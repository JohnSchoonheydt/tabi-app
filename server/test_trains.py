"""Train search through Transitous (server.py, "trains"): python3 -m unittest discover -s server"""
import datetime
import unittest

import server

DAY = datetime.date(2026, 12, 15)


def leg(mode, name, frm, dep, to, arr, tz_from="Europe/Paris", tz_to="Europe/Paris", agency="", **extra):
    return dict({"mode": mode, "displayName": name, "agencyName": agency, "startTime": dep, "endTime": arr,
                 "scheduledStartTime": dep, "scheduledEndTime": arr, "realTime": False, "cancelled": False,
                 "from": {"name": frm, "tz": tz_from, "departure": dep}, "to": {"name": to, "tz": tz_to, "arrival": arr}}, **extra)


def trip(*legs):
    return {"startTime": legs[0]["startTime"], "endTime": legs[-1]["endTime"], "legs": list(legs),
            "duration": int(server.minutes(legs[0]["startTime"], legs[-1]["endTime"]) * 60)}


# Paris (city centre) -> Milan: metro to Gare de Lyon, TGV to Turin, Frecciarossa to Milan, walk out.
PARIS_MILAN = trip(
    leg("WALK", None, "START", "2026-12-15T07:30:00Z", "Châtelet", "2026-12-15T07:35:00Z"),
    leg("SUBWAY", "14", "Châtelet", "2026-12-15T07:35:00Z", "Gare de Lyon", "2026-12-15T07:40:00Z", agency="RATP"),
    leg("HIGHSPEED_RAIL", "TGV INOUI 9247", "Paris Gare de Lyon", "2026-12-15T07:45:00Z", "Torino Porta Susa",
        "2026-12-15T13:20:00Z", tz_to="Europe/Rome", agency="SNCF VOYAGEURS", reservation="COMPULSORY"),
    leg("HIGHSPEED_RAIL", "FR 9731", "Torino Porta Susa", "2026-12-15T13:50:00Z", "Milano Centrale",
        "2026-12-15T14:57:00Z", tz_from="Europe/Rome", tz_to="Europe/Rome", agency="TRENITALIA"),
    leg("WALK", None, "Milano Centrale", "2026-12-15T14:57:00Z", "END", "2026-12-15T15:00:00Z"))
# The same trains, reached by another metro line: the same connection for the user.
PARIS_MILAN_AGAIN = trip(*([leg("SUBWAY", "1", "Concorde", "2026-12-15T07:25:00Z", "Gare de Lyon", "2026-12-15T07:38:00Z")]
                           + PARIS_MILAN["legs"][2:4]))
# A night train that arrives the next day, running late, the second leg cancelled.
NIGHT = trip(
    leg("NIGHT_RAIL", "NJ 40421", "Paris Est", "2026-12-15T19:00:00Z", "Wien Hbf", "2026-12-16T09:00:00Z",
        tz_to="Europe/Vienna", agency="ÖBB", realTime=True, scheduledStartTime="2026-12-15T18:48:00Z"),
    leg("REGIONAL_RAIL", "REX 7", "Wien Hbf", "2026-12-16T09:30:00Z", "Bratislava hl.st.", "2026-12-16T10:30:00Z",
        tz_from="Europe/Vienna", tz_to="Europe/Bratislava", agency="ÖBB", cancelled=True))


class FindPlace(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def fake(path, **q):
            self.calls.append((path, q))
            if q.get("type") == "STOP":
                return [{"type": "STOP", "name": "Milano Rogoredo", "id": "rog", "country": "IT", "tz": "Europe/Rome",
                         "lat": 45.43, "lon": 9.24, "importance": 0.004, "modes": ["HIGHSPEED_RAIL"]},
                        {"type": "STOP", "name": "Milano Centrale", "id": "mic", "country": "IT", "tz": "Europe/Rome",
                         "lat": 45.48, "lon": 9.20, "importance": 0.009, "modes": ["HIGHSPEED_RAIL", "BUS"]},
                        {"type": "STOP", "name": "Centrale FS", "id": "atm", "country": "IT", "tz": "Europe/Rome",
                         "lat": 45.48, "lon": 9.20, "importance": 0.05, "modes": ["SUBWAY", "BUS"]}]
            if q["text"] == "Milano Centrale":
                return [{"type": "STOP", "name": "Milano Centrale", "id": "mic", "country": "IT", "tz": "Europe/Rome",
                         "lat": 45.48, "lon": 9.20, "modes": ["HIGHSPEED_RAIL"]}]
            return [{"type": "PLACE", "name": "Venice", "id": "us", "country": "US", "tz": "America/New_York", "lat": 27.1, "lon": -82.4},
                    {"type": "STOP", "name": "Milano bus", "id": "bus", "country": "IT", "tz": "Europe/Rome", "lat": 45.4, "lon": 9.1, "modes": ["BUS"]},
                    {"type": "PLACE", "name": "Milano", "id": "node/1", "country": "IT", "tz": "Europe/Rome", "lat": 45.46, "lon": 9.19}]
        real = server.transit_json
        server.transit_json = fake
        self.addCleanup(setattr, server, "transit_json", real)
        server.PLACE_CACHE.clear()

    def test_a_station_is_used_as_it_is(self):
        p = server.find_place("Milano Centrale", "IT")
        self.assertEqual((p["place"], p["name"], p["tz"], p["city"]), ("mic", "Milano Centrale", "Europe/Rome", False))

    def test_a_city_starts_from_its_centre_in_the_right_country_skipping_bus_stops(self):
        p = server.find_place("Milano", "it")
        self.assertEqual((p["place"], p["city"], p["tz"]), ("45.46,9.19", True, "Europe/Rome"))

    def test_without_a_country_only_europe_counts(self):
        self.assertEqual(server.find_place("Venice", "")["place"], "45.46,9.19")

    def test_the_station_for_a_city_is_its_busiest_long_distance_one(self):
        self.assertEqual(server.main_station(server.find_place("Milano", "IT"))["place"], "mic")

    def test_lookups_are_cached(self):
        server.find_place("Milano", "IT")
        server.find_place("milano", "IT")
        self.assertEqual(len(self.calls), 1)


class Describe(unittest.TestCase):
    def test_local_times_trains_only_and_reservations(self):
        text = server.describe_trip(PARIS_MILAN, DAY)
        self.assertIn("08:45 Paris Gare de Lyon → 15:57 Milano Centrale", text)      # CET, not UTC
        self.assertIn("7h 12m", text)
        self.assertIn("1 change (Torino Porta Susa, 30 min)", text)
        self.assertIn("TGV INOUI 9247 (SNCF VOYAGEURS)", text)
        self.assertIn("seat reservation required", text)
        self.assertNotIn("Châtelet", text)        # the metro to the station is not part of the summary

    def test_next_day_delay_and_cancellation(self):
        text = server.describe_trip(NIGHT, DAY)
        self.assertIn("10:00 (16 Dec)", text)
        self.assertIn("12 min late", text)
        self.assertIn("CANCELLED", text)
        self.assertIn("1 change", text)

    def test_one_train_published_by_two_operators_is_listed_once(self):
        db = trip(leg("LONG_DISTANCE", "ECE 196", "München Hbf", "2026-12-15T07:52:00Z", "Zürich HB", "2026-12-15T11:28:00Z"))
        sbb = trip(leg("LONG_DISTANCE", "EC 196", "München Hbf", "2026-12-15T07:53:00Z", "Zürich HB", "2026-12-15T11:28:00Z"))
        later = trip(leg("LONG_DISTANCE", "EC 196", "München Hbf", "2026-12-16T07:53:00Z", "Zürich HB", "2026-12-16T11:28:00Z"))
        self.assertEqual(server.describe_trips([db, sbb, later], DAY).count(" 196: "), 2)

    def test_the_same_trains_are_listed_once(self):
        text = server.describe_trips([PARIS_MILAN, PARIS_MILAN_AGAIN, NIGHT], DAY)
        self.assertEqual(text.count("TGV INOUI 9247"), 1)
        self.assertIn("2. ", text)
        self.assertNotIn("3. ", text)


# London -> Amsterdam the evening before, with a night of waiting in Brussels.
SLOW = trip(leg("HIGHSPEED_RAIL", "EST 9158", "St Pancras", "2026-12-14T19:34:00Z", "Bruxelles-Midi", "2026-12-14T21:35:00Z"),
            leg("HIGHSPEED_RAIL", "EST 9301", "Brussel-Zuid", "2026-12-15T04:53:00Z", "Amsterdam Centraal", "2026-12-15T06:50:00Z"))


class Sensible(unittest.TestCase):
    def test_much_slower_journeys_are_dropped_but_not_night_trains(self):
        self.assertEqual(server.sensible([PARIS_MILAN, SLOW, NIGHT]), [PARIS_MILAN, NIGHT])


class Search(unittest.TestCase):
    def setUp(self):
        self.plans = []
        places = {"Paris": {"name": "Paris", "place": "48.85,2.35", "tz": "Europe/Paris", "city": True, "country": "FR", "text": "Paris"},
                  "Milano": {"name": "Milano", "place": "45.46,9.19", "tz": "Europe/Rome", "city": True, "country": "IT", "text": "Milano"}}
        fakes = {"find_place": lambda text, cc: places.get(text),
                 "main_station": lambda p: dict(p, place="station:" + p["name"], city=False),
                 "transit_json": self.plan}
        for name, fake in fakes.items():
            real = getattr(server, name)
            setattr(server, name, fake)
            self.addCleanup(setattr, server, name, real)
        server.TRAIN_PLANS.update(day=None, n=0)

    def plan(self, path, **q):
        self.plans.append(q)
        return {"itineraries": [PARIS_MILAN] if q["toPlace"].startswith("station:") else []}

    def args(self, **more):
        return dict({"from": "Paris", "to": "Milano", "from_country": "FR", "to_country": "IT", "date": "2026-12-15"}, **more)

    def test_departure_time_is_local_and_a_city_falls_back_to_its_station(self):
        text = server.search_trains(self.args(time="09:30"), today=datetime.date(2026, 11, 29))
        self.assertEqual(self.plans[0]["time"], "2026-12-15T08:30:00Z")      # 09:30 in Paris in December
        self.assertEqual(self.plans[0]["transitModes"], "RAIL")
        self.assertEqual(len(self.plans), 2)
        self.assertEqual((self.plans[1]["fromPlace"], self.plans[1]["toPlace"]), ("48.85,2.35", "station:Milano"))
        self.assertIn("TGV INOUI 9247", text)

    def test_mistakes_come_back_as_words(self):
        for bad in (self.args(date="15/12"), self.args(date="2026-11-01"), self.args(time="morning"), self.args(to="Atlantis")):
            self.assertEqual(server.search_trains(bad, today=datetime.date(2026, 11, 29)).split()[0] in ("Dates", "That", "time", "No"), True, bad)
        self.assertEqual(self.plans, [])

    def test_a_daily_cap_keeps_us_light_on_their_servers(self):
        server.TRAIN_PLANS.update(day=datetime.date.today(), n=server.TRAIN_PLANS_PER_DAY)
        self.assertIn("limit", server.search_trains(self.args(), today=datetime.date(2026, 11, 29)))
        self.assertEqual(self.plans, [])


class Tool(unittest.TestCase):
    def setUp(self):
        real = server.TRANSIT_CONTACT
        self.addCleanup(setattr, server, "TRANSIT_CONTACT", real)

    def test_offered_only_with_a_contact_for_the_user_agent(self):
        server.TRANSIT_CONTACT = ""
        self.assertNotIn("search_trains", [t["function"]["name"] for t in server.offered_tools()])
        server.TRANSIT_CONTACT = "https://example.org/contact"
        self.assertIn("search_trains", [t["function"]["name"] for t in server.offered_tools()])

    def test_run_job_credits_transitous_under_a_train_answer(self):
        server.TRANSIT_CONTACT = "https://example.org/contact"
        call = [{"function": {"name": "search_trains", "arguments": {"from": "Paris", "to": "Milano", "date": "2026-12-15"}}}]
        turns, seen = [("", call), ("Take the 08:45 TGV.", [])], []

        def model(job, model, messages, tools=None):
            seen.append([dict(m) for m in messages])
            text, calls = turns.pop(0)
            if text:
                job.emit("text", t=text)
            return text, calls, {}
        for name, fake in {"ollama_stream": model, "add_places": lambda *a: None,
                           "search_trains": lambda args: "TRAINS"}.items():
            real = getattr(server, name)
            setattr(server, name, fake)
            self.addCleanup(setattr, server, name, real)
        job = server.Job()
        server.run_job(job, "m", [{"role": "user", "content": "Paris to Milan by train on 15 Dec?"}])
        self.assertEqual(seen[1][-1], {"role": "tool", "tool_name": "search_trains", "content": "TRAINS"})
        self.assertIn("search_trains", seen[0][0]["content"])
        answer = "".join(e["t"] for e in job.events if e["type"] == "text")
        self.assertTrue(answer.startswith("Take the 08:45 TGV."))
        self.assertIn("https://transitous.org/sources/", answer)
        self.assertIn("https://www.openstreetmap.org/copyright", answer)


if __name__ == "__main__":
    unittest.main()
