"""Lazy read-only access for student requests; no initialization or migration."""

from hashlib import sha256
from importlib.resources import files
import sqlite3
from stat import S_ISREG

from flask import current_app, g

from .connection import connect
from .repository import HousingRepository


class DatabaseUnavailable(RuntimeError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _validate_schema(connection: sqlite3.Connection) -> None:
    required = {"schema_migrations", "communities", "floor_plans", "rental_offers",
                "fee_items", "amenities", "community_amenities", "floor_plan_amenities",
                "source_pages", "field_evidence"}
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not required <= tables:
        raise DatabaseUnavailable("invalid")
    directory = files("terpkeys.database").joinpath("sql")
    names = sorted(p.name for p in directory.iterdir() if p.name.endswith(".sql"))
    expected = [(i, name, sha256(directory.joinpath(name).read_text(encoding="utf-8").encode("utf-8")).hexdigest())
                for i, name in enumerate(names, 1)]
    actual = connection.execute(
        "SELECT version, filename, checksum FROM schema_migrations ORDER BY version"
    ).fetchall()
    if actual != expected:
        raise DatabaseUnavailable("invalid")


def get_db() -> sqlite3.Connection:
    if "housing_db" in g:
        return g.housing_db
    connection = None
    try:
        path = current_app.config["DATABASE"]
        if not S_ISREG(path.stat().st_mode):
            raise DatabaseUnavailable("invalid")
        connection = connect(path, read_only=True)
        _validate_schema(connection)
    except FileNotFoundError as error:
        raise DatabaseUnavailable("missing") from error
    except OSError as error:
        raise DatabaseUnavailable("inaccessible") from error
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xff
        reason = "invalid" if code in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT,
                                       sqlite3.SQLITE_ERROR) else "inaccessible"
        raise DatabaseUnavailable(reason) from error
    else:
        g.housing_db = connection
        return connection
    finally:
        if connection is not None and "housing_db" not in g:
            connection.close()


def get_repository() -> HousingRepository:
    if "housing_repository" not in g:
        g.housing_repository = HousingRepository(get_db())
    return g.housing_repository


def close_db(error=None) -> None:
    g.pop("housing_repository", None)
    connection = g.pop("housing_db", None)
    if connection is not None:
        # Never commit: the repository releases its own snapshots, and closing
        # rolls back any remaining transaction owned by this request.
        connection.close()
