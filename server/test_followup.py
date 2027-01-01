"""A turn that says "let me check" but calls no tool (server.py, run_job): python3 -m unittest discover -s server"""
import unittest

import server

SEARCH = [{"function": {"name": "web_search", "arguments": {"query": "frankfurt christmas market 25 december"}}}]
PROMISE = "Good instinct. Let me check Frankfurt's main Christmas markets and whether they're open on 25 December."


class FollowUp(unittest.TestCase):
    def run_with(self, turns):
        """Run one job with the model's turns scripted as (text, tool calls). Returns what the model was sent each
        turn, whether it had tools that turn, and the answer the user saw."""
        turns, seen, had_tools = list(turns), [], []

        def model(job, model, messages, tools=None):
            seen.append([dict(m) for m in messages])
            had_tools.append(bool(tools))
            text, calls = turns.pop(0)
            if text:
                job.emit("text", t=text)
            return text, calls, {}
        patches = {"ollama_stream": model, "web_search": lambda q: "Römerberg market: 23 Nov to 22 Dec",
                   "add_places": lambda *a: None}
        for name, fake in patches.items():
            real = getattr(server, name)
            setattr(server, name, fake)
            self.addCleanup(setattr, server, name, real)
        job = server.Job()
        server.run_job(job, "m", [{"role": "user", "content": "Berlin might be far, what about Frankfurt"}])
        self.assertEqual(turns, [], "the model was not asked for every scripted turn")
        return seen, had_tools, "".join(e["t"] for e in job.events if e["type"] == "text")

    def search_says(self, *results):
        """The answer's text when its web searches return these, one after the other."""
        left = []
        turns = []

        def model(job, model, messages, tools=None):
            text, calls = turns.pop(0)
            job.emit("text", t=text)
            return text, calls, {}
        for name, fake in {"ollama_stream": model, "add_places": lambda *a: None, "web_search": lambda q: left.pop(0)}.items():
            self.addCleanup(setattr, server, name, getattr(server, name))
            setattr(server, name, fake)
        out = []
        for lang in ("en", "ja"):
            left[:], turns[:] = results, [("", SEARCH)] * len(results) + [("It closes on 22 December.", [])]
            job = server.Job()
            server.run_job(job, "m", [{"role": "user", "content": "When?"}], None, lang)
            out.append("".join(e["t"] for e in job.events if e["type"] == "text"))
        return out

    def test_the_answer_says_when_web_search_was_not_working(self):
        en, ja = self.search_says(server.SEARCH_DOWN)
        self.assertTrue(en.endswith(server.SEARCH_NOTE["en"]))
        self.assertTrue(ja.endswith(server.SEARCH_NOTE["ja"]))

    def test_one_search_that_worked_is_enough(self):
        for results in (("A result",), (server.SEARCH_DOWN, "A result"), ("A result", server.SEARCH_DOWN)):
            for answer in self.search_says(*results):
                self.assertNotIn("Web search was not", answer)
                self.assertNotIn("ウェブ検索", answer)

    def test_engines_that_refuse_are_told_from_a_search_without_results(self):
        reply = {}
        self.addCleanup(setattr, server, "http_json", server.http_json)
        server.http_json = lambda *a, **k: reply
        self.assertTrue(server.web_search("x").startswith("No results"))
        reply["unresponsive_engines"] = [["brave", "too many requests"]]
        self.assertEqual(server.web_search("x"), server.SEARCH_DOWN)
        reply["results"] = [{"title": "T", "url": "https://t.example", "content": "c"}]
        self.assertIn("https://t.example", server.web_search("x"))

    def test_a_promise_to_check_without_a_tool_call_is_followed_up(self):
        seen, had_tools, answer = self.run_with([(PROMISE, []), ("", SEARCH), ("It closes on 22 December.", [])])
        self.assertEqual(had_tools, [True, True, True])
        self.assertEqual(seen[1][-2], {"role": "assistant", "content": PROMISE})
        self.assertEqual(seen[1][-1], {"role": "user", "content": server.NUDGE})
        self.assertEqual(seen[2][-1]["role"], "tool")
        self.assertEqual(answer, PROMISE + "\n\nIt closes on 22 December.")

    def test_the_user_case_two_sentences_run_together(self):
        said = ("Good instinct to push back on Berlin's distance — let me check Frankfurt's actual Christmas Day hours, "
                "because Frankfurt has the same \"closes early\" trap as Cologne and I don't want to send you there for a "
                "market that's shut.Let me check Frankfurt's main Christmas markets and whether they're open on 25 December.")
        seen, _, _ = self.run_with([(said, []), ("It closes on 22 December.", [])])
        self.assertEqual(seen[1][-1]["content"], server.NUDGE)

    def test_a_promise_in_japanese_is_followed_up(self):
        for said in ("フランクフルトのクリスマスマーケットが25日に開いているか確認します。", "営業時間を調べてみますね。", "少々お待ちください。検索します"):
            seen, _, _ = self.run_with([(said, []), ("22日までです。", [])])
            self.assertEqual(seen[1][-1]["content"], server.NUDGE, said)

    def test_an_answer_is_not_followed_up(self):
        for said in ("The market runs until 22 December, so it is shut on the 25th.",
                     "It closes on the 22nd.\n\nWant me to check train times for the 23rd?",
                     "It closes on the 22nd. Would you like me to look up hotels near the station?",
                     "Let me check that for you: the market closes on 22 December. " + "Details follow. " * 30,
                     "I checked: it closes on the 22nd. Let me know if you want the train times.",
                     "22日までです。日程を確認してください。", "確認しました。22日までです。"):
            seen, _, answer = self.run_with([(said, [])])
            self.assertEqual(len(seen), 1, said)
            self.assertEqual(answer, said)

    def test_the_model_is_asked_only_once(self):
        seen, _, answer = self.run_with([(PROMISE, []), ("Let me look that up.", [])])
        self.assertEqual(len(seen), 2)
        self.assertEqual(answer, PROMISE + "\n\nLet me look that up.")

    def test_a_promise_after_a_search_is_followed_up_too(self):
        seen, _, _ = self.run_with([("", SEARCH), ("One source says 22 December. Let me confirm the closing date.", []),
                                    ("Confirmed: 22 December.", [])])
        self.assertEqual(seen[2][-1]["content"], server.NUDGE)

    def test_a_promise_on_the_last_turn_with_tools_gets_the_final_answer_instead(self):
        turns = [("", SEARCH)] * (server.MAX_TOOL_ROUNDS - 1) + [("Let me check one more source.", []), ("It closes on 22 December.", [])]
        seen, had_tools, answer = self.run_with(turns)
        self.assertEqual(had_tools, [True] * server.MAX_TOOL_ROUNDS + [False])
        self.assertIn("No more searches", seen[-1][-1]["content"])
        self.assertNotIn(server.NUDGE, [m["content"] for m in seen[-1]])
        self.assertTrue(answer.endswith("\n\nIt closes on 22 December."))

    def test_text_before_a_search_is_set_apart_from_the_answer(self):
        _, _, answer = self.run_with([("Let me check.", SEARCH), ("It closes on 22 December.", [])])
        self.assertEqual(answer, "Let me check.\n\nIt closes on 22 December.")


if __name__ == "__main__":
    unittest.main()
