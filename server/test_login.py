"""The login's lock: python3 -m unittest discover -s server"""
import os
import threading
import unittest
from unittest import mock

os.environ.setdefault("CHAT_SECRET", "test-secret")
import server as S  # noqa: E402


class Lock(unittest.TestCase):
    def setUp(self):
        S._fails.clear()

    def test_five_guesses_an_address_and_then_none(self):
        got = [S.take_guess("1.2.3.4") for _ in range(7)]
        self.assertEqual([g is not None for g in got], [True] * 5 + [False] * 2)
        self.assertIsNotNone(S.take_guess("5.6.7.8"))                  # another address is not locked out by it

    def test_guesses_sent_at_the_same_moment_are_still_five(self):
        """Each is counted before its password is looked at: 60 at once, with a slow password check, get 5."""
        tried, gate = [], threading.Barrier(60)

        def one():
            gate.wait()
            g = S.take_guess("1.2.3.4")
            if g is not None:
                tried.append(g)
                threading.Event().wait(0.05)                           # the password check: nothing counts in here

        threads = [threading.Thread(target=one) for _ in range(60)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(tried), S.FAIL_PER_IP)
        self.assertEqual(len(set(tried)), S.FAIL_PER_IP)

    def test_a_right_password_gives_its_guess_back(self):
        for _ in range(20):
            S.give_back("1.2.3.4", S.take_guess("1.2.3.4"))
        self.assertEqual(S._fails, {})
        used = [S.take_guess("1.2.3.4") for _ in range(4)]
        S.give_back("1.2.3.4", S.take_guess("1.2.3.4"))                # the fifth was right
        self.assertIsNotNone(S.take_guess("1.2.3.4"))
        self.assertIsNone(S.take_guess("1.2.3.4"))
        self.assertEqual(len(used), 4)

    def test_everyone_waits_once_all_addresses_together_guessed_too_often(self):
        for i in range(S.FAIL_ALL):
            self.assertIsNotNone(S.take_guess("10.0.%d.%d" % (i // 250, i % 250)))
        self.assertIsNone(S.take_guess("9.9.9.9"))

    def test_a_guess_is_forgotten_after_ten_minutes(self):
        with mock.patch.object(S.time, "time", return_value=1000.0):
            for _ in range(5):
                S.take_guess("1.2.3.4")
            self.assertIsNone(S.take_guess("1.2.3.4"))
        with mock.patch.object(S.time, "time", return_value=1000.0 + S.FAIL_WINDOW + 1):
            self.assertIsNotNone(S.take_guess("1.2.3.4"))


if __name__ == "__main__":
    unittest.main()
