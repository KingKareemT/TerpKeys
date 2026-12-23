# Part 5 Recommendation Engine Verification

## Verification scope

Part 5 added validated student preferences, deterministic affordability assessment, recommendation eligibility and ranking, and a database-backed public service. Tests use Python's standard-library `unittest` and disposable SQLite databases. The persistent fictional database is read only during verification.

The Part 5 Master Prompt V1.0 is not stored in this repository. This record describes the implemented source, the consolidated acceptance requirements supplied for Milestone E, and executed results. It does not reconstruct the missing approved document.

## Test history

These checkpoint totals were reported and accepted during development.

| Checkpoint | Passing tests |
|---|---:|
| Part 4 baseline | 37 |
| Milestone A | 37 |
| Milestone B | 51 |
| Milestone C | 62 |
| Milestone D | 68 |
| Milestone E | 82 |

The two final Milestone E executions reported these results.

| Run | Passed | Failures | Errors | Time |
|---|---:|---:|---:|---:|
| Milestone E final | 82 | 0 | 0 | 3.764 seconds |
| Milestone E repeat | 82 | 0 | 0 | 3.898 seconds |

Milestone F newly executed the same full command after the final documentation changes. It ran 82 tests in 3.791 seconds with zero failures and zero errors. This result does not replace the historical timings above.

## Acceptance coverage

The matrix maps each required scenario to assertions inspected in the named tests. All methods listed here passed in both final Milestone E runs.

| # | Required scenario | Test methods and verified assertion |
|---:|---|---|
| 1 | Valid and invalid questionnaire inputs | `PreferencesTests.test_all_budgets_and_defaults`, `test_choices_and_individual_must_haves`, `test_invalid_answers`, and `test_preference_collections_and_numeric_types` accept every supported choice and reject malformed flags, numerics, collections, duplicates, and codes. |
| 2 | Hard budget boundaries | `AffordabilityTests.test_exact_individual_costs` verifies 119999 and 120000 cents within a 120000-cent budget and 120001 cents over it. |
| 3 | Exact versus flexible matches | `RecommendationsTests.test_group_order_and_financial_bounds` separates a complete exact candidate from an affordable flexible layout alternative. |
| 4 | Mandatory distance requirements | `test_strict_distance_layout_and_evidence` accepts exact equality and rejects the next representable value above the threshold, missing distance, and unsupported distance. |
| 5 | Mandatory bedroom requirements | `test_strict_distance_layout_and_evidence` excludes wrong, missing, and inadequately evidenced bedroom counts. |
| 6 | Mandatory bathroom requirements | `test_strict_distance_layout_and_evidence` compares exact half-units and excludes wrong or missing values. |
| 7 | Mandatory amenity requirements | `test_scoped_amenities_and_strict_controls` admits only a confirmed present selected amenity when it is mandatory. |
| 8 | Missing or unknown mandatory amenities | `test_scoped_amenities_and_strict_controls` excludes missing, conflicting, explicit unknown, draft, and unsupported observations. |
| 9 | Verified per-bedroom prices | `AffordabilityTests.test_fixed_prices_and_empty_review` establishes the fixed per-bedroom base and total under a complete empty-fee review. |
| 10 | Verified per-person prices | `test_fixed_prices_and_empty_review` establishes the fixed per-person individual base and total. |
| 11 | Whole-unit prices | `test_whole_unit_billing` produces a whole-unit total, no individual total, and a `whole_unit` budget outcome. |
| 12 | Missing rental prices | `RecommendationsTests.test_only_unconfirmed_prices` puts unavailable and unpublished prices in Contact Needed with the exact base label. |
| 13 | Starting prices | `test_current_starting_rate_lower_bound_only` preserves the starting amount as a lower bound, and `test_starting_without_lease_context_cannot_exclude` prevents an unsupported exclusion. |
| 14 | Stale pricing | `AffordabilityTests.test_unconfirmed_prices` confirms that stored stale or expired amounts establish neither a current base nor a lower bound. |
| 15 | Conflicting pricing | `RecommendationsTests.test_only_unconfirmed_prices` returns a conflicting offer under Contact Needed. |
| 16 | Unknown mandatory fees | `ServiceTests.test_complete_fees_and_review_invalidation` loads an unknown applicable fee and keeps the complete total unresolved. |
| 17 | Known mandatory per-bedroom fees | `AffordabilityTests.test_exact_individual_costs` adds an exact per-bedroom monthly fee to a matching base. |
| 18 | Known mandatory per-person fees | `test_exact_individual_costs` applies an explicitly documented quantity and exact share, producing an 11250-cent subtotal. |
| 19 | Known whole-unit fees | `test_whole_unit_billing` adds 5000 cents to a 170000-cent whole-unit base. |
| 20 | Unknown fee allocation | `test_unresolved_fees_block_completion` and `test_personal_share_cannot_establish_whole_unit_obligation` preserve uncertainty for unsupported individual or unit-wide allocation. |
| 21 | Fees already included in rent | `test_exclusions_and_separate_nonmonthly_charges` verifies that an included fee adds zero. |
| 22 | Optional fees | `test_exclusions_and_separate_nonmonthly_charges` verifies that an optional charge adds zero. |
| 23 | One-time fees | `test_exclusions_and_separate_nonmonthly_charges` keeps one-time charges outside the monthly subtotal. |
| 24 | Known over-budget prices | `test_incomplete_totals_can_establish_violation` and `test_group_order_and_financial_bounds` exclude a verified base or reliable lower bound above budget. |
| 25 | Unconfirmed full monthly cost | `test_unresolved_fees_block_completion` keeps the verified base and lower bound visible without claiming a complete total. |
| 26 | Deterministic ranking ties | `RecommendationsTests.test_ranking_is_lexicographic_and_input_independent` verifies reverse-input stability and stable offer-ID tie-breaking. |
| 27 | Missing distance information | `test_strict_distance_layout_and_evidence` and `test_geography_boundaries_and_provenance` resolve missing or inadequately supported distance to unknown. |
| 28 | No-preference selections | `test_flexible_details_and_explanations` verifies that unselected missing fields do not prevent Best Match classification. |
| 29 | Zero-result behavior | `ServiceTests.test_empty_invalid_inputs_and_database_errors` returns all four production keys with empty tuples. |
| 30 | Fictional versus real-data separation | `test_canonical_demo_and_mixed_database` verifies explicit modes, no fallback, and stable mixed-database separation. |
| 31 | Inactive communities and floor plans | `test_real_groups_approval_amenities_and_inactive_hierarchy` confirms inactive parents and offers are absent. |
| 32 | Database-backed recommendation retrieval | `test_complete_fees_and_review_invalidation` and `test_price_revision_requires_new_persisted_fee_review` verify all ownership-level fees and persisted review invalidation. |
| 33 | Operation without Ollama or internet access | `test_offline_public_request` patches sockets, DNS, and subprocess creation to fail while real and demonstration public-service requests succeed. |

## Significant findings and corrections

### Financial correctness

- A single-pass fee iterator could be consumed during fee-review validation and then contribute no fees to calculation. The function now requires a complete repeatable tuple. The regression also verifies identical deduplication, permutation stability, and rejection of conflicting objects sharing an ID.
- A review fingerprint previously identified only the supplied fee rows. The `mandatory_fees_v2` fingerprint now includes rental-offer financial context and price-evidence identity in addition to every fee's financial terms, evidence, activation, and approval state.
- A review could postdate the fingerprinted terms but predate the evidence that verified the price. Review validation now rejects price evidence verified after the mandatory-fee review.
- Evidence tied to a different official origin could pass a constructed aggregate when its community reused the same numeric ID. Official-source validation now also checks the community's official origin and source chronology.
- A documented personal share of a per-unit charge could be interpreted as the full whole-unit obligation. Whole-unit calculation now requires an established unit-wide payer.
- A starting price with no applicable lease context could create a hard individual-budget exclusion. The amount now remains informational until lease context is established.
- A repeated local clock hour could make elapsed-time evidence checks ambiguous. Financial policy instants are normalized to UTC and tested with two folds of a synthetic repeated hour.

### Matching and explanations

- Duplicate candidate identities could be hidden by eligibility filtering and produce input-order-dependent results. Community, floor-plan, and offer IDs are validated across the full candidate input before classification.
- Real distance values with generic provenance could support a hard distance decision. The engine now requires finite nonnegative distance plus free text that identifies McKeldin Library and a straight-line or Haversine method. This text validation remains subject to human verification.
- Validated preference instances could expose mutable instance storage or retain mutable caller collections. `StudentPreferences` is frozen and slotted and copies valid selections to frozensets.
- Confirmed amenities did not always explain whether the fact applied at community or floor-plan scope. Explanations now label the confirmed scope. Furnishing and in-unit laundry still require plan-specific evidence.

No existing test was weakened to accept a financially unsupported outcome. New regressions failed before the corresponding correction and passed afterward where practical.

## Integration verification

`ServiceTests.test_read_only_and_caller_transaction_ownership` runs the service through a SQLite connection opened in read-only mode, verifies zero changes, and confirms the connection remains usable. It also proves that a caller's active transaction is neither committed nor rolled back by the service.

`ServiceTests.test_concurrent_commit_during_aggregate_load` uses a disposable WAL database and commits an update from a second connection during aggregate loading. The request observes one consistent read snapshot. A following request sees the committed state.

`ServiceTests.test_failed_load_preserves_caller_write_transaction` injects a database error during aggregate loading. The exception propagates, the caller's transaction remains active, and the caller can roll it back. The empty-database error test confirms an internally opened read transaction is released after failure.

`ServiceTests.test_price_revision_requires_new_persisted_fee_review` updates an offer through the repository. The new verified base remains visible, its obsolete fee review cannot establish a total, and a new persisted review restores the total.

## Fictional regression

The canonical regression seeds a disposable database from `legacy/terminal/apartments.txt` and invokes the public service with a 120000-cent budget, one-mile distance, two bedrooms, two bathrooms, no selected amenities, and flexible nonfinancial preferences.

- Apartment B appears as the illustrative exact base-budget match.
- Apartments A, C, D, and G appear as illustrative flexible alternatives.
- Apartments H and F appear as whole-unit exploration in that order.
- Apartment E is excluded because its fictional individual base is over budget.
- All eight offers retain `FeesReview.UNKNOWN`.
- No fictional result has a verified individual or whole-unit total.
- Real mode returns no result for the fictional-only database.
- A mixed database keeps real and demonstration results separate.

These are fictional base-price comparisons. They do not establish current rent, current availability, mandatory fees, or complete affordability.

## Offline verification

The public-service offline test makes `socket.socket`, `socket.getaddrinfo`, and `subprocess.Popen` raise if called. A nonempty real request and a fictional request both complete. Source inspection also found no Ollama, AI, Flask, HTTP, geocoding, or third-party-library import in the recommendation path.

## Milestone F documentation example

Milestone F executed the public example documented in `docs/recommendation_engine.md` against the persistent fictional database. It returned Apartment B, alternatives C, D, A, and G in the engine's deterministic order, whole-unit exploration H then F, and an empty illustrative-price-unknown group. The file SHA-256 remained `296EDC9FEFAD83C7900CC8FA87817BBD445F2C338AF908D8BDA2FFC1200F164B` before and after the request.

## Remaining limitations

The following are known boundaries and are not unresolved engine defects.

1. No verified real housing dataset has been collected.
2. Manual review is required to establish official housing fact accuracy and completeness.
3. A fee-review fingerprint cannot detect a charge omitted from both collection and the reviewed fee set.
4. The pure affordability function requires a complete supplied aggregate.
5. The repository-backed service loads all active applicable community-, floor-plan-, and offer-level fees in one read snapshot.
6. Older fee-review fingerprints require renewed review before complete costs can be confirmed.
7. Geographic provenance remains free text and does not prove that the approved measurement method was actually followed.
8. Large-dataset performance has not been measured.
9. Installed-wheel migration-resource verification remains outstanding because build tooling was not added.
10. Flask and website integration are deferred to Part 6.
