from pathlib import Path
from datetime import UTC, datetime
from dataclasses import replace
from hashlib import sha256
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from terpkeys.app import create_app
from terpkeys.database.connection import connect
from terpkeys.database.migrations import initialize
from terpkeys.database.repository import HousingRepository
from terpkeys.database.seed import seed_database
from terpkeys.domain.housing import Community, FieldEvidence, FloorPlan, PriceQualifier, PriceStatus, PricingBasis, RentalOffer, SourcePage, price_fingerprint
from terpkeys.services.preferences import StudentPreferences


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "legacy/terminal/apartments.txt"


class RecommendationApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "housing.sqlite3"
        initialize(self.database)
        self.app = create_app({"TESTING": True, "DATABASE": self.database,
                               "DEMO_MODE": True})
        seed_database(self.database, SOURCE)
        self.client = self.app.test_client()
        self.payload = {
            "budget_cents": 120000, "distance_miles": 1,
            "bedrooms": 2, "bathrooms": 2, "amenities": [],
            "mandatory_amenities": [], "distance_required": False,
            "bedrooms_required": False, "bathrooms_required": False,
        }

    def test_canonical_demo_uses_service_categories_and_explicit_illustration_labels(self):
        response = self.client.post("/api/recommendations", json=self.payload)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_json()
        self.assertEqual(body["mode"], "demo")
        self.assertIn("fictional", body["disclaimer"])
        self.assertEqual([group["name"] for group in body["categories"]], [
            "Illustrative base-budget matches", "Illustrative base-budget alternatives",
            "Illustrative whole-unit exploration", "Illustrative price unknown",
        ])
        self.assertEqual([[item["name"] for item in group["results"]]
                          for group in body["categories"]], [
            ["Apartment B"], ["Apartment C", "Apartment D", "Apartment A", "Apartment G"],
            ["Apartment H", "Apartment F"], [],
        ])
        first = body["categories"][0]["results"][0]
        self.assertEqual(first["name"], "Apartment B")
        self.assertTrue(first["fictional"])
        self.assertIn("Illustrative base price:", first["base_label"])
        self.assertEqual(first["total_label"],
                         "Illustrative base-budget match only; fees and complete affordability are unverified.")
        self.assertIsNone(first["individual_total_cents"])
        self.assertEqual(body["preferences"]["budget_cents"], 120000)
        self.assertFalse(body["preferences"]["distance_required"])
        whole = body["categories"][2]["results"][0]
        self.assertEqual(whole["base_label"], "Illustrative whole-unit price: $2,250.00 / month")
        self.assertEqual(whole["total_label"],
                         "Whole-unit rental. Your individual monthly cost has not been established.")

    def test_canonical_demo_owner_scenario_matches_engine_order(self):
        payload = self.payload | {"budget_cents": 150000, "amenities": ["in_unit_laundry"]}
        response = self.client.post("/api/recommendations", json=payload)
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual([[item["name"] for item in group["results"]]
                          for group in body["categories"]], [
            ["Apartment B", "Apartment E"], ["Apartment D", "Apartment A", "Apartment C", "Apartment G"],
            ["Apartment H", "Apartment F"], [],
        ])
        self.assertEqual(body["preferences"]["amenities"], ["in_unit_laundry"])
        self.assertFalse(body["preferences"]["bedrooms_required"])

    def test_json_and_validation_failures_are_structured(self):
        self.assertEqual(self.client.post("/api/recommendations", data="{}", content_type="text/plain").status_code, 415)
        repeated_field = self.client.post("/api/recommendations",
            data='{"budget_cents":120000,"budget_cents":150000}', content_type="application/json")
        self.assertEqual(repeated_field.status_code, 400)
        self.assertEqual(repeated_field.get_json()["error"], "validation_error")
        for response in (
            self.client.post("/api/recommendations", json={}),
            self.client.post("/api/recommendations", json=self.payload | {"distance_miles": 3}),
            self.client.post("/api/recommendations", json=self.payload | {"bedrooms": 5}),
            self.client.post("/api/recommendations", json=self.payload | {"bathrooms": 0}),
            self.client.post("/api/recommendations", json=self.payload | {"amenities": ["unknown"]}),
            self.client.post("/api/recommendations", data="{", content_type="application/json"),
            self.client.post("/api/recommendations", json=[]),
            self.client.post("/api/recommendations", json=self.payload | {"other": "no"}),
            self.client.post("/api/recommendations", json=self.payload | {"budget_cents": True}),
            self.client.post("/api/recommendations", json=self.payload | {"bedrooms": 2.0}),
            self.client.post("/api/recommendations", json=self.payload | {"distance_required": 1}),
            self.client.post("/api/recommendations", json=self.payload | {"amenities": ["gym", "gym"]}),
            self.client.post("/api/recommendations", json=self.payload | {"mandatory_amenities": ["gym"]}),
            self.client.post("/api/recommendations", json=self.payload | {"budget_cents": 125000}),
        ):
            with self.subTest(status=response.status_code, data=response.get_data(as_text=True)):
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.get_json())
        self.assertEqual(StudentPreferences(budget_cents=120000).distance_miles, None)

    def test_questionnaire_and_results_pages_and_static_asset(self):
        page = self.client.get("/results")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Your recommendations", page.data)
        self.assertIn(b"results.js", page.data)
        self.assertIn(b'data-mode="demo"', page.data)
        self.assertIn(b'id="preferences-summary"', page.data)
        asset = self.client.get("/static/results.js")
        self.assertEqual(asset.status_code, 200)
        asset.close()
        listing_asset = self.client.get("/static/listing.js")
        self.assertEqual(listing_asset.status_code, 200)
        listing_asset.close()
        script = (ROOT / "src/terpkeys/static/results.js").read_text(encoding="utf-8")
        self.assertIn("textContent", script)
        self.assertNotIn("innerHTML", script)
        self.assertIn("maxAgeMs", script)
        self.assertIn("response.mode !== mode", script)
        self.assertIn("JSON.stringify(saved) !== JSON.stringify(resultPrefs)", script)
        self.assertIn("sessionStorage.removeItem(cacheKey)", script)

    def test_empty_database_and_invalid_database_are_distinct_from_no_matches(self):
        empty = create_app({"TESTING": True, "DATABASE": Path(self.directory.name) / "empty.sqlite3"})
        initialize(empty.config["DATABASE"])
        result = empty.test_client().post("/api/recommendations", json=self.payload).get_json()
        self.assertEqual(result["mode"], "real")
        self.assertTrue(all(not category["results"] for category in result["categories"]))

        invalid_path = Path(self.directory.name) / "invalid.sqlite3"
        invalid_path.write_text("not a database", encoding="utf-8")
        invalid = create_app({"TESTING": True, "DATABASE": invalid_path})
        failure = invalid.test_client().post("/api/recommendations", json=self.payload)
        self.assertEqual(failure.status_code, 503)
        self.assertEqual(failure.get_json()["error"], "database_invalid")
        self.assertNotIn(str(invalid_path), failure.get_data(as_text=True))
        self.assertNotIn("sqlite3", failure.get_data(as_text=True).lower())

    def test_real_mode_does_not_publish_canonical_demo_records_and_stays_offline(self):
        real = create_app({"TESTING": True, "DATABASE": self.database, "DEMO_MODE": False})
        with (patch("socket.socket", side_effect=AssertionError("network")),
              patch("socket.getaddrinfo", side_effect=AssertionError("DNS")),
              patch("subprocess.Popen", side_effect=AssertionError("process"))):
            response = real.test_client().post("/api/recommendations", json=self.payload)
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["mode"], "real")
        self.assertTrue(all(not group["results"] for group in body["categories"]))

    def test_real_contact_needed_result_preserves_service_financial_state_and_read_only_database(self):
        now = datetime.now(UTC).replace(microsecond=0)
        connection = connect(self.database)
        self.addCleanup(connection.close)
        repo = HousingRepository(connection)
        draft = repo.create_community(Community(
            id=101, slug="synthetic-api", name="Synthetic API listing", is_demo=False,
            official_origin="https://synthetic.invalid", distance_miles=0.5,
            geographic_provenance="Synthetic straight line from McKeldin Library"))
        source = repo.record_source_page(SourcePage(
            community=draft, url=draft.official_origin, checked_by="Fixture reviewer", checked_at=now))
        proof = repo.record_field_evidence(FieldEvidence(
            source=source, subject_kind="community", subject_key="101", field_name="identity",
            supporting_text="Synthetic test record", verified_by="Fixture reviewer", verified_at=now))
        community = repo.update_community(replace(draft, active=True, approved_by="Fixture reviewer",
                                                  approved_at=now, evidence_id=proof.id))
        plan_proof = repo.record_field_evidence(FieldEvidence(
            source=source, subject_kind="floor_plan", subject_key="201", field_name="layout",
            supporting_text="Synthetic test record", verified_by="Fixture reviewer", verified_at=now))
        plan = repo.create_floor_plan(FloorPlan(
            id=201, community=community, name="Synthetic two bedroom", bedrooms=2,
            bathroom_half_units=4, active=True, approved_by="Fixture reviewer",
            approved_at=now, evidence_id=plan_proof.id))
        price_proof = repo.record_field_evidence(FieldEvidence(
            source=source, subject_kind="rental_offer", subject_key="301", field_name="price_terms",
            supporting_text="Price is not currently available", verified_by="Fixture reviewer",
            verified_at=now, financial_fingerprint=price_fingerprint(
                advertised_cents=None, basis=PricingBasis.PER_PERSON,
                qualifier=PriceQualifier.UNKNOWN, lease_context=None)))
        offer = repo.create_rental_offer(RentalOffer(
            id=301, floor_plan=plan, basis=PricingBasis.PER_PERSON,
            qualifier=PriceQualifier.UNKNOWN, status=PriceStatus.UNAVAILABLE,
            evidence=price_proof,
            active=True, approved_by="Fixture reviewer", approved_at=now))
        self.assertEqual(offer.id, 301)

        real = create_app({"TESTING": True, "DATABASE": self.database, "DEMO_MODE": False})
        before = sha256(self.database.read_bytes()).digest()
        response = real.test_client().post("/api/recommendations", json=self.payload)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_json()
        groups = {group["name"]: group["results"] for group in body["categories"]}
        self.assertEqual(len(groups["Contact Needed"]), 1)
        self.assertEqual([[item["name"] for item in group["results"]]
                          for group in body["categories"]], [[], [], [], ["Synthetic API listing"]])
        item = groups["Contact Needed"][0]
        self.assertEqual(item["base_label"], "Contact Needed")
        self.assertEqual(item["total_label"], "Total cost: Contact Needed")
        self.assertTrue(item["financial_issues"])
        self.assertIn("Current price could not be verified.", item["financial_reasons"])
        self.assertFalse(item["fictional"])
        self.assertEqual(before, sha256(self.database.read_bytes()).digest())
        self.assertNotIn("Apartment", response.get_data(as_text=True))

        # A verified base does not establish a total when the fee review is unknown.
        # This changes only the disposable fixture, never the persistent database.
        terms = dict(advertised_cents=110000, basis=PricingBasis.PER_PERSON,
                     qualifier=PriceQualifier.FIXED, lease_context="Synthetic 12-month term")
        fixed_proof = repo.record_field_evidence(FieldEvidence(
            source=source, subject_kind="rental_offer", subject_key="301", field_name="price_terms",
            supporting_text="Synthetic fixed base; mandatory fees have not been reviewed",
            verified_by="Fixture reviewer", verified_at=now,
            financial_fingerprint=price_fingerprint(**terms)))
        repo.update_rental_offer(replace(offer, status=PriceStatus.FIXED,
                                        evidence=fixed_proof, **terms))
        before = sha256(self.database.read_bytes()).digest()
        response = real.test_client().post("/api/recommendations", json=self.payload)
        self.assertEqual(response.status_code, 200)
        groups = response.get_json()["categories"]
        self.assertTrue(all(not group["results"] for group in groups[:3]))
        self.assertEqual(groups[3]["name"], "Contact Needed")
        item, = groups[3]["results"]
        self.assertEqual(item["verified_base_cents"], 110000)
        self.assertNotEqual(item["base_label"], "Contact Needed")
        self.assertIn("1,100.00", item["base_label"])
        self.assertIsNone(item["individual_total_cents"])
        self.assertEqual(item["total_label"], "Total cost: Contact Needed")
        self.assertTrue(item["financial_issues"])
        self.assertEqual(before, sha256(self.database.read_bytes()).digest())


if __name__ == "__main__":
    unittest.main()
