"""The server as a visitor meets it, on a port of its own: python3 -m unittest discover -s server"""
import http.client, json, os, re, socket, tempfile, threading, unittest, unittest.mock
from http.server import ThreadingHTTPServer

os.environ.setdefault("CHAT_SECRET", "test-secret")
import server as S  # noqa: E402

JSON = {"Content-Type": "application/json"}
HIDDEN = b"GET /robots.txt HTTP/1.1\r\nHost: x\r\n\r\n"


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = S.PW_HASH, S.STORE
        cls.dir = tempfile.TemporaryDirectory()
        S.PW_HASH, S.STORE = S.hash_password("right"), cls.dir.name
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        S.PW_HASH, S.STORE = cls.old
        cls.dir.cleanup()

    def setUp(self):
        S._fails.clear()

    def ask(self, method, path, body=None, cookie="", headers=JSON):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.request(method, path, body, dict(headers, **({"Cookie": cookie} if cookie else {})))
            r = c.getresponse()
            return r.status, r.getheader("Set-Cookie") or "", r.read().decode()
        finally:
            c.close()

    def login(self):
        status, cookie, _ = self.ask("POST", "/login", json.dumps({"password": "right"}))
        self.assertEqual(status, 200)
        return cookie.split(";")[0]

    def answers(self, raw):
        """The status of every answer the server gives on one line to these bytes."""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=2)
        s.sendall(raw)
        data = b""
        try:
            while True:
                got = s.recv(65536)
                if not got:
                    break
                data += got
        except socket.timeout:
            self.fail("the line stayed open: %r" % data[:200])
        finally:
            s.close()
        return re.findall(r"HTTP/1\.1 (\d{3})", data.decode("latin-1"))

    def test_a_request_hidden_in_a_refused_body_is_not_answered(self):
        """A body the server does not read must not be taken for the next request on that line."""
        post = b"POST %s HTTP/1.1\r\nHost: x\r\nContent-Type: %s\r\n%s\r\n\r\n%s"
        length = b"Content-Length: %d" % len(HIDDEN)
        self.assertEqual(self.answers(post % (b"/login", b"text/plain", length, HIDDEN)), ["415"])
        self.assertEqual(self.answers(post % (b"/api/chat", b"application/json", length, HIDDEN)), ["401"])
        self.assertEqual(self.answers(post % (b"/login", b"application/json", b"Content-Length: 400001", HIDDEN)), ["400"])
        self.assertEqual(self.answers(post % (b"/login", b"application/json", b"Transfer-Encoding: chunked", b"0\r\n\r\n" + HIDDEN)), ["400"])
        self.assertEqual(self.answers(b"GET /robots.txt HTTP/1.1\r\nHost: x\r\n" + length + b"\r\n\r\n" + HIDDEN), ["200"])

    def test_a_line_is_still_used_for_several_ordinary_requests(self):
        get = b"GET /robots.txt HTTP/1.1\r\nHost: x\r\n\r\n"
        self.assertEqual(self.answers(get + get + b"GET /robots.txt HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"), ["200"] * 3)
        body = b'{"password": "wrong"}'
        post = b"POST /login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)
        with unittest.mock.patch.object(S.time, "sleep"):
            self.assertEqual(self.answers(post + b"GET /robots.txt HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"), ["403", "200"])

    def test_an_odd_request_gets_an_answer(self):
        me = self.login()
        ident = "00000000-0000-0000-0000-000000000001"
        odd = '{"name": "t", "chat": {"id": "%s", "messages": [{"role": "user", "content": "x"}], "updated": Infinity}}' % ident
        self.assertEqual(self.ask("POST", "/api/chats/save", odd, me)[0], 200)
        self.assertEqual(self.ask("POST", "/api/chat", json.dumps({"model": ["qwen"], "messages": []}), me)[0], 400)
        with unittest.mock.patch.object(S, "list_chats", side_effect=RuntimeError("a fault nobody foresaw")), \
                unittest.mock.patch.object(S, "log_error") as logged:
            self.assertEqual(self.ask("GET", "/api/chats?name=t", cookie=me)[0], 400)
        self.assertEqual(logged.call_count, 1)
        self.assertEqual(self.ask("GET", "/api/me", cookie=me)[0], 200)

    def test_signing_out_ends_that_login_and_no_other(self):
        with unittest.mock.patch.object(S.time, "time", return_value=1900000000.0):       # two logins in the same second
            other, me = self.login(), self.login()
        self.assertNotEqual(me, other)
        self.assertEqual(self.ask("POST", "/logout", "{}")[0], 401)                        # nobody is signed out by a stranger
        status, cookie, _ = self.ask("POST", "/logout", "{}", me)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", cookie)
        self.assertEqual(self.ask("GET", "/api/me", cookie=me)[0], 401)                    # a copy of the cookie is no use
        self.assertEqual(self.ask("GET", "/api/me", cookie=other)[0], 200)
        S._signed_out.clear()                                                              # as after a restart
        self.assertEqual(self.ask("GET", "/api/me", cookie=me)[0], 401)
        self.assertEqual(self.ask("GET", "/api/me", cookie=other)[0], 200)
        self.assertEqual(S.list_chats("signed-out"), [])                                   # the list is not somebody's chats
        with open(os.path.join(S.STORE, "signed-out.json")) as f:
            self.assertNotIn(me.split("=")[1], f.read())                                   # the file holds no cookie

    def test_a_login_from_before_cookies_had_a_random_part_still_counts(self):
        exp = str(int(S.time.time()) + 1000)
        old = "%s=%s.%s" % (S.COOKIE, exp, S.sign("session:" + exp))
        self.assertEqual(self.ask("GET", "/api/me", cookie=old)[0], 200)
        sig = S.sign("session:" + exp)
        for forged in ("%s.%s%s" % (exp, sig[:-1], "1" if sig[-1] == "0" else "0"), "%s.x.%s" % (exp, sig),
                       "%s.a.b.%s" % (exp, S.sign("session:%s.a.b" % exp)), "%d.%s" % (int(exp) + 1, S.sign("session:" + exp)), exp, ""):
            self.assertEqual(self.ask("GET", "/api/me", cookie="%s=%s" % (S.COOKIE, forged))[0], 401, forged)
        past = str(int(S.time.time()) - 5) + ".ab"
        self.assertEqual(self.ask("GET", "/api/me", cookie="%s=%s.%s" % (S.COOKIE, past, S.sign("session:" + past)))[0], 401)

    def test_the_list_of_signed_out_logins_forgets_those_past_their_end(self):
        late = "%d.x" % (S.time.time() + 1000)
        S.signed_out().clear()
        S.signed_out().update({"old": S.time.time() - 10, "odd": "x"})
        S.sign_out(late)
        self.assertEqual(set(S.signed_out()), {S.cookie_mark(late)})
        with unittest.mock.patch.object(S, "MAX_SIGNED_OUT", 2):
            for n in (3000, 2000, 4000):
                S.sign_out("%d.x" % (S.time.time() + n))
        self.assertEqual(len(S.signed_out()), 2)
        self.assertNotIn(S.cookie_mark(late), S.signed_out())                              # the one that ends soonest went


if __name__ == "__main__":
    unittest.main()
