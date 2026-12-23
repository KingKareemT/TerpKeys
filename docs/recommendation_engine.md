# TerpKeys Recommendation and Affordability Engine

## Scope

Part 5 implements the deterministic recommendation and affordability services for University of Maryland, College Park students. The services use Python's standard library and the existing local SQLite housing repository. They do not use AI, a network service, Flask, or a paid API.

Real housing facts remain a manually collected and approved input. The engine evaluates the facts that have been recorded. It does not retrieve listings or decide whether an official website excerpt is factually sufficient.

## Architecture

```text
StudentPreferences
        |
        v
get_recommendations(HousingRepository, policy)
        |
        v
list_recommendation_communities()
        |
        v
complete community -> floor plan -> offer + fee aggregates
        |
        +--> assess_affordability() -> FinancialAssessment
        |
        +--> eligibility and selected-preference outcomes
        |
        v
category -> lexicographic ranking -> Recommendation explanations
```

The modules have these responsibilities.

| Module | Responsibility |
|---|---|
| `services/preferences.py` | Validates and freezes questionnaire answers. |
| `services/affordability.py` | Verifies current financial evidence, resolves supported monthly obligations, preserves uncertainty, and enforces the individual budget. |
| `services/recommendations.py` | Enforces housing eligibility and mandatory preferences, evaluates flexible preferences, classifies results, ranks each group, and assembles explanations. |
| `services/recommendation_service.py` | Provides the public database-backed entry point. |
| `database/repository.py` | Loads active real or demonstration aggregates in deterministic order and within one SQLite read snapshot. |
| `domain/housing.py` | Defines immutable housing facts, evidence relationships, enumerations, and price and fee fingerprints. |

The pure recommendation functions consume complete repository aggregate dataclasses. The public service is the normal application entry point because it supplies the complete ownership hierarchy and applicable fee set.

## Student preference validation

`StudentPreferences` is an immutable, keyword-only, slotted dataclass.

```python
StudentPreferences(
    *,
    budget_cents: int,
    distance_miles: float | None = None,
    bedrooms: int | None = None,
    bathrooms: int | None = None,
    amenities: frozenset[str] = frozenset(),
    mandatory_amenities: frozenset[str] = frozenset(),
    distance_required: bool = False,
    bedrooms_required: bool = False,
    bathrooms_required: bool = False,
)
```

Supported answers are fixed by the approved questionnaire.

| Input | Supported values |
|---|---|
| Budget | `$900`, `$1,200`, `$1,500`, `$1,800`, or `$2,300`, stored as `90000`, `120000`, `150000`, `180000`, or `230000` cents |
| Distance | `0.5`, `1`, `2`, or `None` miles |
| Bedrooms | `1` through `4`, or `None` |
| Bathrooms | `1` through `4`, or `None` |
| Amenities | `gym`, `study_rooms`, `parking`, `pool`, `furnished`, and `in_unit_laundry` |

`None` represents no preference. Bathrooms are converted to exact half-units through `bathroom_half_units`, so two bathrooms become four half-units. A required flag must be a real Boolean and can be true only when its preference has a value. `mandatory_amenities` must be a subset of the selected `amenities`.

Amenity inputs may be a concrete list, tuple, set, or frozenset. The constructor rejects bare strings, iterators, duplicate selections, unknown codes, and non-string elements. It copies valid selections into frozensets. Budgets and counts reject Boolean values and numeric lookalikes such as `120000.0` or `Decimal("120000")`.

```python
from terpkeys.services.preferences import StudentPreferences

preferences = StudentPreferences(
    budget_cents=120000,
    distance_miles=1,
    bedrooms=2,
    bathrooms=2,
    amenities={"gym", "study_rooms"},
    mandatory_amenities={"gym"},
    bedrooms_required=True,
)
```

Invalid questionnaire values raise `ValueError` before a recommendation request can weaken a hard constraint.

## Financial assessment interface

The pure financial function has this signature.

```python
assess_affordability(
    details: OfferDetails,
    *,
    budget_cents: int,
    as_of: datetime,
    price_max_age: timedelta,
    fee_max_age: timedelta,
    review_max_age: timedelta,
    demo: bool = False,
) -> FinancialAssessment
```

`as_of` must be timezone-aware. All three age policies must be nonnegative `timedelta` instances. There are no hidden default freshness windows.

`FinancialAssessment` contains the following public fields.

| Field | Meaning |
|---|---|
| `basis` | The `PricingBasis` from the offer. |
| `stored_status` | The stored `PriceStatus`, preserved even when the amount is no longer current. |
| `base_label` | A formatted confirmed fixed base price, or exactly `Contact Needed`. |
| `verified_base_cents` | Current verified fixed base rent, when established. |
| `starting_cents` | Current supported starting amount. It is never an exact payable rent. |
| `demo_cents` | Fictional base amount used only in explicit demonstration classification. |
| `verified_monthly_fee_subtotal_cents` | Sum of resolved, evidenced monthly fee amounts. It may support a lower bound even when another issue prevents a complete total. |
| `individual_lower_bound_cents` | Known individual minimum from supported base or starting amounts and supported fees. |
| `individual_total_cents` | Complete confirmed individual monthly total. |
| `whole_unit_total_cents` | Complete confirmed whole-unit monthly total. |
| `budget` | One of `within_budget`, `over_budget`, `unconfirmed`, `whole_unit`, or `fictional`. |
| `issues` | Financial uncertainties that prevent a complete total. |
| `nonmonthly_charges` | Verified annual and one-time charges kept outside the monthly total. |
| `reasons` | Ordered financial explanations. |
| `disclosure` | Leasing-office confirmation reminder. |

The `base_confirmed` property reports whether `verified_base_cents` exists. The `total_label` property formats the applicable confirmed total. It returns exactly `Contact Needed` when that total is unresolved.

Per-bedroom and per-person bases are eligible for individual-budget comparison when the evidence establishes a comparable individual obligation. A whole-unit base stays a whole-unit obligation. The engine never divides it by bedrooms or an assumed roommate count.

## Price and evidence verification

`RentalOffer.confirmed_cents()` remains the domain source for current fixed-price confirmation. Only `PriceStatus.FIXED` with matching evidence inside the caller's window can establish `verified_base_cents`. Starting, stale, unpublished, unavailable, conflicting, and demonstration states do not become confirmed merely because they are recent.

Financial evidence must be identified, linked to the correct subject and field, and sourced through the same community and official origin. Source observation time cannot follow evidence verification time. Real community, floor-plan, offer, fee, and amenity records also require active approved state at the reference instant.

The services normalize the reference instant to UTC before elapsed-time decisions. Evidence exactly at a freshness boundary is accepted. Future evidence and evidence older than the applicable window are rejected. This protects comparisons across timezone offset changes and repeated local clock hours.

A supported current starting amount may contribute only an individual lower bound. It requires matching price evidence and nonblank applicable lease context. The displayed primary price remains `Contact Needed`. Fresh evidence means that the website observation falls within the selected policy. It does not guarantee present availability or unchanged lease terms.

## Mandatory fee calculations

The affordability function requires `OfferDetails.applicable_fees` to be a repeatable tuple. The repository-backed service supplies all active community-, floor-plan-, and offer-owned fees applicable to the offer.

An additional fee contributes to a confirmed monthly total only when it is active, approved, currently evidenced, monthly, mandatory, additional, applicable, and exactly allocable for the offer's pricing basis.

- A per-bedroom fee is an individual amount only for a per-bedroom offer.
- A per-person fee requires an explicitly documented quantity. The engine does not invent an occupant count.
- A per-unit fee can be a whole-unit amount when its payer is `whole_unit` or `leaseholder` and its quantity is missing or one.
- A documented `specified_share` uses the recorded numerator and denominator. The division must produce exact integer cents.
- A fractional-cent result remains unresolved.
- A whole-unit payer cannot establish an individual obligation without an official allocation.
- A personal share cannot establish the full unit-wide obligation.
- Included, optional, and verified nonapplicable fees add nothing to the additional monthly subtotal.
- Annual and one-time charges appear in `nonmonthly_charges` and are not converted to monthly amounts.
- Unknown frequency, scope, payer, applicability, inclusion, mandatory status, amount, quantity, allocation, or evidence keeps the complete total unresolved.

Identical repeated fee objects with the same stable ID are counted once. Conflicting objects with the same ID raise `ValueError` in every input order. This avoids arbitrary precedence. A one-pass iterator is rejected because review validation and calculation both require the complete stable set.

### Synthetic examples

These examples use controlled test values and make no real housing claim.

| Base and fees | Supported result |
|---|---|
| Per-bedroom base `115000` plus mandatory monthly per-bedroom fee `5000` | Individual total `120000` cents, equal to a `120000`-cent budget and therefore within budget |
| Per-person base `115000`, per-person fee `5000` with quantity two, and exact one-quarter share of a `5000` per-unit fee | Fee subtotal `11250` and individual total `126250` cents |
| Whole-unit base `170000` plus verified `5000` whole-unit fee | Whole-unit total `175000` cents and no individual total |
| Mandatory `5000` fee with an unknown payer | Verified base may remain visible, while the total and budget outcome remain unconfirmed |

## Mandatory-fee-review fingerprints

`fee_review_fingerprint(details)` returns the canonical `mandatory_fees_v2` representation used in the review evidence's `financial_fingerprint`.

The fingerprint binds a manual review to these items.

- Community, floor-plan, and rental-offer IDs
- Offer pricing basis, lease context, advertised amount, qualifier, status, and price-evidence ID
- Every applicable fee ID in stable sorted order
- Each fee's owner and financial terms through its domain fee fingerprint
- Fee-evidence ID, activation state, reviewer, and approval instant

The review itself must be current, official-origin evidence for the same offer. Its timestamp cannot precede the offer's price evidence or the approval or evidence timestamp of an applicable fee. A changed offer amount or context, changed fee term, changed evidence identity, new fee, removed or deactivated fee, or later fee approval invalidates the review. A renewed manual review must record a new fingerprint from the repository's complete current `OfferDetails`.

Older fingerprint formats cannot establish complete costs under this contract. They require a renewed review. This is a conservative read-time rule and does not require a schema migration.

The fingerprint proves consistency with the recorded set. It cannot detect a charge omitted from both manual collection and that reviewed set. The owner remains responsible for reviewing official property pages, collecting all applicable mandatory charges, assessing the source excerpt, and renewing reviews when facts change.

## Eligibility and preference matching

Real recommendations require active, identified, approved communities, floor plans, and offers. Community identity, plan layout, offer price, fees, and selected amenities must have correctly linked evidence from the community's approved official origin. Parent relationships must be consistent. Demonstration status must match the explicit execution mode.

Known individual budget violations are excluded. A reliably established lower bound above budget is sufficient for exclusion. An incomplete amount within budget is insufficient for confirmed affordability.

Mandatory distance, bedroom, bathroom, and amenity outcomes must be `match`. A deviation or unknown outcome fails the mandatory requirement. Flexible outcomes use `match`, `deviation`, and `unknown`. Missing information is unknown. A verified `ABSENT` amenity is a deviation and is never represented as merely missing.

Shared facilities may be supported at community or floor-plan scope. Confirmed explanations label that scope. `furnished` and `in_unit_laundry` require floor-plan evidence because a community-level observation does not establish an in-unit feature. Conflicting active observations, explicit unknown observations, incorrect ownership, missing evidence, inactive history, or unapproved real observations resolve to unknown.

Candidate aggregates must use repeatable tuples. Duplicate community, floor-plan, or offer IDs raise `ValueError` before eligibility filters can hide contradictory versions.

For real records, a usable stored distance must be finite and nonnegative. Its free-text provenance must mention `McKeldin Library` and either `straight line`, `straight-line`, or `Haversine`. A supported result carries this disclosure.

```text
Approximate straight-line distance from McKeldin Library.
```

The text check is deliberately conservative. Human review must still establish that the stored measurement actually used the approved method.

## Categories and ranking

Production mode always returns these categories in display order, including empty tuples.

1. `Best Matches`
2. `Worth Considering`
3. `Whole-Unit Rentals to Explore`
4. `Contact Needed`

Best Matches require a complete confirmed individual total within budget and a match for every selected preference. Worth Considering requires the same confirmed individual affordability and no failed mandatory preference, while allowing flexible deviations or unknowns. Whole-Unit Rentals to Explore requires a complete supported whole-unit total and never implies individual affordability. Contact Needed contains eligible offers whose current individual or whole-unit total remains unconfirmed. Known individual budget violations and failed mandatory preferences are excluded.

Ranking is lexicographic and ends with stable offer ID.

| Group | Ranking tuple, ascending |
|---|---|
| Best Matches | Confirmed individual total, selected distance when present or zero, offer ID |
| Other groups | Count of unsatisfied numeric preference categories plus one when any amenity is unsatisfied, number of unsatisfied amenities, number of unknown unsatisfied amenities, bedroom `(unknown, difference)`, bathroom `(unknown, difference)`, distance `(unknown, excess)`, confirmed individual total for Worth Considering or zero otherwise, offer ID |

The numeric preference order is bedrooms, bathroom half-units, then distance. For each numeric field, known differences sort before unknown values. Unselected preferences contribute neutral tuple values. Whole-unit and unconfirmed advertised amounts are not compared with confirmed individual costs because they are not financially comparable.

Explanation order is deterministic. Financial reasons come first, followed by financial issues and selected preference outcomes. Preference outcomes appear in distance, bedrooms, bathrooms, then alphabetically sorted amenity order.

## Demonstration mode

`demo=False` is the default and retrieves real records only. `demo=True` must be selected explicitly and returns the separate categories `Illustrative base-budget matches`, `Illustrative base-budget alternatives`, `Illustrative whole-unit exploration`, and `Illustrative price unknown`.

Demonstration prices use `PriceStatus.DEMO`, remain unconfirmed, and produce no verified individual or whole-unit total. Demonstration distances carry `Fictional sample distance.` All eight imported offers retain `FeesReview.UNKNOWN`. There is no automatic fallback from an empty real result to fictional data.

The executed canonical regression used a `120000`-cent budget, one-mile distance, two bedrooms, two bathrooms, and flexible nonfinancial preferences. Apartment B was the illustrative exact base-budget match. Apartments C, D, A, and G were illustrative alternatives, in that order. Apartments H and F were whole-unit exploration in that order. Apartment E was excluded because its fictional individual base exceeded the selected budget. These results compare fictional base values for development. They are not complete monthly affordability claims or real leasing opportunities.

## Public recommendation service

The public signature is:

```python
get_recommendations(
    repository: HousingRepository,
    preferences: StudentPreferences,
    *,
    as_of: datetime,
    price_max_age: timedelta,
    fee_max_age: timedelta,
    review_max_age: timedelta,
    demo: bool = False,
) -> dict[Category, tuple[Recommendation, ...]]
```

This executable example reads the existing local, Git-ignored fictional database in explicit demonstration mode. Run it from the repository root with `PYTHONPATH=src`.

```python
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from terpkeys.database.connection import connect
from terpkeys.database.repository import HousingRepository
from terpkeys.services.preferences import StudentPreferences
from terpkeys.services.recommendation_service import get_recommendations

database = Path("data/terpkeys-fictional-demo.sqlite3")
preferences = StudentPreferences(
    budget_cents=120000,
    distance_miles=1,
    bedrooms=2,
    bathrooms=2,
)

with closing(connect(database, read_only=True)) as connection:
    repository = HousingRepository(connection)
    groups = get_recommendations(
        repository,
        preferences,
        as_of=datetime.now(UTC),
        price_max_age=timedelta(days=30),
        fee_max_age=timedelta(days=30),
        review_max_age=timedelta(days=30),
        demo=True,
    )

for category, recommendations in groups.items():
    names = [row.details.offer.floor_plan.community.name for row in recommendations]
    print(category.value, names)
```

Milestone F executed this example and observed:

```text
Illustrative base-budget matches ['Apartment B']
Illustrative base-budget alternatives ['Apartment C', 'Apartment D', 'Apartment A', 'Apartment G']
Illustrative whole-unit exploration ['Apartment H', 'Apartment F']
Illustrative price unknown []
```

The database SHA-256 was identical before and after execution.

The caller creates and closes the connection. `HousingRepository.list_recommendation_communities()` reads all active records for the requested mode and loads each full fee hierarchy in community-ID order. When the caller has no transaction, it owns a deferred read transaction for the aggregate load and releases it with rollback after the read. When the caller already has a transaction, the repository preserves it. SQLite errors propagate to the caller. The service performs no writes. An empty database returns all four ordered categories with empty tuples. Invalid mode, time, age, repository, or preference inputs are rejected even when there are no candidates.

## Part 6 Flask integration

Part 6 routes should parse questionnaire values, construct `StudentPreferences`, select an explicit review policy, obtain a caller-owned repository, and call `get_recommendations()`. Routes should translate validation errors into user-facing form feedback and pass the returned categories, recommendations, explanations, and disclosures to templates.

Templates own presentation, formatting, navigation, and accessible disclosure placement. Route and template code must not recalculate costs, reinterpret fee applicability, duplicate eligibility rules, rank offers, or convert fictional values into real claims. Flask startup, routes, request validation, and the approved V0.2 frontend remain Part 6 work.

## Known limitations

- No verified real housing dataset has been collected.
- Manual review establishes official housing fact accuracy and completeness.
- A fee-review fingerprint cannot discover a charge omitted from both collection and the reviewed set.
- The pure affordability function requires a complete supplied aggregate.
- The repository-backed service loads all active applicable ownership-level fees in a consistent snapshot.
- Older fee-review fingerprints require renewed review.
- Geographic provenance is free text and does not independently prove the measurement method.
- Large-dataset performance has not been measured.
- Installed-wheel migration-resource verification remains outstanding.
- Flask and website integration are deferred to Part 6.

## Part 6 integration status
