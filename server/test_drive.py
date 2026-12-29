"""Car trips: road distance and fuel cost (server.py, "driving"): python3 -m unittest discover -s server"""
import datetime
import io
import json
import unittest
import urllib.error
import zipfile

import server

TODAY = datetime.date(2026, 11, 23)
PRICES = {"BE": {"petrol": 1.723, "diesel": 2.207, "currency": "EUR", "date": TODAY, "source": "EU Weekly Oil Bulletin"},
          "DE": {"petrol": 1.964, "diesel": 2.05, "currency": "EUR", "date": TODAY, "source": "EU Weekly Oil Bulletin"},
          "GB": {"petrol": 1.62, "diesel": 1.933, "currency": "GBP", "date": TODAY, "source": "UK weekly road fuel prices"}}


def nominatim(name, country, code, lat, lon, importance):
    return {"name": name, "display_name": "%s, somewhere, %s" % (name, country), "lat": str(lat), "lon": str(lon),
            "importance": importance, "address": {"country": country, "country_code": code}}


PLACES = {
    "Brussels": [nominatim("Brussels", "Belgium", "be", 50.85, 4.35, 0.8)],
    "Munich": [nominatim("Munich", "Germany", "de", 48.14, 11.58, 0.8)],
    "Leeds": [nominatim("Leeds", "United Kingdom", "gb", 53.8, -1.55, 0.7)],
    "York": [nominatim("York", "United Kingdom", "gb", 53.96, -1.08, 0.7)],
    "Cambridge": [nominatim("Cambridge", "United Kingdom", "gb", 52.2, 0.12, 0.70),
                  nominatim("Cambridge", "United States", "us", 42.37, -71.1, 0.67)],
    "Paris": [nominatim("Paris", "France", "fr", 48.86, 2.35, 0.9), nominatim("Paris", "United States", "us", 33.66, -95.55, 0.53)],
    "Zurich": [nominatim("Zürich", "Switzerland", "ch", 47.37, 8.54, 0.8)],
}


class Fakes(unittest.TestCase):
    """osm_request answers from PLACES and a fixed route; fuel_prices from PRICES."""
    route = {"length": 787.0, "time": 28560, "has_toll": False, "has_ferry": False, "has_highway": True}

    def setUp(self):
        self.calls = []

        def fake(url, body=None, timeout=30):
            self.calls.append((url, body))
            if "/search?" in url:
                q = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
                found = [x for x in PLACES.get(q["q"], []) if not q.get("countrycodes")
                         or x["address"]["country_code"] == q["countrycodes"]]
                return json.dumps(found).encode()
            if url.endswith("/route"):
                if self.route is None:
                    raise urllib.error.HTTPError(url, 400, "no route", {}, None)
                return json.dumps({"trip": {"summary": self.route}}).encode()
            raise AssertionError(url)
        for name, value in {"osm_request": fake, "fuel_prices": lambda: PRICES, "GEO_GAP": 0, "GEO_CACHE": {},
                            "DRIVES": {"day": None, "n": 0}}.items():
            real = getattr(server, name)
            setattr(server, name, value)
            self.addCleanup(setattr, server, name, real)

    def drive(self, **kw):
        args = {"from": "Brussels", "to": "Munich", "vehicle": "2019 VW Golf 1.5 TSI", "fuel": "petrol",
                "consumption": 6.0, "consumption_unit": "l_100km", "consumption_from": "estimate"}
        return server.estimate_drive(dict(args, **kw))


import urllib.parse  # noqa: E402  (used by the fake above)


class Units(unittest.TestCase):
    def test_mpg_in_either_gallon_becomes_litres_per_100_km(self):
        self.assertAlmostEqual(server.litres_per_100km(6, "l_100km"), 6)
        self.assertAlmostEqual(server.litres_per_100km(47.08, "mpg_uk"), 6.0, places=2)
        self.assertAlmostEqual(server.litres_per_100km(39.2, "mpg_us"), 6.0, places=2)
        self.assertIsNone(server.litres_per_100km("lots", "mpg_uk"))
        self.assertIsNone(server.litres_per_100km(0, "mpg_uk"))
        self.assertIsNone(server.litres_per_100km(40, "km_per_l"))


class Estimate(Fakes):
    def test_distance_consumption_and_cost_in_both_countries(self):
        said = self.drive()
        self.assertIn("Brussels, Belgium → Munich, Germany: 787 km = 489 miles", said)
        self.assertIn("about 7 h 56 min", said)
        self.assertIn("6.0 L/100 km = 47 mpg (UK) = 39 mpg (US) (an estimate for this car)", said)
        self.assertIn("47 litres = 10.4 UK gallons = 12.5 US gallons", said)       # 787 km at 6 L/100 km = 47.2 L
        self.assertIn("At Belgium's average petrol price (€1.723/L, EU Weekly Oil Bulletin of 23 Nov 2026): €81.36", said)
        self.assertIn("At Germany's average petrol price (€1.964/L", said)
        self.assertIn("something in between", said)
        self.assertIn("vignette", said)
        self.assertNotIn("toll", said)

    def test_the_users_own_mpg_round_trip_and_uk_prices(self):
        self.route = {"length": 40.0, "time": 2400, "has_toll": True, "has_ferry": False, "has_highway": True}
        said = self.drive(**{"from": "Leeds", "to": "York", "fuel": "diesel", "consumption": 55,
                             "consumption_unit": "mpg_uk", "consumption_from": "user", "round_trip": True})
        self.assertIn("Leeds, United Kingdom → York, United Kingdom and back: 80 km = 50 miles in all", said)
        self.assertIn("55 mpg (UK)", said)
        self.assertIn("(the user's own figure)", said)
        self.assertIn("At the UK's average diesel price (£1.933/L, UK weekly road fuel prices of 23 Nov 2026): £7.94", said)   # 80 km at 5.14 L/100 km = 4.11 L
        self.assertIn("about 40 min", said)
        self.assertIn("Fuel needed: 4.1 litres", said)
        self.assertEqual(said.count("average diesel price"), 1)          # one country: one price
        self.assertIn("tolls", said)
        self.assertNotIn("vignette", said)                               # not in the UK

    def test_a_price_the_user_gave_is_used_in_their_unit(self):
        said = self.drive(fuel_price=7.5, fuel_price_per="uk_gallon", fuel_price_currency="GBP")
        self.assertIn("At the user's price (£7.500 per UK gallon): £77.90", said)   # 47.22 L / 4.546 L × £7.50
        self.assertNotIn("Oil Bulletin", said)

    def test_a_country_without_official_prices_asks_for_one(self):
        said = self.drive(**{"from": "Zurich"})
        self.assertIn("No official fuel price for Switzerland here", said)
        self.assertIn("At Germany's average petrol price", said)
        self.assertNotIn("in between", said)

    def test_a_name_in_two_countries_is_a_question_unless_the_country_is_given(self):
        said = self.drive(**{"from": "Cambridge"})
        self.assertIn("'Cambridge' could be Cambridge, United Kingdom or Cambridge, United States. Ask the user", said)
        self.assertFalse(any(u.endswith("/route") for u, _ in self.calls))
        self.assertIn("Cambridge, United Kingdom → Munich", self.drive(**{"from": "Cambridge", "from_country": "gb"}))

    def test_a_far_less_known_namesake_is_not_a_question(self):
        self.assertIn("Paris, France → Munich", self.drive(**{"from": "Paris"}))

    def test_mistakes_come_back_as_words(self):
        self.assertIn("electric car", self.drive(fuel="electric"))
        self.assertIn("between 2 and 30 L/100 km", self.drive(consumption=0.5))
        self.assertIn("between 2 and 30 L/100 km", self.drive(consumption_unit="km_per_l"))
        self.assertIn("No place called 'Atlantis'", self.drive(**{"to": "Atlantis"}))
        self.assertIn("Ask the user", self.drive(**{"to": ""}))
        self.route = None
        self.assertIn("No road route was found", self.drive())

    def test_the_router_hears_only_coordinates_and_who_we_are(self):
        self.drive()
        body = next(b for u, b in self.calls if u.endswith("/route"))
        self.assertEqual(body["locations"], [{"lat": 50.85, "lon": 4.35}, {"lat": 48.14, "lon": 11.58}])

    def test_a_daily_cap_keeps_us_light_on_their_servers(self):
        server.DRIVES.update(day=datetime.date.today(), n=server.DRIVES_PER_DAY)
        self.assertIn("daily limit", self.drive())
        self.assertEqual(self.calls, [])


def xlsx(rows):
    """A minimal .xlsx: one sheet, strings shared, numbers inline."""
    strings, cells = [], []
    for i, row in enumerate(rows, 1):
        out = []
        for col, v in zip("ABCDEFG", row):
            if v is None:
                continue
            if isinstance(v, str):
                strings.append(v)
                out.append('<c r="%s%d" t="s"><v>%d</v></c>' % (col, i, len(strings) - 1))
            else:
                out.append('<c r="%s%d"><v>%s</v></c>' % (col, i, v))
        cells.append('<row r="%d">%s</row>' % (i, "".join(out)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", "<sst>%s</sst>" % "".join("<si><t>%s</t></si>" % s for s in strings))
        z.writestr("xl/worksheets/sheet1.xml", "<worksheet><sheetData>%s</sheetData></worksheet>" % "".join(cells))
    return buf.getvalue()


class FuelPrices(unittest.TestCase):
    def fake(self, pages):
        real = server.osm_request
        server.osm_request = lambda url, body=None, timeout=30: pages[url]
        self.addCleanup(setattr, server, "osm_request", real)

    def test_the_eu_bulletin_per_1000_litres_becomes_per_litre(self):
        sheet = xlsx([["in EUR", "Euro-super 95", "Gas oil automobile"], [46349, "1000 l", "1000 l"],
                      ["Austria", 1570, 1986, 1680.92], ["Malta", None, 1210], ["Narnia", 1, 1]])
        link = "/document/download/abc_en?filename=Weekly%20Oil%20Bulletin%20Weekly%20prices%20with%20Taxes%20-%202026-09-21.xlsx"
        self.fake({server.EU_FUEL_PAGE: ('<a href="/x?filename=without%%20taxes.xlsx">x</a><a href="%s">y</a>' % link).encode(),
                   "https://energy.ec.europa.eu" + link: sheet})
        prices = server.eu_fuel()
        self.assertEqual(prices["AT"], {"petrol": 1.57, "diesel": 1.986, "currency": "EUR", "date": TODAY,
                                        "source": "EU Weekly Oil Bulletin"})
        self.assertEqual(prices["MT"]["diesel"], 1.21)
        self.assertNotIn("petrol", prices["MT"])                    # an empty cell is not a price
        self.assertEqual(set(prices), {"AT", "MT"})

    def test_the_uk_csv_in_pence_becomes_pounds_from_its_latest_week(self):
        link = "https://assets.publishing.service.gov.uk/media/2/CSV__2018_-__.csv"
        csv = "﻿Date,ULSP pence/litre,ULSD pence/litre,Duty\n16/11/2026,167.07,196.77,52.95\n23/11/2026,161.96,193.29,52.95\n"
        self.fake({server.UK_FUEL_PAGE: ('<a href="https://assets.publishing.service.gov.uk/media/1/weekly_road_fuel_prices_2003_to_2017.csv">'
                                         '</a><a href="%s"></a>' % link).encode(), link: csv.encode("utf-8")})
        self.assertEqual(server.uk_fuel(), {"GB": {"petrol": 1.6196, "diesel": 1.9329, "currency": "GBP", "date": TODAY,
                                                   "source": "UK weekly road fuel prices"}})

    def test_a_source_that_fails_keeps_its_last_prices(self):
        for name, value in {"FUEL": {"at": 0.0, "prices": {"GB": "last week"}}, "eu_fuel": lambda: {"AT": "new"},
                            "uk_fuel": lambda: 1 / 0}.items():
            real = getattr(server, name)
            setattr(server, name, value)
            self.addCleanup(setattr, server, name, real)
        self.assertEqual(server.fuel_prices(), {"GB": "last week", "AT": "new"})


class Tool(unittest.TestCase):
    def setUp(self):
        real = server.TRANSIT_CONTACT
        self.addCleanup(setattr, server, "TRANSIT_CONTACT", real)

    def test_offered_only_with_a_contact_for_the_user_agent(self):
        server.TRANSIT_CONTACT = ""
        self.assertNotIn("estimate_drive", [t["function"]["name"] for t in server.offered_tools()])
        server.TRANSIT_CONTACT = "https://example.org/contact"
        self.assertIn("estimate_drive", [t["function"]["name"] for t in server.offered_tools()])

    def test_run_job_credits_the_route_and_price_sources(self):
        server.TRANSIT_CONTACT = "https://example.org/contact"
        call = [{"function": {"name": "estimate_drive", "arguments": {"from": "Leeds", "to": "York"}}}]
        turns, seen = [("", call), ("About £8 of diesel.", [])], []

        def model(job, model, messages, tools=None):
            seen.append([dict(m) for m in messages])
            text, calls = turns.pop(0)
            if text:
                job.emit("text", t=text)
            return text, calls, {}
        for name, fake in {"ollama_stream": model, "add_places": lambda *a: None,
                           "estimate_drive": lambda args: "DRIVE"}.items():
            real = getattr(server, name)
            setattr(server, name, fake)
            self.addCleanup(setattr, server, name, real)
        job = server.Job()
        server.run_job(job, "m", [{"role": "user", "content": "Leeds to York in my diesel Focus?"}])
        self.assertEqual(seen[1][-1], {"role": "tool", "tool_name": "estimate_drive", "content": "DRIVE"})
        self.assertIn("estimate_drive", seen[0][0]["content"])
        answer = "".join(e["t"] for e in job.events if e["type"] == "text")
        self.assertTrue(answer.startswith("About £8 of diesel."))
        self.assertIn("https://www.openstreetmap.org/copyright", answer)
        self.assertNotIn("transitous", answer)
        self.assertNotIn("fuel prices", answer)          # the result quoted none

    def test_the_credit_names_only_the_fuel_prices_used(self):
        line = server.drive_credit(["At the UK's average diesel price (£1.933/L, UK weekly road fuel prices of …"])
        self.assertTrue(line.endswith(" · fuel prices: [UK weekly road fuel prices](%s)*" % server.UK_FUEL_PAGE))
        self.assertNotIn("Oil Bulletin", line)
        self.assertEqual(server.drive_credit(["At the user's price"]).count("*"), 2)


if __name__ == "__main__":
    unittest.main()
