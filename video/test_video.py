"""The video service with a stand-in for the clip maker and for Ollama's proxy: python3 -m unittest discover -s video"""
import base64, contextlib, http.client, json, os, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_clip  # noqa: E402
import make_still  # noqa: E402
import video_service as V  # noqa: E402

KEY = "k" * 40
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50
MAKER = r'''
import json, os, sys, time
job = json.load(sys.stdin)
with open(os.environ["SEEN"], "a") as f:
    f.write(json.dumps(dict(job, argv=sys.argv, photo_there=bool(job.get("photo")) and os.path.exists(job["photo"]), pid=os.getpid())) + "\n")
if "crash" in job["prompt"]:
    raise MemoryError("the secret prompt was: " + job["prompt"])
if "slow" in job["prompt"]:
    time.sleep(30)
if "outs" in job:
    for i, out in enumerate(job["outs"]):
        open(out, "wb").write(b"picture %d" % i)
    sys.exit()
open(job["out"], "wb").write(b"mp4 " + job["prompt"].encode())
'''


class FakeGpu(BaseHTTPRequestHandler):
    """The proxy's /gpu and Ollama's /api/ps and /api/generate, on one port."""
    def log_message(self, *a):
        pass

    def answer(self, body, code=200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def state(self):
        s = self.server
        return {"held": s.held, "active": s.active, "waiting": 0, "idle_seconds": 0 if s.active else s.idle}

    def do_GET(self):
        s = self.server
        if self.path == "/api/ps":
            return self.answer({"models": [{"name": m} for m in s.models]})
        self.answer(self.state())

    def do_POST(self):
        s = self.server
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/api/generate":
            s.calls.append("unload")
            s.models.remove(json.loads(body)["model"])
            return self.answer({})
        if self.path == "/api/chat":
            s.calls.append("read")
            s.models[:] = [json.loads(body)["model"]]
            return self.answer({"message": {"content": s.says.pop(0)}})
        if s.refuse:
            s.held = False
            return self.answer({"detail": "too long"}, 409)
        s.calls.append("renew" if s.held else "hold")
        s.held = True
        self.answer(self.state())

    def do_DELETE(self):
        self.server.calls.append("release")
        self.server.held = False
        self.answer(self.state())


class Service(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        maker = os.path.join(self.tmp.name, "maker.py")
        with open(maker, "w") as f:
            f.write(MAKER)
        os.environ["SEEN"] = os.path.join(self.tmp.name, "seen")
        self.gpu = self.serve(FakeGpu)
        for k, v in dict(held=False, active=0, idle=60, models=["qwen"], calls=[], refuse=False).items():
            setattr(self.gpu, k, v)
        url = "http://127.0.0.1:%d" % self.gpu.server_address[1]
        self.dir = os.path.join(self.tmp.name, "clips")
        os.mkdir(self.dir)
        new = dict(KEY=KEY, DIR=self.dir, OLLAMA=url, GPU=url, MAKER=[sys.executable, maker], POLL=0.02, RENEW=0.05,
                   gpu_free_mb=lambda: 99999, CLIPS={}, LINE=V.deque(), log=lambda t: self.logged.append(t))
        self.logged = []
        for k, v in new.items():
            self.addCleanup(setattr, V, k, getattr(V, k))
            setattr(V, k, v)
        self.http = self.serve(V.Handler)
        self.stop = False

    def serve(self, handler):
        s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        s.daemon_threads = True
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return s

    @contextlib.contextmanager
    def working(self):
        """The worker runs inside this block, and has ended after it."""
        end = threading.Event()

        def loop():
            while not end.is_set():
                if V.LINE:
                    V.work(V.LINE.popleft())
                time.sleep(0.01)
        t = threading.Thread(target=loop, daemon=True)
        t.start()
        try:
            yield
        finally:
            end.set()
            t.join(10)
            self.assertFalse(t.is_alive())

    def ask(self, method, path, body=None, key=KEY):
        c = http.client.HTTPConnection("127.0.0.1", self.http.server_address[1], timeout=10)
        try:
            c.request(method, path, json.dumps(body) if body is not None else None, {"Authorization": "Bearer " + key})
            r = c.getresponse()
            data = r.read()
            return r.status, json.loads(data) if r.getheader("Content-Type") == "application/json" else data
        finally:
            c.close()

    def order(self, prompt="a tram", **more):
        status, d = self.ask("POST", "/clips", dict({"prompt": prompt, "shape": "wide"}, **more))
        self.assertEqual(status, 200, d)
        return d["id"]

    def until(self, id_, state, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            s = self.ask("GET", "/clips/" + id_)[1]
            if s["state"] == state:
                return s
            time.sleep(0.02)
        self.fail("never %s, last %s, log %s" % (state, s, self.logged))

    def seen(self):
        with open(os.environ["SEEN"]) as f:
            return [json.loads(line) for line in f]

    def test_a_clip_from_a_photo_from_start_to_end(self):
        with self.working():
            id_ = self.order("a tram 路面電車", image=base64.b64encode(PNG).decode(), shape="tall")
            self.until(id_, "done")
        self.assertEqual(self.ask("GET", "/clips/%s.mp4" % id_), (200, "mp4 a tram 路面電車".encode()))
        job = self.seen()[0]
        self.assertEqual((job["shape"], job["photo_there"]), ("tall", True))
        self.assertNotIn("tram", " ".join(job["argv"]))                       # not where a process list shows it
        self.assertEqual(os.listdir(self.dir), [id_ + ".mp4"])                # the photo is gone
        calls = [c for c in self.gpu.calls if c != "renew"]
        self.assertEqual(calls, ["hold", "unload", "release"])
        self.assertNotIn("tram", " ".join(self.logged))

    def numbers(self):
        """What /metrics says, without the lines that are 0."""
        status, text = self.ask("GET", "/metrics", key="none")
        self.assertEqual(status, 200)
        rows = [line.rsplit(" ", 1) for line in text.decode().splitlines() if not line.startswith("#")]
        self.assertEqual(len(rows), 20)
        return {k: float(v) for k, v in rows if float(v)}

    def test_what_the_dashboard_reads(self):
        for name, zero in (("ENDED", 0), ("TIMES", None)):
            old = getattr(V, name)
            self.addCleanup(setattr, V, name, old)
            setattr(V, name, {k: 0 if zero == 0 else [0, 0.0] for k in old})
        self.assertEqual(self.numbers(), {})
        waiting = self.order("a secret garden")
        self.assertEqual(self.numbers(), {'tabi_video_clips{state="waiting"}': 1})
        self.ask("DELETE", "/clips/" + waiting)
        with self.working():
            self.until(self.order("a tram"), "done")
            self.until(self.order("a bridge", image=base64.b64encode(PNG).decode()), "done")
            self.until(self.order("crash"), "failed")
        n = self.numbers()
        self.assertEqual({k: v for k, v in n.items() if "_sum" not in k}, {
            'tabi_video_clips_total{kind="text",result="stopped"}': 1, 'tabi_video_clips_total{kind="text",result="done"}': 1,
            'tabi_video_clips_total{kind="photo",result="done"}': 1, 'tabi_video_clips_total{kind="text",result="failed"}': 1,
            'tabi_video_wait_seconds_count{kind="text"}': 2, 'tabi_video_wait_seconds_count{kind="photo"}': 1,
            'tabi_video_make_seconds_count{kind="text"}': 1, 'tabi_video_make_seconds_count{kind="photo"}': 1})
        self.assertTrue(0 < n['tabi_video_make_seconds_sum{kind="text"}'] < 8)
        self.assertNotIn(b"secret", self.ask("GET", "/metrics")[1])

    def test_words_reach_the_maker_and_are_forgotten(self):
        with self.working():
            id_ = self.order("a tram", words=" Happy New Year ")
            self.until(id_, "done")
            self.until(self.order("a bridge"), "done")
        with open(os.environ["SEEN"]) as f:
            self.assertEqual([json.loads(line)["words"] for line in f], ["Happy New Year", ""])
        self.assertEqual(V.CLIPS[id_].words, "")
        self.assertNotIn("Happy", " ".join(self.logged))
        for bad in ("x" * 61, 5):
            self.assertEqual(self.ask("POST", "/clips", {"prompt": "a", "words": bad})[0], 400)

    def test_sounds_reach_the_clip_but_not_the_picture(self):
        self.with_stills("Happy New Year")
        with self.working():
            id_ = self.order("a cabin in the snow", words="Happy New Year", sounds=" Sleigh bells jingle brightly ")
            self.until(id_, "done")
            self.until(self.order("a tram"), "done")
        still, clip, plain = self.jobs()
        self.assertNotIn("bells", still["prompt"])
        self.assertTrue(clip["prompt"].startswith("a cabin in the snow. Sleigh bells jingle brightly. All writing stays"), clip["prompt"])
        self.assertEqual(plain["prompt"], "a tram")
        self.assertEqual(V.CLIPS[id_].sounds, "")
        self.assertEqual(self.ask("POST", "/clips", {"prompt": "a", "sounds": 5})[0], 400)

    def with_stills(self, *says):
        for k, v in dict(STILLS=V.MAKER, READER="muse").items():
            self.addCleanup(setattr, V, k, getattr(V, k))
            setattr(V, k, v)
        self.gpu.says = list(says)

    def jobs(self):
        with open(os.environ["SEEN"]) as f:
            return [json.loads(line) for line in f]

    def test_words_in_the_scene(self):
        self.with_stills("HAPPY\nYEAR", "Happy New Year!\nHappy  new year")
        with self.working():
            self.until(self.order("a tram", words="Happy New Year"), "done")
        still, clip = self.jobs()
        self.assertEqual((still["words"], len(still["outs"])), ("Happy New Year", 2))
        self.assertEqual((clip["words"], clip["photo_there"]), ("", True))
        self.assertIn("stays exactly as it is", clip["prompt"])
        self.assertEqual([c for c in self.gpu.calls if c != "renew"], ["hold", "unload", "read", "read", "unload", "release"])
        self.assertEqual([n for n in os.listdir(self.dir) if not n.endswith(".mp4")], [])
        self.assertNotIn("Happy", " ".join(self.logged))

    def test_accents_are_left_off_capitals(self):
        for words, drawn in (("Meilleurs vœux", "MEILLEURS VOEUX"), ("Joyeux Noël, Amélie !", "JOYEUX NOEL, AMELIE !"), ("Garçon", "GARCON"),
                             ("¡Feliz año nuevo, José!", "¡FELIZ AÑO NUEVO, JOSE!"),                # ano is another word
                             ("Happy New Year", "Happy New Year"), ("It’s Emma’s day", "It’s Emma’s day"), ("よいお年を", "よいお年を"),
                             ("Hyvää joulua", "Hyvää joulua"), ("Šťastný nový rok", "Šťastný nový rok"), ("Chúc mừng năm mới", "Chúc mừng năm mới")):
            self.assertEqual(V.to_draw(words), drawn)
        self.with_stills("M E I L L E U R S / V Ô E U X", "M E I L L E U R S / V O E U X")
        with self.working():
            self.until(self.order("a tram", words="Meilleurs vœux"), "done")
        still, clip = self.jobs()
        self.assertEqual((still["words"], len(still["outs"]), clip["words"], clip["photo_there"]), ("MEILLEURS VOEUX", 2, "", True))

    def test_a_picture_without_a_stray_quotation_mark_goes_first(self):
        for says, taken in ((["H i / y o u ”", "H i / y o u"], 2), (["‘ H i / y o u .", "H i / y u o"], 1)):
            self.with_stills(*says)
            self.logged.clear()
            with self.working():
                self.until(self.order("a tram", words="Hi you"), "done")
            self.assertTrue([t for t in self.logged if "picture %d of 2" % taken in t], self.logged)
        self.assertEqual([V.stray("J'aime", w) for w in ("J’aime", "Jaime")], [False, True])

    def test_words_go_on_top_when_no_picture_is_right(self):
        self.with_stills(*["あけましで よめでとう"] * 4)
        with self.working():
            self.until(self.order("a tram, the words on a sign, soft snow.", words="あけまして おめでとう"), "done")
            self.until(self.order("crash", words="Hi"), "failed")       # no picture, and then no clip either
            self.until(self.order("a tram", words="Hi", image=base64.b64encode(PNG).decode()), "done")
        still, clip, _, crash, photo = self.jobs()
        self.assertEqual((len(still["outs"]), clip["words"], clip["photo"], clip["prompt"]), (4, "あけまして おめでとう", None, "a tram, soft snow."))
        self.assertEqual((crash["words"], photo["words"], photo["photo_there"]), ("Hi", "Hi", True))

    def test_a_picture_can_be_stopped(self):
        self.with_stills()
        with self.working():
            id_ = self.order("slow", words="Hi")
            self.until(id_, "making")
            self.ask("DELETE", "/clips/" + id_)
            self.assertEqual(self.until(id_, "failed")["reason"], "stopped")
        self.assertEqual(os.listdir(self.dir), [])

    def test_every_request_needs_the_key(self):
        id_ = self.order()
        for method, path in (("GET", "/healthz"), ("POST", "/clips"), ("GET", "/clips/" + id_), ("GET", "/clips/%s.mp4" % id_), ("DELETE", "/clips/" + id_)):
            for key in ("", "x", KEY + "k", "é"):
                self.assertEqual(self.ask(method, path, key=key.encode().decode("latin-1"))[0], 401, (method, path))
        self.assertEqual(self.ask("GET", "/healthz"), (200, {"ok": True}))
        self.assertEqual(len(V.LINE), 1)

    def test_odd_requests_are_refused(self):
        for body in ({}, {"prompt": ""}, {"prompt": 5}, {"prompt": "x", "shape": "round"}, {"prompt": "x", "image": "%%%"}, [1],
                     {"prompt": "x", "image": base64.b64encode(b"GIF89a").decode()}, {"prompt": "x", "image": {"a": 1}}):
            self.assertEqual(self.ask("POST", "/clips", body)[0], 400, body)
        for path in ("/clips/../../etc/passwd", "/clips/" + "0" * 32, "/clips/" + "0" * 32 + ".mp4", "/", "/clips/../x.mp4"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)
        self.assertEqual(os.listdir(self.dir), [])

    def test_how_long_a_clip_is(self):
        for bad in (4, 21, 600, 0, -5, "10", 10.5, True, None, [10]):
            status, d = self.ask("POST", "/clips", {"prompt": "x", "seconds": bad})
            self.assertEqual((status, d), (400, {"error": "seconds: 5 to 20"}), bad)
        self.assertEqual(len(V.LINE), 0)
        needs = []
        with self.working():
            V.gpu_free_mb = lambda: needs.append(1) or 28000        # enough for a short clip, not for a long one
            for seconds in ({}, {"seconds": 10}):
                self.until(self.order(**seconds), "done")
        with open(os.environ["SEEN"]) as f:
            self.assertEqual([json.loads(line)["seconds"] for line in f], [5, 10])
        for seconds, room in ((10, True), (20, False)):
            clip = V.Clip("x")
            clip.seconds, self.gpu.models = seconds, []
            now = [0.0]
            V.time, old = type("T", (), {"monotonic": staticmethod(lambda: now.__setitem__(0, now[0] + 5) or now[0]), "sleep": staticmethod(lambda s: None)}), V.time
            try:
                if room:
                    V.unload_models(clip)
                else:
                    self.assertRaises(V.Stopped, V.unload_models, clip)
            finally:
                V.time = old

    def test_the_number_of_frames(self):
        for seconds, frames in ((None, "121"), (10, "241"), (20, "481")):
            job = {"shape": "wide", "seed": 1, "out": "o", "prompt": "p"}
            if seconds:
                job["seconds"] = seconds
            a = make_clip.arguments(job, "/m")
            self.assertEqual(a[a.index("--num-frames") + 1], frames)

    def test_the_line_has_room_for_three(self):
        ids = [self.order("clip %d" % i) for i in range(3)]
        self.assertEqual(self.ask("POST", "/clips", {"prompt": "one more"})[0], 429)
        with self.working():
            for i in ids:
                self.until(i, "done")
        self.assertEqual([j["prompt"] for j in self.seen()], ["clip 0", "clip 1", "clip 2"])

    def test_it_waits_while_the_gpu_is_used_and_until_it_is_quiet(self):
        self.gpu.active = 1
        with self.working():
            id_ = self.order()
            time.sleep(0.2)
            self.gpu.active, self.gpu.idle = 0, 3
            time.sleep(0.2)
            self.assertEqual((self.ask("GET", "/clips/" + id_)[1]["state"], self.gpu.calls), ("waiting", []))
            self.gpu.idle = 15
            self.until(id_, "done")

    def test_after_a_while_it_holds_new_requests_back_and_lets_the_running_one_finish(self):
        V.PATIENCE, old = 0.1, V.PATIENCE
        self.addCleanup(setattr, V, "PATIENCE", old)
        self.gpu.active = 1
        with self.working():
            id_ = self.order()
            end = time.time() + 5
            while "hold" not in self.gpu.calls and time.time() < end:
                time.sleep(0.01)
            time.sleep(0.1)
            self.assertEqual(self.ask("GET", "/clips/" + id_)[1]["state"], "waiting")
            self.assertNotIn("unload", self.gpu.calls)
            self.gpu.active = 0
            self.until(id_, "done")

    def test_a_request_that_does_not_end_gets_the_gpu_back(self):
        for k, v in dict(PATIENCE=0.05, DRAIN=0.1, GIVE_UP=0.6).items():
            self.addCleanup(setattr, V, k, getattr(V, k))
            setattr(V, k, v)
        self.gpu.active = 1
        with self.working():
            self.assertEqual(self.until(self.order(), "failed")["reason"], "busy")
        self.assertFalse(self.gpu.held)
        self.assertIn("release", self.gpu.calls)

    def check_ended(self, id_, reason):
        self.assertEqual(self.until(id_, "failed")["reason"], reason)
        self.assertEqual(self.ask("GET", "/clips/%s.mp4" % id_)[0], 404)

    def assert_gone(self, pid):
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def started(self):
        end = time.time() + 5
        while time.time() < end:
            if os.path.exists(os.environ["SEEN"]) and self.seen():
                return self.seen()[0]["pid"]
            time.sleep(0.02)
        self.fail("never started")

    def test_stopping_a_clip_that_is_being_made_frees_the_gpu(self):
        with self.working():
            id_ = self.order("slow", image=base64.b64encode(PNG).decode())
            pid = self.started()
            self.assertEqual(self.ask("DELETE", "/clips/" + id_)[0], 200)
            self.check_ended(id_, "stopped")
        self.assert_gone(pid)
        self.assertFalse(self.gpu.held)
        self.assertEqual(os.listdir(self.dir), [])

    def test_stopping_a_waiting_clip_and_deleting_a_finished_one(self):
        first = self.order(image=base64.b64encode(PNG).decode())
        self.ask("DELETE", "/clips/" + first)
        self.check_ended(first, "stopped")
        with self.working():
            second = self.order()
            self.until(second, "done")
        self.ask("DELETE", "/clips/" + second)
        self.check_ended(second, "stopped")
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_clip_that_takes_too_long_is_ended(self):
        V.LIMIT, old = 0.5, V.LIMIT
        self.addCleanup(setattr, V, "LIMIT", old)
        with self.working():
            id_ = self.order("slow")
            pid = self.started()
            self.check_ended(id_, "too long")
        self.assert_gone(pid)
        self.assertFalse(self.gpu.held)
        self.assertIn("renew", self.gpu.calls)

    def test_it_ends_when_the_line_takes_the_gpu_back(self):
        with self.working():
            id_ = self.order("slow")
            self.started()
            self.gpu.refuse = True
            self.check_ended(id_, "too long")

    def test_a_crash_is_logged_without_the_prompt_and_the_next_clip_is_made(self):
        with self.working():
            bad, good = self.order("crash secret"), self.order("fine")
            self.check_ended(bad, "failed")
            self.until(good, "done")
        self.assertIn("MemoryError", " ".join(self.logged))
        self.assertNotIn("secret", " ".join(self.logged))
        self.assertEqual(os.listdir(self.dir), [good + ".mp4"])

    def test_without_a_line_it_only_unloads(self):
        V.GPU = ""
        with self.working():
            self.until(self.order(), "done")
        self.assertEqual(self.gpu.calls, ["unload"])

    def test_after_a_restart_finished_clips_are_there_and_half_made_work_is_gone(self):
        ids = ["%032x" % i for i in range(4)]
        for name in (ids[0] + ".mp4", ids[1] + ".part.mp4", ids[2] + ".err", ids[3] + ".photo.png", "notes.txt"):
            with open(os.path.join(self.dir, name), "wb") as f:
                f.write(b"x")
        V.start_afresh()
        self.assertEqual(sorted(os.listdir(self.dir)), sorted([ids[0] + ".mp4", "notes.txt"]))
        self.assertEqual(self.ask("GET", "/clips/%s.mp4" % ids[0]), (200, b"x"))

    def test_clips_go_after_a_day(self):
        with self.working():
            old, new = self.order("old"), self.order("new")
            self.until(new, "done")
        V.CLIPS[old].since -= V.KEEP + 1
        V.forget_old()
        self.assertEqual(self.ask("GET", "/clips/" + old)[0], 404)
        self.assertEqual(os.listdir(self.dir), [new + ".mp4"])


class Sizes(unittest.TestCase):
    def test_a_photo_keeps_its_shape(self):
        for w, h in ((1600, 1200), (1200, 1600), (1600, 900), (900, 1600), (1000, 1000), (1600, 1067), (1280, 800)):
            cw, ch = make_clip.size_for(w, h)
            self.assertEqual((cw % 64, ch % 64), (0, 0))
            self.assertLessEqual(cw * ch, make_clip.AREA * 1.03)
            self.assertLess(max(cw / ch / (w / h), w / h / (cw / ch)), 1.08, (w, h, cw, ch))

    def test_lines(self):
        def width(text):
            return sum(100 if ord(c) > 0x2000 else 60 for c in text)
        for words, w, h, lines in (("Happy New Year", 1280, 704, ["Happy New Year"]), ("Happy New Year 2027", 704, 1280, ["Happy New", "Year 2027"]),
                                   ("あけまして おめでとう", 704, 1280, ["あけまして", "おめでとう"]), ("Hi", 704, 1280, ["Hi"]),
                                   ("明けましておめでとう！今年もよろしくお願いします。", 1280, 704, ["明けましておめでとう！", "今年もよろしくお願いします。"])):
            size, got = make_clip.laid_out(words, w, h, width)
            self.assertEqual(got, lines)
            self.assertLessEqual(max(map(width, got)) * size / 100, w * .9)

    def test_how_much_louder(self):
        for loudness, peak, gain in ((-16, -6, 0), (-26, -14, 10), (-12, -5, -4),       # to the usual loudness
                                     (-26, -4, 3),                                      # the peaks keep their shape
                                     (-64, -53, 24), (-200, -200, 0)):                  # a hum is not blown up, silence stays
            self.assertAlmostEqual(make_clip.louder_by(loudness, peak), gain, msg=(loudness, peak))

    def test_a_picture_is_not_asked_for_camera_and_sounds(self):
        ask = make_still.asked({"prompt": "Snow falls on a hill, the words glow in the sky, camera moving slowly, soft wind and chimes.", "words": "Hi"})
        self.assertTrue(ask.startswith('Snow falls on a hill, the words glow in the sky. The writing reads "Hi"'), ask)
        self.assertTrue(make_still.asked({"prompt": "The camera pans.", "words": "Hi"}).startswith("The camera pans"))

    def test_the_prompt_is_one_argument(self):
        args = make_clip.arguments({"prompt": "--help me", "shape": "tall", "photo": None, "out": "/o.mp4", "seed": 1}, "/m")
        self.assertEqual(args[args.index("--width") + 1], "704")
        self.assertIn("--prompt=--help me", args)


if __name__ == "__main__":
    unittest.main()
