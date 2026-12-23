from dataclasses import replace
from datetime import UTC, datetime, timedelta, tzinfo
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terpkeys.database.connection import connect
from terpkeys.database.migrations import initialize
from terpkeys.database.repository import HousingRepository, OfferDetails
from terpkeys.domain.housing import (
    Applicability, Community, FeeItem, FeeScope, FeesReview, FieldEvidence, FloorPlan,
    Frequency, Inclusion, MandatoryStatus, Payer, PriceQualifier, PriceStatus,
    PricingBasis, RentalOffer, SourcePage, fee_terms_fingerprint, price_fingerprint,
)
from terpkeys.services.affordability import (
    BudgetAssessment, assess_affordability, fee_review_fingerprint,
)


NOW = datetime(2026, 11, 20, tzinfo=UTC)
DAY = timedelta(days=1)
APPROVED = dict(active=True, approved_by="Reviewer", approved_at=NOW - 10 * DAY)


class AffordabilityTests(unittest.TestCase):
    def setUp(self):
        self.community = Community(id=1, name="Fixture", is_demo=False, evidence_id=1,
                                   official_origin="https://example.invalid", **APPROVED)
        self.plan = FloorPlan(id=2, community=self.community, name="4BR", bedrooms=4,
                              evidence_id=2, **APPROVED)
        self.source = SourcePage(id=1, community=self.community, url=self.community.official_origin,
                                 checked_at=NOW - 30 * DAY, checked_by="Reviewer")

    def evidence(self, kind, key, field, fingerprint, when):
        return FieldEvidence(id=key + 10, source=self.source, subject_kind=kind,
                             subject_key=str(key), field_name=field, supporting_text="Synthetic terms",
                             verified_by="Reviewer", verified_at=when, financial_fingerprint=fingerprint)

    def offer(self, cents=115000, basis=PricingBasis.PER_BEDROOM, status=PriceStatus.FIXED, when=NOW):
        qualifier = {PriceStatus.FIXED: PriceQualifier.FIXED, PriceStatus.STALE: PriceQualifier.FIXED,
                     PriceStatus.STARTING: PriceQualifier.STARTING}.get(status, PriceQualifier.UNKNOWN)
        terms = dict(advertised_cents=cents, basis=basis, qualifier=qualifier, lease_context="12 months")
        return RentalOffer(id=3, floor_plan=self.plan, status=status, **terms, **APPROVED,
                           evidence=self.evidence("rental_offer", 3, "price_terms", price_fingerprint(**terms), when))

    def fee(self, identifier=4, when=NOW, **changes):
        terms = dict(name="Service", owner=self.plan, amount_cents=5000, frequency=Frequency.MONTHLY,
                     scope=FeeScope.PER_BEDROOM, payer=Payer.LEASEHOLDER, inclusion=Inclusion.ADDITIONAL,
                     mandatory=MandatoryStatus.MANDATORY, applicability=Applicability.APPLICABLE,
                     quantity=None, share_numerator=None, share_denominator=None) | changes
        evidence = self.evidence("fee_item", identifier, "fee_terms", fee_terms_fingerprint(**terms), when)
        return FeeItem(id=identifier, **terms, evidence=evidence, **APPROVED)

    def details(self, offer=None, fees=(), complete=True, when=NOW):
        details = OfferDetails(offer or self.offer(), tuple(fees))
        if complete:
            review = replace(self.evidence("rental_offer", 3, "mandatory_fee_review",
                                           fee_review_fingerprint(details), when), id=90)
            details = replace(details, offer=replace(details.offer, fees_review=FeesReview.COMPLETE,
                                                     mandatory_fee_review=review))
        return details

    def assess(self, details, **changes):
        policy = dict(budget_cents=120000, as_of=NOW, price_max_age=DAY,
                      fee_max_age=2 * DAY, review_max_age=3 * DAY)
        return assess_affordability(details, **(policy | changes))

    def test_fixed_prices_and_empty_review(self):
        for basis in PricingBasis:
            result = self.assess(self.details(self.offer(basis=basis, when=NOW - DAY)))
            self.assertTrue(result.base_confirmed)
            self.assertEqual(result.verified_base_cents, 115000)
            self.assertEqual(result.verified_monthly_fee_subtotal_cents, 0)
            self.assertIn(basis.value.replace("_", " "), result.base_label)
            if basis is PricingBasis.WHOLE_UNIT:
                self.assertEqual(result.whole_unit_total_cents, 115000)
                self.assertIsNone(result.individual_lower_bound_cents)
            else:
                self.assertEqual(result.individual_total_cents, 115000)
                self.assertEqual(result.budget, BudgetAssessment.WITHIN)

    def test_unconfirmed_prices(self):
        cases = [(PriceStatus.STALE, 125000, NOW), (PriceStatus.FIXED, 125000, NOW - 2 * DAY),
                 (PriceStatus.FIXED, 125000, NOW + DAY), (PriceStatus.UNPUBLISHED, None, NOW),
                 (PriceStatus.UNAVAILABLE, None, NOW), (PriceStatus.CONFLICTING, None, NOW),
                 (PriceStatus.STARTING, 125000, NOW - 2 * DAY)]
        for status, amount, when in cases:
            with self.subTest(status=status, when=when):
                result = self.assess(self.details(self.offer(amount, status=status, when=when)))
                self.assertEqual(result.stored_status, status)
                self.assertIsNone(result.verified_base_cents)
                self.assertIsNone(result.individual_lower_bound_cents)
                self.assertEqual(result.base_label, "Contact Needed")
                self.assertEqual(result.budget, BudgetAssessment.UNCONFIRMED)

    def test_current_starting_rate_lower_bound_only(self):
        for amount, budget in [(115000, BudgetAssessment.UNCONFIRMED), (120001, BudgetAssessment.OVER)]:
            result = self.assess(self.details(self.offer(amount, status=PriceStatus.STARTING)))
            self.assertEqual(result.base_label, "Contact Needed")
            self.assertEqual(result.starting_cents, amount)
            self.assertIsNone(result.individual_total_cents)
            self.assertEqual(result.budget, budget)

    def test_starting_without_lease_context_cannot_exclude(self):
        offer = self.offer(130000, status=PriceStatus.STARTING)
        terms = dict(advertised_cents=130000, basis=offer.basis, qualifier=offer.qualifier, lease_context=None)
        offer = replace(offer, lease_context=None, evidence=replace(
            offer.evidence, financial_fingerprint=price_fingerprint(**terms)))
        result = self.assess(self.details(offer))
        self.assertEqual(result.base_label, "Contact Needed")
        self.assertIsNone(result.individual_lower_bound_cents)
        self.assertEqual(result.budget, BudgetAssessment.UNCONFIRMED)

    def test_fee_review_binds_offer_price_and_fee_dimensions(self):
        fee = self.fee()
        details = self.details(fees=[fee])
        review = details.offer.mandatory_fee_review
        revised = replace(self.offer(110000), mandatory_fee_review=review, fees_review=FeesReview.COMPLETE)
        self.assertIsNone(self.assess(OfferDetails(revised, (fee,))).individual_total_cents)
        changes = [dict(amount_cents=4500), dict(frequency=Frequency.ANNUAL),
                   dict(scope=FeeScope.PER_PERSON), dict(mandatory=MandatoryStatus.OPTIONAL),
                   dict(inclusion=Inclusion.INCLUDED), dict(applicability=Applicability.NOT_APPLICABLE),
                   dict(payer=Payer.UNKNOWN), dict(quantity=1), dict(owner=self.community),
                   dict(payer=Payer.SPECIFIED_SHARE, share_numerator=1, share_denominator=2)]
        changed = [self.fee(**fields) for fields in changes]
        changed += [replace(fee, active=False), replace(fee, evidence=replace(fee.evidence, id=999))]
        for replacement in changed:
            with self.subTest(fee=replacement):
                after = replace(details, applicable_fees=(replacement,))
                self.assertNotEqual(review.financial_fingerprint, fee_review_fingerprint(after))
                self.assertIsNone(self.assess(after).individual_total_cents)

    def test_duplicate_and_single_pass_fees(self):
        first, second = self.fee(), self.fee(5, amount_cents=1000)
        details = self.details(fees=[first, second])
        for fees in [(first, second, first), (second, first, first)]:
            after = replace(details, applicable_fees=fees)
            self.assertEqual(fee_review_fingerprint(details), fee_review_fingerprint(after))
            self.assertEqual(self.assess(after), self.assess(details))
            self.assertEqual(self.assess(after).individual_total_cents, 121000)
        for conflict in [self.fee(amount_cents=1), self.fee(applicability=Applicability.UNKNOWN),
                         replace(first, evidence=replace(first.evidence, id=200))]:
            for pair in [(first, conflict), (conflict, first)]:
                with self.assertRaisesRegex(ValueError, "Conflicting"):
                    self.assess(replace(details, applicable_fees=pair))
        with self.assertRaises(ValueError):
            self.assess(replace(details, applicable_fees=iter((first, second))))

    def test_personal_share_cannot_establish_whole_unit_obligation(self):
        fee = self.fee(scope=FeeScope.PER_UNIT, payer=Payer.SPECIFIED_SHARE,
                       share_numerator=1, share_denominator=4)
        result = self.assess(self.details(self.offer(basis=PricingBasis.WHOLE_UNIT), [fee]))
        self.assertIsNone(result.whole_unit_total_cents)
        self.assertIsNone(result.individual_total_cents)

    def test_price_evidence_from_different_origin_with_same_community_id(self):
        offer = self.offer()
        foreign = replace(self.community, official_origin="https://other.invalid")
        page = replace(self.source, community=foreign, url=foreign.official_origin)
        malformed = replace(offer, evidence=replace(offer.evidence, source=page))
        with self.assertRaises(ValueError):
            self.assess(self.details(malformed))

    def test_freshness_measures_elapsed_time_across_repeated_hour(self):
        # A synthetic fall-back hour avoids a system timezone-data dependency.
        class RepeatedHour(tzinfo):
            def utcoffset(self, dt):
                return timedelta(hours=-5 if dt.fold else -4)

        first = NOW.replace(hour=1, tzinfo=RepeatedHour())
        second = first.replace(fold=1)
        offer = self.offer(when=first)
        details = self.details(offer, when=NOW-DAY)
        expired = self.assess(details, as_of=second, price_max_age=timedelta(minutes=59))
        self.assertIsNone(expired.verified_base_cents)
        self.assertEqual(self.assess(details, as_of=second, price_max_age=timedelta(hours=1))
                         .verified_base_cents, 115000)
        future = self.assess(self.details(self.offer(when=second)), as_of=first)
        self.assertIsNone(future.verified_base_cents)

    def test_exact_individual_costs(self):
        for amount, budget in [(4999, BudgetAssessment.WITHIN), (5000, BudgetAssessment.WITHIN),
                               (5001, BudgetAssessment.OVER)]:
            result = self.assess(self.details(fees=[self.fee(amount_cents=amount)]))
            self.assertEqual(result.individual_total_cents, 115000 + amount)
            self.assertEqual(result.budget, budget)
        person = self.fee(scope=FeeScope.PER_PERSON, quantity=2)
        share = self.fee(identifier=5, scope=FeeScope.PER_UNIT, payer=Payer.SPECIFIED_SHARE,
                         share_numerator=1, share_denominator=4)
        result = self.assess(self.details(self.offer(basis=PricingBasis.PER_PERSON), [share, person, share]))
        self.assertEqual(result.verified_monthly_fee_subtotal_cents, 11250)
        self.assertEqual(result.individual_total_cents, 126250)

    def test_whole_unit_billing(self):
        fee = self.fee(scope=FeeScope.PER_UNIT, payer=Payer.WHOLE_UNIT)
        result = self.assess(self.details(self.offer(170000, basis=PricingBasis.WHOLE_UNIT), [fee]))
        self.assertEqual(result.whole_unit_total_cents, 175000)
        self.assertIsNone(result.individual_total_cents)
        self.assertEqual(result.budget, BudgetAssessment.WHOLE_UNIT)
        self.assertIsNone(self.assess(self.details(fees=[fee])).individual_total_cents)

    def test_exclusions_and_separate_nonmonthly_charges(self):
        fees = [self.fee(inclusion=Inclusion.INCLUDED), self.fee(5, mandatory=MandatoryStatus.OPTIONAL),
                self.fee(6, applicability=Applicability.NOT_APPLICABLE),
                self.fee(7, frequency=Frequency.ONE_TIME), self.fee(8, frequency=Frequency.ANNUAL)]
        result = self.assess(self.details(fees=fees))
        self.assertEqual(result.individual_total_cents, 115000)
        self.assertEqual(result.nonmonthly_charges, tuple(fees[-2:]))

    def test_unresolved_fees_block_completion(self):
        cases = [dict(scope=FeeScope.PER_PERSON), dict(payer=Payer.UNKNOWN),
                 dict(scope=FeeScope.PER_UNIT, payer=Payer.SPECIFIED_SHARE,
                      share_numerator=1, share_denominator=3),
                 dict(amount_cents=None), dict(frequency=Frequency.UNKNOWN),
                 dict(applicability=Applicability.UNKNOWN), dict(mandatory=MandatoryStatus.UNKNOWN),
                 dict(inclusion=Inclusion.UNKNOWN), dict(quantity=2)]
        fees = [self.fee(**changes) for changes in cases]
        fees.extend([FeeItem(id=4, name="Unverified", owner=self.plan, **APPROVED),
                     self.fee(when=NOW - 3 * DAY), self.fee(when=NOW + DAY),
                     replace(self.fee(), active=False),
                     replace(self.fee(), approved_by=None, approved_at=None)])
        for fee in fees:
            with self.subTest(fee=fee):
                result = self.assess(self.details(fees=[fee]))
                self.assertIsNone(result.verified_monthly_fee_subtotal_cents)
                self.assertEqual(result.individual_lower_bound_cents, 115000)
                self.assertEqual(result.total_label, "Contact Needed")
                self.assertEqual(result.budget, BudgetAssessment.UNCONFIRMED)
                self.assertTrue(result.issues)

    def test_incomplete_totals_can_establish_violation(self):
        for base, fees, expected in [(120001, [], 120001), (115001, [self.fee()], 120001)]:
            result = self.assess(self.details(self.offer(base), fees, complete=False))
            self.assertEqual(result.individual_lower_bound_cents, expected)
            self.assertEqual(result.budget, BudgetAssessment.OVER)
            self.assertIsNone(result.individual_total_cents)
            self.assertEqual(result.verified_base_cents, base)
            self.assertEqual(result.total_label, "Contact Needed")

    def test_review_freshness_and_fee_set_changes(self):
        details = self.details(fees=[self.fee()])
        unbound = replace(details.offer.mandatory_fee_review, financial_fingerprint=None)
        cases = [self.details(complete=False), self.details(when=NOW - 4 * DAY),
                 self.details(when=NOW + DAY), self.details(fees=[self.fee()], when=NOW - DAY),
                 replace(details, offer=replace(details.offer, mandatory_fee_review=unbound)),
                 replace(details, applicable_fees=()), replace(details, applicable_fees=(self.fee(amount_cents=1),)),
                 replace(details, applicable_fees=(self.fee(), self.fee(5)))]
        for case in cases:
            with self.subTest(case=case):
                result = self.assess(case)
                self.assertTrue(result.issues)
                self.assertIsNone(result.individual_total_cents)
        boundary = self.assess(self.details(self.offer(when=NOW - 3 * DAY), when=NOW - 3 * DAY),
                               price_max_age=3 * DAY)
        self.assertEqual(boundary.individual_total_cents, 115000)

    def test_review_cannot_predate_verified_offer_terms(self):
        details = self.details(self.offer(when=NOW), when=NOW - DAY)
        result = self.assess(details)
        self.assertEqual(result.verified_base_cents, 115000)
        self.assertIsNone(result.individual_total_cents)
        self.assertEqual(result.total_label, "Contact Needed")

    def test_mode_and_candidate_validation(self):
        demo_plan = replace(self.plan, community=Community(id=8, name="Demo", is_demo=True))
        demo = OfferDetails(RentalOffer(id=8, floor_plan=demo_plan, basis=PricingBasis.PER_PERSON,
                                       status=PriceStatus.DEMO, qualifier=PriceQualifier.FIXED,
                                       advertised_cents=90000), ())
        result = self.assess(demo, demo=True)
        self.assertEqual((result.base_label, result.demo_cents, result.budget),
                         ("Contact Needed", 90000, BudgetAssessment.DEMO))
        self.assertIsNone(result.verified_base_cents)
        self.assertIsNone(result.individual_lower_bound_cents)
        self.assertIsNone(result.individual_total_cents)
        with self.assertRaises(ValueError):
            self.assess(demo)
        with self.assertRaises(ValueError):
            self.assess(self.details(), demo=True)
        with self.assertRaises(ValueError):
            self.assess(self.details(replace(self.offer(), active=False)))
        for changes in [dict(as_of=NOW.replace(tzinfo=None)), dict(price_max_age=-DAY),
                        dict(review_max_age=-DAY), dict(fee_max_age=-DAY), dict(budget_cents=True)]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.assess(self.details(), **changes)

    def test_review_survives_repository_round_trip_and_detects_fee_deactivation(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "review.sqlite3"
            initialize(path)
            with closing(connect(path)) as connection:
                repo = HousingRepository(connection)
                with repo.transaction():
                    draft = replace(self.community, slug="fixture", active=False, approved_at=None,
                                    approved_by=None, evidence_id=None)
                    repo.create_community(draft)
                    repo.record_source_page(self.source)
                    for kind, key, field in [("community", 1, "identity"), ("floor_plan", 2, "layout")]:
                        repo.record_field_evidence(replace(self.evidence(kind, key, field, None, NOW),
                                                           id=key))
                    repo.update_community(replace(self.community, slug="fixture"))
                    repo.create_floor_plan(self.plan)
                    offer = self.offer()
                    repo.record_field_evidence(offer.evidence)
                    repo.create_rental_offer(offer)
                    fee = self.fee(owner=offer)
                    repo.record_field_evidence(fee.evidence)
                    repo.create_fee_item(fee)
                    aggregate = repo.get_floor_plan_details(2).offers[0]
                    review = repo.record_field_evidence(replace(self.evidence(
                        "rental_offer", 3, "mandatory_fee_review", fee_review_fingerprint(aggregate), NOW),
                        id=90))
                    repo.update_rental_offer(replace(aggregate.offer, mandatory_fee_review=review,
                                                     fees_review=FeesReview.COMPLETE))
            with closing(connect(path)) as connection:
                repo = HousingRepository(connection)
                result = self.assess(repo.get_floor_plan_details(2).offers[0])
                self.assertEqual(result.individual_total_cents, 120000)
                repo.deactivate_fee_item(fee.id)
                result = self.assess(repo.get_floor_plan_details(2).offers[0])
                self.assertIsNone(result.individual_total_cents)
                self.assertTrue(result.issues)
