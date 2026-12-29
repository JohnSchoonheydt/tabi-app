"""Flight search through SerpApi's Google Flights engine (server.py, "flights"): python3 -m unittest discover -s server"""
import datetime
import unittest

import server

TODAY = datetime.date(2026, 11, 29)
LINK = "https://www.google.com/travel/flights?hl=en&curr=JPY&tfs=abc"
# Trimmed from a real answer (NRT -> LIS round trip, and NRT -> CTS one way).
REPLY = {
    "search_metadata": {"status": "Success", "google_flights_url": LINK},
    "best_flights": [{
        "flights": [
            {"departure_airport": {"id": "NRT", "time": "2027-03-10 21:55"},
             "arrival_airport": {"id": "DXB", "time": "2027-03-11 04:05"},
             "airline": "Emirates", "flight_number": "EK 321", "overnight": True},
            {"departure_airport": {"id": "DXB", "time": "2027-03-11 06:40"},
             "arrival_airport": {"id": "LIS", "time": "2027-03-11 12:05"},
             "airline": "Emirates", "flight_number": "EK 191"}],
        "layovers": [{"duration": 155, "name": "Dubai International Airport", "id": "DXB"}],
        "total_duration": 1400, "price": 269080, "type": "Round trip"}],
    "other_flights": [{
        "flights": [
            {"departure_airport": {"id": "NRT", "time": "2027-03-10 18:00"},
             "arrival_airport": {"id": "LIS", "time": "2027-03-11 09:00"},
             "airline": "Jetstar", "flight_number": "GK 119"}],
        "total_duration": 1260, "type": "Round trip"}],
    "price_insights": {"lowest_price": 269080, "price_level": "typical", "typical_price_range": [240000, 310000]},
}


class Query(unittest.TestCase):
    def q(self, **args):
        return server.flight_query(args, "en", TODAY)

    def test_one_way(self):
        p = self.q(**{"from": "hnd, nrt", "to": "CTS", "date": "2026-12-18"})
        self.assertEqual(p["departure_id"], "HND,NRT")
        self.assertEqual(p["arrival_id"], "CTS")
        self.assertEqual(p["outbound_date"], "2026-12-18")
        self.assertEqual(p["type"], 2)
        self.assertNotIn("return_date", p)
        self.assertEqual(p["currency"], "USD")
        self.assertEqual(p["adults"], 1)

    def test_round_trip_with_options(self):
        p = self.q(**{"from": "NRT", "to": "LIS", "date": "2027-03-10", "return_date": "2027-03-20", "adults": "2",
                      "cabin": "business", "nonstop": "true", "currency": "jpy"})
        self.assertEqual((p["type"], p["return_date"], p["adults"]), (1, "2027-03-20", 2))
        self.assertEqual((p["travel_class"], p["stops"], p["currency"]), (3, 1, "JPY"))

    def test_mistakes_come_back_as_words_for_the_model(self):
        for args in ({"from": "Tokyo", "to": "CTS", "date": "2026-12-18"},
                     {"from": "NRT", "to": "CTS", "date": "18 December"},
                     {"from": "NRT", "to": "CTS", "date": "2026-11-01"},
                     {"from": "NRT", "to": "CTS", "date": "2026-12-18", "return_date": "2026-12-10"},
                     {"from": "NRT", "to": "NRT", "date": "2026-12-18"}):
            self.assertIsInstance(self.q(**args), str, args)

    def test_a_day_behind_is_allowed(self):
        # The server keeps UTC; in Japan it is often already tomorrow.
        self.assertIsInstance(self.q(**{"from": "NRT", "to": "CTS", "date": "2026-11-28"}), dict)

    def test_odd_values_fall_back(self):
        p = self.q(**{"from": "NRT", "to": "CTS", "date": "2026-12-18", "adults": "lots", "cabin": "deluxe",
                      "currency": "dollars", "nonstop": False})
        self.assertEqual((p["adults"], p["currency"]), (1, "USD"))
        self.assertNotIn("travel_class", p)
        self.assertNotIn("stops", p)


class Describe(unittest.TestCase):
    def test_options_prices_and_link(self):
        text = server.describe_flights(REPLY, {"currency": "JPY", "type": 1, "adults": 1})
        self.assertIn("269,080 JPY", text)
        self.assertIn("EK 321, EK 191", text)
        self.assertIn("1 stop (DXB 2h 35m)", text)
        self.assertIn("23h 20m", text)
        self.assertIn("Overnight flight", text)
        self.assertIn("nonstop", text)
        self.assertIn("price not shown", text)
        self.assertIn("typical", text)
        self.assertIn("round trip", text.lower())
        self.assertTrue(text.rstrip().endswith(LINK))
        self.assertLess(text.index("Emirates"), text.index("Jetstar"))

    def test_nothing_found(self):
        text = server.describe_flights({"search_metadata": {}, "error": "Google Flights hasn't returned any results for this query."},
                                       {"currency": "JPY", "type": 2, "adults": 1})
        self.assertIn("No flights found", text)


class Tool(unittest.TestCase):
    def setUp(self):
        real = server.SERPAPI_KEY
        self.addCleanup(setattr, server, "SERPAPI_KEY", real)

    def test_offered_only_with_a_key(self):
        server.SERPAPI_KEY = ""
        self.assertNotIn("search_flights", [t["function"]["name"] for t in server.offered_tools()])
        server.SERPAPI_KEY = "k"
        self.assertIn("search_flights", [t["function"]["name"] for t in server.offered_tools()])

    def test_run_job_sends_the_call_to_search_flights(self):
        server.SERPAPI_KEY = "k"
        call = [{"function": {"name": "search_flights", "arguments": {"from": "NRT", "to": "CTS", "date": "2026-12-18"}}}]
        turns, seen = [("", call), ("Jetstar at 18:00 for 10,300 yen.", [])], []

        def model(job, model, messages, tools=None):
            seen.append([dict(m) for m in messages])
            text, calls = turns.pop(0)
            return text, calls, {}
        asked = []
        for name, fake in {"ollama_stream": model, "add_places": lambda *a: None,
                           "search_flights": lambda args, lang: asked.append((args, lang)) or "FLIGHTS"}.items():
            real = getattr(server, name)
            setattr(server, name, fake)
            self.addCleanup(setattr, server, name, real)
        job = server.Job()
        server.run_job(job, "m", [{"role": "user", "content": "flights Tokyo to Sapporo on 18 Dec?"}])
        self.assertEqual(asked, [({"from": "NRT", "to": "CTS", "date": "2026-12-18"}, "en")])
        self.assertEqual(seen[1][-1], {"role": "tool", "tool_name": "search_flights", "content": "FLIGHTS"})
        self.assertIn("search_flights", seen[0][0]["content"])      # the system prompt says when to use it


if __name__ == "__main__":
    unittest.main()
