"""SQLite connections for TerpKeys. The caller owns and closes the connection."""

import sqlite3
from pathlib import Path


def connect(path: str | Path, *, read_only: bool = False) -> sqlite3.Connection:
    """Open a caller-owned connection; read-only mode never creates the database.

    The default preserves the migration, seed and administration write contract.
    URI quoting keeps characters such as '?' and '#' in filenames literal.
    """
    if type(read_only) is not bool:
        raise ValueError("read_only must be a boolean")
    if read_only:
        connection = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    else:
        connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise RuntimeError("SQLite foreign-key enforcement is required")
        if read_only:
            connection.execute("PRAGMA query_only = ON")
    except BaseException:
        connection.close()
        raise
    return connection
