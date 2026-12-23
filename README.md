# TerpKeys

**Your Key to Off-Campus Living**

TerpKeys is a local portfolio application for University of Maryland, College Park students exploring off-campus housing. A five-step questionnaire produces explained recommendations, offer details, and comparisons of two or three offers.

The included eight apartments are fictional. TerpKeys is independent of UMD and provides no live inventory or real leasing opportunities.

## Features

- Individual budget, distance, bedroom, bathroom, and amenity preferences.
- Flexible preferences with optional must-have requirements.
- Explained recommendation groups, editable answers, apartment details, and comparison.
- Responsive interface, keyboard focus styles, and reduced-motion support.
- Explicit fictional-data labels and conservative financial disclosures.

## Verified technical accomplishments

- A clean Windows source checkout installed the pinned dependencies, rebuilt all eight fictional apartments, and served recommendations.
- Independent verification passed 156 unit/integration tests and a Chromium browser run. An earlier documented browser run reported 161 checks; the later run's exact count was not retained.
- The web application reads housing data from SQLite without creating, migrating, or changing it during student requests.

![TerpKeys homepage](docs/images/homepage.png)

## Stack and architecture

Python 3.14+, Flask, Jinja2, SQLite, HTML, CSS, SVG, and vanilla JavaScript. Tests use unittest and Flask's test client; the separate browser suite uses an installed Chromium browser. No paid services, frontend build system, or AI runtime is required.

Browser -> Flask blueprints -> validated preferences -> deterministic recommendation service -> repository snapshot -> SQLite.

The Flask factory owns configuration and request lifecycle. Domain models validate facts; repository operations maintain evidence and relationships. Web requests open existing databases read-only and never seed or migrate them. Templates and static assets are included locally.

## Recommendation and affordability rules

Money uses integer cents. Budget is mandatory; other preferences can be flexible or required. Individual and whole-unit prices remain distinct: the engine never assumes roommate division. Unknown mandatory fees are not zero, starting prices are lower bounds, and unsupported totals remain Contact Needed. Real records require approval and matching current evidence. Fictional prices illustrate base-budget matching without establishing full affordability.

See [recommendation logic](docs/recommendation_engine.md), [database design](docs/housing_database.md), and [API](docs/api.md).

## Application walkthrough

Choose a budget and optional housing preferences in the five-step questionnaire:

![Housing questionnaire with a $1,500 budget selected](docs/images/questionnaire.png)

Review explained fictional recommendations and their illustrative pricing:

![Two fictional recommendation cards with price, rental basis, and affordability disclosures](docs/images/results.png)

Inspect an individual offer and its available details:

![Fictional apartment details](docs/images/apartment-detail.png)

Compare selected offers and their pricing and affordability disclosures:

![Side-by-side comparison of two fictional apartments](docs/images/comparison.png)

## Setup and run

Use Python 3.14 or newer. The verified environment uses Python 3.14.7. From this repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c constraints.txt Flask==3.1.3
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -B -m terpkeys.database.seed --database data/terpkeys-fictional-demo.sqlite3 --source legacy/terminal/apartments.txt
$env:TERPKEYS_DEMO_MODE = 'true'
$env:TERPKEYS_DATABASE = 'data/terpkeys-fictional-demo.sqlite3'
.\.venv\Scripts\python.exe -B -m terpkeys
```

Open http://127.0.0.1:5000/ and stop with Ctrl+C. After setup, Windows users can double-click `start_terpkeys.bat` to open the browser automatically. Installation requires internet or cached packages; normal demo operation works offline. All software requirements cost $0.

On macOS/Linux use `.venv/bin/python` and `export PYTHONPATH=src`, `export TERPKEYS_DEMO_MODE=true`, and `export TERPKEYS_DATABASE=data/terpkeys-fictional-demo.sqlite3`. These platforms have not been separately verified.

The supported workflow runs from a source checkout. Editable and wheel installation are not verified. The canonical fictional input must remain at `legacy/terminal/apartments.txt`. Seed commands initialize all three migrations and refuse to overwrite conflicting records. Keep existing databases; use a new filename for a separate rebuild. Startup defaults to real mode unless demo mode is explicitly enabled. No real dataset is included.

## Testing

With PYTHONPATH set as above:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B tests/browser_compare.py "C:\Program Files\Google\Chrome\Application\chrome.exe"
```

Independent verification on Windows with a fresh virtual environment passed 156 unit/integration tests and the Chromium browser suite. A previous documented run reported 161 browser checks; the later captured output did not retain its count. Tests create disposable databases; the batch-launcher test requires Windows. See [testing](docs/testing.md) for staging verification and limitations.

## AI-Assisted Development & Transparency

OpenAI ChatGPT and Codex assisted throughout development with planning, architecture, code generation, debugging, testing, and documentation. The project owner directed requirements and architectural decisions, reviewed implementation, and approved milestones. The owner confirms that the building illustration, prototype imagery, and project branding were created for TerpKeys through a ChatGPT/Codex-assisted workflow; Uber and Uber Eats provided visual inspiration, not copied code, logos, or proprietary assets.

Local LLM experiments evaluated structured data extraction, output accuracy, hallucination detection, and computational feasibility. The results were not sufficiently reliable for operational housing decisions. TerpKeys uses deterministic algorithms for recommendations and affordability; the running application has no LLM dependency, external AI API, or paid AI service. The [local AI decision record](docs/decisions/local-ai.md) explains the evaluation and its limits.

## Limitations and provenance

This is a UMD College Park portfolio demonstration using fictional data, not a production housing service. Real-data collection, administration UI, accounts, scraping, public hosting, and AI integration are outside the implemented scope. Formal screen-reader testing, comprehensive WCAG conformance, and large-dataset performance remain unverified. Browser session storage and JavaScript are required for results and comparison; saved results expire after 15 minutes.

This directory is a curated snapshot of a completed private development project. Protected original development materials and history remain in that repository. See [architecture](docs/architecture.md), [design](docs/design.md), and [third-party notices](docs/third-party-notices.md). No general project license is granted. Third-party components retain their respective licenses.
