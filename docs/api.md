# Part 6 — Milestone D: Recommendation API & Results

> Final status update — November 30, 2026: the owner accepted Milestones A–E. Final Part 6 verification is PASS WITH LIMITATIONS; 129 tests passed in 7.881 seconds with zero failures, errors, or skips. Owner-reported browser review covers the homepage, questionnaire, demo results, refined cards/disclosures, keyboard controls, and general mobile simulation. Exact 390px/320px measurements, formal screen-reader behavior, expired-result recovery, and comprehensive WCAG 2.2 AA conformance remain unverified. Earlier results and pending-review language below are historical milestone records. Current startup, acceptance evidence, and repository status are in the testing guide. Commit/push await approval; Part 7 has not begun.

Milestone D integrates the V0.2 questionnaire with the existing database-backed recommendation service. It does not change matching, affordability, eligibility, sorting, or category logic. No real housing data is bundled or collected by the request path.

## Request and service boundary

`POST /api/recommendations` accepts only `application/json` and a JSON object with `budget_cents`, `distance_miles`, `bedrooms`, `bathrooms`, `amenities`, `mandatory_amenities`, `distance_required`, `bedrooms_required`, and `bathrooms_required`. The budget is required integer cents; nullable nonfinancial choices use JSON `null`; optional amenity collections are arrays of codes; must-have flags are JSON booleans. Unknown keys, duplicate JSON object keys, duplicate amenity codes, invalid types, and invalid preference combinations return a safe 400 response. Unsupported content types return 415 and malformed JSON returns 400.

`StudentPreferences` is constructed before opening the database. The route then gets the request-scoped, read-only `HousingRepository` and calls `get_recommendations()` with `datetime.now(UTC)`, the configured price, fee, and fee-review windows, and app-configured `DEMO_MODE`. URL parameters and payloads cannot choose demo mode. Categories and rows are serialized in the service-provided order.

The response includes the mode and disclaimer, normalized preference selections, all four ordered categories (including empty groups), and per-result reviewed name/layout facts, disclosed distance when the service provides one, pricing basis, engine-supplied financial labels and reasons/issues, selected-preference explanations, and price/fee evidence dates. It does not expose a direct database listing or run a second matching/ranking pass.

## Financial and real/demo presentation

Real result cards preserve the service's base-price label, including the exact `Contact Needed` label when the base is unconfirmed. A confirmed base with an unresolved total is displayed as `Total cost: Contact Needed`. The engine's total labels, budget categories, reasons, issues, and disclosures are carried through. The price basis is stated separately. Nonmonthly charges are not presented as monthly totals.

Demo cards retain their illustrative category names and clearly label the advertised base price. Individual demo records distinguish base-budget matches from flexible alternatives and state that complete affordability is unverified. Whole-unit demo records explicitly state that individual monthly cost is not established. Demo records stay in their own service-selected groups. Real mode over the canonical demo-only test database returns four empty real groups, not fictional fallbacks. An empty real result is distinct from a missing or invalid database error.

## Browser flow and accessibility

The five-step questionnaire submits JSON to the API, disables navigation during submission, announces loading/errors through live regions, and keeps entered answers in tab-scoped `sessionStorage`. The API response is also kept in tab-scoped storage so `/results` can render it after navigation and refresh. Returning to `/find` restores saved answers. Result text is created with DOM nodes and `textContent`; housing text is never inserted as HTML. No result detail, compare, contact, or external-link flow was added.

Milestone E refined the results page using the approved V0.2 card styles, local building artwork, and responsive three/two/one-column layout. It shows the independent-project disclosure and mode banner through the shared base. The selected preferences and Edit answers action appear above the categories. Existing keyboard focus styling and reduced-motion support remain in effect. These are accessibility improvements toward WCAG 2.2 AA, not a formal compliance claim.


The no-script form POST remains a validation-only fallback and clearly states that results were not generated. Recommendation requests require JavaScript so the browser can submit the JSON contract.

## Freshness configuration

The application defaults `PRICE_MAX_AGE_DAYS`, `FEE_MAX_AGE_DAYS`, and `REVIEW_MAX_AGE_DAYS` to 30 days as provisional defaults requested for this integration. These can be overridden independently through `TERPKEYS_*` environment values or a factory mapping. An explicit all-`None` override remains possible and yields a safe 503 if recommendations are requested. Freshness only determines whether existing verification is recent enough; it does not guarantee availability or establish facts.

## Verification

Automated verification uses the repository's existing `unittest` suite and Flask test client. New API tests cover the canonical fictional dataset, endpoint rendering assets, JSON and validation errors, duplicate fields/amenities, real/demo isolation, an empty initialized real database, a synthetic real `Contact Needed` result, unchanged database bytes across the API read, an invalid database, and offline operation. Existing tests cover read-only repository access and connection cleanup, service ordering, fee/price state distinctions, and preservation of Milestone B behavior.

The automated suite passed **127 tests** with zero failures or errors. A direct loopback HTTP check also returned 200 for `/`, `/find`, `/static/results.js`, and `POST /api/recommendations`; the response included four ordered demo groups and the expected illustrative cost labels. The server was stopped after the check, and the existing fictional database was only read. A browser executable, Node, and Playwright are not available in the environment, and no browser-testing software was installed. Before owner sign-off, manually test:

1. In PowerShell, set `$env:PYTHONPATH = 'src'`, set `$env:TERPKEYS_DATABASE = (Resolve-Path 'data/terpkeys-fictional-demo.sqlite3').Path`, and set `$env:TERPKEYS_DEMO_MODE = 'true'`. Start with `& '.\.venv\Scripts\python.exe' -B -m terpkeys` and open `http://127.0.0.1:5000/`.
2. Complete all five questionnaire steps, toggle and clear individual must-haves, navigate Back, refresh, submit, and refresh `/results`.
3. Confirm the demo banner and illustrative-only cost language; no card should claim a verified individual monthly total.
4. Repeat with keyboard only. Check that focus moves to each step heading, loading and errors are announced, and the submit action cannot be triggered twice while pending.
5. Check 1280px, 390px, and 320px viewports for readable content, card reflow, and no horizontal overflow.
6. In real mode, check an initialized empty database (four empty groups), then a missing database (safe service-unavailable message). Do not seed or alter a persistent housing database for this check.

## Changed files and boundaries

New: `src/terpkeys/routes/api.py`, `src/terpkeys/static/results.js`, `src/terpkeys/templates/results.html`, `tests/test_api.py`, and this document.


`pyproject.toml` already includes package data patterns for all Jinja, CSS, JavaScript, and SVG resources, so no packaging change was needed. The installed Flask packages were reused; nothing was installed or upgraded. The existing database adapter remains read-only and never initializes, migrates, seeds, or writes request data. Original approved design references are unchanged. Work remains uncommitted and local; added expenditure is **$0**.

## Limitations and next review

- The owner reports successful browser interaction, keyboard controls, and general mobile simulation. Exact viewport measurements and formal accessibility checks remain outstanding.
- The real housing database is not included, so real cards are only verified with empty-database and service-level synthetic fixtures.
- The provisional 30-day windows need owner review.
- Result and answer storage depends on browser session storage; a restricted/private browser that blocks it will show a safe recovery message.
- No apartment detail, comparison, contact, data collection, public deployment, or AI runtime was added. Milestone F has since been authorized and completed; final commit and push await owner review.
