#!/usr/bin/env python3
"""Makes short video clips, one at a time, on a machine whose GPU is shared with Ollama.

Standard library only; the clip itself is made by make_clip.py in a process of its own, with the Python environment of
the video model (LTX-2), so that all GPU memory is free again when it ends. Tabi's server is the only client.

  POST   /clips  {"prompt", "shape": "wide" | "tall", "image": base64 JPEG/PNG, "words": text, "sounds": text, "seconds": 5 to 20;
                 the last four optional}   -> {"id"}   words appear in the scene, or else on top of it; 5 seconds if not said
  GET    /clips/<id>        -> {"state": "waiting" | "making" | "done" | "failed", "elapsed", "reason"}
  GET    /clips/<id>.mp4    the finished clip
  DELETE /clips/<id>        stops it, or deletes it
  GET    /healthz           -> {"ok": true}
  GET    /metrics           counts and times for Prometheus; no key needed, nothing in it but numbers
Every other request needs "Authorization: Bearer <VIDEO_KEY>".

The GPU: with GPU_URL set (a proxy in front of Ollama that can hold requests back: GET /gpu, POST and DELETE /gpu/hold),
a clip waits for a quiet moment, holds the GPU, unloads Ollama's models, and lets go when it is done. Without GPU_URL it
only unloads the models.

A photo is deleted when its clip is done or has failed, a clip after a day. Prompts are never logged.
Env (see video.env.example): VIDEO_KEY, VIDEO_BIND, VIDEO_PORT, VIDEO_DIR, VIDEO_PYTHON, VIDEO_MODELS, VIDEO_FONT, VIDEO_STILLS,
VIDEO_STILLS_PYTHON, VIDEO_READER, OLLAMA_URL, GPU_URL.
"""
import base64, hmac, json, os, re, secrets, signal, subprocess, sys, threading, time, unicodedata, urllib.error, urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
KEY = os.environ.get("VIDEO_KEY", "")
DIR = os.environ.get("VIDEO_DIR") or os.environ.get("STATE_DIRECTORY", "").split(":")[0]
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
GPU = os.environ.get("GPU_URL", "").rstrip("/")
MAKER = [os.environ.get("VIDEO_PYTHON", sys.executable), os.path.join(HERE, "make_clip.py")]
# For words in the scene itself (on a sign, in the snow): an image model that can spell makes the first picture, and READER, a
# model of Ollama's that can see, checks it. Without them the words are drawn on top of the clip.
STILLS = [os.environ.get("VIDEO_STILLS_PYTHON", ""), os.path.join(HERE, "make_still.py")] if os.environ.get("VIDEO_STILLS") else None
READER = os.environ.get("VIDEO_READER", "")

MAX_WAITING = 3             # clips in line behind the one being made
BODY_MAX = 5_000_000        # a request, photo included
PROMPT_MAX = 2000
WORDS_MAX = 60
SOUNDS_MAX = 500
SECONDS, SECONDS_MAX = 5, 20        # the length of a clip: usually, at most. 20 need 29.5 GB of GPU memory and 110 s
KEEP = 24 * 3600            # seconds a clip stays
QUIET = 15                  # seconds without a model request before a clip starts
PATIENCE = 30               # after this long it no longer waits for quiet: new requests wait, the running one finishes
DRAIN = 60                  # seconds the running one gets for that
GIVE_UP = 900               # a clip that got no GPU for this long has failed
STILLS_LIMIT = 150          # of them for pictures with words; after that the words are drawn on top
LIMIT = 300                 # seconds from holding the GPU to the end: a held request must be answered within 10 minutes
LEASE, RENEW = 60, 15
POLL = 1.0
GPU_FREE_MB = int(os.environ.get("VIDEO_GPU_MB", "27000"))     # free GPU memory a clip needs
GPU_MORE_MB = 3500          # and that much more when it is longer than 10 seconds
CLIP_ID = re.compile(r"^[0-9a-f]{32}$")


class Stopped(Exception):
    """This clip ends here; the text is the reason the client gets."""


class Clip:
    def __init__(self, prompt="", shape="wide", photo=None, id_=None):
        self.id = id_ or secrets.token_hex(16)
        self.prompt, self.shape, self.photo = prompt, shape, photo
        self.state, self.reason, self.cancel = "waiting", "", False
        self.created = self.since = time.time()
        self.kind = "photo" if photo else "text"
        self.words, self.sounds, self.seconds = "", "", SECONDS

    def enter(self, state, reason=""):
        self.state, self.reason, self.since = state, reason, time.time()

    @property
    def file(self):
        return os.path.join(DIR, self.id + ".mp4")


CLIPS = {}
LINE = deque()
LOCK = threading.Condition()


# ---------- what the dashboard shows ----------
KINDS, RESULTS = ("text", "photo"), ("done", "stopped", "busy", "too long", "failed")
# All there at 0 from the start: Prometheus does not see the first event of a series that begins with it.
ENDED = {(k, r): 0 for k in KINDS for r in RESULTS}
TIMES = {(what, k): [0, 0.0] for what in ("wait", "make") for k in KINDS}       # [clips, seconds]


def count_end(clip, result):
    with LOCK:
        ENDED[clip.kind, result if result in RESULTS else "failed"] += 1


def count_time(what, clip, seconds):
    with LOCK:
        TIMES[what, clip.kind][0] += 1
        TIMES[what, clip.kind][1] += seconds


def metrics():
    with LOCK:
        out = ["# HELP tabi_video_clips_total Clips that ended, by how.", "# TYPE tabi_video_clips_total counter"]
        out += ['tabi_video_clips_total{kind="%s",result="%s"} %d' % (k, r, n) for (k, r), n in ENDED.items()]
        for what, text in (("wait", "From the request to the start of the work."), ("make", "Making a clip that was finished.")):
            name = "tabi_video_%s_seconds" % what
            out += ["# HELP %s %s" % (name, text), "# TYPE %s summary" % name]
            for k in KINDS:
                n, seconds = TIMES[what, k]
                out += ['%s_count{kind="%s"} %d' % (name, k, n), '%s_sum{kind="%s"} %.3f' % (name, k, seconds)]
        now = [c.state for c in CLIPS.values()]
        out += ["# HELP tabi_video_clips Clips waiting or being made now.", "# TYPE tabi_video_clips gauge"]
        out += ['tabi_video_clips{state="%s"} %d' % (s, now.count(s)) for s in ("waiting", "making")]
    return "\n".join(out) + "\n"


# ---------- the GPU ----------
def call(url, method="GET", body=None, timeout=10):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


class Hold:
    """Holds the GPU until release(), renewing the lease. `lost`: the line took it back."""

    def __init__(self):
        self.lost, self._end = False, threading.Event()
        self.state = call("%s/gpu/hold?lease=%d" % (GPU, LEASE), "POST")
        self.thread = threading.Thread(target=self._renew, daemon=True)
        self.thread.start()

    def _renew(self):
        while not self._end.wait(RENEW):
            try:
                call("%s/gpu/hold?lease=%d" % (GPU, LEASE), "POST")
            except urllib.error.HTTPError as e:
                if e.code == 409:
                    self.lost = True
                    return
            except OSError:
                pass            # the proxy is restarting: the next renewal holds it again

    def release(self):
        self._end.set()
        self.thread.join()      # a renewal under way must not hold it again after this
        try:
            call(GPU + "/gpu/hold", "DELETE")
        except OSError:
            pass                # the lease ends by itself


def take_gpu(clip):
    """Wait for a good moment and hold the GPU. Returns the Hold, or None when there is no line to stand in."""
    if not GPU:
        return None
    began = time.monotonic()
    while True:
        waited = time.monotonic() - began
        if clip.cancel:
            raise Stopped("stopped")
        if waited > GIVE_UP:
            raise Stopped("busy")
        try:
            s = call(GPU + "/gpu")
            quiet = not s["held"] and s["active"] == 0 and s["idle_seconds"] >= QUIET
            if quiet or (waited > PATIENCE and not s["held"]):
                hold = Hold()
                try:
                    if drained(clip, hold):
                        return hold
                except BaseException:
                    hold.release()
                    raise
                hold.release()
                time.sleep(POLL * 5)
        except (OSError, ValueError, KeyError):
            pass                # the proxy is away for a moment
        time.sleep(POLL)


def drained(clip, hold):
    """The requests that were being answered when the hold began have ended (new ones wait)."""
    end = time.monotonic() + DRAIN
    active = hold.state["active"]
    while active:
        if clip.cancel:
            raise Stopped("stopped")
        if time.monotonic() > end or hold.lost:
            return False
        time.sleep(POLL)
        active = call(GPU + "/gpu")["active"]
    return True


def gpu_free_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return GPU_FREE_MB      # cannot be read: try


def unload_models(clip):
    """Ask Ollama to let go of its models (straight, not through the line, which is held) and wait for the memory."""
    end, need = time.monotonic() + 30, GPU_FREE_MB + (GPU_MORE_MB if clip.seconds > 10 else 0)
    while time.monotonic() < end:
        loaded = call(OLLAMA + "/api/ps").get("models") or []
        for m in loaded:
            call(OLLAMA + "/api/generate", "POST", {"model": m["name"], "keep_alive": 0}, timeout=30)
        if not loaded and gpu_free_mb() >= need:
            return
        time.sleep(POLL / 2)
    raise Stopped("busy")


# ---------- a clip ----------
def run(command, job, clip, hold, deadline):
    """Run one of the two makers. Its output, a list of files, must be there in the end."""
    errors = os.path.join(DIR, clip.id + ".err")
    try:
        with open(errors, "wb") as err:
            # The prompt goes in on standard input: an argument could be read by anyone with a process list.
            p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, start_new_session=True)
        why = ""
        try:
            try:
                p.stdin.write(json.dumps(job).encode())
                p.stdin.close()
            except BrokenPipeError:
                pass
            while p.poll() is None and not why:
                time.sleep(POLL / 4)
                why = ("stopped" if clip.cancel else "too long" if time.monotonic() > deadline or (hold and hold.lost) else "")
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        if why:
            raise Stopped(why)
        if p.returncode or not all(map(os.path.exists, job.get("outs") or [job["out"]])):
            # Which error it was, never its text, which can quote the prompt.
            with open(errors, encoding="utf-8", errors="replace") as f:
                names = re.findall(r"^(?:\w+\.)*(\w*(?:Error|Exception|Interrupt))\b", f.read()[-20000:], re.M)
            log("%s failed: exit %d, %s" % ("a picture" if "outs" in job else "a clip", p.returncode, names[-1] if names else "no error named"))
            raise Stopped("failed")
    finally:
        remove(errors)


def letters(text):
    """What counts when words are compared: letters and digits, without case, spaces and signs."""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


PLAIN = dict(zip("ÁÀÂÇÉÈÊËÍÌÎÏÓÒÔÚÙÛŸ", "AAACEEEEIIIIOOOUUUY"), **{"Œ": "OE", "Ñ": "Ñ"})       # Ñ is a letter of its own


def to_draw(words):
    """The words as the image model can write them. It cannot do œ and mixes up accents, so French and Spanish get capitals
    without them, as on many a card. Other languages (Hyvää, Šťastný) would be wrong without theirs and stay as they are."""
    capitals = unicodedata.normalize("NFC", words).upper()
    odd = [c for c in capitals if c.isalpha() and not c.isascii()]
    return "".join(PLAIN.get(c, c) for c in capitals) if odd and all(c in PLAIN for c in odd) else words


def stray(said, words):
    """Is there a quotation mark in the picture that is not in the words? The image model takes some over from its request."""
    def marks(text):
        return set(re.sub("[‘’`´]", "'", re.sub("[“”„«»「」]", '"', text))) & {"'", '"'}
    return bool(marks(said) - marks(words))


def reads(path, words):
    """What the picture says: "right", "stray" (right, with a stray quotation mark) or "". Saying it more than once is fine."""
    with open(path, "rb") as f:
        picture = base64.b64encode(f.read()).decode()
    # Asked to copy the writing, the reader corrects it (vôeux became vœux); spelling it out, it does not.
    said = call(OLLAMA + "/api/chat", "POST", {
        "model": READER, "stream": False, "think": False, "options": {"num_ctx": 8192, "temperature": 0, "num_predict": 1500},
        "messages": [{"role": "user", "images": [picture], "content": "Spell out the writing in this picture: every single character as "
                      "it is drawn, with its accents, one after another, separated by spaces, with / between words. Do not correct "
                      "anything: it may be misspelt or have stray marks. Answer with the characters only."}]}, timeout=60)["message"]["content"]
    got, wanted = letters(said), letters(words)
    if not got or got != wanted * (len(got) // len(wanted)):
        return ""
    return "stray" if stray(said, words) else "right"


# What a request says about the writing in its scene.
WRITING = re.compile(r"\b(?:words?|letter(?:s|ing)|writing|writ(?:ten|es)|greeting|message|text|signs?|signboard|banner|read(?:s|ing)|spell\w*|says)\b", re.I)


def without_writing(prompt):
    """The request for a clip with its words drawn on top: a sign left in the scene would be scribbled on."""
    parts = [p for p in re.split(r"(?<=[.,;])\s+", prompt) if not WRITING.search(p)]
    return " ".join(parts) or prompt


def picture_with(clip, hold, deadline):
    """A first picture that has the words in the scene, spelt right; None when that did not work out."""
    # Latin letters nearly always come out right, Japanese about two times in three.
    words = to_draw(clip.words)
    outs = [os.path.join(DIR, "%s.still%d.png" % (clip.id, i)) for i in range(2 if letters(words).isascii() else 4)]
    job = {"prompt": clip.prompt, "words": words, "shape": clip.shape, "outs": outs, "seed": secrets.randbelow(2 ** 31)}
    began = time.monotonic()
    try:
        run(STILLS, job, clip, hold, deadline)
        best = None
        for i, path in enumerate(outs):
            found = reads(path, words)
            if clip.cancel:
                raise Stopped("stopped")
            if found and (best is None or found == "right"):
                best = (i, path, found)
            if found == "right":
                break
        if best:
            i, path, found = best
            log("words: picture %d of %d is %s, after %.0f s" % (i + 1, len(outs), {"stray": "right but for a stray mark"}.get(found, found), time.monotonic() - began))
            photo = os.path.join(DIR, clip.id + ".photo.png")
            os.replace(path, photo)
            return photo
        log("words: none of %d pictures is right, after %.0f s" % (len(outs), time.monotonic() - began))
    except Exception as e:
        if clip.cancel or (hold and hold.lost):
            raise
        log("words: no picture (%s)" % type(e).__name__)
    finally:
        remove(*outs)
    return None


def make(clip, hold, began):
    part = os.path.join(DIR, clip.id + ".part.mp4")
    prompt, words, more = clip.prompt, clip.words, ""
    if STILLS and READER and letters(words) and not clip.photo:
        clip.photo = picture_with(clip, hold, began + STILLS_LIMIT)
        unload_models(clip)             # the reader
        if clip.photo:
            words = ""
            more = " All writing stays exactly as it is, sharp and still. One continuous shot that goes on, evenly lit from beginning to end."
        else:
            prompt = without_writing(prompt)
    if clip.sounds:                     # apart from the scene until here: the picture is not asked for them
        prompt = "%s. %s." % (prompt.rstrip(" .,;"), clip.sounds.rstrip(" .,;"))
    try:
        run(MAKER, {"prompt": prompt + more, "shape": clip.shape, "photo": clip.photo, "out": part, "seed": secrets.randbelow(2 ** 31),
                    "words": words, "seconds": clip.seconds}, clip, hold, began + LIMIT)
        os.replace(part, clip.file)
    finally:
        remove(part)


def work(clip):
    """One clip from its turn in the line to its end."""
    hold, began = None, time.monotonic()
    try:
        hold = take_gpu(clip)
        held = time.monotonic()
        clip.enter("making")
        count_time("wait", clip, time.time() - clip.created)
        unload_models(clip)
        make(clip, hold, held)
        if clip.cancel:
            raise Stopped("stopped")
        log("a clip is done: waited %.0f s, made in %.0f s" % (held - began, time.monotonic() - held))
        count_time("make", clip, time.monotonic() - held)
        clip.enter("done")
        count_end(clip, "done")
    except Stopped as e:
        clip.enter("failed", str(e))
        count_end(clip, str(e))
    except Exception as e:
        log("a clip failed: %s" % type(e).__name__)
        clip.enter("failed", "failed")
        count_end(clip, "failed")
    finally:
        if hold:
            hold.release()
        if clip.photo:
            remove(clip.photo)
        clip.prompt = clip.words = clip.sounds = ""
        if clip.state == "failed":
            remove(clip.file)


def worker():
    while True:
        with LOCK:
            while not LINE:
                LOCK.wait()
            clip = LINE.popleft()
        work(clip)


# ---------- files ----------
def remove(*paths):
    for p in paths:
        try:
            os.remove(p)
        except OSError:
            pass


def start_afresh():
    """After a restart: finished clips are still there to fetch, half-made work is cleared."""
    for name in os.listdir(DIR):
        path, id_ = os.path.join(DIR, name), name[:-4]
        if name.endswith(".mp4") and CLIP_ID.match(id_):
            clip = Clip(id_=id_)
            clip.state, clip.created, clip.since = "done", os.path.getmtime(path), os.path.getmtime(path)
            CLIPS[id_] = clip
        elif re.match(r"^[0-9a-f]{32}\.(part\.mp4|err|photo\.png|still\d\.png)$", name):
            remove(path)


def forget_old():
    with LOCK:
        for clip in [c for c in CLIPS.values() if c.state in ("done", "failed") and time.time() - c.since > KEEP]:
            remove(clip.file)
            del CLIPS[clip.id]


def log(text):
    print(text, file=sys.stderr, flush=True)


# ---------- http ----------
def photo_bytes(b64):
    """The decoded photo if it is a JPEG or PNG, else None."""
    try:
        raw = base64.b64decode(b64, validate=True)
    except (ValueError, TypeError):
        return None
    return raw if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n" else None


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "video", ""
    timeout = 30

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        given = self.headers.get("Authorization", "").encode("utf-8", "replace")
        if hmac.compare_digest(given, b"Bearer " + KEY.encode()):
            return True
        self.send(401, {"error": "key"})
        return False

    def clip(self, suffix=""):
        """The clip a path names; answers 404 itself when there is none."""
        m = re.match(r"^/clips/([0-9a-f]{32})%s$" % re.escape(suffix), self.path)
        clip = CLIPS.get(m.group(1)) if m else None
        if not clip:
            self.send(404, {"error": "gone"})
        return clip

    def do_GET(self):
        if self.path == "/metrics":
            return self.send(200, metrics().encode(), "text/plain; version=0.0.4")
        if not self.allowed():
            return
        if self.path == "/healthz":
            return self.send(200, {"ok": True})
        if self.path.endswith(".mp4"):
            clip = self.clip(".mp4")
            if not clip:
                return
            try:
                with open(clip.file, "rb") as f:
                    return self.send(200, f.read(), "video/mp4")
            except OSError:
                return self.send(404, {"error": "not ready" if clip.state != "done" else "gone"})
        clip = self.clip()
        if clip:
            self.send(200, {"state": clip.state, "elapsed": round(time.time() - clip.since), "reason": clip.reason})

    def do_POST(self):
        if not self.allowed():
            return
        if self.path != "/clips":
            return self.send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= BODY_MAX:
                raise ValueError
            data = json.loads(self.rfile.read(n))
            prompt = data["prompt"].strip()[:PROMPT_MAX]
            words = (data.get("words") or "").strip()
            sounds = (data.get("sounds") or "").strip()[:SOUNDS_MAX]
            seconds = data.get("seconds", SECONDS)
            if type(seconds) is not int or not SECONDS <= seconds <= SECONDS_MAX:
                return self.send(400, {"error": "seconds: %d to %d" % (SECONDS, SECONDS_MAX)})
            raw = photo_bytes(data["image"]) if data.get("image") else None
            if not prompt or len(words) > WORDS_MAX or data.get("shape", "wide") not in ("wide", "tall") or (data.get("image") and not raw):
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.send(400, {"error": "bad request"})
        clip = Clip(prompt, data.get("shape", "wide"))
        clip.words, clip.sounds, clip.seconds = words, sounds, seconds
        with LOCK:
            if len(LINE) >= MAX_WAITING:
                return self.send(429, {"error": "full"})
            if raw:
                clip.kind = "photo"
                clip.photo = os.path.join(DIR, clip.id + ".photo.png")
                with open(clip.photo, "wb") as f:
                    f.write(raw)
            CLIPS[clip.id] = clip
            LINE.append(clip)
            LOCK.notify_all()
        self.send(200, {"id": clip.id})

    def do_DELETE(self):
        if not self.allowed():
            return
        clip = self.clip()
        if not clip:
            return
        clip.cancel = True
        with LOCK:
            waiting = clip in LINE
            if waiting:
                LINE.remove(clip)
        if waiting:
            remove(*[p for p in (clip.photo,) if p])
            clip.prompt = clip.words = clip.sounds = ""
            clip.enter("failed", "stopped")
            count_end(clip, "stopped")
        elif clip.state == "done":
            remove(clip.file)
            clip.enter("failed", "stopped")
        self.send(200, {"ok": True})


def main():
    if len(KEY) < 32 or not DIR:
        sys.exit("VIDEO_KEY (32 characters or more) and VIDEO_DIR must be set")
    os.umask(0o077)
    os.makedirs(DIR, exist_ok=True)
    start_afresh()
    threading.Thread(target=worker, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    server = ThreadingHTTPServer((os.environ.get("VIDEO_BIND", "127.0.0.1"), int(os.environ.get("VIDEO_PORT", "8790"))), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop(*_):
        raise SystemExit
    signal.signal(signal.SIGTERM, stop)
    try:
        while True:
            forget_old()
            time.sleep(600)
    finally:        # the clip being made runs in a session of its own: end it, and let go of the GPU
        for clip in CLIPS.values():
            clip.cancel = True
        end = time.monotonic() + 10
        while time.monotonic() < end and any(c.state == "making" for c in CLIPS.values()):
            time.sleep(0.1)


if __name__ == "__main__":
    main()
