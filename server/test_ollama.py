"""Requests to Ollama (server.py): python3 -m unittest discover -s server"""
import base64
import unittest

import server


class OneContextSize(unittest.TestCase):
    """Ollama reloads the model (3 s, and its cache of the chat is lost) whenever num_ctx changes between requests,
    so the answer, the places pass and the photo pass must all ask for the same size."""

    def test_every_model_request_asks_for_num_ctx(self):
        bodies = []

        def fake_http_json(url, body=None, timeout=20):
            bodies.append(body)
            return {"message": {"content": '{"places": [], "blocks": []}'}}
        real = server.http_json
        server.http_json = fake_http_json
        self.addCleanup(setattr, server, "http_json", real)
        server.add_places(server.Job(), "m", "Senso-ji is in Asakusa.")
        server.add_overlay(server.Job(), base64.b64encode(b"\xff\xd8\xff").decode(), "en")
        sizes = [b["options"]["num_ctx"] for b in bodies if b and "options" in b]
        self.assertEqual(len(sizes), 2)
        self.assertEqual(set(sizes), {server.NUM_CTX})

    def test_the_answer_asks_for_num_ctx(self):
        sent = []

        class Reply:
            def __enter__(self):
                return iter([b'{"message": {"content": "ok"}, "done": true}\n'])

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=None):
            import json
            sent.append(json.loads(req.data))
            return Reply()
        real = server.urllib.request.urlopen
        server.urllib.request.urlopen = fake_urlopen
        self.addCleanup(setattr, server.urllib.request, "urlopen", real)
        server.ollama_stream(server.Job(), "m", [{"role": "user", "content": "hi"}])
        self.assertEqual(sent[0]["options"]["num_ctx"], server.NUM_CTX)


class ControlMarks(unittest.TestCase):
    """Muse now and then writes a control mark into its answer; it never reaches the chat."""

    def streamed(self, *parts):
        import json

        class Reply:
            def __enter__(self):
                lines = [{"message": {"content": p}} for p in parts] + [{"message": {"content": ""}, "done": True}]
                return iter([json.dumps(line).encode() for line in lines])

            def __exit__(self, *a):
                return False
        self.addCleanup(setattr, server.urllib.request, "urlopen", server.urllib.request.urlopen)
        server.urllib.request.urlopen = lambda req, timeout=None: Reply()
        job = server.Job()
        text, _, _ = server.ollama_stream(job, "m", [{"role": "user", "content": "hi"}])
        self.assertEqual("".join(e["t"] for e in job.events if e["type"] == "text"), text)
        return text

    def test_marks_are_left_out_whole_or_in_pieces(self):
        self.assertEqual(self.streamed("完全に<|start|>離れられます"), "完全に離れられます")
        self.assertEqual(self.streamed("a <", "|st", "art|", ">b"), "a b")
        self.assertEqual(self.streamed("end<|im_end|>"), "end")

    def test_other_text_stays(self):
        for parts in (["a < b and c <| d"], ["1 <", " 2"], ["ends in <"], ["ends in <|sta"], ["<b>", "bold", "</b>"], ["a | b |", "> c"]):
            self.assertEqual(self.streamed(*parts), "".join(parts))


if __name__ == "__main__":
    unittest.main()
