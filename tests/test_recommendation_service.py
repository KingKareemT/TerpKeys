from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
import json
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from terpkeys.app import create_app
from terpkeys.database.connection import connect
from terpkeys.database.migrations import initialize
from terpkeys.database.repository import HousingRepository
from terpkeys.database.seed import seed_database
from terpkeys.domain.housing import (
    Amenity, AmenityObservation, Applicability, Community, ContactStatus, FeeItem, FeeScope, FeesReview,
    FieldEvidence, FloorPlan, Frequency, Inclusion, MandatoryStatus, Payer, Presence,
    PriceQualifier, PriceStatus, PricingBasis, RentalOffer, SourcePage,
    fee_terms_fingerprint, price_fingerprint,
)
from terpkeys.services.affordability import BudgetAssessment, fee_review_fingerprint
from terpkeys.services.preferences import StudentPreferences
from terpkeys.services.recommendation_service import get_recommendations
from terpkeys.services.recommendations import Category


NOW = datetime(2026, 11, 26, tzinfo=UTC)
DAY = timedelta(days=1)
POLICY = dict(as_of=NOW, price_max_age=DAY, fee_max_age=DAY, review_max_age=DAY)
APPROVED = dict(active=True, approved_by="Fixture reviewer", approved_at=NOW)
DEFAULT = StudentPreferences(budget_cents=120000)
SOURCE = Path(__file__).resolve().parents[1] / "legacy/terminal/apartments.txt"


class ServiceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "integration.sqlite3"
        initialize(self.path)
        self.connection = connect(self.path)
        self.addCleanup(self.connection.close)
        self.repo = HousingRepository(self.connection)

    def results(self, preferences=DEFAULT, **options):
        return get_recommendations(self.repo, preferences, **(POLICY | options))

    def evidence(self, kind, key, field, fingerprint=None, when=NOW):
        return self.repo.record_field_evidence(FieldEvidence(
            source=self.source, subject_kind=kind, subject_key=str(key), field_name=field,
            supporting_text="Synthetic integration fixture", verified_by="Reviewer",
            verified_at=when, financial_fingerprint=fingerprint,
        ))

    def community(self, key=101, origin="https://fixture.invalid"):
        draft = self.repo.create_community(Community(
            id=key, slug=f"fixture-{key}", name="Synthetic community", is_demo=False,
            official_origin=origin, distance_miles=.5,
            geographic_provenance="Synthetic straight-line measurement from McKeldin Library",
        ))
        self.source = self.repo.record_source_page(SourcePage(
            community=draft, url=draft.official_origin, checked_by="Reviewer", checked_at=NOW-10*DAY,
        ))
        proof = self.evidence("community", key, "identity")
        return self.repo.update_community(replace(draft, evidence_id=proof.id, **APPROVED))

    def plan(self, root, key=201, beds=2):
        proof = self.evidence("floor_plan", key, "layout")
        return self.repo.create_floor_plan(FloorPlan(
            id=key, community=root, name=f"Plan {key}", bedrooms=beds, bathroom_half_units=4,
            evidence_id=proof.id, **APPROVED,
        ))

    def offer(self, plan, key=301, cents=100000, basis=PricingBasis.PER_PERSON,
              status=PriceStatus.FIXED, when=NOW):
        qualifier = PriceQualifier.STARTING if status is PriceStatus.STARTING else PriceQualifier.FIXED
        terms = dict(advertised_cents=cents, basis=basis, qualifier=qualifier, lease_context="12 months")
        proof = self.evidence("rental_offer", key, "price_terms", price_fingerprint(**terms), when)
        return self.repo.create_rental_offer(RentalOffer(
            id=key, floor_plan=plan, status=status, evidence=proof, **terms, **APPROVED,
        ))

    def review(self, offer, when=NOW):
        aggregate = next(row for row in self.repo.get_floor_plan_details(offer.floor_plan.id).offers
                         if row.offer.id == offer.id)
        proof = self.evidence("rental_offer", offer.id, "mandatory_fee_review",
                              fee_review_fingerprint(aggregate), when)
        return self.repo.update_rental_offer(replace(aggregate.offer, mandatory_fee_review=proof,
                                                     fees_review=FeesReview.COMPLETE))

    def fee(self, owner, key, amount, *, unknown=False, update=False):
        terms = dict(owner=owner, name=f"Fee {key}", amount_cents=amount, frequency=Frequency.MONTHLY,
                     scope=FeeScope.PER_PERSON, mandatory=MandatoryStatus.MANDATORY,
                     inclusion=Inclusion.ADDITIONAL, payer=Payer.LEASEHOLDER,
                     applicability=Applicability.UNKNOWN if unknown else Applicability.APPLICABLE,
                     quantity=None if unknown else 1, share_numerator=None, share_denominator=None)
        proof = self.evidence("fee_item", key, "fee_terms", fee_terms_fingerprint(**terms))
        fee = FeeItem(id=key, evidence=proof, **terms, **APPROVED)
        return self.repo.update_fee_item(fee) if update else self.repo.create_fee_item(fee)

    def detail_response(self, offer_id, **options):
        app = create_app({"TESTING": True, "DATABASE": self.path, **options})
        with patch("terpkeys.routes.listings.datetime") as clock:
            clock.now.return_value = NOW
            return app.test_client().get(f"/apartments/{offer_id}")

    def test_details_select_exact_active_offer_without_budget_or_search(self):
        root = self.community()
        floor = self.plan(root)
        other = self.plan(root, 202, beds=3)
        self.offer(floor, 301, 300000, PricingBasis.PER_BEDROOM)
        self.review(self.offer(floor, 302, 420000, PricingBasis.WHOLE_UNIT))
        self.offer(other, 303, 260000)
        before = sha256(self.path.read_bytes()).digest()
        with patch("terpkeys.routes.listings.get_recommendations", side_effect=AssertionError("search")):
            for key, plan_name, price, basis in (
                (301, "Plan 201", "3,000.00", "per bedroom"),
                (302, "Plan 201", "4,200.00", "whole unit"),
                (303, "Plan 202", "2,600.00", "per person"),
            ):
                page = self.detail_response(key)
                self.assertEqual(page.status_code, 200)
                html = page.get_data(as_text=True)
                for expected in (plan_name, price, basis, "Synthetic community", "Property image unavailable"):
                    self.assertIn(expected, html)
                self.assertNotIn("within budget", html)
                self.assertNotIn("building.svg", html)
                if key == 302:
                    self.assertIn("Individual monthly cost is unknown", html)
                else:
                    self.assertIn("Total cost: Contact Needed", html)
        self.assertEqual(before, sha256(self.path.read_bytes()).digest())
        self.assertEqual(self.detail_response(301, DEMO_MODE=True).status_code, 404)
        for bad in ("abc", -1, 2**70):
            self.assertEqual(self.detail_response(bad).status_code, 404)
        self.repo.deactivate_rental_offer(301)
        self.assertEqual(self.detail_response(301).status_code, 404)
        self.repo.deactivate_floor_plan(201)
        self.assertEqual(self.detail_response(302).status_code, 404)
        self.repo.deactivate_community(101)
        self.assertEqual(self.detail_response(303).status_code, 404)

    def test_details_display_fields_with_matching_official_evidence(self):
        root = self.community()
        floor = self.plan(root)
        floor = self.repo.update_floor_plan(replace(floor, bathroom_half_units=3, square_feet=750,
                                                    availability="Join waiting list"))
        self.offer(floor)
        html = self.detail_response(301).get_data(as_text=True)
        self.assertIn("1.5 bathrooms", html)
        self.assertNotIn("750 sq ft", html)
        self.assertNotIn("Join waiting list", html)
        self.evidence("floor_plan", floor.id, "square_feet")
        self.evidence("floor_plan", floor.id, "availability")
        html = self.detail_response(301).get_data(as_text=True)
        self.assertIn("750 sq ft", html)
        self.assertIn("Join waiting list (recorded Nov 26, 2026", html)

    def test_details_unconfirmed_price_states_and_exact_primary_label(self):
        floor = self.plan(self.community())
        for key, status, cents, reason in (
            (301, PriceStatus.STARTING, 95000, "Published starting amount: $950.00"),
            (302, PriceStatus.STALE, 93000, "Previously observed price is stale"),
            (303, PriceStatus.UNPUBLISHED, None, "Price was not published"),
            (304, PriceStatus.CONFLICTING, None, "Official price information conflicts"),
            (305, PriceStatus.UNAVAILABLE, None, "Current price could not be verified"),
        ):
            qualifier = {PriceStatus.STARTING: PriceQualifier.STARTING,
                         PriceStatus.STALE: PriceQualifier.FIXED}.get(status, PriceQualifier.UNKNOWN)
            terms = dict(advertised_cents=cents, basis=PricingBasis.PER_PERSON,
                         qualifier=qualifier, lease_context="12 months")
            proof = self.evidence("rental_offer", key, "price_terms", price_fingerprint(**terms))
            self.repo.create_rental_offer(RentalOffer(id=key, floor_plan=floor, status=status,
                                                      evidence=proof, **terms, **APPROVED))
            with self.subTest(status=status):
                html = self.detail_response(key).get_data(as_text=True)
                self.assertIn('<h2 class="listing-price">Contact Needed</h2>', html)
                self.assertIn(reason, html)
                self.assertIn("Mandatory fees have not been completely reviewed", html)

    def test_details_scope_amenities_and_show_separate_fee_terms(self):
        root = self.community()
        floor = self.plan(root)
        self.offer(floor)
        gym = self.repo.create_amenity(Amenity(code="gym", label="Gym"))
        for owner, kind, state, save in (
            (root, "community_amenity", Presence.PRESENT, self.repo.associate_community_amenity),
            (floor, "floor_plan_amenity", Presence.ABSENT, self.repo.associate_floor_plan_amenity),
        ):
            proof = self.evidence(kind, f"{owner.id}:{gym.id}", "presence")
            save(AmenityObservation(owner=owner, amenity=gym, presence=state, evidence=proof, **APPROVED))
        fee = self.fee(floor, 401, 5000)
        terms = dict(owner=floor, name="Parking permit", amount_cents=12000, frequency=Frequency.ANNUAL,
                     scope=fee.scope, mandatory=MandatoryStatus.OPTIONAL, inclusion=fee.inclusion,
                     payer=fee.payer, applicability=fee.applicability, quantity=1,
                     share_numerator=None, share_denominator=None)
        proof = self.evidence("fee_item", 402, "fee_terms", fee_terms_fingerprint(**terms))
        self.repo.create_fee_item(FeeItem(id=402, evidence=proof, **terms, **APPROVED))
        html = self.detail_response(301).get_data(as_text=True)
        community_html, plan_html = html.split("<h2>Floor-plan amenities</h2>")
        self.assertIn("Gym: present", community_html)
        self.assertIn("Gym: absent", plan_html)
        self.assertIn("Furnishing: unknown", plan_html)
        self.assertIn("Fee 401: $50.00", html)
        self.assertIn("monthly, per person, mandatory", html)
        self.assertIn("Parking permit: $120.00", html)
        self.assertIn("annual, per person, optional", html)

    def test_compare_real_offer_order_basis_evidence_and_snapshot(self):
        root = self.community()
        first = self.plan(root)
        second = self.plan(root, 202, beds=3)
        self.offer(first, 301, status=PriceStatus.STARTING)
        self.offer(first, 302, 210000, PricingBasis.WHOLE_UNIT)
        self.offer(second, 303, status=PriceStatus.STALE)
        app = create_app({"TESTING": True, "DATABASE": self.path})
        gym = self.repo.create_amenity(Amenity(code="gym", label="Gym"))
        for owner, kind, state, save in (
            (root, "community_amenity", Presence.PRESENT, self.repo.associate_community_amenity),
            (first, "floor_plan_amenity", Presence.ABSENT, self.repo.associate_floor_plan_amenity),
        ):
            proof = self.evidence(kind, f"{owner.id}:{gym.id}", "presence")
            save(AmenityObservation(owner=owner, amenity=gym, presence=state, evidence=proof, **APPROVED))
        before = sha256(self.path.read_bytes()).digest()
        with patch("terpkeys.routes.listings.datetime") as clock, patch(
                "terpkeys.routes.listings.get_recommendations", wraps=get_recommendations) as search:
            clock.now.return_value = NOW
            def compare(ids):
                return app.test_client().post("/compare", data={
                    "offer_ids": ids, "preferences": json.dumps({"budget_cents": 120000})})
            response = compare([303, 301, 302])
            self.assertEqual(response.status_code, 200, response.data)
            search.assert_called_once()
            html = response.get_data(as_text=True)
            positions = [html.index(f'data-remove-compare="{key}"') for key in (303, 301, 302)]
            self.assertEqual(positions, sorted(positions))
            for detail in ("Plan 202", "Plan 201", "Starting amount: $1,000.00",
                           "Previously observed price is stale", "Contact Needed",
                           "Individual cost unknown", "Total cost: Contact Needed",
                           "Basis: whole unit", "Price evidence: Nov 26, 2026", "Gym: present", "Gym: absent",
                           "Mandatory fees have not been completely reviewed"):
                self.assertIn(detail, html)
            self.assertEqual(before, sha256(self.path.read_bytes()).digest())
            self.repo.deactivate_rental_offer(301)
            self.assertEqual(compare([301, 302]).status_code, 400)
            self.repo.deactivate_floor_plan(second.id)
            self.assertEqual(compare([303, 302]).status_code, 400)
            third = self.plan(root, 203)
            self.offer(third, 304)
            self.assertEqual(compare([302, 304]).status_code, 200)
            self.repo.deactivate_community(root.id)
            self.assertEqual(compare([302, 304]).status_code, 400)

    def contact_pages(self):
        app = create_app({"TESTING": True, "DATABASE": self.path})
        with patch("terpkeys.routes.listings.datetime") as clock, patch(
                "socket.socket", side_effect=AssertionError("network")), patch(
                "socket.getaddrinfo", side_effect=AssertionError("DNS")):
            clock.now.return_value = NOW
            client = app.test_client()
            detail = client.get("/apartments/301?next=https://redirect.invalid")
            comparison = client.post("/compare", data={
                "offer_ids": ["301", "302"], "preferences": '{"budget_cents":120000}'})
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(comparison.status_code, 200)
            return [detail.get_data(as_text=True), comparison.get_data(as_text=True)]

    def test_contact_website_independent_of_phone_and_verified_number_consistent(self):
        root = self.community()
        floor = self.plan(root)
        self.offer(floor)
        self.offer(floor, 302)
        for html in self.contact_pages():
            self.assertIn('href="https://fixture.invalid"', html)
            self.assertIn('rel="noopener noreferrer"', html)
            self.assertNotIn('href="tel:', html)
            self.assertNotIn("redirect.invalid", html)
        root = self.repo.update_community(replace(
            root, leasing_phone="+1 (202) 555-0100", contact_status=ContactStatus.VERIFIED))
        # Status without matching field evidence is insufficient.
        for html in self.contact_pages():
            self.assertNotIn('href="tel:', html)
        self.evidence("community", root.id, "leasing_notes")
        self.evidence("community", root.id + 1, "leasing_phone")
        for html in self.contact_pages():
            self.assertNotIn('href="tel:', html)
        self.evidence("community", root.id, "leasing_phone", when=NOW+DAY)
        for html in self.contact_pages():
            self.assertNotIn('href="tel:', html)
        self.evidence("community", root.id, "leasing_phone")
        before = sha256(self.path.read_bytes()).digest()
        for html in self.contact_pages():
            self.assertIn('href="tel:+12025550100"', html)
        self.assertEqual(before, sha256(self.path.read_bytes()).digest())
        self.repo.update_community(replace(root, contact_status=ContactStatus.UNKNOWN))
        for html in self.contact_pages():
            self.assertNotIn('href="tel:', html)

    def test_invalid_phone_values_and_missing_safe_contact_disclosures(self):
        root = self.community(origin="https://bad..invalid")
        floor = self.plan(root)
        self.offer(floor)
        self.offer(floor, 302)
        self.evidence("community", root.id, "leasing_phone")
        for phone in ("123", "+1abc2025550100", "2025550100;ext=1", "1234567890123456",
                      "++12025550100", '<script>alert(1)</script>', "2025550100\n"):
            self.repo.update_community(replace(root, leasing_phone=phone, contact_status=ContactStatus.VERIFIED))
            for html in self.contact_pages():
                self.assertNotIn('href="tel:', html)
                self.assertNotIn("<script>alert", html)
        # A malformed origin can pass the stored model's broad origin check.
        # Presentation suppresses it on both pages.
        self.repo.update_community(replace(root, name="<script>property</script>"))
        for html in self.contact_pages():
            self.assertNotIn('href="https://bad..invalid"', html)
            self.assertNotIn('href="tel:', html)
            self.assertIn("No verified", html)
            self.assertIn("&lt;script&gt;property&lt;/script&gt;", html)

    def test_empty_invalid_inputs_and_database_errors(self):
        results = self.results()
        self.assertEqual(list(results), [Category.BEST, Category.ALTERNATIVE, Category.WHOLE, Category.CONTACT])
        self.assertFalse(any(results.values()))
        with self.assertRaises(TypeError):
            self.results({"budget_cents": 120000})
        with self.assertRaises(TypeError):
            get_recommendations(None, DEFAULT, **POLICY)
        for policy in (dict(demo=1), dict(as_of=NOW.replace(tzinfo=None)), dict(as_of="now"),
                       dict(price_max_age=-DAY), dict(fee_max_age=0), dict(review_max_age=-DAY)):
            with self.subTest(policy=policy), self.assertRaises(ValueError):
                self.results(**policy)
        self.connection.set_authorizer(lambda action, *args: sqlite3.SQLITE_DENY
                                       if action == sqlite3.SQLITE_READ else sqlite3.SQLITE_OK)
        with self.assertRaises(sqlite3.DatabaseError):
            self.results()
        self.connection.set_authorizer(None)
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(results, self.results())

    def test_real_groups_approval_amenities_and_inactive_hierarchy(self):
        root = self.community()
        plan = self.plan(root)
        other = self.plan(root, 202, beds=3)
        self.review(self.offer(plan))
        self.review(self.offer(other, 302))
        self.review(self.offer(plan, 303, 200000, PricingBasis.WHOLE_UNIT))
        self.offer(plan, 304, 90000, status=PriceStatus.STARTING)
        self.review(self.offer(plan, 305, 120001))
        self.offer(plan, 306, 200000, PricingBasis.WHOLE_UNIT)
        self.review(self.offer(plan, 307, when=NOW-2*DAY))
        self.repo.deactivate_rental_offer(self.offer(plan, 308).id)
        inactive = self.plan(root, 203)
        self.review(self.offer(inactive, 309))
        self.repo.deactivate_floor_plan(inactive.id)
        amenity = self.repo.create_amenity(Amenity(code="gym", label="Gym"))
        proof = self.evidence("floor_plan_amenity", f"{plan.id}:{amenity.id}", "presence")
        self.repo.associate_floor_plan_amenity(AmenityObservation(
            owner=plan, amenity=amenity, presence=Presence.PRESENT, evidence=proof, **APPROVED))
        self.repo.deactivate_community(self.community(102).id)
        aggregate, = self.repo.list_recommendation_communities()
        self.assertEqual([p.floor_plan.id for p in aggregate.floor_plans], [201, 202])
        self.assertNotIn(308, [d.offer.id for p in aggregate.floor_plans for d in p.offers])
        prefs = replace(DEFAULT, bedrooms=2, distance_miles=1)
        groups = self.results(prefs)
        self.assertEqual([[r.details.offer.id for r in rows] for rows in groups.values()],
                         [[301], [302], [303], [304, 306, 307]])
        best, = groups[Category.BEST]
        self.assertEqual(best.financial.individual_total_cents, 100000)
        self.assertEqual(best.distance_disclosure, "Approximate straight-line distance from McKeldin Library.")
        self.assertIn("Verified individual monthly cost is within budget.", best.reasons)
        self.assertEqual(groups[Category.WHOLE][0].financial.whole_unit_total_cents, 200000)
        self.assertIsNone(groups[Category.WHOLE][0].financial.individual_lower_bound_cents)
        starting, whole, expired = groups[Category.CONTACT]
        self.assertEqual(starting.financial.base_label, "Contact Needed")
        self.assertEqual(expired.financial.base_label, "Contact Needed")
        self.assertTrue(whole.financial.base_confirmed)
        self.assertEqual(whole.financial.total_label, "Contact Needed")
        for strict in [replace(prefs, bedrooms_required=True),
                       replace(prefs, amenities={"gym"}, mandatory_amenities={"gym"})]:
            self.assertFalse(self.results(strict)[Category.ALTERNATIVE])
            self.assertTrue(self.results(strict)[Category.BEST])
        self.assertEqual(groups, self.results(prefs))

    def test_complete_fees_and_review_invalidation(self):
        root = self.community()
        plan = self.plan(root)
        offer = self.offer(plan)
        incomplete, = self.results()[Category.CONTACT]
        self.assertIn("Mandatory fees have not been completely reviewed.", incomplete.financial.issues)
        self.review(offer)
        self.assertEqual(self.results()[Category.BEST][0].financial.individual_total_cents, 100000)
        total = 100000
        for key, owner, amount in [(1, root, 1000), (2, plan, 2000), (3, offer, 3000)]:
            self.fee(owner, key, amount)
            total += amount
            pending, = self.results()[Category.CONTACT]
            self.assertEqual(pending.financial.individual_lower_bound_cents, total)
            self.assertIsNone(pending.financial.individual_total_cents)
            self.review(offer)
            result, = self.results()[Category.BEST]
            self.assertEqual(result.financial.individual_total_cents, total)
        self.assertEqual([fee.id for fee in result.details.applicable_fees], [1, 2, 3])
        self.assertTrue(all(fee.evidence.financial_fingerprint for fee in result.details.applicable_fees))
        self.assertEqual(result.details.offer.mandatory_fee_review.financial_fingerprint,
                         fee_review_fingerprint(result.details))
        self.fee(plan, 2, 2500, update=True)
        self.assertTrue(self.results()[Category.CONTACT])
        self.review(offer)
        self.assertEqual(self.results()[Category.BEST][0].financial.individual_total_cents, 106500)
        self.repo.deactivate_fee_item(2)
        self.assertTrue(self.results()[Category.CONTACT])
        self.review(offer)
        expired, = self.results(as_of=NOW+DAY, review_max_age=timedelta(0))[Category.CONTACT]
        self.assertTrue(expired.financial.base_confirmed)
        self.assertIn("Mandatory-fee review falls outside the review window.", expired.financial.issues)
        self.fee(offer, 4, None, unknown=True)
        self.review(offer)
        uncertain, = self.results()[Category.CONTACT]
        self.assertEqual([f.id for f in uncertain.details.applicable_fees], [1, 3, 4])
        self.assertEqual(uncertain.financial.individual_lower_bound_cents, 104000)
        self.assertIsNone(uncertain.financial.individual_total_cents)
        self.fee(root, 5, 17000)
        self.assertFalse(any(self.results().values()))  # Lower bound 121000; fee 4 still unresolved.

    def test_canonical_demo_and_mixed_database(self):
        seed_database(self.path, SOURCE)
        prefs = replace(DEFAULT, distance_miles=1, bedrooms=2, bathrooms=2)
        self.assertFalse(any(self.results(prefs).values()))
        demo = self.results(prefs, demo=True)
        names = [[r.details.offer.floor_plan.community.name for r in rows] for rows in demo.values()]
        self.assertEqual(names[0], ["Apartment B"])
        self.assertCountEqual(names[1], ["Apartment A", "Apartment C", "Apartment D", "Apartment G"])
        self.assertEqual(names[2:], [["Apartment H", "Apartment F"], []])
        all_demo = self.repo.list_recommendation_communities(demo=True)
        self.assertEqual([d.community.id for d in all_demo], sorted(d.community.id for d in all_demo))
        offers = [o.offer for c in all_demo for p in c.floor_plans for o in p.offers]
        self.assertEqual(len(offers), 8)
        self.assertTrue(all(o.fees_review is FeesReview.UNKNOWN for o in offers))
        for rows in demo.values():
            for row in rows:
                self.assertEqual(row.financial.budget, BudgetAssessment.DEMO)
                self.assertIsNone(row.financial.individual_total_cents)
                self.assertIsNone(row.financial.whole_unit_total_cents)
        self.review(self.offer(self.plan(self.community())))
        self.assertEqual([d.community.id for d in self.repo.list_recommendation_communities()], [101])
        self.assertEqual(self.results(prefs, demo=True), demo)
        real = self.results(prefs)
        self.assertEqual([r.details.offer.id for group in real.values() for r in group], [301])

    def test_read_only_and_caller_transaction_ownership(self):
        self.review(self.offer(self.plan(self.community())))
        before = sha256(self.path.read_bytes()).digest()
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
            reader.execute("PRAGMA foreign_keys=ON")
            groups = get_recommendations(HousingRepository(reader), DEFAULT, **POLICY)
            self.assertEqual(groups[Category.BEST][0].details.offer.id, 301)
            self.assertFalse(reader.in_transaction)
            self.assertEqual(reader.total_changes, 0)
            self.assertEqual(reader.execute("SELECT 1").fetchone(), (1,))
        self.assertEqual(before, sha256(self.path.read_bytes()).digest())
        self.connection.execute("BEGIN")
        self.repo.deactivate_rental_offer(301)
        self.assertFalse(any(self.results().values()))
        self.assertTrue(self.connection.in_transaction)
        self.connection.rollback()
        self.assertTrue(self.results()[Category.BEST])

    def test_concurrent_commit_during_aggregate_load(self):
        # WAL on this disposable fixture permits an actual commit while the reader is open.
        self.connection.execute("PRAGMA journal_mode=WAL")
        root = self.community()
        self.review(self.offer(self.plan(root)))
        load = self.repo.get_community_details
        with closing(connect(self.path)) as other:
            def load_after_deactivation(key):
                HousingRepository(other).deactivate_community(key)
                return load(key)

            with patch.object(self.repo, "get_community_details", side_effect=load_after_deactivation):
                self.assertTrue(self.results()[Category.BEST])
            self.assertFalse(any(self.results().values()))

    def test_offline_public_request(self):
        seed_database(self.path, SOURCE)
        self.review(self.offer(self.plan(self.community())))
        with (patch("socket.socket", side_effect=AssertionError("Unexpected network socket")),
              patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS lookup")),
              patch("subprocess.Popen", side_effect=AssertionError("Unexpected external process"))):
            rows = self.results(replace(DEFAULT, bedrooms=2, bathrooms=2, distance_miles=1), demo=True)
            self.assertEqual([r.details.offer.legacy_option_id for r in rows[Category.DEMO_EXACT]], ["R02"])
            real, = self.results()[Category.BEST]
            self.assertEqual(real.financial.individual_total_cents, 100000)
            self.assertFalse(real.fictional)

    def test_price_revision_requires_new_persisted_fee_review(self):
        plan = self.plan(self.community())
        offer = self.review(self.offer(plan))
        self.assertTrue(self.results()[Category.BEST])
        terms = dict(advertised_cents=110000, basis=offer.basis,
                     qualifier=offer.qualifier, lease_context=offer.lease_context)
        proof = self.evidence("rental_offer", offer.id, "price_terms", price_fingerprint(**terms))
        revised = self.repo.update_rental_offer(replace(offer, evidence=proof, **terms))
        result, = self.results()[Category.CONTACT]
        self.assertEqual(result.financial.verified_base_cents, 110000)
        self.assertIsNone(result.financial.individual_total_cents)
        self.review(revised)
        self.assertEqual(self.results()[Category.BEST][0].financial.individual_total_cents, 110000)

    def test_failed_load_preserves_caller_write_transaction(self):
        self.connection.execute("BEGIN")
        self.community()
        with patch.object(self.repo, "get_community_details", side_effect=sqlite3.DatabaseError("load failed")):
            with self.assertRaisesRegex(sqlite3.DatabaseError, "load failed"):
                self.results()
        self.assertTrue(self.connection.in_transaction)
        self.assertEqual(self.repo.get_community(101).id, 101)
        self.connection.rollback()
        self.assertFalse(self.repo.list_recommendation_communities())
