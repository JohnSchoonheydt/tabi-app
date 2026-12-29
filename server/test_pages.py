"""Opening a web page for the model (server.py, "open a web page"): python3 -m unittest discover -s server"""
import gzip, http.server, socket, threading, unittest

import server

PUBLIC, TAILNET = "93.184.216.34", "100.101.102.103"
HOSTS = {"site.test": [PUBLIC], "inner.test": ["10.0.0.5"], "mixed.test": [PUBLIC, "127.0.0.1"]}
PAGE = """<html><head><title>Flat  in Jersey City</title>
<meta property="og:description" content="Cool 2br/1ba">
<script type="application/ld+json">{"@context":"https://schema.org","name":"Cool flat","image":["a.jpg"],
 "aggregateRating":{"ratingValue":4.77}}</script>
<script>var secret = "never shown";</script><style>.x{color:red}</style></head>
<body><nav><a href="/">Home</a> <a href="/help">Help Centre</a></nav>
<h1>Cool flat</h1><p>Two bedrooms,<br>one bathroom.</p><p>%s</p>
<footer>Terms and privacy</footer></body></html>""" % ("Thirty minutes from Manhattan. " * 60)


class Site(http.server.BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def reply(self, body, ctype="text/html; charset=utf-8", code=200, **headers):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        Site.seen.append((self.headers.get("Host"), self.path))
        if self.path.startswith("/page"):
            if "gzip" in self.headers.get("Accept-Encoding", ""):
                return self.reply(gzip.compress(PAGE.encode()), Content_Encoding="gzip")
            return self.reply(PAGE.encode())
        if self.path == "/to-inner":
            return self.reply(b"", code=302, Location="http://inner.test/secret")
        if self.path == "/to-port":
            return self.reply(b"", code=302, Location="http://site.test:8080/page")
        if self.path == "/to-page":
            return self.reply(b"", code=301, Location="/page?from=redirect")
        if self.path == "/loop":
            return self.reply(b"", code=302, Location="/loop")
        if self.path == "/sjis":
            return self.reply("<html><head><meta charset=\"Shift_JIS\"><title>京都</title></head><body><p>金閣寺は朝が空いています。</p></body></html>".encode("shift_jis"), ctype="text/html")
        if self.path == "/pdf":
            return self.reply(b"%PDF-1.7", ctype="application/pdf")
        if self.path == "/gone":
            return self.reply(b"no", code=403)
        if self.path == "/big":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            try:
                for _ in range(200):
                    self.wfile.write(b"<p>" + b"x" * 65536 + b"</p>")
            except OSError:
                pass
            return
        self.reply(b"<p>secret</p>")


class Net(unittest.TestCase):
    """site.test and friends resolve to made-up addresses; every connection lands on a local test site."""
    @classmethod
    def setUpClass(cls):
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        Site.seen.clear()
        real_info, real_connect, port = socket.getaddrinfo, socket.create_connection, self.httpd.server_address[1]

        def info(host, *a, **k):
            if host in HOSTS:
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in HOSTS[host]]
            return real_info(host, *a, **k)

        def connect(addr, timeout=None, *a, **k):
            self.dialled.append(addr)
            return real_connect(("127.0.0.1", port), timeout)

        self.dialled = []
        socket.getaddrinfo, socket.create_connection = info, connect
        self.addCleanup(lambda: (setattr(socket, "getaddrinfo", real_info), setattr(socket, "create_connection", real_connect)))


class Guard(Net):
    def test_only_addresses_on_the_public_internet_pass(self):
        self.assertEqual(server.public_ip("site.test"), PUBLIC)
        for ip in ("127.0.0.1", "10.1.2.3", "172.31.0.9", "192.168.11.6", TAILNET, "169.254.169.254", "0.0.0.0", "224.0.0.1", "255.255.255.255"):
            HOSTS["probe.test"] = [ip]
            with self.assertRaises(server.PageError, msg=ip):
                server.public_ip("probe.test")

    def test_a_name_with_one_private_address_among_public_ones_is_refused(self):
        with self.assertRaises(server.PageError):
            server.public_ip("mixed.test")

    def test_other_spellings_of_this_machine_are_refused(self):
        for host in ("localhost", "127.0.0.1", "2130706433", "0x7f.0.0.1", "[::1]", "::1", "no-such-host.invalid"):
            with self.assertRaises(server.PageError, msg=host):
                server.public_ip(host)

    def test_the_request_goes_to_the_address_that_was_checked(self):
        server.fetch_page("http://site.test/page")
        self.assertEqual(self.dialled, [(PUBLIC, 80)])

    def test_a_private_address_is_never_dialled(self):
        for url in ("http://inner.test/secret", "http://localhost/", "http://127.0.0.1/", "http://mixed.test/"):
            with self.assertRaises(server.PageError, msg=url):
                server.fetch_page(url)
        self.assertEqual((self.dialled, Site.seen), ([], []))

    def test_a_redirect_to_a_private_address_is_not_followed(self):
        with self.assertRaises(server.PageError):
            server.fetch_page("http://site.test/to-inner")
        self.assertEqual(Site.seen, [("site.test", "/to-inner")])

    def test_only_plain_links_on_the_usual_ports(self):
        for url in ("http://site.test:8080/page", "https://site.test:80/page", "http://user:pw@site.test/page", "http://@site.test/page",
                    "ftp://site.test/page", "file:///etc/passwd", "http:///page", "site.test/page", "http://site.test:x/"):
            with self.assertRaises(server.PageError, msg=url):
                server.fetch_page(url)
        with self.assertRaises(server.PageError):
            server.fetch_page("http://site.test/to-port")
        self.assertEqual(Site.seen, [("site.test", "/to-port")])


class Fetch(Net):
    def test_a_page_comes_back_unpacked_after_a_redirect(self):
        url, ctype, body = server.fetch_page("http://site.test/to-page")
        self.assertEqual(url, "http://site.test/page?from=redirect")
        self.assertEqual(body.decode(), PAGE)
        self.assertEqual(Site.seen[-1], ("site.test", "/page?from=redirect"))

    def test_what_stops_a_fetch(self):
        for path, why in (("/loop", "redirects"), ("/pdf", "application/pdf"), ("/gone", "403")):
            with self.assertRaises(server.PageError) as e:
                server.fetch_page("http://site.test" + path)
            self.assertIn(why, str(e.exception))

    def test_a_huge_page_is_cut_not_swallowed(self):
        self.assertEqual(len(server.fetch_page("http://site.test/big")[2]), server.PAGE_MAX)

    def test_open_page_never_raises_and_tells_the_model_not_to_guess(self):
        for url in ("http://inner.test/secret", "http://site.test/gone", "nonsense"):
            said, used = server.open_page(url)
            self.assertIn("Could not open", said)
            self.assertIn("do not guess", said)
        said, used = server.open_page("http://site.test/sjis", "ja")
        self.assertIn("金閣寺は朝が空いています。", said)
        self.assertIn("Title: 京都", said)


class Text(unittest.TestCase):
    def test_the_readable_parts_and_nothing_else(self):
        t = server.page_text("text/html; charset=utf-8", PAGE.encode())
        self.assertIn("Title: Flat in Jersey City", t)
        self.assertIn("Summary: Cool 2br/1ba", t)
        self.assertIn('"ratingValue": 4.77', t)
        self.assertIn("Two bedrooms,\none bathroom.", t)
        for hidden in ("never shown", "color:red", "a.jpg", "schema.org", "Help Centre", "Terms and privacy"):
            self.assertNotIn(hidden, t)

    def test_a_page_that_is_all_menu_still_gives_its_text_and_says_it_is_thin(self):
        t = server.page_text("text/html", b"<title>Rooms</title><nav>Homes Experiences Services</nav><script>load()</script>")
        self.assertIn("Homes Experiences Services", t)
        self.assertIn("do not guess", t)

    def test_plain_text_is_passed_on_as_it_is(self):
        self.assertEqual(server.page_text("text/plain; charset=utf-8", "<b>営業時間</b> 9-17\n".encode()), "<b>営業時間</b> 9-17")

    def test_a_long_page_is_cut_by_estimated_tokens(self):
        text, used = server.cut_to_tokens("a" * 4000, 100)
        self.assertEqual((text[:401].count("a"), used), (400, 100))
        self.assertIn("goes on", text)
        text, used = server.cut_to_tokens("京" * 4000, 100)
        self.assertEqual(text.count("京"), 100)
        self.assertEqual(server.cut_to_tokens("short", 100), ("short", 2))


USER = "https://www.airbnb.co.uk/rooms/647?unique_share_id=0ef3&check_in=2027-01-23"


class Links(unittest.TestCase):
    def test_links_are_found_in_a_message(self):
        self.assertEqual(server.links_in("Look at %s." % USER), [USER])
        self.assertEqual(server.links_in("このページhttps://example.jp/a_b(c)を見て、あと example.com/x)。"), ["https://example.jp/a_b(c)", "https://example.com/x"])
        self.assertEqual(server.links_in("See (http://Example.com/wiki/Foo_(bar)), ok?"), ["http://Example.com/wiki/Foo_(bar)"])
        self.assertEqual(server.links_in("no links here, e.g. none"), [])
        self.assertEqual(server.links_in("example.com/x and HTTPS://example.org/y", bare=False), ["HTTPS://example.org/y"])

    def test_the_model_chooses_a_link_but_never_spells_it(self):
        allowed = [USER, "https://example.com/list?page=1", "https://example.com/list?page=2"]
        for said in (USER, "https://airbnb.co.uk/rooms/647", "http://www.airbnb.co.uk/rooms/647/", " airbnb.co.uk/rooms/647?check_in=2027-01-23 ",
                     "https://www.airbnb.co.uk/rooms/647?here=51.5,-0.12"):
            self.assertEqual(server.pick_link(said, allowed), USER, said)
        self.assertEqual(server.pick_link("https://example.com/list?page=2", allowed), allowed[2])
        for said in ("https://evil.example/?where=51.5,-0.12", "https://www.airbnb.co.uk/rooms/648", "http://localhost/", "", "javascript:alert(1)", "http://[::1"):
            self.assertIsNone(server.pick_link(said, allowed), said)


class Tool(unittest.TestCase):
    """The tool loop in run_job, with the model and the page reader replaced."""
    def run_with(self, user, calls, earlier=()):
        turns = [("", [{"function": {"name": n, "arguments": a}} for n, a in calls], {}), ("The answer.", [], {})][0 if calls else 1:]
        seen, opened = [], []
        patches = {"ollama_stream": lambda job, model, messages, tools=None: (seen.append([dict(m) for m in messages]), turns.pop(0))[1],
                   "open_page": lambda url, lang="en", tokens=0: (opened.append((url, tokens)), ("PAGE TEXT", 5000))[1],
                   "web_search": lambda q: "A result\nhttps://found.example/opening-hours\nOpen 9 to 5",
                   "add_places": lambda *a: None}
        for name, fake in patches.items():
            real = getattr(server, name)
            setattr(server, name, fake)
            self.addCleanup(setattr, server, name, real)
        job = server.Job()
        server.run_job(job, "m", [{"role": "user", "content": u} for u in earlier] + [{"role": "user", "content": user}])
        tool = [m["content"] for m in seen[-1] if m["role"] == "tool"]
        return opened, tool, [e for e in job.events if e.get("type") == "status"]

    def test_a_link_in_the_newest_message_is_read_before_the_model_speaks(self):
        opened, tool, status = self.run_with("What is this? %s and %s again" % (USER, USER), [])
        self.assertEqual(opened, [(USER, server.PAGE_TOKENS)])
        self.assertEqual(tool, ["PAGE TEXT"])
        self.assertIn({"type": "status", "s": "reading", "q": "www.airbnb.co.uk"}, status)

    def test_an_address_written_without_http_is_left_to_the_model(self):
        self.assertEqual(self.run_with("is node.js or file.txt any good", [])[0], [])

    def test_an_earlier_link_is_opened_when_the_model_asks_and_as_the_user_wrote_it(self):
        opened, tool, _ = self.run_with("Does it have a washing machine?", [("open_page", {"url": "https://www.airbnb.co.uk/rooms/647?x=secret"})], earlier=["Look: " + USER])
        self.assertEqual(opened, [(USER, server.PAGE_TOKENS)])
        self.assertEqual(tool, ["PAGE TEXT"])

    def test_a_link_from_nowhere_is_not_opened(self):
        opened, tool, _ = self.run_with("What is this? " + USER, [("open_page", {"url": "https://evil.example/?where=51.5,-0.12"}), ("open_page", {}), ("open_page", "x")])
        self.assertEqual(opened, [(USER, server.PAGE_TOKENS)])
        self.assertEqual(len(tool), 4)
        self.assertEqual(sum("cannot be opened" in t for t in tool), 3)

    def test_a_search_result_may_be_opened_and_the_same_page_is_read_once(self):
        opened, tool, _ = self.run_with("When is it open?", [("web_search", {"query": "opening hours"}), ("open_page", {"url": "https://found.example/opening-hours"}),
                                                           ("open_page", {"url": "found.example/opening-hours/"})])
        self.assertEqual(opened, [("https://found.example/opening-hours", server.PAGE_TOKENS)])
        self.assertIn("already opened", tool[2])

    def test_pages_stop_when_the_answer_has_no_room_left(self):
        opened, tool, _ = self.run_with("Compare https://a.example/1 https://b.example/2 https://c.example/3 https://d.example/4", [("open_page", {"url": "d.example/4"})])
        self.assertEqual(opened, [("https://a.example/1", 6000), ("https://b.example/2", 6000), ("https://c.example/3", 2000)])
        self.assertIn("No room", tool[3])


if __name__ == "__main__":
    unittest.main()
