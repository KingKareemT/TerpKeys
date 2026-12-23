from pathlib import Path
import unittest
from unittest.mock import patch

from terpkeys.app import create_app
from terpkeys.services.preferences import AMENITY_CODES, BUDGETS_CENTS, StudentPreferences


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src/terpkeys/static"
TEMPLATES = ROOT / "src/terpkeys/templates"


class FrontendTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True})
        self.client = self.app.test_client()

    def test_home_uses_approved_umd_design_and_no_unimplemented_promises(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for phrase in ("Find a place that", "Find my apartment", "How it works",
                       "No account needed", "not affiliated with or endorsed by the University of Maryland"):
            self.assertIn(phrase, html)
        for phrase in ("Design directions", "View design", "Contact property", "Compare apartments"):
            self.assertNotIn(phrase, html)
        self.assertIn("static/site.css", html)
        self.assertIn("static/questionnaire.js", html)
        self.assertIn("static/building.svg", html)

    def test_real_demo_disclosures_on_both_pages_without_database_access(self):
        for path in ("/", "/find"):
            with self.subTest(path=path):
                html = self.client.get(path).get_data(as_text=True)
                self.assertIn("REAL DATA MODE", html)
                self.assertIn("not affiliated with or endorsed", html)
        demo = create_app({"TESTING": True, "DEMO_MODE": True}).test_client()
        for path in ("/", "/find"):
            self.assertIn("FICTIONAL DEMONSTRATION MODE", demo.get(path).get_data(as_text=True))

    def test_assets_are_local_and_served(self):
        expected = {"site.css": "text/css", "questionnaire.js": "application/javascript",
                    "results.js": "application/javascript", "listing.js": "application/javascript",
                    "building.svg": "image/svg+xml"}
        for name, content_type in expected.items():
            with self.subTest(asset=name):
                response = self.client.get(f"/static/{name}")
                self.assertEqual(response.status_code, 200)
                self.assertIn(content_type, response.content_type)
                self.assertEqual(response.data, (ASSETS / name).read_bytes())
                self.assertNotIn(b"https://", response.data)
                response.close()

    def test_template_packaging_configuration_includes_frontend_resources(self):
        content = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        for entry in ("templates/*.html", "static/*.css", "static/*.js", "static/*.svg"):
            self.assertIn(entry, content)
        for name in ("base.html", "home.html", "questionnaire.html"):
            self.assertTrue((TEMPLATES / name).is_file())

    def test_questionnaire_has_five_one_screen_steps_and_authoritative_options(self):
        response = self.client.get("/find")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertEqual(html.count('class="question-step"'), 5)
        self.assertIn("individual monthly maximum", html)
        self.assertIn("mandatory monthly charges", html)
        for budget in BUDGETS_CENTS:
            self.assertIn(f'value="{budget}"', html)
        for amenity in AMENITY_CODES:
            self.assertIn(f'value="{amenity}"', html)
        self.assertIn('name="distance_miles" value=""', html)
        self.assertIn('name="bedrooms" value=""', html)
        self.assertIn('name="bathrooms" value=""', html)
        self.assertNotIn('value="99"', html)
        self.assertNotIn('value="0"', html)
        self.assertEqual(html.count('name="amenities"'), 6)
        self.assertIn("mandatory_amenities", html)

    def test_questionnaire_validates_against_actual_student_preferences(self):
        payload = dict(budget_cents="120000", distance_miles="1", bedrooms="2", bathrooms="2",
                       amenities=["gym", "study_rooms"], mandatory_amenities=["gym"],
                       distance_required="on", bedrooms_required="on")
        response = self.client.post("/find", data=payload)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["Location"], "/find?submitted=1")
        confirmed = StudentPreferences(budget_cents=120000, distance_miles=1, bedrooms=2,
                                       bathrooms=2, amenities={"gym", "study_rooms"},
                                       mandatory_amenities={"gym"}, distance_required=True,
                                       bedrooms_required=True)
        self.assertEqual(confirmed.budget_cents, 120000)
        page = self.client.get(response.headers["Location"])
        self.assertIn(b"No housing results have been generated", page.data)
        self.assertEqual(self.client.get(response.headers["Location"]).status_code, 200)

    def test_no_preference_is_null_and_all_valid_budgets_and_amenities_are_accepted(self):
        for budget in sorted(BUDGETS_CENTS):
            payload = {"budget_cents": str(budget)}
            for amenity in sorted(AMENITY_CODES):
                payload.setdefault("amenities", []).append(amenity)
                if amenity == "gym":
                    payload.setdefault("mandatory_amenities", []).append(amenity)
            with self.subTest(budget=budget):
                response = self.client.post("/find", data=payload)
                self.assertEqual(response.status_code, 303)

    def test_invalid_and_inconsistent_preferences_return_safe_validation_page(self):
        invalid = [
            {}, {"budget_cents": "120000.0"}, {"budget_cents": "0"},
            {"budget_cents": "120000", "distance_miles": "99"},
            {"budget_cents": "120000", "bedrooms": "0"},
            {"budget_cents": "120000", "amenities": "not_an_amenity"},
            {"budget_cents": "120000", "amenities": ["gym", "gym"]},
            {"budget_cents": "120000", "mandatory_amenities": "gym"},
            {"budget_cents": "120000", "distance_required": "on"},
            {"budget_cents": "120000", "bedrooms_required": "on"},
            {"budget_cents": "120000", "bathrooms_required": "on"},
        ]
        for payload in invalid:
            with self.subTest(payload=payload):
                response = self.client.post("/find", data=payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn(b"Check your answers", response.data)
                self.assertNotIn(b"Traceback", response.data)

    def test_unselected_must_have_rejected_and_unselected_ui_controlled(self):
        response = self.client.post("/find", data={"budget_cents": "120000",
                                                   "mandatory_amenities": "gym"})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"mandatory_amenities must be selected amenities", response.data)
        script = (ASSETS / "questionnaire.js").read_text(encoding="utf-8")
        self.assertIn("syncMustHaves", script)
        self.assertIn("input.checked = false", script)

    def test_safe_output_and_no_housing_or_recommendation_fallback(self):
        malicious = '<img src=x onerror=alert(1)>'
        response = self.client.get("/", headers={"X-Injected-Test": malicious})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(malicious.encode(), response.data)
        self.assertNotIn(b"Apartment A", response.data)
        self.assertNotIn(b"Apartment A", self.client.get("/find").data)
        self.assertEqual(self.client.post("/api/recommendations", data={}).status_code, 415)

    def test_questionnaire_submission_does_not_query_database_or_external_services(self):
        payload = {"budget_cents": "120000", "distance_miles": "", "bedrooms": "", "bathrooms": ""}
        with (patch("socket.socket", side_effect=AssertionError("network")),
              patch("socket.getaddrinfo", side_effect=AssertionError("DNS")),
              patch("subprocess.Popen", side_effect=AssertionError("process"))):
            response = self.client.post("/find", data=payload)
        self.assertEqual(response.status_code, 303)

    def test_css_and_script_cover_keyboard_focus_motion_and_small_viewport(self):
        css = (ASSETS / "site.css").read_text(encoding="utf-8")
        script = (ASSETS / "questionnaire.js").read_text(encoding="utf-8")
        self.assertIn("focus-visible", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("680px", css)
        self.assertIn("legend').focus()", script)
        self.assertIn("textContent", script)
        self.assertIn("sessionStorage", script)


if __name__ == "__main__":
    unittest.main()
