from contextlib import chdir, closing
from datetime import timedelta
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from flask import g, request

from terpkeys.app import create_app
from terpkeys.config import FreshnessNotConfigured, get_freshness_policy
from terpkeys.database.connection import connect
from terpkeys.database.migrations import initialize
from terpkeys.database.repository import HousingRepository
from terpkeys.database.seed import seed_database
from terpkeys.database.web import DatabaseUnavailable, get_db, get_repository


SOURCE = Path(__file__).resolve().parents[1] / "legacy/terminal/apartments.txt"
POLICY = dict(PRICE_MAX_AGE_DAYS=2, FEE_MAX_AGE_DAYS=3, REVIEW_MAX_AGE_DAYS=4)


class WebTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.database = self.root / "housing.sqlite3"
        self.app = self.make_app()

    def make_app(self, **overrides):
        return create_app(dict(TESTING=True, DATABASE=self.database) | overrides)

    def seed(self):
        seed_database(self.database, SOURCE)

    def add_database_route(self, app=None, connections=None):
        app = app or self.app

        def read():
            connection = get_db()
            if connections is not None:
                connections.append(connection)
            repository = get_repository()
            rows = repository.list_recommendation_communities(demo=app.config["DEMO_MODE"])
            return {"count": len(rows)}

        app.add_url_rule("/test/database", view_func=read)

    def test_factory_defaults_and_initial_routes_without_database_access(self):
        with patch("terpkeys.database.web.connect") as opener:
            client = self.app.test_client()
            for path in ("/", "/find", "/?demo=true", "/find?DEMO_MODE=true"):
                response = client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"University of Maryland", response.data)
                self.assertIn(b"REAL DATA MODE", response.data)
                self.assertIn("text/html", response.content_type)
            opener.assert_not_called()
        self.assertFalse(self.database.exists())
        self.assertFalse(self.app.config["DEMO_MODE"])
        self.assertFalse(self.app.debug)
        self.assertEqual(self.app.config["PRICE_MAX_AGE_DAYS"], 30)
        self.assertEqual(client.post("/api/recommendations").status_code, 415)

    def test_isolated_apps_and_explicit_demo_mode(self):
        demo = self.make_app(DEMO_MODE=True, **POLICY)
        demo.config["TRUSTED_HOSTS"].append("test.invalid")
        self.assertNotIn("test.invalid", self.app.config["TRUSTED_HOSTS"])
        self.assertFalse(self.app.config["DEMO_MODE"])
        self.assertEqual(self.app.config["PRICE_MAX_AGE_DAYS"], 30)
        for route in ("/", "/find"):
            self.assertIn(b"FICTIONAL DEMONSTRATION MODE", demo.test_client().get(route).data)
        with demo.app_context():
            self.assertEqual(get_freshness_policy(), dict(price_max_age=timedelta(days=2),
                             fee_max_age=timedelta(days=3), review_max_age=timedelta(days=4)))

    def test_owner_environment_and_test_override_isolation(self):
        with patch.dict(os.environ, {"TERPKEYS_DEMO_MODE": "true",
                                     "TERPKEYS_DATABASE": str(self.database)}, clear=True):
            configured = create_app()
            self.assertTrue(configured.config["DEMO_MODE"])
            self.assertEqual(configured.config["DATABASE"], self.database.resolve())
            self.assertFalse(create_app({"TESTING": True}).config["DEMO_MODE"])
        with patch.dict(os.environ, {"TERPKEYS_DEMO_MODE": "yes"}, clear=True):
            with self.assertRaises(ValueError):
                create_app()

    def test_invalid_configuration(self):
        invalid = [dict(DEMO_MODE="false"), dict(DEMO_MODE=1), dict(DEBUG=1), dict(TESTING="true"),
                   dict(DATABASE=None), dict(DATABASE=""), dict(DATABASE=" "),
                   dict(DATABASE=17), dict(DATABASE=":memory:"), dict(DATABASE="file:example?mode=rw"),
                   dict(MAX_CONTENT_LENGTH=0), dict(MAX_CONTENT_LENGTH=True),
                   dict(MAX_FORM_MEMORY_SIZE=-1), dict(MAX_FORM_PARTS="50"),
                   dict(PRICE_MAX_AGE_DAYS=None)]
        for key in POLICY:
            for value in (-1, True, 1.5, "30", 1000000000):
                invalid.append(POLICY | {key: value})
        for config in invalid:
            with self.subTest(config=config), self.assertRaises(ValueError):
                self.make_app(**config)

    def test_provisional_default_zero_and_unconfigured_freshness(self):
        with self.app.app_context():
            self.assertEqual(set(get_freshness_policy().values()), {timedelta(days=30)})
        with self.make_app(**dict.fromkeys(POLICY, 0)).app_context():
            self.assertEqual(set(get_freshness_policy().values()), {timedelta(0)})
        with self.make_app(**dict.fromkeys(POLICY, None)).app_context(), self.assertRaises(FreshnessNotConfigured):
            get_freshness_policy()

    def test_relative_database_paths_do_not_follow_working_directory(self):
        with patch("terpkeys.config.PROJECT_ROOT", self.root):
            first = self.make_app(DATABASE="housing.sqlite3")
            elsewhere = self.root / "elsewhere"
            elsewhere.mkdir()
            with chdir(elsewhere):
                second = self.make_app(DATABASE="housing.sqlite3")
        self.assertEqual(first.config["DATABASE"], self.database.resolve())
        self.assertEqual(first.config["DATABASE"], second.config["DATABASE"])

    def test_lazy_connection_repository_reuse_and_teardown(self):
        initialize(self.database)
        with self.app.app_context():
            self.assertNotIn("housing_db", g)
            connection = get_db()
            self.assertIs(connection, get_db())
            self.assertIs(get_repository(), get_repository())
            self.assertIs(get_repository().connection, connection)
            self.assertIsNone(connection.row_factory)
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
        with self.app.app_context():
            self.assertIsNot(get_db(), connection)

    def test_request_connections_are_distinct_and_closed(self):
        initialize(self.database)
        connections = []
        self.add_database_route(connections=connections)
        client = self.app.test_client()
        self.assertEqual(client.get("/test/database").status_code, 200)
        self.assertEqual(client.get("/test/database").status_code, 200)
        self.assertIsNot(connections[0], connections[1])
        for connection in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")

    def test_foreign_keys_and_read_only_protection(self):
        self.seed()
        before = sha256(self.database.read_bytes()).digest()
        with self.app.app_context():
            connection = get_db()
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone(), (1,))
            self.assertEqual(connection.execute("PRAGMA query_only").fetchone(), (1,))
            for sql in ("DELETE FROM communities", "CREATE TABLE unwanted(x)", "PRAGMA user_version=9"):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.OperationalError):
                    connection.execute(sql)
            connection.rollback()
            # mode=ro remains protection even if query_only is accidentally disabled.
            connection.execute("PRAGMA query_only=OFF")
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("UPDATE communities SET name='changed'")
            self.assertEqual(connection.total_changes, 0)
        self.assertEqual(before, sha256(self.database.read_bytes()).digest())

    def test_read_only_helper_quotes_path_and_does_not_create_missing_file(self):
        special = self.root / "housing # sample.sqlite3"
        initialize(special)
        with closing(connect(special, read_only=True)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM communities").fetchone(), (0,))
        missing = self.root / "missing.sqlite3"
        with self.assertRaises(sqlite3.OperationalError):
            connect(missing, read_only=True)
        self.assertFalse(missing.exists())
        with self.assertRaises(ValueError):
            connect(missing, read_only="true")

    def test_default_helper_retains_writable_behavior(self):
        with closing(connect(self.database)) as connection:
            connection.execute("CREATE TABLE sample(value INTEGER REFERENCES sample(value))")
            connection.commit()
            self.assertEqual(connection.execute("PRAGMA query_only").fetchone(), (0,))
        self.assertTrue(self.database.is_file())

    def test_missing_database_safe_response_and_no_creation(self):
        self.add_database_route()
        response = self.app.test_client().get("/test/database")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["error"], "database_missing")
        self.assertNotIn(str(self.database), response.text)
        self.assertFalse(self.database.exists())

    def test_inaccessible_database_safe_response(self):
        initialize(self.database)
        self.add_database_route()
        # Deterministic permission denial; Windows ACLs vary by test account.
        with patch("terpkeys.database.web.connect", side_effect=PermissionError("private path")):
            response = self.app.test_client().get("/test/database")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["error"], "database_inaccessible")
        self.assertNotIn("private path", response.text)

    def test_invalid_database_file_and_directory(self):
        self.add_database_route()
        self.database.write_bytes(b"this is not SQLite")
        before = self.database.read_bytes()
        response = self.app.test_client().get("/test/database")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["error"], "database_invalid")
        self.assertEqual(self.database.read_bytes(), before)
        other = self.make_app(DATABASE=self.root)
        self.add_database_route(other)
        self.assertEqual(other.test_client().get("/test/database").json["error"], "database_invalid")

    def test_empty_sqlite_database_is_not_initialized(self):
        with closing(connect(self.database)) as connection:
            connection.execute("CREATE TABLE unrelated(value TEXT)")
            connection.commit()
        before = sha256(self.database.read_bytes()).digest()
        with self.app.app_context(), self.assertRaises(DatabaseUnavailable) as caught:
            get_db()
        self.assertEqual(caught.exception.reason, "invalid")
        self.assertEqual(before, sha256(self.database.read_bytes()).digest())

    def test_incomplete_schema_is_rejected_and_failed_connection_closed(self):
        initialize(self.database)
        with closing(connect(self.database)) as connection:
            connection.execute("DROP TABLE amenities")
            connection.commit()
        reader = connect(self.database, read_only=True)
        with patch("terpkeys.database.web.connect", return_value=reader):
            with self.app.app_context(), self.assertRaises(DatabaseUnavailable):
                get_db()
        with self.assertRaises(sqlite3.ProgrammingError):
            reader.execute("SELECT 1")

    def test_migration_checksum_mismatch_is_not_repaired(self):
        initialize(self.database)
        with closing(connect(self.database)) as connection:
            connection.execute("DROP TRIGGER schema_migration_history_immutable")
            connection.execute("UPDATE schema_migrations SET checksum=? WHERE version=1", ("0" * 64,))
            connection.commit()
        before = sha256(self.database.read_bytes()).digest()
        with self.app.app_context(), self.assertRaises(DatabaseUnavailable):
            get_db()
        self.assertEqual(before, sha256(self.database.read_bytes()).digest())

    def test_snapshot_and_caller_transaction_ownership(self):
        self.seed()
        with self.app.app_context():
            repository = get_repository()
            connection = repository.connection
            self.assertEqual(len(repository.list_recommendation_communities(demo=True)), 8)
            self.assertFalse(connection.in_transaction)
            connection.execute("BEGIN DEFERRED")
            self.assertEqual(len(repository.list_recommendation_communities(demo=True)), 8)
            self.assertTrue(connection.in_transaction)
            with patch.object(repository, "get_community_details", side_effect=sqlite3.DatabaseError("failed")):
                with self.assertRaises(sqlite3.DatabaseError):
                    repository.list_recommendation_communities(demo=True)
            self.assertTrue(connection.in_transaction)
            connection.rollback()

    def test_real_demo_separation_and_contents_preserved(self):
        self.seed()
        before = sha256(self.database.read_bytes()).digest()
        demo = self.make_app(DEMO_MODE=True)
        self.add_database_route()
        self.add_database_route(demo)
        self.assertEqual(self.app.test_client().get("/test/database?demo=true").json, {"count": 0})
        self.assertEqual(demo.test_client().get("/test/database").json, {"count": 8})
        self.assertEqual(before, sha256(self.database.read_bytes()).digest())

    def test_safe_sqlite_error_and_cleanup(self):
        initialize(self.database)
        connections = []

        def fail():
            connections.append(get_db())
            raise sqlite3.OperationalError("private SQL and path")

        self.app.add_url_rule("/test/fail", view_func=fail)
        with self.assertLogs(self.app.logger, level="ERROR"):
            response = self.app.test_client().get("/test/fail")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private SQL", response.text)
        with self.assertRaises(sqlite3.ProgrammingError):
            connections[0].execute("SELECT 1")

    def test_safe_unexpected_error_and_cleanup(self):
        initialize(self.database)
        app = self.make_app(TESTING=False)
        connections = []

        def fail():
            connections.append(get_db())
            raise RuntimeError("private diagnostic")

        app.add_url_rule("/test/fail", view_func=fail)
        with self.assertLogs(app.logger, level="ERROR"):
            response = app.test_client().get("/test/fail")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json["error"], "internal_error")
        self.assertNotIn("private diagnostic", response.text)
        with self.assertRaises(sqlite3.ProgrammingError):
            connections[0].execute("SELECT 1")

    def test_http_errors_preserve_status_and_method_headers(self):
        client = self.app.test_client()
        self.assertEqual(client.get("/missing").status_code, 404)
        response = client.post("/find")
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"budget", response.data.lower())
        self.assertEqual(client.get("/", headers={"Host": "untrusted.example"}).status_code, 400)

    def test_freshness_missing_has_safe_response(self):
        app = self.make_app(**dict.fromkeys(POLICY, None))
        app.add_url_rule("/test/policy", view_func=get_freshness_policy)
        response = app.test_client().get("/test/policy")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["error"], "freshness_not_configured")

    def test_request_size_limit_on_declared_and_streamed_bodies(self):
        app = self.make_app(MAX_CONTENT_LENGTH=32)
        app.add_url_rule("/test/body", view_func=lambda: request.get_data(), methods=["POST"])
        client = app.test_client()
        self.assertEqual(client.post("/test/body", data=b"a" * 32).status_code, 200)
        self.assertEqual(client.post("/api/recommendations", data=b"a" * 33,
                                     content_type="application/json").status_code, 413)
        for route in ("/", "/test/body"):
            response = client.open(route, method="POST" if route.endswith("body") else "GET", data=b"a" * 33)
            self.assertEqual(response.status_code, 413)
        response = client.post("/test/body", data=b"a" * 33,
                               environ_overrides={"CONTENT_LENGTH": "", "wsgi.input_terminated": True})
        # Werkzeug caps an unknown-length stream at the configured limit. A
        # subsequent read raises 413; get_data alone returns the bounded bytes.
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"a" * 32)

    def test_form_part_limit(self):
        app = self.make_app(MAX_FORM_PARTS=2)
        app.add_url_rule("/test/form", view_func=lambda: dict(request.form), methods=["POST"])
        response = app.test_client().post("/test/form", data={"a": "1", "b": "2", "c": "3"},
                                          content_type="multipart/form-data")
        self.assertEqual(response.status_code, 413)

    def test_offline_without_ai_or_external_processes(self):
        self.seed()
        with (patch("socket.socket", side_effect=AssertionError("network prohibited")),
              patch("socket.getaddrinfo", side_effect=AssertionError("DNS prohibited")),
              patch("subprocess.Popen", side_effect=AssertionError("external process prohibited"))):
            app = self.make_app(DEMO_MODE=True)
            self.add_database_route(app)
            client = app.test_client()
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/find").status_code, 200)
            self.assertEqual(client.get("/test/database").json, {"count": 8})

    def test_startup_is_loopback_without_debugger_or_reloader(self):
        from terpkeys.__main__ import main
        with patch("terpkeys.__main__.create_app") as factory:
            main()
        factory.return_value.run.assert_called_once_with(host="127.0.0.1", port=5000,
            debug=False, use_debugger=False, use_reloader=False, load_dotenv=False)


if __name__ == "__main__":
    unittest.main()
