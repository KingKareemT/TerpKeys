from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from terpkeys.database.connection import connect
from terpkeys.database.migrations import initialize
from terpkeys.database.repository import HousingRepository
from terpkeys.domain.housing import (
    Amenity, AmenityObservation, Applicability, Community, FeeItem, FeeScope,
    FieldEvidence, FloorPlan, Frequency, Inclusion, MandatoryStatus, Payer,
    Presence, PriceQualifier, PriceStatus, PricingBasis, RentalOffer, SourcePage,
    fee_terms_fingerprint, price_fingerprint,
)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "repository.sqlite"
        initialize(self.path)
        self.connection = connect(self.path)
        self.addCleanup(self.connection.close)
        self.repository = HousingRepository(self.connection)
        self.now = datetime(2026, 11, 25, 17, 0, tzinfo=UTC)

    def real_community(self, name="O'Brien ?; DROP TABLE communities;--"):
        community = self.repository.create_community(Community(
            id=None, name=name, slug="real-community", is_demo=False,
            official_origin="https://housing.example.invalid",
        ))
        source = self.repository.record_source_page(SourcePage(
            id=None, community=community, url="https://housing.example.invalid/plans",
            checked_by="Owner", checked_at=self.now,
        ))
        evidence = self.repository.record_field_evidence(FieldEvidence(
            id=None, source=source, subject_kind="community", subject_key=str(community.id),
            field_name="identity", supporting_text="Synthetic official identity",
            verified_by="Owner", verified_at=self.now,
        ))
        return self.repository.update_community(replace(
            community, active=True, approved_by="Owner", approved_at=self.now,
            evidence_id=evidence.id,
        )), source

    def plan(self, community, source, identifier=10, name="Two Bedroom"):
        plan = self.repository.create_floor_plan(FloorPlan(
            id=identifier, community=community, name=name, bedrooms=2,
            bathroom_half_units=3,
        ))
        evidence = self.repository.record_field_evidence(FieldEvidence(
            id=None, source=source, subject_kind="floor_plan", subject_key=str(plan.id),
            field_name="layout", supporting_text="2 beds, 1.5 baths",
            verified_by="Owner", verified_at=self.now,
        ))
        return self.repository.update_floor_plan(replace(
            plan, active=True, approved_by="Owner", approved_at=self.now,
            evidence_id=evidence.id,
        ))

    def offer(self, plan, source, identifier=20, amount=120000):
        evidence = self.repository.record_field_evidence(FieldEvidence(
            id=None, source=source, subject_kind="rental_offer", subject_key=str(identifier),
            field_name="price_terms", supporting_text="Fixed synthetic rent",
            verified_by="Owner", verified_at=self.now,
            financial_fingerprint=price_fingerprint(
                advertised_cents=amount, basis=PricingBasis.PER_PERSON,
                qualifier=PriceQualifier.FIXED, lease_context="Synthetic 12-month term"),
        ))
        return self.repository.create_rental_offer(RentalOffer(
            id=identifier, floor_plan=plan, basis=PricingBasis.PER_PERSON,
            qualifier=PriceQualifier.FIXED, status=PriceStatus.FIXED,
            advertised_cents=amount, lease_context="Synthetic 12-month term",
            evidence=evidence, active=True, approved_by="Owner", approved_at=self.now,
        ))

    def fee(self, owner, source, identifier, name):
        community = owner if isinstance(owner, Community) else (
            owner.community if isinstance(owner, FloorPlan) else owner.floor_plan.community)
        evidence = self.repository.record_field_evidence(FieldEvidence(
            id=None, source=source, subject_kind="fee_item", subject_key=str(identifier),
            field_name="fee_terms", supporting_text=f"Synthetic {name} terms",
            verified_by="Owner", verified_at=self.now,
            financial_fingerprint=fee_terms_fingerprint(
                owner=owner, name=name, amount_cents=5000,
                frequency=Frequency.MONTHLY, scope=FeeScope.PER_PERSON,
                mandatory=MandatoryStatus.MANDATORY, inclusion=Inclusion.ADDITIONAL,
                applicability=Applicability.APPLICABLE, payer=Payer.LEASEHOLDER,
                quantity=1, share_numerator=None, share_denominator=None),
        ))
        return self.repository.create_fee_item(FeeItem(
            id=identifier, owner=owner, name=name, amount_cents=5000,
            frequency=Frequency.MONTHLY, scope=FeeScope.PER_PERSON,
            mandatory=MandatoryStatus.MANDATORY, inclusion=Inclusion.ADDITIONAL,
            applicability=Applicability.APPLICABLE, payer=Payer.LEASEHOLDER,
            quantity=1, evidence=evidence, active=True, approved_by="Owner",
            approved_at=self.now,
        ))

    def test_create_retrieve_and_parameterized_values(self):
        community, source = self.real_community()
        first = self.plan(community, source)
        second = self.plan(community, source, identifier=11, name="Studio")
        self.offer(first, source)
        self.offer(first, source, identifier=21, amount=125000)
        details = self.repository.get_community_details(community.id)
        self.assertEqual(details.community.name, "O'Brien ?; DROP TABLE communities;--")
        self.assertEqual([plan.floor_plan.id for plan in details.floor_plans], [10, 11])
        self.assertEqual([item.offer.id for item in details.floor_plans[0].offers], [20, 21])
        self.assertEqual(second.bathrooms, 1.5)
        self.assertEqual(self.connection.execute("SELECT count(*) FROM communities").fetchone(), (1,))

    def test_complete_details_fees_amenities_and_provenance(self):
        community, source = self.real_community("Complete Community")
        plan = self.plan(community, source)
        offer = self.offer(plan, source)
        self.fee(community, source, 31, "Community fee")
        self.fee(plan, source, 32, "Plan fee")
        self.fee(offer, source, 33, "Offer fee")
        amenity = self.repository.create_amenity(Amenity(code="gym", label="Gym"))
        plan_evidence = self.repository.record_field_evidence(FieldEvidence(
            id=None, source=source, subject_kind="floor_plan_amenity",
            subject_key=f"{plan.id}:{amenity.id}", field_name="presence",
            supporting_text="Synthetic gym observation", verified_by="Owner",
            verified_at=self.now,
        ))
        self.repository.associate_floor_plan_amenity(AmenityObservation(
            owner=plan, amenity=amenity, presence=Presence.PRESENT, active=True,
            approved_by="Owner", approved_at=self.now, evidence=plan_evidence,
        ))
        details = self.repository.get_floor_plan_details(plan.id)
        self.assertEqual([item.amenity.code for item in details.amenities], ["gym"])
        self.assertEqual([fee.id for fee in details.common_fees], [31, 32])
        self.assertEqual([fee.id for fee in details.offers[0].applicable_fees], [31, 32, 33])
        self.assertEqual(len({fee.id for fee in details.offers[0].applicable_fees}), 3)
        self.assertEqual(len(details.source_pages), 1)
        self.assertGreaterEqual(len(details.evidence), 6)

    def test_validated_update_and_deactivation_preserve_history(self):
        community, source = self.real_community("Update Community")
        plan = self.plan(community, source)
        offer = self.offer(plan, source)
        updated = self.repository.update_floor_plan(replace(plan, availability="Ask leasing office"))
        self.assertEqual(updated.availability, "Ask leasing office")
        with self.assertRaises(ValueError):
            self.repository.update_rental_offer(replace(offer, advertised_cents=121000))
        revised_evidence = self.repository.record_field_evidence(FieldEvidence(
            id=None, source=source, subject_kind="rental_offer", subject_key=str(offer.id),
            field_name="price_terms", supporting_text="Revised synthetic rent",
            verified_by="Owner", verified_at=self.now,
            financial_fingerprint=price_fingerprint(
                advertised_cents=121000, basis=offer.basis,
                qualifier=offer.qualifier, lease_context=offer.lease_context),
        ))
        offer = self.repository.update_rental_offer(replace(
            offer, advertised_cents=121000, evidence=revised_evidence,
        ))
        self.assertEqual(offer.advertised_cents, 121000)
        self.repository.deactivate_community(community.id)
        self.assertFalse(self.repository.get_community(community.id).active)
        self.assertFalse(self.repository.get_floor_plan(plan.id).active)
        self.assertFalse(self.repository.get_rental_offer(offer.id).active)
        self.assertEqual(self.repository.get_community_details(community.id).floor_plans, ())
        self.assertEqual(len(self.repository.get_community_details(
            community.id, include_inactive=True).floor_plans), 1)

    def test_transactions_roll_back_and_reject_invalid_relationships(self):
        community, source = self.real_community("Rollback Community")
        with self.assertRaises(sqlite3.IntegrityError):
            with self.repository.transaction():
                self.repository.create_floor_plan(FloorPlan(
                    id=10, community=community, name="Temporary", bedrooms=1,
                ))
                missing = replace(community, id=999)
                self.repository.create_floor_plan(FloorPlan(
                    id=11, community=missing, name="Invalid", bedrooms=1,
                ))
        with self.assertRaises(LookupError):
            self.repository.get_floor_plan(10)
        self.assertEqual(self.repository.get_community(community.id).name, "Rollback Community")

    def test_nested_transaction_rolls_back_only_failed_savepoint(self):
        with self.repository.transaction():
            community = self.repository.create_community(Community(
                id=None, name="Outer", slug="outer", is_demo=True,
            ))
            with self.assertRaises(sqlite3.IntegrityError):
                with self.repository.transaction():
                    self.repository.create_floor_plan(FloorPlan(
                        id=10, community=community, name="Rolled back", bedrooms=1,
                    ))
                    self.repository.create_floor_plan(FloorPlan(
                        id=11, community=replace(community, id=999),
                        name="Invalid", bedrooms=1,
                    ))
            self.repository.create_floor_plan(FloorPlan(
                id=12, community=community, name="Committed", bedrooms=1,
            ))
        self.assertEqual(self.repository.get_floor_plan(12).name, "Committed")
        with self.assertRaises(LookupError):
            self.repository.get_floor_plan(10)

    def test_repository_rejects_connection_without_foreign_keys(self):
        raw = sqlite3.connect(":memory:")
        self.addCleanup(raw.close)
        with self.assertRaisesRegex(ValueError, "foreign keys"):
            HousingRepository(raw)

    def test_cross_community_evidence_is_rejected(self):
        first, first_source = self.real_community("First")
        plan = self.plan(first, first_source)
        second = self.repository.create_community(Community(
            id=None, name="Second", slug="second", is_demo=False,
            official_origin="https://second.example.invalid",
        ))
        source = self.repository.record_source_page(SourcePage(
            id=None, community=second, url="https://second.example.invalid/plans",
            checked_by="Owner", checked_at=self.now,
        ))
        wrong = self.repository.record_field_evidence(FieldEvidence(
            id=None, source=source, subject_kind="rental_offer", subject_key="20",
            field_name="price_terms", supporting_text="Wrong property",
            verified_by="Owner", verified_at=self.now,
            financial_fingerprint=price_fingerprint(
                advertised_cents=100000, basis=PricingBasis.PER_BEDROOM,
                qualifier=PriceQualifier.FIXED, lease_context="Test"),
        ))
        with self.assertRaises(ValueError):
            RentalOffer(id=20, floor_plan=plan, basis=PricingBasis.PER_BEDROOM,
                        qualifier=PriceQualifier.FIXED, status=PriceStatus.FIXED,
                        advertised_cents=100000, lease_context="Test", evidence=wrong)

    def test_persistence_across_connections(self):
        community, source = self.real_community("Persistent Community")
        plan = self.plan(community, source)
        self.connection.close()
        self.connection = connect(self.path)
        self.addCleanup(self.connection.close)
        self.repository = HousingRepository(self.connection)
        self.assertEqual(self.repository.get_community(community.id).name, "Persistent Community")
        self.assertEqual(self.repository.get_floor_plan(plan.id).bathroom_half_units, 3)
