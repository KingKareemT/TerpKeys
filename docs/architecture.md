# Architecture

The src/terpkeys package contains the Flask application factory, page/API/listing blueprints, domain models, SQLite repository, and deterministic services. Jinja templates and local static assets implement the approved student experience.

Database initialization and seeding are explicit maintenance commands. Student requests use read-only connections, validate migration checksums, and close connections during teardown. Preserve all numbered SQL migrations unchanged.

Configuration uses TERPKEYS_DATABASE and TERPKEYS_DEMO_MODE. Price, fee, and review freshness default provisionally to 30 days and can be configured through TERPKEYS_PRICE_MAX_AGE_DAYS, TERPKEYS_FEE_MAX_AGE_DAYS, and TERPKEYS_REVIEW_MAX_AGE_DAYS.

The local launcher binds only to 127.0.0.1 with debug/reload disabled. Request-size and trusted-host checks, escaped templates, DOM textContent, and validated contact origins support safe local rendering. Comparison reconstructs current offers on the server. Answers/results/selections use tab-scoped sessionStorage. No accounts, analytics, operational AI, or external housing lookups are required.

See [database](housing_database.md), [recommendations](recommendation_engine.md), and [API](api.md).
