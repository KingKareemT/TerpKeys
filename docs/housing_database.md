# TerpKeys Housing Database

## Purpose and scope

The TerpKeys housing database stores manually verified housing facts for University of Maryland, College Park students. It runs locally through Python's standard-library `sqlite3` module and requires no database server or paid service.

The database layer provides schema migrations, typed domain models, financial validation, provenance, repository operations, and a reproducible fictional dataset. Part 5 consumes this layer through the recommendation and affordability services documented in `docs/recommendation_engine.md`.

Real housing facts must come from an official property website and receive manual review before activation. AI is not required and cannot approve records, calculate affordability, or modify verified data.

## Architecture

The database is a normalized SQLite schema with foreign-key enforcement enabled by every connection returned from `terpkeys.database.connection.connect()`.

```text
communities
├── floor_plans
│   ├── rental_offers
│   │   └── fee_items
│   ├── fee_items
│   └── floor_plan_amenities ── amenities
├── fee_items
├── community_amenities ─────── amenities
├── source_pages
│   └── field_evidence
└── geographic provenance fields
```

`schema_migrations` tracks migration versions, filenames, SHA-256 checksums, and application times. Migration history is immutable after insertion.

### Implemented tables

| Table | Purpose |
|---|---|
| `communities` | Property identity, official origin, contact state, fictional status, geographic data, approval, and activation |
| `floor_plans` | Community layouts, bedrooms, half-bathroom units, square footage, availability, approval, and activation |
| `rental_offers` | Advertised amount, pricing basis, qualifier, verification state, lease context, mandatory-fee review, and legacy identifier |
| `fee_items` | Individually scoped fees and their amount, recurrence, payer, inclusion, applicability, and allocation evidence |
| `amenities` | Standard amenity codes and labels |
| `community_amenities` | Present, absent, or unknown community-level amenity observations |
| `floor_plan_amenities` | Present, absent, or unknown floor-plan-level amenity observations |
| `source_pages` | Manually checked official pages belonging to the correct community origin |
| `field_evidence` | Field-level source excerpts, reviewers, timestamps, and optional financial fingerprints |
| `schema_migrations` | Applied migration history and checksums |

Foreign keys prevent cross-community plan, offer, fee, source, and evidence relationships. Fee rows require exactly one owner: a community, floor plan, or rental offer.

## Migrations and initialization

Migration SQL is stored in `src/terpkeys/database/sql/` and packaged through the `terpkeys.database` package-data configuration in `pyproject.toml`.

`initialize(path)` performs the following work atomically:

1. Opens the explicitly selected database with foreign keys enabled.
2. Discovers sequential SQL migrations beginning with `001_`.
3. Calculates each migration's SHA-256 checksum.
4. Verifies the recorded filename and checksum of every applied migration.
5. Applies pending migrations inside one immediate transaction.
6. Records the new version only after its SQL succeeds.
7. Rolls back schema, data, and tracking changes together after a failure.

Databases created before checksum tracking adopt the current checksums once during their first upgraded initialization. Later changes to applied SQL are rejected.

Command Prompt initialization:

```cmd
set PYTHONPATH=src
.venv\Scripts\python.exe -B -c "from terpkeys.database.migrations import initialize; initialize(r'data\terpkeys-fictional-demo.sqlite3')"
```

PowerShell initialization:

```powershell
$env:PYTHONPATH = 'src'
& '.\.venv\Scripts\python.exe' -B -c "from terpkeys.database.migrations import initialize; initialize(r'data\terpkeys-fictional-demo.sqlite3')"
```

Repeated initialization is safe. It verifies history and applies only pending migrations.

## Domain models

`src/terpkeys/domain/housing.py` defines immutable typed dataclasses:

- `Community`
- `FloorPlan`
- `RentalOffer`
- `FeeItem`
- `Amenity`
- `AmenityObservation`
- `SourcePage`
- `FieldEvidence`

It also defines enumerations for pricing basis, price qualifier, price status, fee frequency, fee scope, mandatory status, inclusion, applicability, payer, amenity presence, contact status, and fee-review completeness.

Domain validation is independent of SQL persistence. SQLite repeats the high-risk constraints so invalid direct SQL cannot bypass financial and relationship rules.

## Financial representation

### Money

All monetary amounts use positive integer cents. For example, `$1,190.00` is stored as `119000`. `NULL` and Python `None` represent an unknown amount. Floating-point, text, zero, negative, and binary monetary values are rejected.

### Bathrooms

Bathrooms use integer half-bathroom units:

| Stored value | Display value |
|---:|---:|
| `2` | 1 bathroom |
| `3` | 1.5 bathrooms |
| `4` | 2 bathrooms |
| `NULL` | Unknown |

`FloorPlan.bathrooms` converts half-units to `Decimal` without floating-point rounding.

### Rental pricing bases

- `per_bedroom`
- `per_person`
- `whole_unit`

These bases are never converted into one another. A whole-unit price is never divided by an assumed roommate count.

### Price states

| `PriceStatus` | Meaning |
|---|---|
| `published_fixed` | A manually verified fixed advertised amount with lease context |
| `published_starting` | A verified lower-bound advertisement whose exact price remains unconfirmed |
| `stale` | A previously observed amount that no longer satisfies the review policy |
| `not_published` | Manual review confirmed that a price is not published |
| `verification_unavailable` | The current price could not be verified |
| `conflicting` | Official information conflicts or is ambiguous |
| `demo` | A fictional development value |

Only `published_fixed` can return a confirmed base amount, and only when it has matching evidence and falls within the caller's configurable review window. Recency does not independently promote any other state to confirmed.

Every unconfirmed base price uses the exact primary label `Contact Needed`. This includes starting, stale, unpublished, unavailable, conflicting, and demonstration prices.

### Financial evidence fingerprints

Price evidence stores a canonical fingerprint of:

- Advertised amount
- Pricing basis
- Price qualifier
- Lease context

Fee evidence stores a canonical fingerprint of:

- Owner type and identifier
- Fee name and amount
- Frequency and scope
- Mandatory and inclusion status
- Applicability and payer
- Quantity and any documented fraction

Python validation and SQLite triggers both require the evidence fingerprint to match the actual structured values. Changing a price amount or fee term requires a new matching evidence record. A fixed price may be marked stale without inventing new source evidence because staleness is an application verification state rather than a changed advertisement.

Part 5 adds a separate read-time `mandatory_fees_v2` review fingerprint. It binds the applicable fee set to the rental offer's financial context and price-evidence identity, plus every fee's terms, ownership, evidence, activation, and approval state. Relevant offer or fee changes invalidate the review and require renewed manual review. Older review fingerprints cannot establish complete verified costs. This fingerprint proves consistency with the recorded set. It cannot reveal a charge omitted from both manual collection and that reviewed set.

## Fee semantics

Each fee belongs to exactly one community, floor plan, or rental offer.

Supported dimensions include:

- Frequency: monthly, one-time, annual, other, or unknown
- Scope: per-person, per-bedroom, per-unit, or unknown
- Mandatory status: mandatory, optional, or unknown
- Inclusion: included, additional, or unknown
- Applicability: applicable, not applicable, or unknown
- Payer: leaseholder, documented share, whole unit, or unknown

An unknown amount remains `NULL`. An unknown fee does not become zero. One-time fees are not converted into monthly charges. Included fees are not added again. Whole-unit fees are not assigned to an individual without an official allocation rule.

`RentalOffer.fees_review` is either `unknown` or `complete`. `complete` requires separate `mandatory_fee_review` evidence. The absence of fee rows does not establish that mandatory fees are absent. The Part 5 engine treats `FeesReview.UNKNOWN`, obsolete fingerprints, and reviews that predate relevant financial evidence as unresolved cost information.

## Official sources and approval

A real community has an approved website origin. `source_pages` accepts only that origin or a path beneath it. Each source observation records who checked it and when.

`field_evidence` records the community, target entity, target key, field name, supporting text, reviewer, and verification time. Source observations and evidence rows are immutable. Corrections create new observations and evidence.

Active real communities, floor plans, offers, fees, and amenity observations require approval information and appropriate evidence. Active children require active parents. Direct parent deactivation is blocked while active children remain.

Software validation cannot determine whether a human-entered excerpt truthfully represents an official page. That semantic verification remains an owner responsibility.

Geographic provenance is stored separately from housing-fact evidence. A distance or coordinate requires a geographic provenance description and cannot act as official rent, amenity, or contact evidence.

## Fictional data

The canonical demonstration source is `legacy/terminal/apartments.txt`. The importer preserves all eight records and marks them as fictional.

Fictional records have:

- `is_demo = 1`
- `price_status = demo`
- `fees_review = unknown`
- `contact_status = fictional_unavailable`
- No official origin, source page, field evidence, verified contact, or fee record
- An explicit legacy option identifier from `R01` through `R08`

Legacy rent values remain available for controlled tests but never become verified real prices. Sample distances retain explicit fictional provenance. Legacy phone numbers are omitted from verified contact fields. Amenity values are floor-plan-level demonstration observations because each source row describes one rental option and does not prove a community-wide fact.

Command Prompt import:

```cmd
set PYTHONPATH=src
.venv\Scripts\python.exe -B -m terpkeys.database.seed --database data\terpkeys-fictional-demo.sqlite3 --source legacy\terminal\apartments.txt
```

The command initializes the selected database and imports or verifies the canonical records transactionally. Repeated execution does not duplicate rows. Manually changed seed data causes a conflict instead of being overwritten.

To recreate the environment safely, select a new path rather than deleting an existing database:

```cmd
set PYTHONPATH=src
.venv\Scripts\python.exe -B -m terpkeys.database.seed --database data\terpkeys-fictional-rebuild.sqlite3 --source legacy\terminal\apartments.txt
```

Both database files are excluded by `.gitignore`.

## Repository interfaces

`HousingRepository` accepts a caller-owned SQLite connection with foreign keys enabled. It provides typed create, retrieve, update, aggregate retrieval, and deactivation methods for all implemented entities.

Important aggregate return types are:

- `OfferDetails(offer, applicable_fees)`
- `FloorPlanDetails(floor_plan, amenities, common_fees, offers, source_pages, evidence)`
- `CommunityDetails(community, amenities, community_fees, floor_plans, source_pages, evidence)`

`get_applicable_fees(floor_plan_id, rental_offer_id=...)` returns each community-, plan-, and selected offer-level fee once. `OfferDetails.applicable_fees` already includes the common fees. A calculation must not add `common_fees` to that same list again.

Aggregate retrieval excludes inactive related rows by default. Passing `include_inactive=True` supports maintenance and audit views.

## Transactions and maintenance

Each individual repository write is atomic. `HousingRepository.transaction()` groups multiple operations into one transaction. Nested transaction contexts use SQLite savepoints, allowing an inner failure to roll back without discarding valid outer work.

Financial updates require fresh matching evidence. Source observations and evidence are append-only. Deactivation preserves records and performs child-first updates so historical information remains accessible.

The current implementation provides foundational audit information through immutable evidence, migration history, approval fields, and retained inactive rows. A complete change-proposal and before/after audit workflow remains deferred.

## Testing

Command Prompt:

```cmd
set PYTHONPATH=src
.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

Tests use disposable databases. They cover migrations, rollback, checksums, direct SQL constraints, domain validation, repositories, nested savepoints, evidence ownership, financial fingerprints, deactivation, canonical imports, and persistence across connections.

## Known limitations and deferred work

- Milestone F reconfirmed that `setuptools`, `wheel`, and `build` are absent. Source-checkout SQL/resource loading and migration checksums pass; installed-wheel execution remains unverified. No build dependencies were installed or downloaded.
- Official source content and evidence sufficiency require manual owner review.
- A full change-proposal audit and administration interface are deferred.
- Real housing data has not been collected.
- Recommendation performance on a large verified real dataset remains unmeasured.
- Flask routes, the five-step questionnaire, and database-backed results are implemented in Part 6. Scraping, real data collection, and public deployment remain outside the implemented scope.
- Local AI remains experimental and is not part of database correctness or runtime availability.

## Part 6 read-only web integration

The web adapter opens existing files with `connect(path, read_only=True)`, SQLite `mode=ro`, `query_only=ON`, and foreign keys enabled. It validates the packaged migration manifest without applying migrations, caches the connection/repository on Flask `g`, and closes them during teardown. Migration and seed callers retain the helper's original writable default. No web request creates, seeds, migrates, or writes housing records.
