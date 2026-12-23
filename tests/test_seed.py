from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from terpkeys.database.connection import connect
from terpkeys.database.migrations import initialize
from terpkeys.database.repository import HousingRepository
from terpkeys.database.seed import (
    AMENITIES, DISTANCE_PROVENANCE, SeedConflictError, SeedDataError,
    read_legacy_apartments, seed_database,
)
from terpkeys.domain.housing import Community, ContactStatus, FeesReview, Presence, PriceStatus


SOURCE = Path(__file__).parents[1] / "legacy" / "terminal" / "apartments.txt"


class SeedTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "seed.sqlite"

    def counts(self):
        connection = connect(self.path)
        try:
            tables = (
                "schema_migrations", "communities", "floor_plans", "rental_offers",
                "fee_items", "amenities", "community_amenities", "floor_plan_amenities",
                "source_pages", "field_evidence",
            )
            return {table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                    for table in tables}
        finally:
            connection.close()

    def test_imports_exact_canonical_records(self):
        self.assertEqual(seed_database(self.path, SOURCE), 8)
        connection = connect(self.path)
        try:
            rows = connection.execute(
                """SELECT o.legacy_option_id, c.name, p.name, o.advertised_cents,
                          o.pricing_basis, c.distance_miles, p.bedrooms,
                          p.bathroom_half_units, o.price_status, o.fees_review,
                          c.contact_status, c.leasing_phone, c.official_origin,
                          c.geographic_provenance, c.leasing_notes
                   FROM rental_offers o JOIN floor_plans p ON p.id=o.floor_plan_id
                   JOIN communities c ON c.id=p.community_id
                   ORDER BY o.legacy_option_id"""
            ).fetchall()
            expected = [
                ("R01", "Apartment A", "4 Bed 4 Bath", 112000, "per_bedroom", 0.25, 4, 8),
                ("R02", "Apartment B", "2 Bed 2 Bath", 119000, "per_bedroom", 0.45, 2, 4),
                ("R03", "Apartment C", "3 Bed 2 Bath", 98000, "per_bedroom", 0.50, 3, 4),
                ("R04", "Apartment D", "4 Bed 2 Bath", 89000, "per_bedroom", 0.85, 4, 4),
                ("R05", "Apartment E", "2 Bed 2 Bath", 129000, "per_bedroom", 0.80, 2, 4),
                ("R06", "Apartment F", "1 Bed 1 Bath", 165000, "whole_unit", 1.00, 1, 2),
                ("R07", "Apartment G", "3 Bed 3 Bath", 105000, "per_bedroom", 1.40, 3, 6),
                ("R08", "Apartment H", "2 Bed 1 Bath", 225000, "whole_unit", 2.00, 2, 2),
            ]
            self.assertEqual([row[:8] for row in rows], expected)
            notes = [
                "Ask about roommate matching and application fees.",
                "Confirm parking costs and the lease start date.",
                "Ask about shared bathroom arrangements and laundry access.",
                "Confirm furniture requirements and available lease terms.",
                "Ask about amenity fees and roommate policies.",
                "Confirm utility costs and security deposit requirements.",
                "Ask about transportation and move-in scheduling.",
                "Confirm full-unit leasing terms and occupant responsibilities.",
            ]
            for row, note in zip(rows, notes, strict=True):
                self.assertEqual(row[8:13], (PriceStatus.DEMO.value, FeesReview.UNKNOWN.value,
                                             ContactStatus.FICTIONAL_UNAVAILABLE.value, None, None))
                self.assertEqual(row[13], DISTANCE_PROVENANCE)
                self.assertEqual(row[14], note)
            self.assertEqual(self.counts(), {
                "schema_migrations": 3, "communities": 8, "floor_plans": 8,
                "rental_offers": 8, "fee_items": 0, "amenities": 6,
                "community_amenities": 0, "floor_plan_amenities": 48,
                "source_pages": 0, "field_evidence": 0,
            })
        finally:
            connection.close()

    def test_amenities_are_floor_plan_demo_observations(self):
        seed_database(self.path, SOURCE)
        connection = connect(self.path)
        try:
            rows = connection.execute(
                """SELECT o.legacy_option_id, a.code, fa.presence, fa.active,
                          fa.approved_at, fa.evidence_id
                   FROM floor_plan_amenities fa
                   JOIN amenities a ON a.id=fa.amenity_id
                   JOIN rental_offers o ON o.floor_plan_id=fa.floor_plan_id
                   ORDER BY o.legacy_option_id, a.code"""
            ).fetchall()
            self.assertEqual(len(rows), 48)
            self.assertEqual({row[1] for row in rows}, set(AMENITIES))
            self.assertEqual({row[2] for row in rows}, {Presence.PRESENT.value, Presence.ABSENT.value})
            self.assertTrue(all(row[3:] == (1, None, None) for row in rows))
            actual = {(option, code): presence for option, code, presence, *_ in rows}
            expected = {
                (record.option_id, code): presence.value
                for record in read_legacy_apartments(SOURCE)
                for code, presence in record.amenities
            }
            self.assertEqual(actual, expected)
        finally:
            connection.close()

    def test_repeated_seed_is_idempotent_and_detects_manual_changes(self):
        seed_database(self.path, SOURCE)
        first = self.counts()
        self.assertEqual(seed_database(self.path, SOURCE), 8)
        self.assertEqual(self.counts(), first)
        connection = connect(self.path)
        try:
            repository = HousingRepository(connection)
            offer = repository.get_rental_offer_by_legacy_id("R03")
            community = offer.floor_plan.community
            repository.update_community(replace(community, leasing_notes="Manual change"))
        finally:
            connection.close()
        with self.assertRaises(SeedConflictError):
            seed_database(self.path, SOURCE)
        self.assertEqual(self.counts(), first)

    def test_malformed_input_leaves_existing_database_unchanged(self):
        initialize(self.path)
        connection = connect(self.path)
        try:
            repository = HousingRepository(connection)
            repository.create_community(Community(
                id=None, name="Unrelated", slug="unrelated", is_demo=True,
            ))
        finally:
            connection.close()
        malformed = Path(self.directory.name) / "malformed.txt"
        lines = SOURCE.read_text(encoding="utf-8").splitlines()
        lines[-1] = lines[-1].replace("whole_unit", "contradictory")
        malformed.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaises(SeedDataError):
            seed_database(self.path, malformed)
        self.assertEqual(self.counts()["communities"], 1)
        self.assertEqual(self.counts()["rental_offers"], 0)

    def test_insert_failure_rolls_back_all_seed_rows_and_preserves_unrelated_data(self):
        initialize(self.path)
        connection = connect(self.path)
        try:
            repository = HousingRepository(connection)
            repository.create_community(Community(
                id=None, name="Unrelated", slug="legacy-r04", is_demo=True,
            ))
        finally:
            connection.close()
        with self.assertRaises(sqlite3.IntegrityError):
            seed_database(self.path, SOURCE)
        counts = self.counts()
        self.assertEqual(counts["communities"], 1)
        self.assertEqual(counts["floor_plans"], 0)
        self.assertEqual(counts["rental_offers"], 0)
        self.assertEqual(counts["amenities"], 0)

    def test_parser_requires_exact_eight_records_and_half_bathrooms(self):
        records = read_legacy_apartments(SOURCE)
        self.assertEqual(len(records), 8)
        self.assertEqual(records[0].bathroom_half_units, 8)
        short = Path(self.directory.name) / "short.txt"
        lines = SOURCE.read_text(encoding="utf-8").splitlines()
        short.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
        with self.assertRaises(SeedDataError):
            read_legacy_apartments(short)
