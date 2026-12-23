"""Owner-controlled local settings with provisional review windows."""

from datetime import timedelta
from pathlib import Path

from flask import current_app


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRESHNESS_KEYS = ("PRICE_MAX_AGE_DAYS", "FEE_MAX_AGE_DAYS", "REVIEW_MAX_AGE_DAYS")


class FreshnessNotConfigured(RuntimeError):
    """Recommendations require an explicit owner-selected review policy."""


def configure(app, overrides=None):
    app.config.from_mapping(
        DATABASE="data/terpkeys.sqlite3",
        DEMO_MODE=False,
        # Provisional implementation defaults; the owner can configure these
        # together through TERPKEYS_* environment variables or factory overrides.
        PRICE_MAX_AGE_DAYS=30,
        FEE_MAX_AGE_DAYS=30,
        REVIEW_MAX_AGE_DAYS=30,
        MAX_CONTENT_LENGTH=16 * 1024,
        MAX_FORM_MEMORY_SIZE=16 * 1024,
        MAX_FORM_PARTS=50,
        DEBUG=False,
        TESTING=False,
        TRUSTED_HOSTS=["localhost", "127.0.0.1", "[::1]"],
    )
    # Explicit factory overrides isolate tests from the owner's environment.
    if overrides is None:
        app.config.from_prefixed_env(prefix="TERPKEYS")
    else:
        app.config.update(overrides)
    for key in ("DEMO_MODE", "DEBUG", "TESTING"):
        if type(app.config[key]) is not bool:
            raise ValueError(f"{key} must be a boolean")
    for key in ("MAX_CONTENT_LENGTH", "MAX_FORM_MEMORY_SIZE", "MAX_FORM_PARTS"):
        if type(app.config[key]) is not int or app.config[key] <= 0:
            raise ValueError(f"{key} must be a positive integer")
    ages = [app.config[key] for key in FRESHNESS_KEYS]
    for key, age in zip(FRESHNESS_KEYS, ages):
        if age is not None and (type(age) is not int or not 0 <= age <= 999999999):
            raise ValueError(f"{key} must be a nonnegative integer number of days or None")
    if any(age is not None for age in ages) and any(age is None for age in ages):
        raise ValueError("Configure all three freshness windows together")
    database = app.config["DATABASE"]
    if not isinstance(database, (str, Path)) or not str(database).strip():
        raise ValueError("DATABASE must be a filesystem path")
    if str(database) == ":memory:" or str(database).startswith("file:"):
        raise ValueError("DATABASE must name an existing file, not a SQLite URI or memory database")
    path = Path(database).expanduser()
    app.config["DATABASE"] = (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


def get_freshness_policy() -> dict[str, timedelta]:
    """Translate configured provisional windows for the existing service."""
    ages = [current_app.config[key] for key in FRESHNESS_KEYS]
    if any(age is None for age in ages):
        raise FreshnessNotConfigured("An explicit freshness policy is required")
    return dict(zip(("price_max_age", "fee_max_age", "review_max_age"),
                    (timedelta(days=age) for age in ages)))
