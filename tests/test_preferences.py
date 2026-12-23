from dataclasses import FrozenInstanceError
import unittest
from decimal import Decimal

from terpkeys.database.seed import AMENITIES
from terpkeys.services.preferences import AMENITY_CODES, StudentPreferences


class PreferencesTests(unittest.TestCase):
    def test_preference_collections_and_numeric_types(self):
        for field, value in [("amenities", {"gym": True}), ("mandatory_amenities", "gym"),
                             ("amenities", iter(["gym"])), ("distance_miles", Decimal("1")),
                             ("bathrooms", float("nan")), ("budget_cents", Decimal("120000")),
                             ("distance_required", 1), ("bedrooms_required", "true")]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                StudentPreferences(**({"budget_cents": 120000} | {field: value}))
        answers = StudentPreferences(budget_cents=120000)
        self.assertFalse(hasattr(answers, "__dict__"))

    def test_all_budgets_and_defaults(self):
        for cents in (90000, 120000, 150000, 180000, 230000):
            answers = StudentPreferences(budget_cents=cents)
            self.assertEqual(answers.budget_cents, cents)
            self.assertIsNone(answers.bathroom_half_units)
            self.assertIsNone(answers.distance_miles)
            self.assertIsNone(answers.bedrooms)
            self.assertFalse(answers.distance_required or answers.bedrooms_required or answers.bathrooms_required)
            self.assertFalse(answers.mandatory_amenities)

    def test_choices_and_individual_must_haves(self):
        self.assertEqual(AMENITY_CODES, set(AMENITIES))
        selected = list(AMENITIES)
        for miles in (0.5, 1, 2):
            for count in (1, 2, 3, 4):
                answers = StudentPreferences(
                    budget_cents=90000, distance_miles=miles, bedrooms=count, bathrooms=count,
                    bedrooms_required=True, bathrooms_required=True, distance_required=True,
                    amenities=selected, mandatory_amenities={"gym"},
                )
                self.assertEqual(answers.bathroom_half_units, 2 * count)
                self.assertEqual(answers.mandatory_amenities, {"gym"})
        selected.clear()
        self.assertEqual(answers.amenities, AMENITY_CODES)
        with self.assertRaises(FrozenInstanceError):
            answers.budget_cents = 100

    def test_invalid_answers(self):
        invalid = {
            "budget_cents": [None, True, 900, -90000, 120000.0, "120000"],
            "distance_miles": [True, 0, -1, "1", 1.5, float("nan"), float("inf")],
            "bedrooms": [True, 0, 5, "2", 2.0], "bathrooms": [False, 0, 1.5, 5],
            "distance_required": [True, 0], "bedrooms_required": [True], "bathrooms_required": [True],
            "amenities": [None, "gym", ["other"], ["gym", "gym"], [[]]],
            "mandatory_amenities": [{"pool"}, {"other"}],
        }
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                    StudentPreferences(**({"budget_cents": 120000} | {field: value}))
