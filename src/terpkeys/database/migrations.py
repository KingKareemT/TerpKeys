"""Initialize an explicitly chosen database with packaged, numbered SQL files."""

from contextlib import closing
from hashlib import sha256
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
import sqlite3

from .connection import connect


def _migration_authorizer(action, arg1, arg2, database, trigger):
    if action in (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _apply_script(connection: sqlite3.Connection, script: str) -> None:
    # executescript() can implicitly commit. Keep DDL and tracking in one transaction.
    start = 0
    for end, char in enumerate(script, 1):
        if char == ";" and sqlite3.complete_statement(script[start:end]):
            connection.execute(script[start:end])
            start = end
    if script[start:].strip():
        raise ValueError("Expected a complete, semicolon-terminated migration")


def _migrate(connection: sqlite3.Connection, directory: Traversable) -> None:
    scripts = sorted(p.name for p in directory.iterdir() if p.name.endswith(".sql"))
    if not scripts or any(not name.startswith(f"{i:03d}_")
                          for i, name in enumerate(scripts, 1)):
        raise ValueError("Expected sequential migrations starting at 001")
    contents = {name: directory.joinpath(name).read_text(encoding="utf-8") for name in scripts}
    checksums = {name: sha256(contents[name].encode("utf-8")).hexdigest() for name in scripts}
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY, filename TEXT NOT NULL UNIQUE,
                checksum TEXT NOT NULL,
                applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) STRICT
        """)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(schema_migrations)")}
        if "checksum" not in columns:
            # Databases created before checksum tracking adopt the current packaged
            # migration bytes once. Every later initialization verifies them.
            connection.execute("ALTER TABLE schema_migrations ADD COLUMN checksum TEXT")
            for version, filename in connection.execute(
                    "SELECT version, filename FROM schema_migrations ORDER BY version"):
                if version > len(scripts) or scripts[version - 1] != filename:
                    raise ValueError("Database migration history differs from packaged migrations")
                connection.execute("UPDATE schema_migrations SET checksum=? WHERE version=?",
                                   (checksums[filename], version))
        connection.execute("""CREATE TRIGGER IF NOT EXISTS schema_migration_checksum_required
            BEFORE INSERT ON schema_migrations
            WHEN NEW.checksum IS NULL OR length(NEW.checksum) <> 64
            BEGIN SELECT RAISE(ABORT, 'Invalid migration checksum'); END""")
        connection.execute("""CREATE TRIGGER IF NOT EXISTS schema_migration_history_immutable
            BEFORE UPDATE ON schema_migrations
            BEGIN SELECT RAISE(ABORT, 'Migration history is immutable'); END""")
        connection.execute("""CREATE TRIGGER IF NOT EXISTS schema_migration_history_no_delete
            BEFORE DELETE ON schema_migrations
            BEGIN SELECT RAISE(ABORT, 'Migration history is immutable'); END""")
        applied = connection.execute(
            "SELECT version, filename, checksum FROM schema_migrations ORDER BY version"
        ).fetchall()
        expected = [(version, name, checksums[name])
                    for version, name in enumerate(scripts[:len(applied)], 1)]
        if applied != expected:
            raise ValueError("Database migration history differs from packaged migrations")
        for version, name in enumerate(scripts[len(applied):], len(applied) + 1):
            connection.set_authorizer(_migration_authorizer)
            try:
                _apply_script(connection, contents[name])
            finally:
                connection.set_authorizer(None)
            connection.execute(
                "INSERT INTO schema_migrations(version, filename, checksum) VALUES (?, ?, ?)",
                (version, name, checksums[name]),
            )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def initialize(path: str | Path) -> None:
    """Apply all pending migrations atomically. Re-running preserves existing records."""
    with closing(connect(path)) as connection:
        _migrate(connection, files("terpkeys.database").joinpath("sql"))
