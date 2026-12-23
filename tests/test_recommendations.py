from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import nextafter, inf
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terpkeys.database.connection import connect
from terpkeys.database.repository import CommunityDetails, FloorPlanDetails, HousingRepository, OfferDetails
from terpkeys.database.seed import seed_database
from terpkeys.domain.housing import (
    Amenity, AmenityObservation, Community, FeesReview, FieldEvidence, FloorPlan, Presence,
    PriceQualifier, PriceStatus, PricingBasis, RentalOffer, SourcePage, price_fingerprint,
)
from terpkeys.services.affordability import BudgetAssessment, fee_review_fingerprint
from terpkeys.services.preferences import StudentPreferences
from terpkeys.services.recommendations import Category, Match, recommend


NOW = datetime(2026, 11, 26, tzinfo=UTC)
POLICY = dict(as_of=NOW, price_max_age=timedelta(days=1), fee_max_age=timedelta(days=2),
              review_max_age=timedelta(days=3))
APPROVED = dict(active=True, approved_by="Owner", approved_at=NOW)


def candidate(key=1, *, beds=2, halves=4, miles=1, cents=120000, complete=True,
              basis=PricingBasis.PER_BEDROOM, status=PriceStatus.FIXED, price_age=0,
              layout_field="layout", shared=(), local=(), fee_factory=None,
              provenance="Reviewed straight-line measurement from McKeldin Library"):
    root = Community(id=key, name=f"Property {key}", is_demo=False, distance_miles=miles,
                     geographic_provenance=provenance,
                     official_origin="https://fixture.invalid", evidence_id=1, **APPROVED)
    floor = FloorPlan(id=key, community=root, name="Plan", bedrooms=beds,
                      bathroom_half_units=halves, evidence_id=2, **APPROVED)
    source = SourcePage(id=1, community=root, url=root.official_origin,
                        checked_at=NOW - timedelta(days=5), checked_by="Reviewer")

    def evidence(identifier, kind, field, subject=None, fingerprint=None, age=0):
        return FieldEvidence(id=identifier, source=source, subject_kind=kind, subject_key=str(
            key if subject is None else subject), field_name=field, supporting_text="Synthetic fixture",
            verified_by="Reviewer", verified_at=NOW - timedelta(days=age), financial_fingerprint=fingerprint)

    identity = evidence(1, "community", "identity")
    layout = evidence(2, "floor_plan", layout_field)
    qualifier = {PriceStatus.FIXED: PriceQualifier.FIXED, PriceStatus.STALE: PriceQualifier.FIXED,
                 PriceStatus.STARTING: PriceQualifier.STARTING}.get(status, PriceQualifier.UNKNOWN)
    terms = dict(advertised_cents=cents, basis=basis, qualifier=qualifier, lease_context="12 months")
    price = evidence(3, "rental_offer", "price_terms", fingerprint=price_fingerprint(**terms), age=price_age)
    offer = RentalOffer(id=key, floor_plan=floor, status=status, evidence=price, **terms, **APPROVED)
    fees = () if fee_factory is None else fee_factory(floor, evidence)
    detail = OfferDetails(offer, fees)
    if complete:
        review = evidence(4, "rental_offer", "mandatory_fee_review", fingerprint=fee_review_fingerprint(detail))
        detail = replace(detail, offer=replace(offer, fees_review=FeesReview.COMPLETE, mandatory_fee_review=review))

    def observations(owner, items, kind):
        result = []
        for i, (code, presence, quality) in enumerate(items, 10):
            proof = evidence(i, kind, "presence", f"{key}:{i}")
            result.append(AmenityObservation(owner=owner, amenity=Amenity(id=i, code=code, label=code),
                          presence=presence, evidence=None if quality == "missing" else proof,
                          **(APPROVED if quality != "draft" else {"active": True})))
        return tuple(result)

    plan = FloorPlanDetails(floor, observations(floor, local, "floor_plan_amenity"), (),
                            (detail,), (source,), (layout, price))
    return CommunityDetails(root, observations(root, shared, "community_amenity"), (), (plan,),
                            (source,), (identity, layout, price))


def groups(*candidates, demo=False, **answers):
    return recommend(candidates, StudentPreferences(budget_cents=120000, **answers), demo=demo, **POLICY)


def ids(group):
    return [row.details.offer.id for row in group]


class RecommendationsTests(unittest.TestCase):
    def test_duplicate_candidates_rejected_before_classification(self):
        c = candidate()
        p = c.floor_plans[0]
        cheap = p.offers[0]
        expensive = candidate(cents=130000).floor_plans[0].offers[0]
        for offers in [(cheap, cheap), (cheap, expensive), (expensive, cheap)]:
            with self.assertRaisesRegex(ValueError, "Duplicate recommendation offer"):
                groups(replace(c, floor_plans=(replace(p, offers=offers),)))
        with self.assertRaisesRegex(ValueError, "Duplicate recommendation community"):
            groups(c, replace(c, floor_plans=()))
        with self.assertRaisesRegex(ValueError, "Duplicate recommendation floor plan"):
            groups(replace(c, floor_plans=(p, p)))
        with self.assertRaises(ValueError):
            groups(replace(c, floor_plans=iter((p, p))))

    def test_geography_boundaries_and_provenance(self):
        for miles in (inf, float("nan"), True):
            self.assertFalse(any(groups(candidate(miles=miles), distance_miles=1, distance_required=True).values()))
        with self.assertRaises(ValueError):
            candidate(miles=-.1)
        with self.assertRaises(ValueError):
            candidate(provenance=" ")
        for note in ("Unknown", "Walking time from McKeldin Library"):
            result = groups(candidate(provenance=note), distance_miles=1)[Category.ALTERNATIVE][0]
            self.assertIsNone(result.distance_disclosure)
            self.assertEqual(result.preferences[0].match, Match.UNKNOWN)

    def test_scoped_explanations_order_and_combined_constraints(self):
        yes = ("gym", Presence.PRESENT, "ok")
        rows = (("furnished", Presence.PRESENT, "ok"), ("pool", Presence.PRESENT, "ok"))
        prefs = dict(bedrooms=2, bedrooms_required=True, bathrooms=2, bathrooms_required=True,
                     distance_miles=1, distance_required=True, amenities={"pool", "furnished", "gym"},
                     mandatory_amenities={"gym", "furnished"})
        a = groups(candidate(shared=(yes,), local=rows), **prefs)[Category.BEST][0]
        b = groups(candidate(shared=(yes,), local=rows[::-1]), **prefs)[Category.BEST][0]
        self.assertEqual(a.reasons, b.reasons)
        self.assertIn("Gym (community): present.", a.reasons)
        self.assertIn("Furnished (floor plan): present.", a.reasons)
        self.assertFalse(any(groups(candidate(shared=(yes, *rows)), **prefs).values()))
        self.assertFalse(any(groups(candidate(shared=(yes,), local=rows, halves=3, complete=False), **prefs).values()))
        c = candidate(shared=(yes,), local=(("gym", Presence.ABSENT, "ok"),))
        plan = c.floor_plans[0]
        inactive = replace(plan.amenities[0], active=False)
        plan = replace(plan, amenities=(inactive,))
        self.assertTrue(groups(replace(c, floor_plans=(plan,)), amenities={"gym"})[Category.BEST])
        with self.assertRaises(ValueError):
            replace(inactive, evidence=replace(inactive.evidence, subject_key="99:99"))

    def test_empty_and_ineligible_hierarchies(self):
        c = candidate()
        p = c.floor_plans[0]
        o = p.offers[0]
        for row in [replace(c, community=replace(c.community, active=False)),
                    replace(c, community=replace(c.community, approved_at=None, approved_by=None)),
                    replace(c, evidence=()), replace(c, floor_plans=(replace(p, evidence=()),))]:
            self.assertFalse(any(groups(row).values()))
        for change in [dict(active=False), dict(id=2), dict(approved_by=None, approved_at=None)]:
            bad_plan = replace(p, floor_plan=replace(p.floor_plan, **change))
            self.assertFalse(any(groups(replace(c, floor_plans=(bad_plan,))).values()))
        for offer in (replace(o.offer, active=False), replace(o.offer, approved_at=None, approved_by=None),
                      replace(o.offer, floor_plan=replace(p.floor_plan, id=99))):
            bad_plan = replace(p, offers=(replace(o, offer=offer),))
            self.assertFalse(any(groups(replace(c, floor_plans=(bad_plan,))).values()))
        self.assertFalse(any(groups().values()))
        self.assertFalse(any(groups(c, demo=True).values()))

    def test_strict_distance_layout_and_evidence(self):
        for miles in [0.9, 1, nextafter(1, inf), None]:
            rows = groups(candidate(miles=miles), distance_miles=1, distance_required=True)
            self.assertEqual(bool(rows[Category.BEST]), miles in (0.9, 1))
            self.assertFalse(any(rows[g] for g in rows if g != Category.BEST))
        for beds, halves, expected in [(2, 4, True), (3, 4, False), (2, 3, False),
                                      (None, 4, False), (2, None, False)]:
            rows = groups(candidate(beds=beds, halves=halves), bedrooms=2, bedrooms_required=True,
                          bathrooms=2, bathrooms_required=True)
            self.assertEqual(bool(any(rows.values())), expected)
        self.assertFalse(any(groups(candidate(layout_field="name"), bedrooms=2, bedrooms_required=True).values()))

    def test_scoped_amenities_and_strict_controls(self):
        yes = ("gym", Presence.PRESENT, "ok")
        no = ("gym", Presence.ABSENT, "ok")
        cases = [((yes,), (), Match.MATCH), ((), (no,), Match.DEVIATION),
                 ((), (), Match.UNKNOWN), ((yes,), (no,), Match.UNKNOWN),
                 ((), (("gym", Presence.PRESENT, "draft"),), Match.UNKNOWN),
                 ((), (("gym", Presence.PRESENT, "missing"),), Match.UNKNOWN),
                 ((), (("gym", Presence.UNKNOWN, "ok"),), Match.UNKNOWN)]
        for shared, local, expected in cases:
            c = candidate(shared=shared, local=local)
            rows = groups(c, amenities={"gym"})
            row, = rows[Category.BEST] or rows[Category.ALTERNATIVE]
            self.assertEqual(row.preferences[0].match, expected)
            strict = groups(c, amenities={"gym"}, mandatory_amenities={"gym"})
            self.assertEqual(bool(any(strict.values())), expected is Match.MATCH)
        c = candidate(local=(yes, ("parking", Presence.PRESENT, "ok")))
        self.assertTrue(groups(c, amenities={"gym", "parking"},
                               mandatory_amenities={"gym", "parking"})[Category.BEST])
        c = candidate(shared=(("in_unit_laundry", Presence.PRESENT, "ok"),))
        self.assertFalse(any(groups(c, amenities={"in_unit_laundry"},
                                    mandatory_amenities={"in_unit_laundry"}).values()))

    def test_flexible_details_and_explanations(self):
        c = candidate(beds=None, halves=3, miles=1.4, local=(("pool", Presence.ABSENT, "ok"),))
        self.assertTrue(groups(c)[Category.BEST])
        row, = groups(c, bedrooms=2, bathrooms=2, distance_miles=1,
                      amenities={"pool", "gym"})[Category.ALTERNATIVE]
        self.assertEqual([v.field for v in row.preferences],
                         ["distance", "bedrooms", "bathroom_half_units", "gym", "pool"])
        self.assertEqual([v.match for v in row.preferences],
                         [Match.DEVIATION, Match.UNKNOWN, Match.DEVIATION, Match.UNKNOWN, Match.DEVIATION])
        self.assertEqual(row.preferences[2].difference, 1)
        self.assertIn("0.4 miles beyond your preferred distance.", row.reasons)
        self.assertIn("1.5 bathrooms, 0.5 fewer than your requested 2.", row.reasons)
        self.assertIn("Gym: unconfirmed.", row.reasons)
        self.assertIn("Pool (floor plan): absent.", row.reasons)
        self.assertEqual(row.distance_disclosure, "Approximate straight-line distance from McKeldin Library.")
        self.assertIn(row.financial.reasons[0], row.reasons)

    def test_matching_layout_and_distance_explanations_are_clear_and_grammatical(self):
        row, = groups(candidate(miles=1), bedrooms=2, bathrooms=2,
                      distance_miles=1)[Category.BEST]
        self.assertIn("Within your preferred distance (1 mile).", row.reasons)
        self.assertIn("Matches your requested layout: 2 bedrooms.", row.reasons)
        self.assertIn("Matches your requested layout: 2 bathrooms.", row.reasons)
        farther, = groups(candidate(miles=2), distance_miles=1)[Category.ALTERNATIVE]
        self.assertIn("1 mile beyond your preferred distance.", farther.reasons)

    def test_group_order_and_financial_bounds(self):
        cases = [candidate(1), candidate(2, beds=3), candidate(3, basis=PricingBasis.WHOLE_UNIT, cents=250000),
                 candidate(4, complete=False), candidate(5, status=PriceStatus.STARTING, cents=100),
                 candidate(6, cents=120001), candidate(7, cents=120001, complete=False),
                 candidate(8, basis=PricingBasis.WHOLE_UNIT, complete=False)]
        rows = groups(*reversed(cases), bedrooms=2)
        self.assertEqual(list(rows), [Category.BEST, Category.ALTERNATIVE, Category.WHOLE, Category.CONTACT])
        self.assertEqual([ids(v) for v in rows.values()], [[1], [2], [3], [4, 5, 8]])
        verified, starting, _ = rows[Category.CONTACT]
        self.assertTrue(verified.financial.base_confirmed)
        self.assertEqual(verified.financial.total_label, "Contact Needed")
        self.assertEqual(starting.financial.base_label, "Contact Needed")
        self.assertIsNone(rows[Category.WHOLE][0].financial.individual_total_cents)

    def test_only_unconfirmed_prices(self):
        for status, cents in [(PriceStatus.STALE, 130000), (PriceStatus.UNAVAILABLE, None),
                              (PriceStatus.CONFLICTING, None), (PriceStatus.UNPUBLISHED, None)]:
            rows = groups(candidate(status=status, cents=cents))
            self.assertEqual([ids(v) for v in rows.values()], [[], [], [], [1]])
            self.assertEqual(rows[Category.CONTACT][0].financial.base_label, "Contact Needed")
        self.assertTrue(groups(candidate(price_age=2))[Category.CONTACT])

    def test_fees_from_offer_aggregate_alone(self):
        from terpkeys.domain.housing import (FeeItem, FeeScope, Frequency, Payer, Inclusion,
                                             Applicability, MandatoryStatus, fee_terms_fingerprint)

        def fees(plan, evidence):
            terms = dict(owner=plan, name="Bedroom fee", amount_cents=5000, scope=FeeScope.PER_BEDROOM,
                         frequency=Frequency.MONTHLY, payer=Payer.LEASEHOLDER, inclusion=Inclusion.ADDITIONAL,
                         applicability=Applicability.APPLICABLE, mandatory=MandatoryStatus.MANDATORY,
                         quantity=None, share_numerator=None, share_denominator=None)
            proof = evidence(7, "fee_item", "fee_terms", "6", fee_terms_fingerprint(**terms))
            return (FeeItem(id=6, evidence=proof, **terms, **APPROVED),)

        c = candidate(cents=115000, fee_factory=fees)
        p = c.floor_plans[0]
        c = replace(c, floor_plans=(replace(p, common_fees=p.offers[0].applicable_fees),))
        self.assertEqual(groups(c)[Category.BEST][0].financial.individual_total_cents, 120000)
        self.assertFalse(any(groups(candidate(cents=115001, fee_factory=fees, complete=False)).values()))

        def two_fees(plan, evidence):
            first, = fees(plan, evidence)
            proof = replace(first.evidence, id=8, subject_key="7")
            return first, replace(first, id=7, evidence=proof)

        c = candidate(cents=110000, fee_factory=two_fees)
        p, = c.floor_plans
        detail, = p.offers
        reversed_fees = replace(detail, applicable_fees=detail.applicable_fees[::-1])
        reordered = replace(c, floor_plans=(replace(p, offers=(reversed_fees,)),))
        for root in (c, reordered):
            best, = groups(root)[Category.BEST]
            self.assertEqual(best.financial.individual_total_cents, 120000)

    def test_ranking_is_lexicographic_and_input_independent(self):
        candidates = [candidate(9, cents=119999, miles=.5), candidate(4, cents=119999, miles=.9),
                      candidate(8, cents=119998), candidate(2, beds=4, cents=99999),
                      candidate(5, beds=3), candidate(6, beds=3), candidate(1, beds=None, cents=1),
                      candidate(3, beds=3, miles=1.1, cents=1)]
        answers = dict(bedrooms=2, distance_miles=1)
        rows = groups(*candidates, **answers)
        self.assertEqual(rows, groups(*reversed(candidates), **answers))
        self.assertEqual(ids(rows[Category.BEST]), [8, 9, 4])
        self.assertEqual(ids(rows[Category.ALTERNATIVE]), [5, 6, 2, 1, 3])
        self.assertEqual(ids(groups(*candidates[:2])[Category.BEST]), [4, 9])

    def test_amenity_layout_distance_and_cost_tiebreaks(self):
        present = ("gym", Presence.PRESENT, "ok")
        absent = ("pool", Presence.ABSENT, "ok")
        rows = groups(candidate(3, local=(present, absent)), candidate(2, local=(present,)),
                      candidate(1), amenities={"gym", "pool"})
        self.assertEqual(ids(rows[Category.ALTERNATIVE]), [3, 2, 1])
        rows = groups(candidate(1, halves=None), candidate(2, halves=2),
                      candidate(3, halves=3), bathrooms=2)
        self.assertEqual(ids(rows[Category.ALTERNATIVE]), [3, 2, 1])
        rows = groups(candidate(1, beds=4, halves=3), candidate(2, beds=3, halves=2),
                      bedrooms=2, bathrooms=2)
        self.assertEqual(ids(rows[Category.ALTERNATIVE]), [2, 1])
        rows = groups(candidate(1, miles=None), candidate(2, miles=2, cents=100),
                      candidate(3, miles=1.2), candidate(4, miles=1.2, cents=110000), distance_miles=1)
        self.assertEqual(ids(rows[Category.ALTERNATIVE]), [4, 3, 2, 1])

    def test_exploration_and_contact_use_nonfinancial_order(self):
        for basis, complete, category in [(PricingBasis.WHOLE_UNIT, True, Category.WHOLE),
                                          (PricingBasis.PER_PERSON, False, Category.CONTACT)]:
            options = dict(basis=basis, complete=complete)
            rows = groups(candidate(3, beds=3, cents=100, **options),
                          candidate(2, cents=1000, **options),
                          candidate(1, cents=100000, **options), bedrooms=2)
            self.assertEqual(ids(rows[category]), [1, 2, 3])

    def test_demo_regression_from_canonical_source(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.sqlite3"
            seed_database(path, Path(__file__).resolve().parents[1] / "legacy/terminal/apartments.txt")
            with closing(connect(path)) as conn:
                repo = HousingRepository(conn)
                candidates = [repo.get_community_details(repo.get_rental_offer_by_legacy_id(
                    f"R{i:02}").floor_plan.community.id) for i in range(1, 9)]
        prefs = dict(distance_miles=1, bedrooms=2, bathrooms=2)
        self.assertFalse(any(groups(*candidates, **prefs).values()))
        result = groups(*candidates, demo=True, **prefs)
        names = [[row.details.offer.floor_plan.community.name for row in group] for group in result.values()]
        self.assertEqual(names[0], ["Apartment B"])
        self.assertEqual(set(names[1]), {"Apartment A", "Apartment C", "Apartment D", "Apartment G"})
        # Both have two deviating categories. H matches the requested bedroom count.
        self.assertEqual(names[2], ["Apartment H", "Apartment F"])
        self.assertFalse(names[3])
        self.assertTrue(all(c.floor_plans[0].offers[0].offer.fees_review is FeesReview.UNKNOWN for c in candidates))
        for group in result.values():
            for row in group:
                self.assertTrue(row.fictional)
                self.assertEqual(row.financial.budget, BudgetAssessment.DEMO)
                self.assertEqual(row.financial.total_label, "Contact Needed")
                self.assertEqual(row.distance_disclosure, "Fictional sample distance.")
        with_pool = groups(candidates[1], demo=True, amenities={"pool"}, mandatory_amenities={"pool"})
        self.assertTrue(with_pool[Category.DEMO_EXACT])
