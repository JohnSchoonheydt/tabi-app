"""Video clips (server.py, make_video) and the busy notice: python3 -m unittest discover -s server"""
import base64, http.client, io, json, tempfile, threading, time, unittest, urllib.error
from http.server import ThreadingHTTPServer

import server

ID = "ab" * 16
PHOTO = base64.b64encode(b"\xff\xd8\xff photo").decode()
SAID = "A paper boat drifts down the stream."


def call(**args):
    return [{"function": {"name": "make_video", "arguments": args}}]


class Patched(unittest.TestCase):
    def patch(self, **new):
        for k, v in new.items():
            self.addCleanup(setattr, server, k, getattr(server, k))
            setattr(server, k, v)


class MakeVideo(Patched):
    def setUp(self):
        self.calls, self.sent, self.passes = [], [], []
        self.service = {"id": ID}
        self.patch(VIDEO_URL="http://video", VIDEO_KEY="k", video_call=self.video_call, ollama_stream=self.model,
                   add_places=lambda *a: self.passes.append("places"), add_overlay=lambda *a: self.passes.append("overlay"),
                   log_error=lambda *a: None)

    def video_call(self, method, path, body=None, timeout=15):
        self.calls.append((method, path, body))
        if isinstance(self.service, Exception):
            raise self.service
        return json.dumps(self.service).encode()

    def model(self, job, model, messages, tools=None):
        self.sent.append(([dict(m) for m in messages], [t["function"]["name"] for t in tools or []]))
        text, calls = self.turns.pop(0)
        if text == "STOP":
            job.cancel, text = True, ""
        if text:
            job.emit("text", t=text)
        return text, calls, {}

    def run_with(self, *turns, photo=None, video=True):
        self.turns = list(turns)
        job = server.Job()
        history = [{"role": "user", "content": "make a video"}]
        if photo:
            history[0]["images"] = [photo]
        server.run_job(job, "m", history, photo, video=video)
        return job

    def events(self, job, type_):
        return [e for e in job.events if e["type"] == type_]

    def test_words_in_the_picture(self):
        for given, sent in (('"Happy New Year 🎉"', "Happy New Year"), ("「あけまして おめでとう」", "あけまして おめでとう"), ("Joyeux\nNoël", "Joyeux Noël")):
            self.calls.clear()
            self.run_with(("", call(prompt="Snow falls.", words=given)), (SAID, []))
            self.assertEqual(self.calls[0][2], {"prompt": "Snow falls.", "shape": "wide", "words": sent})

    def test_words_that_cannot_be_drawn_are_sent_back(self):
        for words, why in (("สวัสดีปีใหม่", "English"), ("x" * 61, "60")):
            self.calls.clear()
            self.sent.clear()
            self.run_with(("", call(prompt="Snow.", words=words)), ("", call(prompt="Snow.", words="Hello")), (SAID, []))
            self.assertIn(why, self.sent[1][0][-1]["content"])
            self.assertEqual([c[2]["words"] for c in self.calls], ["Hello"])

    def test_a_clip_from_words(self):
        job = self.run_with(("", call(prompt="A paper boat drifts.", shape="tall")), (SAID, []))
        self.assertEqual(self.calls, [("POST", "/clips", {"prompt": "A paper boat drifts.", "shape": "tall"})])
        self.assertEqual(self.events(job, "video"), [{"type": "video", "id": ID}])
        self.assertEqual(self.events(job, "error"), [])
        self.assertEqual(self.passes, [])              # no places pass for a few words about the clip
        self.assertIn(server.VIDEO_NOTE.strip()[:60], self.sent[0][0][0]["content"])

    def test_sounds_are_sent_apart_from_the_scene(self):
        self.run_with(("", call(prompt="Snow falls.", sounds=" Sleigh  bells jingle. ")), (SAID, []))
        self.assertEqual(self.calls[0][2], {"prompt": "Snow falls.", "shape": "wide", "sounds": "Sleigh bells jingle."})
        self.assertIn("sounds", server.VIDEO_TOOL["function"]["parameters"]["required"])

    def test_how_long_a_clip_is(self):
        for given, sent, told in ((20, 20, "20 seconds is being made"), ("10 seconds", 10, "10 seconds"), (12.4, 12, "12 seconds"), (5, None, "5 seconds"),
                                  (2, None, "5 seconds"), ("long", None, "5 seconds"), (None, None, "5 seconds"), ([], None, "5 seconds")):
            self.calls.clear()
            self.sent.clear()
            self.run_with(("", call(prompt="Snow.", seconds=given)), (SAID, []))
            self.assertEqual(self.calls[0][2].get("seconds"), sent, given)
            self.assertIn(told, self.sent[1][0][-1]["content"])

    def test_a_clip_that_would_be_too_long_is_not_made(self):
        for seconds in (21, 60, "90 seconds", 10 ** 9):
            self.calls.clear()
            self.sent.clear()
            job = self.run_with(("", call(prompt="Snow.", seconds=seconds)), ("At most 20 seconds.", []))
            self.assertEqual((self.calls, self.events(job, "video"), self.events(job, "error")), ([], [], []))
            self.assertIn("at most 20", self.sent[1][0][-1]["content"])

    def test_a_clip_from_the_photo_is_not_translated_too(self):
        self.run_with(("", call(prompt="The tram moves.", use_photo=True)), (SAID, []), photo=PHOTO)
        body = self.calls[0][2]
        self.assertEqual(body["image"], PHOTO)
        self.assertIn("only small, natural movements", body["prompt"])
        self.assertEqual(self.passes, [])

    def test_a_photo_that_is_not_there(self):
        job = self.run_with(("", call(prompt="x", use_photo=True)), ("Please attach it.", []))
        self.assertEqual((self.calls, self.events(job, "video")), ([], []))
        self.assertIn("no photo", self.sent[1][0][-1]["content"])

    def test_one_clip_for_each_answer(self):
        job = self.run_with(("", call(prompt="a") + call(prompt="b")), (SAID, []))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.events(job, "video")), 1)

    def test_a_long_answer_still_gets_its_places(self):
        self.run_with(("", call(prompt="a")), ("Day 1: Senso-ji. " * 60, []))
        self.assertEqual(self.passes, ["places"])

    def test_the_service_is_down_or_full(self):
        for error, words in ((urllib.error.URLError("x"), "not available right now"), (ValueError(), "not available"),
                             (urllib.error.HTTPError("u", 429, "", {}, io.BytesIO()), "waiting already"),
                             (urllib.error.HTTPError("u", 400, "", {}, io.BytesIO()), "could not be made")):
            self.service, self.sent = error, []
            job = self.run_with(("", call(prompt="a")), ("Sorry, not now.", []))
            self.assertIn(words, self.sent[1][0][-1]["content"])
            self.assertEqual(self.events(job, "video") + self.events(job, "error"), [])

    def test_an_odd_id_is_not_passed_on(self):
        self.service = {"id": "../x"}
        self.assertEqual(self.events(self.run_with(("", call(prompt="a")), ("Sorry.", [])), "video"), [])

    def test_stopping_the_answer_stops_its_clip(self):
        self.run_with(("", call(prompt="a")), ("STOP", []))
        self.assertEqual(self.calls[-1], ("DELETE", "/clips/" + ID, None))

    def test_only_for_a_client_that_can_show_it(self):
        job = self.run_with(("", call(prompt="a")), ("Sorry.", []), video=False)
        self.assertNotIn("make_video", self.sent[0][1])
        self.assertNotIn("make_video", self.sent[0][0][0]["content"])
        self.assertEqual((self.calls, self.events(job, "video")), ([], []))

    def test_offered_last_and_only_when_asked(self):
        names = [t["function"]["name"] for t in server.offered_tools(True)]
        self.assertEqual(names[-1], "make_video")
        self.assertEqual(names[:-1], [t["function"]["name"] for t in server.offered_tools()])


class Relay(Patched):
    def setUp(self):
        self.calls, self.reply = [], b'{"state": "making"}'
        self.patch(VIDEO_URL="http://video", VIDEO_KEY="k", SECRET=b"s" * 32, video_call=self.video_call)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.cookie = "%s=%s" % (server.COOKIE, server.make_cookie())

    def video_call(self, method, path, body=None, timeout=15):
        self.calls.append((method, path))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def ask(self, method, path, body=None, cookie=True):
        c = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, json.dumps(body) if body is not None else None,
                  dict({"Content-Type": "application/json"}, **({"Cookie": self.cookie} if cookie else {})))
        r = c.getresponse()
        return r.status, r.getheader("Content-Type"), r.read()

    def test_state_clip_and_stop(self):
        self.assertEqual(self.ask("GET", "/api/video/" + ID), (200, "application/json", b'{"state": "making"}'))
        self.reply = b"mp4"
        self.assertEqual(self.ask("GET", "/api/video/%s.mp4" % ID), (200, "video/mp4", b"mp4"))
        self.assertEqual(self.ask("POST", "/api/video/stop", {"id": ID})[0], 200)
        self.assertEqual(self.calls, [("GET", "/clips/" + ID), ("GET", "/clips/%s.mp4" % ID), ("DELETE", "/clips/" + ID)])

    def test_it_needs_a_login(self):
        for method, path, body in (("GET", "/api/video/" + ID, None), ("GET", "/api/video/%s.mp4" % ID, None), ("POST", "/api/video/stop", {"id": ID})):
            self.assertEqual(self.ask(method, path, body, cookie=False)[0], 401)
        self.assertEqual(self.calls, [])

    def test_only_ids_are_passed_on(self):
        for path in ("", "x", "../healthz", ID + "/..", ID.upper(), ID + ".mp4.mp4", ID + "%0a", ID + "\x0b"[:0] + "0"):
            self.assertEqual(self.ask("GET", "/api/video/" + path)[0], 404, path)
        self.ask("POST", "/api/video/stop", {"id": "../healthz"})
        self.ask("POST", "/api/video/stop", {"id": [ID]})
        self.assertEqual(self.calls, [])

    def test_gone_and_down(self):
        self.reply = urllib.error.HTTPError("u", 404, "", {}, io.BytesIO())
        self.assertEqual(self.ask("GET", "/api/video/" + ID)[0], 404)
        for e in (urllib.error.HTTPError("u", 401, "", {}, io.BytesIO()), urllib.error.URLError("x"), TimeoutError()):
            self.reply = e
            self.assertEqual(self.ask("GET", "/api/video/" + ID)[0], 502)
        self.assertEqual(self.ask("POST", "/api/video/stop", {"id": ID})[0], 200)

    def test_without_a_video_service(self):
        server.VIDEO_KEY = ""
        self.assertEqual(self.ask("GET", "/api/video/" + ID)[0], 404)
        self.assertIs(json.loads(self.ask("GET", "/api/me")[2])["video"], False)
        self.assertEqual(self.calls, [])

    def test_which_model_answers(self):
        got = {}
        self.patch(run_job=lambda job, model, history, *a: got.update({history[-1]["content"]: model}))
        want = {"qwen": "qwen", "muse": "muse", "gemma": "muse", "x": "muse", "": "muse"}     # gemma: an app from before Muse
        for m in want:
            self.ask("POST", "/api/chat", {"model": m, "messages": [{"role": "user", "content": "I am " + m}]})
        end = time.time() + 5
        while len(got) < len(want) and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(got, {"I am " + m: server.MODELS[k] for m, k in want.items()})

    def test_the_chat_asks_for_clips_only_when_the_client_says_so(self):
        got = []
        self.patch(run_job=lambda *a: got.append(a[-1]))
        for extra in ({}, {"video": True}, {"video": "yes"}):
            self.ask("POST", "/api/chat", dict({"messages": [{"role": "user", "content": "hi"}]}, **extra))
        end = time.time() + 5
        while len(got) < 3 and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(sorted(got), [False, False, True])

    def test_a_saved_chat_keeps_only_a_mark(self):
        m = server.clean_message({"role": "assistant", "content": "x", "video": {"id": ID}})
        self.assertIs(m["video"], True)
        self.assertNotIn("video", server.clean_message({"role": "user", "content": "x", "video": True}))


class SavedMark(Patched):
    def test_an_older_app_does_not_take_the_mark_away(self):
        with tempfile.TemporaryDirectory() as d:
            self.patch(STORE=d)
            cid = "12345678-1234-1234-1234-123456789abc"

            def save(*messages):
                self.assertIsNone(server.save_chat("zz", {"id": cid, "updated": 5, "messages": list(messages)}))
                return [m.get("video") for m in server.load_chat("zz", cid)["messages"]]
            a = {"id": "a", "role": "assistant", "content": "x"}
            self.assertEqual(save({"id": "q", "role": "user", "content": "q"}, dict(a, video=True)), [None, True])
            self.assertEqual(save({"id": "q", "role": "user", "content": "q"}, a, dict(a, id="b")), [None, True, None])


class Busy(Patched):
    """What an answer says while it waits behind other work on the GPU."""

    def told(self, states, seconds=0.2):
        """The `busy` of each status emitted while a request waits, with the GPU going through these states."""
        states = list(states)

        def http_json(url, body=None, timeout=20):
            self.assertEqual(url, server.OLLAMA + "/gpu")
            held, active = states.pop(0) if len(states) > 1 else states[0]
            return {"held": held, "active": active, "waiting": 0, "idle_seconds": 0}
        self.patch(http_json=http_json, BUSY_EVERY=0.01)
        job = server.Job()
        with server.tell_busy(job, "waiting"):
            time.sleep(seconds)
        n = len(job.events)
        time.sleep(0.05)
        self.assertEqual(len(job.events), n, "still telling after the answer began")
        self.assertTrue(all(e["type"] == "status" and e["s"] == "waiting" for e in job.events))
        return [e.get("busy") for e in job.events]

    def test_nothing_is_said_when_the_gpu_is_free(self):
        self.assertEqual(self.told([(False, 0), (False, 1)]), [])

    def test_a_video_then_our_turn(self):
        self.assertEqual(self.told([(True, 0), (True, 0), (True, 0), (False, 1)]), ["video", None])

    def test_other_work_then_our_turn(self):
        self.assertEqual(self.told([(False, 1), (False, 2), (False, 2), (False, 1)]), ["other", None])

    def test_other_work_then_a_video(self):
        self.assertEqual(self.told([(False, 1), (False, 2), (True, 1), (True, 0), (False, 1)]), ["other", "video", None])

    def test_an_ollama_without_the_proxy(self):
        def http_json(url, body=None, timeout=20):
            raise urllib.error.HTTPError(url, 404, "", {}, io.BytesIO())
        self.patch(http_json=http_json)
        job = server.Job()
        with server.tell_busy(job, "waiting"):
            pass
        self.assertEqual(job.events, [])

    def test_nothing_more_is_said_once_the_answer_began(self):
        self.assertGreater(len(self.told([(True, 0), (False, 2)] * 5000, seconds=0.05)), 1)      # a new status at every look

    def test_the_line_drops_out_while_waiting(self):
        self.assertEqual(self.told([(True, 0), ("x", None)]), ["video"])


if __name__ == "__main__":
    unittest.main()
