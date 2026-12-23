from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import unittest

from terpkeys.domain.housing import (
    Amenity, AmenityObservation, Applicability, Community, FeeItem, FeeScope, FieldEvidence,
    FloorPlan, Frequency, Inclusion, MandatoryStatus, Payer, Presence, PriceQualifier,
    PriceStatus, PricingBasis, RentalOffer, SourcePage, fee_terms_fingerprint,
    price_fingerprint,
)


class HousingTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 25, tzinfo=UTC)
        self.policy = dict(as_of=self.now, max_age=timedelta(days=2))
        self.community = Community(id=1, name="Test", is_demo=False, official_origin="https://example.invalid")
        self.plan = FloorPlan(id=1, community=self.community, name="Plan")
        source = SourcePage(community=self.community, url="https://example.invalid/test",
                            checked_at=self.now, checked_by="Owner")
        self.price = FieldEvidence(source=source, subject_kind="rental_offer", subject_key="1",
                                   field_name="price_terms", supporting_text="Synthetic terms",
                                   verified_at=self.now, verified_by="Owner",
                                   financial_fingerprint=price_fingerprint(
                                       advertised_cents=119001, basis=PricingBasis.PER_BEDROOM,
                                       qualifier=PriceQualifier.FIXED, lease_context="Fall test term"))
        self.fixed = RentalOffer(id=1, floor_plan=self.plan, basis=PricingBasis.PER_BEDROOM,
                                 status=PriceStatus.FIXED, qualifier=PriceQualifier.FIXED,
                                 advertised_cents=119001, lease_context="Fall test term", evidence=self.price)
        self.fee = FeeItem(id=1, name="Test fee", owner=self.fixed)
        self.fee_evidence = replace(
            self.price, subject_kind="fee_item", field_name="fee_terms",
            financial_fingerprint=fee_terms_fingerprint(
                owner=self.fixed, name="Test fee", amount_cents=1000,
                frequency=Frequency.ONE_TIME, scope=FeeScope.PER_UNIT,
                mandatory=MandatoryStatus.OPTIONAL, inclusion=Inclusion.INCLUDED,
                applicability=Applicability.APPLICABLE, payer=Payer.SPECIFIED_SHARE,
                quantity=1, share_numerator=1, share_denominator=2),
        )

    def test_fixed_base_price_preserves_basis(self):
        for basis in PricingBasis:
            with self.subTest(basis=basis):
                evidence = replace(self.price, financial_fingerprint=price_fingerprint(
                    advertised_cents=self.fixed.advertised_cents, basis=basis,
                    qualifier=self.fixed.qualifier, lease_context=self.fixed.lease_context))
                offer = replace(self.fixed, basis=basis, evidence=evidence)
                self.assertEqual(offer.confirmed_cents(**self.policy), 119001)
                self.assertEqual(offer.primary_price_label(**self.policy),
                                 f"$1,190.01 / month ({basis.value.replace('_', ' ')})")
                self.assertIsNone(offer.mandatory_fee_review)

    def test_unconfirmed_states(self):
        for status, qualifier, amount in (
                (PriceStatus.STARTING, PriceQualifier.STARTING, 95000),
                (PriceStatus.STALE, PriceQualifier.FIXED, 111000),
                (PriceStatus.UNPUBLISHED, PriceQualifier.UNKNOWN, None),
                (PriceStatus.UNAVAILABLE, PriceQualifier.UNKNOWN, None),
                (PriceStatus.CONFLICTING, PriceQualifier.UNKNOWN, None)):
            with self.subTest(status=status):
                evidence = replace(self.price, financial_fingerprint=price_fingerprint(
                    advertised_cents=amount, basis=self.fixed.basis, qualifier=qualifier,
                    lease_context=self.fixed.lease_context))
                offer = replace(self.fixed, status=status, qualifier=qualifier,
                                advertised_cents=amount, evidence=evidence)
                self.assertEqual(offer.advertised_cents, amount)
                self.assertIsNone(offer.confirmed_cents(**self.policy))
                self.assertEqual(offer.primary_price_label(**self.policy), "Contact Needed")

    def test_configurable_review_age(self):
        later = self.now + timedelta(days=3)
        self.assertIsNone(self.fixed.confirmed_cents(as_of=later, max_age=timedelta(days=2)))
        self.assertEqual(self.fixed.confirmed_cents(as_of=later, max_age=timedelta(days=3)), 119001)
        self.assertIsNone(self.fixed.confirmed_cents(as_of=self.now - timedelta(seconds=1),
                                                     max_age=timedelta(days=3)))
        with self.assertRaises(ValueError):
            self.fixed.confirmed_cents(as_of=later, max_age=timedelta(days=-1))

    def test_invalid_financial_values(self):
        for amount in (0, True, -42, 105.0, "105", 2**63):
            with self.subTest(amount=amount):
                for obj, key in [(self.fixed, "advertised_cents"), (self.fee, "amount_cents")]:
                    with self.assertRaises(ValueError):
                        replace(obj, **{key: amount})
        for changes in (dict(evidence=None), dict(qualifier=PriceQualifier.STARTING),
                        dict(status=PriceStatus.UNPUBLISHED), dict(basis="whole_unit"),
                        dict(advertised_cents=None), dict(evidence=self.fee_evidence), dict(lease_context=None),
                        dict(mandatory_fee_review=self.price)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.fixed, **changes)

    def test_demo_price_remains_fictional(self):
        demo = replace(self.community, is_demo=True, official_origin=None)
        plan = replace(self.plan, community=demo)
        offer = replace(self.fixed, floor_plan=plan, status=PriceStatus.DEMO, evidence=None)
        self.assertEqual(offer.advertised_cents, 119001)
        self.assertEqual(offer.primary_price_label(**self.policy), "Contact Needed")
        with self.assertRaises(ValueError):
            replace(self.fixed, floor_plan=plan)
        with self.assertRaises(ValueError):
            replace(self.price.source, community=demo)

    def test_bathroom_conversion_and_unknowns(self):
        self.assertIsNone(self.plan.bathrooms)
        self.assertEqual(replace(self.plan, bathroom_half_units=3).bathrooms, Decimal("1.5"))
        with self.assertRaises(ValueError):
            replace(self.plan, bathroom_half_units=1.5)
        observation = AmenityObservation(owner=self.plan, amenity=Amenity(code="gym", label="Gym"),
                                         presence=Presence.UNKNOWN)
        self.assertNotEqual(observation.presence, Presence.ABSENT)

    def test_fee_uncertainty_and_scope(self):
        self.assertIsNone(self.fee.amount_cents)
        self.assertIsNone(self.fee.quantity)
        self.assertEqual(self.fee.mandatory, MandatoryStatus.UNKNOWN)
        self.assertEqual(self.fee.payer, Payer.UNKNOWN)
        for changes in (dict(owner=None), dict(frequency="monthly"), dict(scope="per_student"),
                        dict(payer=Payer.LEASEHOLDER), dict(quantity=1), dict(share_denominator=4),
                        dict(applicability=Applicability.APPLICABLE),
                        dict(payer=Payer.WHOLE_UNIT, scope=FeeScope.PER_PERSON, evidence=self.fee_evidence)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.fee, **changes)

    def test_documented_allocation_and_fee_classifications(self):
        fee = replace(self.fee, frequency=Frequency.ONE_TIME, mandatory=MandatoryStatus.OPTIONAL,
                      inclusion=Inclusion.INCLUDED, payer=Payer.SPECIFIED_SHARE, scope=FeeScope.PER_UNIT,
                      applicability=Applicability.APPLICABLE, amount_cents=1000, quantity=1,
                      share_numerator=1, share_denominator=2, evidence=self.fee_evidence)
        self.assertEqual(fee.frequency, Frequency.ONE_TIME)
        self.assertNotEqual(fee.inclusion, Inclusion.ADDITIONAL)
        self.assertEqual((fee.amount_cents, fee.share_numerator, fee.share_denominator), (1000, 1, 2))
        with self.assertRaises(ValueError):
            replace(fee, share_numerator=3)
        with self.assertRaises(ValueError):
            replace(fee, applicability=Applicability.NOT_APPLICABLE)
