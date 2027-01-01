"""Apple Maps route links, the chat window, the user's local time, one job per device (server.py):
python3 -m unittest discover -s server"""
import datetime, json, re, unittest, urllib.parse

import server

KYOTO = {"Kyoto Station": (34.985849, 135.758767), "Fushimi Inari Taisha": (34.96714, 135.772672),
         "Kiyomizu-dera": (34.994856, 135.785046), "Pontocho": (35.00504, 135.77077)}
DAY = {"title": "Day 1", "mode": "walking", "stops": ["Kyoto Station", "Fushimi Inari Taisha", "Kiyomizu-dera", "Pontocho"]}


def query(url):
    return urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)


def links(text):
    return re.findall(r"\[([^\]]+)\]\((https://[^\s)]+)\)", text)


class RouteLink(unittest.TestCase):
    def test_first_stop_is_the_start_last_the_destination_the_rest_waypoints_in_order(self):
        url = server.route_link(list(KYOTO.values()), "driving")
        self.assertTrue(url.startswith("https://maps.apple.com/directions?source=34.985849,135.758767&waypoint="))
        self.assertEqual(query(url), [("source", "34.985849,135.758767"), ("waypoint", "34.967140,135.772672"),
                                      ("waypoint", "34.994856,135.785046"), ("destination", "35.005040,135.770770"),
                                      ("mode", "driving")])


class RouteText(unittest.TestCase):
    def test_a_walk_gets_all_stops_by_car_and_each_leg_on_foot(self):
        text = server.route_text([DAY], KYOTO, "en")
        found = links(text)
        self.assertEqual(found[0][0], "All 4 stops in Apple Maps")
        self.assertEqual([v for k, v in query(found[0][1]) if k != "mode"], ["%.6f,%.6f" % c for c in KYOTO.values()])
        self.assertEqual(query(found[0][1])[-1], ("mode", "driving"))      # the only mode in which Maps keeps every stop
        self.assertEqual([t for t, _ in found[1:]], ["Kyoto Station → Fushimi Inari Taisha",
                                                     "Fushimi Inari Taisha → Kiyomizu-dera", "Kiyomizu-dera → Pontocho"])
        for _, url in found[1:]:
            self.assertEqual([k for k, _ in query(url)], ["source", "destination", "mode"])
            self.assertEqual(query(url)[-1], ("mode", "walking"))
        self.assertTrue(text.startswith("\n\n🗺️ **Day 1:** [All 4 stops"))
        self.assertIn(" · on foot: [Kyoto Station → ", text)
        self.assertTrue(text.endswith("only by car; the links between two stops use the way the plan travels.*"))

    def test_a_drive_gets_one_link_and_no_note(self):
        text = server.route_text([dict(DAY, mode="driving", title="")], KYOTO, "en")
        self.assertEqual(len(links(text)), 1)
        self.assertTrue(text.startswith("\n\n🗺️ [All 4 stops in Apple Maps]("))
        self.assertNotIn("only by car", text)

    def test_several_days_get_a_line_each(self):
        routes = [{"title": "Day 1", "mode": "transit", "stops": ["Kyoto Station", "Fushimi Inari Taisha"]},
                  {"title": "Day 2", "mode": "walking", "stops": ["Kiyomizu-dera", "Pontocho"]}]
        text = server.route_text(routes, KYOTO, "en")
        self.assertIn("🗺️ **Day 1:** [All 2 stops", text)
        self.assertIn("by public transport: [Kyoto Station → Fushimi Inari Taisha](", text)
        self.assertIn("\n\n🗺️ **Day 2:** ", text)
        self.assertEqual(text.count("only by car"), 1)

    def test_japanese(self):
        text = server.route_text([dict(DAY, title="1日目")], KYOTO, "ja")
        self.assertIn("**1日目:** [Apple マップで4か所すべて](", text)
        self.assertIn("徒歩: [", text)

    def test_a_stop_without_coordinates_is_left_out_and_named(self):
        text = server.route_text([dict(DAY, stops=["Kyoto Station", "Ramen Sen no Kaze", "Pontocho"])], KYOTO, "en")
        self.assertIn("[All 2 stops in Apple Maps]", text)
        self.assertIn("(not found on the map, left out: Ramen Sen no Kaze)", text)

    def test_no_route_no_link(self):
        for routes in ([], None, "x", [{"title": "x", "mode": "walking", "stops": ["Pontocho"]}],
                       [{"title": "x", "mode": "walking", "stops": ["Atlantis", "El Dorado"]}]):
            self.assertEqual(server.route_text(routes, KYOTO, "en"), "", routes)

    def test_unknown_names_and_repeats_are_dropped_an_unknown_mode_is_walking(self):
        text = server.route_text([{"title": "", "mode": "flying", "stops": ["Kyoto Station", "Pontocho", "Pontocho", 7]}], KYOTO, "en")
        self.assertIn("[All 2 stops", text)
        self.assertIn("on foot: ", text)

    def test_a_name_cannot_break_out_of_its_link(self):
        coords = {"A](https://evil.example)[": (1.0, 2.0), "B": (1.5, 2.5)}
        text = server.route_text([{"title": "x]", "mode": "walking", "stops": list(coords)}], coords, "en")
        self.assertNotIn("evil.example)", "".join(u for _, u in links(text)))
        self.assertTrue(all(u.startswith("https://maps.apple.com/") for _, u in links(text)))

    def test_a_route_stops_at_fifteen_stops(self):
        coords = {"P%d" % i: (41.9 + i / 100, 12.5) for i in range(20)}
        text = server.route_text([{"title": "", "mode": "driving", "stops": list(coords)}], coords, "en")
        url = links(text)[0][1]
        self.assertEqual(len(query(url)), server.MAX_STOPS + 1)
        self.assertEqual(query(url)[-2], ("destination", "42.040000,12.500000"))


class AddPlaces(unittest.TestCase):
    def run_with(self, reply, wiki=None, geo=None):
        sent, looked_up = [], []

        def fake(url, body=None, timeout=20):
            sent.append(body)
            return {"message": {"content": json.dumps(reply)}}

        def geocode(text, country=""):
            looked_up.append(text)
            return (geo or {}).get(text)
        fakes = {"http_json": fake, "wiki_lookup": lambda titles: {t: v for t, v in (wiki or {}).items() if t in titles},
                 "wiki_search": lambda *a: None, "geocode": geocode, "TRANSIT_CONTACT": "test"}
        for name, f in fakes.items():
            real = getattr(server, name)
            setattr(server, name, f)
            self.addCleanup(setattr, server, name, real)
        job = server.Job()
        server.add_places(job, "m", "the answer", "en")
        return sent, job.events, looked_up

    PLACES = [{"name": "Kyoto Station", "wiki_title": "Kyoto Station", "lang": "en", "town": "Kyoto, Japan"},
              {"name": "Pontocho", "wiki_title": "Pontochō", "lang": "en", "town": "Kyoto, Japan"},
              {"name": "Menbaka Fire Ramen", "wiki_title": "", "lang": "en", "town": "Kyoto, Japan"}]
    WIKI = {"Kyoto Station": {"lat": 34.985849, "lon": 135.758767}, "Pontochō": {"lat": 35.00504, "lon": 135.77077}}

    def test_cards_then_the_route_with_a_restaurant_found_on_openstreetmap(self):
        _, events, looked_up = self.run_with(
            {"places": self.PLACES, "routes": [{"title": "Evening", "mode": "walking",
                                                "stops": ["Kyoto Station", "Menbaka Fire Ramen", "Pontocho"]}]},
            self.WIKI, {"Menbaka Fire Ramen, Kyoto, Japan": {"lat": 35.0101, "lon": 135.7502}})
        self.assertEqual([e["type"] for e in events], ["status", "place", "place", "place", "text", "status"])
        self.assertEqual(looked_up, ["Menbaka Fire Ramen, Kyoto, Japan"])
        self.assertIn("[All 3 stops in Apple Maps]", events[4]["t"])
        self.assertIn("[Kyoto Station → Menbaka Fire Ramen](", events[4]["t"])

    def test_a_place_named_like_its_town_is_looked_up_once_then_by_name_alone(self):
        _, _, looked_up = self.run_with(
            {"places": [{"name": "Glencoe", "wiki_title": "", "lang": "en", "town": "Glencoe, Scotland, UK"},
                        {"name": "Fort William", "wiki_title": "", "lang": "en", "town": "Fort William, UK"},
                        {"name": "Kyoto Station", "wiki_title": "", "lang": "en", "town": "Kyoto, Japan"}],
             "routes": [{"title": "", "mode": "driving", "stops": ["Glencoe", "Fort William", "Kyoto Station"]}]},
            geo={"Fort William": {"lat": 56.82, "lon": -5.1}})
        self.assertEqual(looked_up, ["Glencoe, Scotland, UK", "Glencoe", "Fort William, UK", "Fort William",
                                     "Kyoto Station, Kyoto, Japan", "Kyoto Station"])

    def test_without_routes_only_cards_and_no_lookups(self):
        _, events, looked_up = self.run_with({"places": self.PLACES, "routes": []}, self.WIKI)
        self.assertEqual([e["type"] for e in events], ["status", "place", "place", "place", "status"])
        self.assertEqual(looked_up, [])

    def test_the_places_pass_asks_for_routes_with_the_one_context_size(self):
        sent = [b for b in self.run_with({"places": [], "routes": []})[0] if b]      # not the look at the GPU
        self.assertIn("routes", sent[0]["format"]["required"])
        self.assertEqual(sent[0]["options"]["num_ctx"], server.NUM_CTX)

    def test_a_broken_reply_gives_no_cards_and_no_route(self):
        _, events, _ = self.run_with({"places": "nonsense", "routes": [{"stops": "x"}]})
        self.assertEqual([e["type"] for e in events], ["status", "status"])


def msgs(n, size=10):
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": "%d " % i + "x" * size} for i in range(n)]


class Window(unittest.TestCase):
    def test_a_short_chat_is_sent_whole(self):
        h = msgs(30)
        self.assertEqual(server.window(h), (h, None))

    def test_a_long_chat_keeps_the_newest_and_the_first_message(self):
        h = msgs(60, size=8000)          # about 2,000 tokens each: 120,000 in all
        kept, first = server.window(h)
        self.assertLessEqual(sum(server.tokens(m["content"]) for m in kept), server.HISTORY_TOKENS)
        self.assertEqual(kept[-1], h[-1])
        self.assertEqual(kept[0]["role"], "user")
        self.assertTrue(first.startswith("0 xxx"))

    def test_the_cut_moves_in_steps_so_the_start_stays_put_for_several_turns(self):
        starts = []
        for n in range(60, 76, 2):
            kept, _ = server.window(msgs(n, size=8000))
            starts.append(kept[0]["content"].split()[0])
        self.assertLess(len(set(starts)), len(starts) // 2)

    def test_a_photo_counts_too(self):
        h = msgs(4)
        h[2]["images"] = ["..."]
        self.assertEqual(server.window(h)[0], h)


class LocalTime(unittest.TestCase):
    def test_the_users_zone_decides_the_day(self):
        self.assertEqual(server.user_time("Asia/Tokyo").utcoffset(), datetime.timedelta(hours=9))
        self.assertEqual(server.user_time("America/Los_Angeles").utcoffset() in
                         (datetime.timedelta(hours=-8), datetime.timedelta(hours=-7)), True)

    def test_a_bad_or_missing_zone_falls_back_to_the_servers(self):
        for tz in (None, "", "Mars/Olympus", "../../etc/passwd", 7):
            self.assertIsInstance(server.user_time(tz), datetime.datetime)

    def test_the_newest_message_carries_the_time_and_the_system_prompt_the_day(self):
        seen = []

        def model(job, model, messages, tools=None):
            seen.append(messages)
            return "Fine.", [], {}
        for name, fake in {"ollama_stream": model, "add_places": lambda *a: None}.items():
            real = getattr(server, name)
            setattr(server, name, fake)
            self.addCleanup(setattr, server, name, real)
        server.run_job(server.Job(), "m", [{"role": "user", "content": "Dinner tonight?"}], tz="Asia/Tokyo")
        now = server.user_time("Asia/Tokyo")
        self.assertIn("Today is %s where the user is." % now.strftime("%A %d %B %Y"), seen[0][0]["content"])
        self.assertRegex(seen[0][-1]["content"], r"^Dinner tonight\?\n\n\(sent at \d\d:\d\d, the user's local time\)$")


class ErrorLog(unittest.TestCase):
    def test_the_log_has_the_type_and_the_code_never_the_message(self):
        import contextlib, io
        err = io.StringIO()
        try:
            raise ValueError("what the user wrote about their " + "ho" + "tel")
        except ValueError as e:
            with contextlib.redirect_stderr(err):
                server.log_error("run_job", e)
        self.assertIn("run_job: ValueError", err.getvalue())
        self.assertIn("test_route.py", err.getvalue())
        self.assertNotIn("hotel", err.getvalue())


class OneJobPerDevice(unittest.TestCase):
    def setUp(self):
        self.addCleanup(server.JOBS.clear)

    def test_a_new_message_stops_only_the_same_devices_answer(self):
        a1, b = server.new_job("phone"), server.new_job("laptop")
        a2 = server.new_job("phone")
        self.assertTrue(a1.cancel)
        self.assertFalse(b.cancel)
        self.assertFalse(a2.cancel)


if __name__ == "__main__":
    unittest.main()
