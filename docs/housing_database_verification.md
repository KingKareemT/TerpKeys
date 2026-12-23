# TerpKeys Housing Database Verification

## Scope

This record summarizes the executed verification of the Part 4 SQLite schema, domain models, financial safeguards, repository, fictional import, migrations, and finalized development database.

Environment:

| Component | Verified value |
|---|---|
| Python | 3.14.7 |
| SQLite runtime | 3.50.4 |
| Interpreter | `.venv\Scripts\python.exe` |
| Additional expenditure | $0 |
| Added Python dependencies | None |

## Previously reported milestones

These results were reported during earlier Part 4 tasks:

| Task | Result |
|---|---|
| Task 2 schema, models, and financial integrity | 20 tests passed, 0 failed, 0 errors |
| Task 3 repository and fictional import | 32 tests passed, 0 failed, 0 errors |
| Task 4 comprehensive QA | 37 tests passed, 0 failed, 0 errors |

## Task 4 QA findings and corrections

The QA review identified and corrected:

- Financial evidence that identified the right field but did not bind to the actual new amount or allocation
- Active child records that could otherwise exist beneath an inactive parent
- Migration history without SQL-content checksums
- An upgrade conflict between evidence immutability and one-time fingerprint backfilling
- A price fingerprint design that initially would have blocked a legitimate fixed-to-stale transition
- Missing exact test comparisons for all 48 amenities and all eight leasing notes
- Missing nested-savepoint and foreign-key-disabled connection tests

Migration 003 now binds evidence to structured financial values, enforces active hierarchy rules, prevents fictional offers from claiming official approval, validates existing rows during upgrade, and preserves conservative stale-price transitions.

## Task 5 development database finalization

Before migration 003, the development database contained:

| Table | Rows |
|---|---:|
| `schema_migrations` | 2 |
| `communities` | 8 |
| `floor_plans` | 8 |
| `rental_offers` | 8 |
| `fee_items` | 0 |
| `amenities` | 6 |
| `community_amenities` | 0 |
| `floor_plan_amenities` | 48 |
| `source_pages` | 0 |
| `field_evidence` | 0 |

Pre-migration checks returned `integrity_check = ok`, no foreign-key violations, eight exact canonical records, and 48 exact amenity observations.

A SQLite backup was created at:

```text
data\backups\terpkeys-fictional-demo-pre-migration-003.sqlite3
```

The backup independently returned `integrity_check = ok`, no foreign-key violations, migrations 001–002, and eight offers. It is excluded by the `*.sqlite3` Git rule.

Migration 003 was applied through:

```cmd
set PYTHONPATH=src
.venv\Scripts\python.exe -B -c "from terpkeys.database.migrations import initialize; initialize(r'data\terpkeys-fictional-demo.sqlite3')"
```

Post-migration verification found:

- Migrations 001, 002, and 003 recorded
- A 64-character SHA-256 checksum for every migration
- Every recorded checksum equal to the packaged SQL contents
- `integrity_check = ok`
- No foreign-key violations
- Unchanged housing and amenity row counts
- All eight records still equal to the canonical legacy dataset
- All 48 amenity observations unchanged
- All eight leasing notes unchanged
- No fee, official-source, or field-evidence rows introduced
- No verified contacts or official origins introduced

Repeated initialization completed successfully. The database SHA-256 remained unchanged at:

```text
296EDC9FEFAD83C7900CC8FA87817BBD445F2C338AF908D8BDA2FFC1200F164B
```

## Fictional dataset comparison

| ID | Community | Floor plan | Rent | Basis | Distance |
|---|---|---|---:|---|---:|
| R01 | Apartment A | 4 Bed 4 Bath | $1,120 | Per bedroom | 0.25 mi |
| R02 | Apartment B | 2 Bed 2 Bath | $1,190 | Per bedroom | 0.45 mi |
| R03 | Apartment C | 3 Bed 2 Bath | $980 | Per bedroom | 0.50 mi |
| R04 | Apartment D | 4 Bed 2 Bath | $890 | Per bedroom | 0.85 mi |
| R05 | Apartment E | 2 Bed 2 Bath | $1,290 | Per bedroom | 0.80 mi |
| R06 | Apartment F | 1 Bed 1 Bath | $1,650 | Whole unit | 1.00 mi |
| R07 | Apartment G | 3 Bed 3 Bath | $1,050 | Per bedroom | 1.40 mi |
| R08 | Apartment H | 2 Bed 1 Bath | $2,250 | Whole unit | 2.00 mi |

The imported bedroom counts, half-bathroom conversions, demonstration distances, notes, pricing bases, and amounts all match `legacy/terminal/apartments.txt`. Demonstration prices remain `demo` values and use `Contact Needed` under normal confirmation rules.

## Final automated verification

Task 5 final command:

```cmd
set PYTHONPATH=src
.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

Task 5 final result:

```text
Ran 37 tests
OK
```

All 37 tests passed with zero failures and zero errors. Tests used temporary databases exclusively.

## Protected files

The original terminal files retain their recorded SHA-256 hashes:

| File | SHA-256 |
|---|---|
| `apartments.py` | `9528485AA13A688BB2B83B6F5366F308146D384CDDCEAD01B9CB06EB70D31EB3` |
| `apartments.txt` | `934B53507AF808C7F990826542FC4741EC424C8CCE878DC90157FA5EFD680D6E` |
| `matching.py` | `595FCD36379479DB405B402C14F01FC7293D44317D1BC2A6617DDDDBEE648F18` |
| `main.py` | `8E0F9E41EC4F7817EC5E0AFA525AB384AD69E885F3C0BD2DCF367D07C1CA0BBE` |

Approved reference documents and Part 3 experiment files have no Git differences from checkpoint `f413350`.

## Limitations

The source package discovers all three migration SQL files through `importlib.resources`. An installed-wheel test remains unverified because the virtual environment contains no `setuptools`, `wheel`, or `build`, and no dependency installation was authorized.

Software verifies source ownership, entity and field association, timestamps, approval state, and structured financial values. A human owner must still confirm that an excerpt accurately represents the official website and that the evidence is sufficient.

No real housing records, recommendation rules, affordability calculations, Flask routes, scraping, or production AI integration were implemented during Part 4.
