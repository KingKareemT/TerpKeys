import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terpkeys.database.connection import connect
from terpkeys.database.migrations import initialize, _migrate
from terpkeys.domain.housing import (
    Applicability, Community, FeeScope, Frequency, Inclusion, MandatoryStatus,
    Payer, PriceQualifier, PricingBasis, fee_terms_fingerprint,
    price_fingerprint,
)


STAMP = "2026-11-25T12:00:00Z"
ORIGIN = "https://example.invalid"


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "test.sqlite"
        initialize(self.path)
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.insert("communities", id=1, slug="test", name="Test", is_demo=0, official_origin=ORIGIN)
        self.insert("communities", id=2, slug="demo", name="Demo", is_demo=1, active=1)
        self.insert("floor_plans", id=1, name="A", community_id=1)
        self.insert("floor_plans", id=2, name="B", community_id=1, bathroom_half_units=3)
        self.insert("floor_plans", id=3, name="A", community_id=2, active=1)
        self.insert("source_pages", id=1, community_id=1, official_origin=ORIGIN,
                    url=ORIGIN + "/plans", checked_by="Owner", checked_at=STAMP)

    def insert(self, table, **fields):
        # Table and column names are fixed by these test cases.
        marks = ", ".join("?" for _ in fields)
        return self.db.execute(f"INSERT INTO {table} ({', '.join(fields)}) VALUES ({marks})",
                               tuple(fields.values())).lastrowid

    def evidence(self, kind, key, field, **changes):
        values = dict(community_id=1, source_page_id=1, subject_kind=kind, subject_key=str(key),
                      field_name=field, supporting_text="Synthetic test evidence",
                      verified_at=STAMP, verified_by="Owner")
        return self.insert("field_evidence", **(values | changes))

    def offer(self, **changes):
        values = dict(id=1, floor_plan_id=1, community_id=1, pricing_basis="per_bedroom", lease_context="Fall test term",
                      qualifier="unknown", price_status="verification_unavailable")
        return self.insert("rental_offers", **(values | changes))

    def fee(self, **changes):
        values = dict(id=1, community_id=1, owner_community_id=1, name="Parking",
                      frequency="unknown", scope="unknown", mandatory_status="unknown",
                      inclusion="unknown", applicability="unknown", payer="unknown")
        return self.insert("fee_items", **(values | changes))

    @staticmethod
    def price_fp(amount, status, qualifier, basis="per_bedroom", lease_context="Fall test term"):
        return price_fingerprint(
            advertised_cents=amount, basis=PricingBasis(basis),
            qualifier=PriceQualifier(qualifier), lease_context=lease_context,
        )

    @staticmethod
    def fee_fp(*, amount=None, frequency="unknown", scope="unknown", mandatory="unknown",
               inclusion="unknown", applicability="unknown", payer="unknown",
               quantity=None, numerator=None, denominator=None):
        return fee_terms_fingerprint(
            owner=Community(id=1, name="Test", is_demo=False), name="Parking",
            amount_cents=amount, frequency=Frequency(frequency), scope=FeeScope(scope),
            mandatory=MandatoryStatus(mandatory), inclusion=Inclusion(inclusion),
            applicability=Applicability(applicability), payer=Payer(payer), quantity=quantity,
            share_numerator=numerator, share_denominator=denominator,
        )

    def test_repeat_init_preserves_data_and_history(self):
        self.db.commit()
        initialize(self.path)
        other = connect(self.path)
        self.addCleanup(other.close)
        self.assertEqual(other.execute("SELECT version, filename FROM schema_migrations").fetchall(),
                         [(1, "001_initial.sql"), (2, "002_legacy_import.sql"),
                          (3, "003_qa_integrity.sql")])
        self.assertEqual(other.execute("SELECT count(*) FROM communities").fetchone(), (2,))
        self.assertEqual(other.execute("PRAGMA foreign_keys").fetchone(), (1,))
        self.assertEqual(other.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_failed_migration_rolls_back_schema_data_and_tracking(self):
        scripts = Path(self.directory.name) / "sql"
        scripts.mkdir()
        (scripts / "001_base.sql").write_text(
            "CREATE TABLE sample(id INTEGER PRIMARY KEY, name TEXT);"
            "INSERT INTO sample VALUES(1, 'original');")
        migration_db = connect(Path(self.directory.name) / "migration.sqlite")
        self.addCleanup(migration_db.close)
        _migrate(migration_db, scripts)
        (scripts / "002_add.sql").write_text("CREATE TABLE probe(x TEXT);")
        (scripts / "003_bad.sql").write_text(
            "UPDATE sample SET name='changed'; INSERT INTO missing VALUES(1);")
        with self.assertRaises(sqlite3.OperationalError):
            _migrate(migration_db, scripts)
        self.assertFalse(migration_db.in_transaction)
        self.assertEqual(migration_db.execute("SELECT count(*) FROM schema_migrations").fetchone(), (1,))
        self.assertIsNone(migration_db.execute(
            "SELECT name FROM sqlite_schema WHERE name='probe'").fetchone())
        self.assertEqual(migration_db.execute("SELECT name FROM sample WHERE id=1").fetchone(), ("original",))
        (scripts / "003_bad.sql").write_text("COMMIT;")
        with self.assertRaises(sqlite3.DatabaseError):
            _migrate(migration_db, scripts)
        self.assertIsNone(migration_db.execute(
            "SELECT name FROM sqlite_schema WHERE name='probe'").fetchone())
        (scripts / "003_bad.sql").write_text("INSERT INTO probe VALUES('a;b');")
        _migrate(migration_db, scripts)
        self.assertEqual(migration_db.execute("SELECT * FROM probe").fetchall(), [("a;b",)])

    def test_applied_migration_checksum_detects_changed_sql(self):
        scripts = Path(self.directory.name) / "checksums"
        scripts.mkdir()
        migration = scripts / "001_base.sql"
        migration.write_text("CREATE TABLE sample(id INTEGER PRIMARY KEY);")
        migration_db = connect(Path(self.directory.name) / "checksums.sqlite")
        self.addCleanup(migration_db.close)
        _migrate(migration_db, scripts)
        stored = migration_db.execute(
            "SELECT checksum FROM schema_migrations WHERE version=1").fetchone()[0]
        self.assertEqual(len(stored), 64)
        with self.assertRaises(sqlite3.IntegrityError):
            migration_db.execute("UPDATE schema_migrations SET checksum='tampered' WHERE version=1")
        migration_db.rollback()
        migration.write_text("CREATE TABLE sample(id INTEGER PRIMARY KEY, changed TEXT);")
        with self.assertRaisesRegex(ValueError, "migration history"):
            _migrate(migration_db, scripts)

    def test_existing_two_migration_database_upgrades_without_data_loss(self):
        legacy_path = Path(self.directory.name) / "legacy-two.sqlite"
        legacy = connect(legacy_path)
        sql_dir = Path(__file__).parents[1] / "src" / "terpkeys" / "database" / "sql"
        try:
            legacy.execute("""CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY, filename TEXT NOT NULL UNIQUE,
                applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) STRICT""")
            for version, filename in ((1, "001_initial.sql"), (2, "002_legacy_import.sql")):
                legacy.executescript((sql_dir / filename).read_text(encoding="utf-8"))
                legacy.execute("INSERT INTO schema_migrations(version, filename) VALUES (?, ?)",
                               (version, filename))
            legacy.execute(
                "INSERT INTO communities(id,name,slug,is_demo,active,contact_status) "
                "VALUES(1,'Preserved','legacy-preserved',1,1,'fictional_unavailable')")
            legacy.execute(
                "INSERT INTO floor_plans(id,community_id,name,active) VALUES(1,1,'Plan',1)")
            legacy.execute("""INSERT INTO rental_offers
                (id,community_id,floor_plan_id,pricing_basis,advertised_cents,
                 qualifier,price_status,active,legacy_option_id)
                VALUES(1,1,1,'whole_unit',100000,'fixed','demo',1,'R99')""")
            legacy.execute("""INSERT INTO communities
                (id,name,slug,is_demo,official_origin,contact_status)
                VALUES(2,'Real','real',0,'https://real.example.invalid','unknown')""")
            legacy.execute("""INSERT INTO source_pages
                (id,community_id,official_origin,url,checked_by,checked_at)
                VALUES(2,2,'https://real.example.invalid','https://real.example.invalid/plans',
                       'Owner','2026-11-25T12:00:00Z')""")
            legacy.execute("""INSERT INTO field_evidence
                (id,community_id,source_page_id,subject_kind,subject_key,field_name,
                 supporting_text,verified_by,verified_at)
                VALUES(2,2,2,'rental_offer','2','price_terms','Fixed test price',
                       'Owner','2026-11-25T12:00:00Z')""")
            legacy.execute(
                "INSERT INTO floor_plans(id,community_id,name) VALUES(2,2,'Real plan')")
            legacy.execute("""INSERT INTO rental_offers
                (id,community_id,floor_plan_id,lease_context,pricing_basis,
                 advertised_cents,qualifier,price_status,evidence_id)
                VALUES(2,2,2,'Test term','per_person',120000,'fixed','published_fixed',2)""")
            legacy.commit()
        finally:
            legacy.close()
        initialize(legacy_path)
        upgraded = connect(legacy_path)
        self.addCleanup(upgraded.close)
        self.assertEqual(upgraded.execute("SELECT count(*) FROM schema_migrations").fetchone(), (3,))
        self.assertTrue(all(row[0] and len(row[0]) == 64 for row in upgraded.execute(
            "SELECT checksum FROM schema_migrations")))
        self.assertEqual(upgraded.execute(
            "SELECT name FROM communities WHERE id=1").fetchone(), ("Preserved",))
        self.assertEqual(upgraded.execute(
            "SELECT financial_fingerprint FROM field_evidence WHERE id=2").fetchone(),
            (self.price_fp(120000, "published_fixed", "fixed", "per_person", "Test term"),))
        self.assertEqual(upgraded.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_multiple_offers_and_unknown_layout(self):
        self.offer()
        self.offer(id=2, pricing_basis="per_person")
        self.offer(id=3, floor_plan_id=2, pricing_basis="whole_unit")
        self.assertEqual(self.db.execute("SELECT bathroom_half_units FROM floor_plans ORDER BY id").fetchall(),
                         [(None,), (3,), (None,)])
        self.assertEqual(self.db.execute("SELECT advertised_cents, fees_review FROM rental_offers LIMIT 1").fetchone(),
                         (None, "unknown"))

    def test_relations_and_demo_boundary(self):
        for changes in (dict(floor_plan_id=9), dict(floor_plan_id=3), dict(price_status="demo"),
                        dict(pricing_basis="per_student"), dict(active=1),
                        dict(community_id=2, floor_plan_id=3)):
            with self.subTest(changes=changes), self.assertRaises(sqlite3.IntegrityError):
                self.offer(**changes)
        self.offer(community_id=2, floor_plan_id=3, price_status="demo", qualifier="fixed",
                   advertised_cents=100000, active=1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE communities SET is_demo=0 WHERE id=2")

    def test_direct_price_states(self):
        for key, (status, qualifier, amount) in enumerate([
            ("published_fixed", "fixed", 91000), ("published_starting", "starting", 95000),
            ("stale", "fixed", 90000), ("not_published", "unknown", None),
            ("verification_unavailable", "unknown", None), ("conflicting", "unknown", None)
        ], 1):
            with self.subTest(status=status):
                evidence = self.evidence(
                    "rental_offer", key, "price_terms",
                    financial_fingerprint=self.price_fp(amount, status, qualifier),
                )
                self.offer(id=key, price_status=status, qualifier=qualifier,
                           advertised_cents=amount, evidence_id=evidence)

    def test_money_type_and_price_consistency(self):
        evidence = self.evidence(
            "rental_offer", 1, "price_terms",
            financial_fingerprint=self.price_fp(100, "published_fixed", "fixed"),
        )
        fixed = dict(price_status="published_fixed", qualifier="fixed", evidence_id=evidence,
                     advertised_cents=100)
        for changes in ([dict(advertised_cents=x) for x in (None, -1, 0, 1.0, "100", b"100")]
                        + [dict(qualifier="starting"), dict(evidence_id=None), dict(lease_context=None),
                           dict(price_status="not_published"), dict(price_status="conflicting")]):
            with self.subTest(changes=changes), self.assertRaises(sqlite3.IntegrityError):
                self.offer(**(fixed | changes))

    def test_verification_is_field_and_subject_specific(self):
        fingerprint = self.price_fp(10000, "published_fixed", "fixed")
        wrong = [self.evidence("rental_offer", 2, "price_terms", financial_fingerprint=fingerprint),
                 self.evidence("rental_offer", 1, "mandatory_fee_review"),
                 self.evidence("floor_plan", 1, "layout")]
        for evidence in wrong:
            with self.subTest(evidence=evidence), self.assertRaises(sqlite3.IntegrityError):
                self.offer(price_status="published_fixed", qualifier="fixed",
                           advertised_cents=10000, evidence_id=evidence)
        price = self.evidence("rental_offer", 1, "price_terms", financial_fingerprint=fingerprint)
        with self.assertRaises(sqlite3.IntegrityError):
            self.offer(fees_review="complete", fees_review_evidence_id=price)
        community_evidence = self.evidence("community", 1, "identity")
        self.db.execute("UPDATE communities SET active=1, approved_by='Owner', approved_at=?, evidence_id=? WHERE id=1",
                        (STAMP, community_evidence))
        self.db.execute("UPDATE floor_plans SET active=1, approved_by='Owner', approved_at=?, evidence_id=? WHERE id=1",
                        (STAMP, wrong[2]))
        self.offer(price_status="published_fixed", qualifier="fixed", advertised_cents=10000,
                   evidence_id=price, fees_review="complete", fees_review_evidence_id=wrong[1],
                   approved_by="Owner", approved_at=STAMP, active=1)

    def test_source_boundaries_and_dates(self):
        for community, origin, url in [(1, ORIGIN, ORIGIN + ".other.invalid/a"),
                                       (2, ORIGIN, ORIGIN), (1, "https://other.invalid", "https://other.invalid")]:
            with self.subTest(url=url), self.assertRaises(sqlite3.IntegrityError):
                self.insert("source_pages", community_id=community, official_origin=origin, url=url,
                            checked_by="Owner", checked_at=STAMP)
        for stamp in ("bad", "2026-02-31T12:00:00Z", "2025-01-01T00:00:00Z"):
            with self.subTest(stamp=stamp), self.assertRaises(sqlite3.IntegrityError):
                self.evidence("community", 1, "name", verified_at=stamp)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE communities SET distance_miles=1 WHERE id=1")

    def test_fee_ownership(self):
        self.offer()
        for changes in (dict(owner_community_id=None), dict(floor_plan_id=1),
                        dict(owner_community_id=2), dict(owner_community_id=None, floor_plan_id=3)):
            with self.subTest(changes=changes), self.assertRaises(sqlite3.IntegrityError):
                self.fee(**changes)
        self.fee()
        self.fee(id=2, owner_community_id=None, floor_plan_id=1)
        self.fee(id=3, owner_community_id=None, rental_offer_id=1)

    def test_changes_to_reviewed_terms_require_new_evidence(self):
        price = self.evidence(
            "rental_offer", 1, "price_terms",
            financial_fingerprint=self.price_fp(90000, "published_fixed", "fixed"),
        )
        self.offer(evidence_id=price, price_status="published_fixed", qualifier="fixed", advertised_cents=90000)
        self.fee(evidence_id=self.evidence(
            "fee_item", 1, "fee_terms", financial_fingerprint=self.fee_fp(amount=5000)),
            amount_cents=5000)
        for sql in ("UPDATE rental_offers SET advertised_cents=91000",
                    "UPDATE fee_items SET frequency='monthly'",
                    "UPDATE field_evidence SET supporting_text='replacement'",
                    "UPDATE source_pages SET url=official_origin"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql)
        wrong_price = self.evidence(
            "rental_offer", 1, "price_terms", supporting_text="Wrong revised value",
            financial_fingerprint=self.price_fp(92000, "published_fixed", "fixed"),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "UPDATE rental_offers SET advertised_cents=91000, evidence_id=? WHERE id=1",
                (wrong_price,),
            )
        new_price = self.evidence(
            "rental_offer", 1, "price_terms", supporting_text="Revised price",
            financial_fingerprint=self.price_fp(91000, "published_fixed", "fixed"),
        )
        self.db.execute("UPDATE rental_offers SET advertised_cents=91000, evidence_id=?", (new_price,))
        self.db.execute("UPDATE rental_offers SET price_status='stale' WHERE id=1")
        self.assertEqual(self.db.execute(
            "SELECT price_status FROM rental_offers WHERE id=1").fetchone(), ("stale",))
        wrong_fee = self.evidence(
            "fee_item", 1, "fee_terms", supporting_text="Wrong revised fee",
            financial_fingerprint=self.fee_fp(amount=6000),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE fee_items SET amount_cents=5500, evidence_id=? WHERE id=1",
                            (wrong_fee,))
        correct_fee = self.evidence(
            "fee_item", 1, "fee_terms", supporting_text="Correct revised fee",
            financial_fingerprint=self.fee_fp(amount=5500),
        )
        self.db.execute("UPDATE fee_items SET amount_cents=5500, evidence_id=? WHERE id=1",
                        (correct_fee,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM field_evidence").fetchone(), (6,))

    def test_active_hierarchy_rejects_orphaned_student_visible_rows(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE floor_plans SET active=1 WHERE id=1")
        self.offer(community_id=2, floor_plan_id=3, price_status="demo", qualifier="fixed",
                   advertised_cents=100000, active=1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE floor_plans SET active=0 WHERE id=3")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE communities SET active=0 WHERE id=2")

    def test_fee_constraints(self):
        evidence = self.evidence(
            "fee_item", 1, "fee_terms", financial_fingerprint=self.fee_fp(
                frequency="monthly", scope="per_unit", mandatory="mandatory",
                inclusion="additional", applicability="applicable", payer="specified_share",
                quantity=1, numerator=1, denominator=3),
        )
        for changes in (dict(frequency="weekly"), dict(scope="all"), dict(inclusion="free"),
                        dict(mandatory_status="no"), dict(amount_cents="50"), dict(amount_cents=-2),
                        dict(payer="leaseholder", scope="per_unit"), dict(quantity=1),
                        dict(applicability="applicable"), dict(share_numerator=1),
                        dict(evidence_id=evidence, payer="specified_share", scope="per_unit",
                             share_numerator=3, share_denominator=2)):
            with self.subTest(changes=changes), self.assertRaises(sqlite3.IntegrityError):
                self.fee(**changes)
        self.fee(evidence_id=evidence, scope="per_unit", payer="specified_share",
                 share_numerator=1, share_denominator=3, quantity=1, applicability="applicable",
                 frequency="monthly", inclusion="additional", mandatory_status="mandatory")
        self.fee(id=2, inclusion="included", frequency="one_time")
        self.assertEqual(self.db.execute("SELECT amount_cents, quantity FROM fee_items WHERE id=2").fetchone(),
                         (None, None))

    def test_amenities(self):
        self.insert("amenities", id=1, code="gym", label="Gym")
        self.insert("community_amenities", community_id=1, amenity_id=1, presence="present")
        for plan, value in [(1, "absent"), (2, "unknown")]:
            self.insert("floor_plan_amenities", community_id=1, floor_plan_id=plan, amenity_id=1, presence=value)
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert("community_amenities", community_id=1, amenity_id=1, presence="unknown")
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert("community_amenities", community_id=2, amenity_id=1, presence="maybe")
