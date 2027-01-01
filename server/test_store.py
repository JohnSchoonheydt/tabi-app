"""Saved chats (server.py, "saved chats"): python3 -m unittest discover -s server"""
import json, os, tempfile, unittest
from unittest import mock

import server

ID = "11111111-2222-3333-4444-555555555555"


def chat(**over):
    return dict({"id": ID, "title": "Kyoto", "updated": 1000, "model": "gemma",
                 "messages": [{"id": "a", "role": "user", "content": "hi"}, {"id": "b", "role": "assistant", "content": "hello"}]}, **over)


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.old, server.STORE = server.STORE, self.dir.name
        self.addCleanup(lambda: setattr(server, "STORE", self.old))

    def test_a_name_is_the_same_whatever_its_capitals_and_spaces(self):
        self.assertIsNone(server.save_chat(" John ", chat()))
        self.assertEqual([c["id"] for c in server.list_chats("john")], [ID])
        self.assertEqual(server.load_chat("JOHN", ID)["messages"][1]["content"], "hello")
        self.assertEqual(server.list_chats("mino"), [])
        self.assertIsNone(server.load_chat("mino", ID))

    def test_nothing_is_saved_without_a_name_or_without_a_store(self):
        self.assertTrue(server.save_chat("", chat()))
        self.assertTrue(server.save_chat(None, chat()))
        server.STORE = ""
        self.assertTrue(server.save_chat("john", chat()))
        self.assertEqual(server.list_chats("john"), [])
        self.assertEqual(os.listdir(self.dir.name), [])

    def test_only_a_real_chat_id_reaches_the_disk(self):
        for bad in ("../../etc/passwd", "", None, "x" * 36, ID + "/.."):
            self.assertEqual(server.save_chat("john", chat(id=bad)), "bad chat")
            self.assertIsNone(server.chat_id(bad))
        self.assertEqual(server.chat_id(ID.upper()), ID)

    def test_a_saved_message_keeps_only_what_is_drawn(self):
        m = server.clean_message({
            "id": "b", "role": "assistant", "content": "x", "photo": 1, "html": "<script>",
            "places": [{"name": "Bad", "maps": "javascript:alert(1)"},
                       {"name": "Kinkaku-ji", "maps": "https://maps.apple.com/?q=K", "img": "https://evil.example/x.png", "lat": "35", "lon": 135.7}],
            "stats": {"model": "qwen", "tok_out": 5, "nested": {"a": 1}},
            "overlay": [{"text": "a", "translation": "b", "box": [1, 2, 300, 400]}, {"text": "no box"}]})
        self.assertEqual(m, {"id": "b", "role": "assistant", "content": "x", "photo": True,
                             "places": [{"name": "Kinkaku-ji", "maps": "https://maps.apple.com/?q=K", "lat": 35.0, "lon": 135.7}],
                             "overlay": [{"text": "a", "translation": "b", "box": [1, 2, 300, 400]}],
                             "stats": {"model": "qwen", "tok_out": 5}})
        self.assertIsNone(server.clean_message({"role": "system", "content": "x"}))
        self.assertEqual(server.save_chat("john", chat(messages=[{"role": "tool", "content": "x"}])), "empty chat")

    def test_the_place_links_the_server_makes_itself_are_kept(self):
        card = {"name": "X", "maps": server.maps_link("X", 35.0, 135.7), "img": server.img_link("https://upload.wikimedia.org/a.jpg")}
        self.assertEqual(server.clean_message({"role": "assistant", "content": "", "places": [card]})["places"], [card])

    def test_a_deleted_chat_leaves_a_mark_and_can_be_saved_again(self):
        server.save_chat("john", chat())
        server.delete_chat("john", ID)
        (entry,) = server.list_chats("john")
        self.assertTrue(entry["deleted"])
        gone = server.load_chat("john", ID)
        self.assertTrue(gone["deleted"] and gone["updated"] > 1000 and "messages" not in gone)
        self.assertIsNone(server.save_chat("john", chat(updated=gone["updated"] + 1)))
        self.assertNotIn("deleted", server.list_chats("john")[0])
        self.assertEqual(len(server.load_chat("john", ID)["messages"]), 2)

    def test_the_list_is_newest_first_and_limited(self):
        other = ID.replace("1", "2")
        server.save_chat("john", chat())
        server.save_chat("john", chat(id=other, updated=2000))
        self.assertEqual([c["id"] for c in server.list_chats("john")], [other, ID])
        old, server.MAX_SAVED = server.MAX_SAVED, 2
        self.addCleanup(lambda: setattr(server, "MAX_SAVED", old))
        self.assertIn("Too many", server.save_chat("john", chat(id=ID.replace("1", "3"))))
        self.assertIsNone(server.save_chat("john", chat(updated=3000)))      # one already saved may still change


if __name__ == "__main__":
    unittest.main()


class Room(unittest.TestCase):
    """How much may be saved: per name, for all names together, and the marks deleted chats leave."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.old, server.STORE = server.STORE, self.dir.name
        self.addCleanup(lambda: setattr(server, "STORE", self.old))
        server._store_bytes.clear()
        self.addCleanup(server._store_bytes.clear)

    def ident(self, n):
        return "00000000-0000-0000-0000-%012d" % n

    def index(self, name="john"):
        return server.read_json(os.path.join(server.name_dir(name), "index.json"))["chats"]

    def test_deleted_chats_do_not_count_towards_a_names_limit(self):
        with mock.patch.object(server, "MAX_SAVED", 3):
            for n in range(3):
                self.assertIsNone(server.save_chat("john", chat(id=self.ident(n))))
            self.assertIn("Too many", server.save_chat("john", chat(id=self.ident(9))))
            server.delete_chat("john", self.ident(0))
            self.assertIsNone(server.save_chat("john", chat(id=self.ident(9))))            # room again
            self.assertIn("Too many", server.save_chat("john", chat(id=self.ident(0))))    # a deleted one coming back needs room too
            self.assertIsNone(server.save_chat("john", chat(id=self.ident(9), title="again")))   # one it has can always be saved

    def test_deleting_a_chat_the_name_never_had_leaves_no_mark(self):
        self.assertIsNone(server.save_chat("john", chat()))
        for n in range(50):
            server.delete_chat("john", self.ident(n))
        self.assertEqual(list(self.index()), [ID])
        server.delete_chat("john", ID)
        stamp = self.index()[ID]["updated"]
        server.delete_chat("john", ID)                                                     # again: the mark stays as it is
        self.assertEqual(self.index(), {ID: {"title": "", "updated": stamp, "deleted": True}})

    def test_only_the_newest_marks_of_deleted_chats_are_kept(self):
        with mock.patch.object(server, "MAX_GONE", 3):
            for n in range(6):
                self.assertIsNone(server.save_chat("john", chat(id=self.ident(n))))
                with mock.patch.object(server.time, "time", return_value=5000.0 + n):
                    server.delete_chat("john", self.ident(n))
        self.assertEqual(sorted(self.index()), [self.ident(n) for n in (3, 4, 5)])

    def test_all_names_together_have_a_limit_and_deleting_makes_room(self):
        one = len(json.dumps(server.load_chat("john", ID) if server.save_chat("john", chat()) is None else None, ensure_ascii=False).encode())
        with mock.patch.object(server, "STORE_MAX", one * 3 + 10):
            self.assertIsNone(server.save_chat("mino", chat(id=self.ident(1))))
            self.assertIsNone(server.save_chat("mino", chat(id=self.ident(2))))
            self.assertEqual(server.save_chat("mino", chat(id=self.ident(3))), server.STORE_FULL)
            self.assertEqual(server.save_chat("a new name", chat(id=self.ident(3))), server.STORE_FULL)
            self.assertEqual(len(os.listdir(self.dir.name)), 2)                            # no folder for the name that was refused
            self.assertIsNone(server.save_chat("john", chat(title="Nara ")))               # a chat it has, no bigger: still saved
            self.assertEqual(server.load_chat("mino", self.ident(1))["title"], "Kyoto")    # nothing was thrown out to make room
            server.delete_chat("john", ID)
            self.assertIsNone(server.save_chat("mino", chat(id=self.ident(3))))
        self.assertEqual(server.store_bytes(), one * 3)

    def test_what_is_already_there_is_counted_after_a_restart(self):
        self.assertIsNone(server.save_chat("john", chat()))
        size = server.store_bytes()
        self.assertGreater(size, 100)
        server._store_bytes.clear()                                                        # as after a restart
        self.assertEqual(server.store_bytes(), size)

    def test_an_odd_time_or_model_is_replaced_not_stumbled_over(self):
        for odd in (float("inf"), float("nan"), -5, 10 ** 400, "soon", [1]):
            self.assertIsNone(server.save_chat("john", chat(updated=odd, model=["qwen"])))
            got = server.load_chat("john", ID)
            self.assertTrue(10 ** 12 < got["updated"] < 10 ** 14 and got["model"] == server.DEFAULT_MODEL, odd)
