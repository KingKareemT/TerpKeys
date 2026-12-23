from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
from unittest.mock import patch
from hashlib import sha256
import unittest

from terpkeys.app import create_app
from terpkeys.database.migrations import initialize
from terpkeys.database.seed import seed_database
from terpkeys.routes.listings import _safe_url


ROOT = Path(__file__).resolve().parents[1]


class ListingExperienceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "demo.sqlite3"
        initialize(self.database)
        seed_database(self.database, ROOT / "legacy/terminal/apartments.txt")
        self.app = create_app({"TESTING": True, "DATABASE": self.database, "DEMO_MODE": True})
        self.client = self.app.test_client()
        self.preferences = {
            "budget_cents": 120000, "distance_miles": 1, "bedrooms": 2, "bathrooms": 2,
            "amenities": [], "mandatory_amenities": [], "distance_required": False,
            "bedrooms_required": False, "bathrooms_required": False,
        }

    def results(self):
        return self.client.post("/api/recommendations", json=self.preferences).get_json()

    def ids(self):
        return [item["offer_id"] for group in self.results()["categories"] for item in group["results"]]

    def compare(self, ids, preferences=None):
        return self.client.post("/compare", data={
            "offer_ids": [str(value) for value in ids],
            "preferences": json.dumps(preferences or self.preferences),
        })

    def test_detail_uses_selected_offer_identity_and_fictional_disclosures(self):
        groups = self.results()["categories"]
        first = groups[0]["results"][0]
        response = self.client.get(f"/apartments/{first['offer_id']}")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Fictional demonstration record", response.data)
        self.assertIn(b"Contact actions are unavailable for fictional demonstration records", response.data)
        self.assertIn(first["name"].encode(), response.data)
        self.assertIn(first["floor_plan"].encode(), response.data)
        self.assertNotIn(b"tel:", response.data)
        self.assertNotIn(b"mailto:", response.data)
        self.assertEqual(self.client.get("/apartments/999999").status_code, 404)
        self.assertEqual(self.client.get("/apartments/0").status_code, 404)

    def test_result_cards_link_by_offer_id(self):
        script = (ROOT / "src/terpkeys/static/results.js").read_text(encoding="utf-8")
        self.assertIn("detail.href = '/apartments/' + encodeURIComponent(item.offer_id)", script)
        for group in self.results()["categories"]:
            for item in group["results"]:
                page = self.client.get(f"/apartments/{item['offer_id']}")
                self.assertEqual(page.status_code, 200)
                self.assertIn(item["name"].encode(), page.data)
                self.assertIn(item["floor_plan"].encode(), page.data)

    def test_compare_two_and_three_server_reloads_records_and_shows_basis(self):
        ids = self.ids()
        self.assertGreaterEqual(len(ids), 3)
        two = self.compare(ids[:2])
        self.assertEqual(two.status_code, 200)
        self.assertIn(b"Apartment B", two.data)
        self.assertIn(b"Advertised rent", two.data)
        self.assertIn(b"Basis:", two.data)
        self.assertIn(b"Unknown; not a live availability claim", two.data)
        groups = self.results()["categories"]
        whole_id = groups[2]["results"][0]["offer_id"]
        three = self.compare([ids[0], ids[1], whole_id])
        self.assertEqual(three.status_code, 200)
        self.assertIn(b"Apartment C", three.data)
        self.assertIn(b"Whole-unit", three.data)

    def test_detail_does_not_promote_unverified_address_or_availability(self):
        item = self.results()["categories"][0]["results"][0]
        response = self.client.get(f"/apartments/{item['offer_id']}")
        self.assertIn(b"Address not recorded", response.data)
        self.assertIn(b"Availability is unknown", response.data)

    def test_untrusted_database_text_is_escaped_in_details_and_comparison(self):
        marker = "<script>alert('untrusted')</script>"
        connection = sqlite3.connect(self.database)
        try:
            connection.execute("UPDATE communities SET name = ? WHERE name = ?", (marker, "Apartment B"))
            connection.commit()
        finally:
            connection.close()
        ids = self.ids()
        first = self.client.get(f"/apartments/{ids[0]}")
        self.assertIn(b"&lt;script&gt;", first.data)
        self.assertNotIn(marker.encode(), first.data)
        comparison = self.compare(ids[:2])
        self.assertIn(b"&lt;script&gt;", comparison.data)
        self.assertNotIn(marker.encode(), comparison.data)

    def test_official_contact_url_validation_rejects_unsafe_schemes_and_credentials(self):
        self.assertTrue(_safe_url("https://apartments.example.edu"))
        for value in ("javascript:alert(1)", "data:text/html,hello", "//example.edu",
                      "https://user:secret@example.edu", "", None):
            with self.subTest(value=value):
                self.assertFalse(_safe_url(value))

    def test_contact_url_rejects_malformed_hosts_and_accepts_official_origins(self):
        for url in ("https://-bad.invalid", "https://bad-.invalid", "https://bad..invalid",
                    "https://.", "https://127.0.0.1", "https://2130706433", "https://localhost",
                    "https://host.local", "https://0x7f000001", "https://fixture.invalid:",
                    "https://fixture.invalid:99999", "https://fixture.invalid/path",
                    "https://fixture.invalid?next=https://evil.invalid", "https://fixture.invalid#x",
                    "https://fixture.invalid\\\\evil.invalid", "https://fixture.invalid\n",
                    "https://[::1]", "https://bad_host.invalid"):
            with self.subTest(url=url):
                self.assertFalse(_safe_url(url))
        for url in ("http://fixture.invalid", "https://leasing.fixture.invalid",
                    "https://fixture.invalid:443", "https://xn--bcher-kva.example"):
            self.assertTrue(_safe_url(url))

    def test_all_fictional_contacts_are_unavailable_offline_and_read_only(self):
        before = sha256(self.database.read_bytes()).digest()
        with patch("socket.socket", side_effect=AssertionError("network")), patch(
                "socket.getaddrinfo", side_effect=AssertionError("DNS")):
            for offer_id in range(1, 9):
                page = self.client.get(f"/apartments/{offer_id}")
                self.assertEqual(page.status_code, 200)
                self.assertIn(b"No real leasing office or contact is represented", page.data)
                for action in (b'href="http', b'href="tel:', b'href="mailto:'):
                    self.assertNotIn(action, page.data)
            page = self.compare(self.ids()[:3])
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"no real leasing office or verified contact exists", page.data)
            for action in (b'href="http', b'href="tel:', b'href="mailto:'):
                self.assertNotIn(action, page.data)
        self.assertEqual(before, sha256(self.database.read_bytes()).digest())

    def test_compare_rejects_one_four_duplicate_and_tampered_ids(self):
        ids = self.ids()
        self.assertEqual(self.compare(ids[:1]).status_code, 400)
        self.assertEqual(self.compare(ids[:3] + [ids[3]]).status_code, 400)
        self.assertEqual(self.compare([ids[0], ids[0]]).status_code, 400)
        self.assertEqual(self.compare([ids[0], 999999]).status_code, 400)
        self.assertEqual(self.compare(ids[:2], self.preferences | {"budget_cents": 90000}).status_code, 400)
        bad = self.client.post("/compare", data={"offer_ids": ["1", "2"], "preferences": "{}"})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.client.get("/compare").status_code, 200)

    def test_real_mode_never_displays_demo_detail_or_comparison_records(self):
        real = create_app({"TESTING": True, "DATABASE": self.database, "DEMO_MODE": False})
        client = real.test_client()
        self.assertEqual(client.get("/apartments/1").status_code, 404)
        payload = self.preferences
        response = client.post("/compare", data={
            "offer_ids": ["1", "2"], "preferences": json.dumps(payload),
        })
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(b"Apartment A", response.data)

    def test_compare_rejects_malformed_ids_preferences_and_housing_facts(self):
        ids = self.ids()[:2]
        for value in ("", "-1", "0", "2.0", " 2", "true", "02", "abc", "9" * 40):
            with self.subTest(identifier=value):
                self.assertEqual(self.compare([ids[0], value]).status_code, 400)
        for prefs in ('null', '[]', '{"budget_cents":120000,"budget_cents":90000}',
                      '{"budget_cents":"120000"}', '{"budget_cents":120000,"amenities":"gym"}'):
            with self.subTest(prefs=prefs):
                self.assertEqual(self.client.post("/compare", data={
                    "offer_ids": ids, "preferences": prefs}).status_code, 400)
        for fields in ({}, {"offer_ids": ids}, {"preferences": "{}"},
                       {"offer_ids": ids, "preferences": ["{}", "{}"]},
                       {"offer_ids": ids, "preferences": json.dumps(self.preferences), "price": "1"}):
            self.assertEqual(self.client.post("/compare", data=fields).status_code, 400)
        self.assertEqual(self.client.post("/compare", json={"offer_ids": ids}).status_code, 400)

    def test_templates_expose_accessible_links_forms_and_table_headers(self):
        first = self.results()["categories"][0]["results"][0]
        detail = self.client.get(f"/apartments/{first['offer_id']}").get_data(as_text=True)
        self.assertIn("aria-live=\"polite\"", detail)
        self.assertIn("listing.js", detail)
        compare = self.compare(self.ids()[:2]).get_data(as_text=True)
        self.assertIn('scope="col"', compare)
        self.assertIn('scope="row"', compare)
        self.assertIn("role=\"region\"", compare)
        self.assertIn("data-remove-compare", compare)


if __name__ == "__main__":
    unittest.main()
