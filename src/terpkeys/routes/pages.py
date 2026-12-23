"""Student-facing V0.2 pages and the validated questionnaire handoff."""

from flask import Blueprint, current_app, redirect, render_template, request, url_for

from terpkeys.services.preferences import StudentPreferences


pages = Blueprint("pages", __name__)

BUDGETS = ((90000, "$900"), (120000, "$1,200"), (150000, "$1,500"),
           (180000, "$1,800"), (230000, "$2,300"))
DISTANCES = (("0.5", "Within 0.5 miles"), ("1", "Within 1 mile"),
             ("2", "Within 2 miles"))
COUNTS = (("1", "1"), ("2", "2"), ("3", "3"), ("4", "4"))
AMENITIES = (("gym", "Gym"), ("study_rooms", "Study rooms"), ("parking", "Parking"),
             ("pool", "Pool"), ("furnished", "Furnished"),
             ("in_unit_laundry", "In-unit laundry"))
STEPS = ("budget", "distance", "bedrooms", "bathrooms", "amenities")


def _render_questionnaire(*, errors=(), submitted=False, status=200):
    return render_template("questionnaire.html", demo=current_app.config["DEMO_MODE"],
                           budgets=BUDGETS, distances=DISTANCES, counts=COUNTS,
                           amenities=AMENITIES, errors=errors, submitted=submitted,
                           steps=STEPS), status


@pages.get("/")
def home():
    return render_template("home.html", demo=current_app.config["DEMO_MODE"])


@pages.get("/find")
def find():
    return _render_questionnaire(submitted=request.args.get("submitted") == "1")


@pages.post("/find")
def validate_questionnaire_fallback():
    """Keep server-side form validation for no-script clients; JS uses the JSON API."""
    form = request.form
    try:
        budget = int(form.get("budget_cents", ""))
        distance_raw = form.get("distance_miles", "")
        distance = None if distance_raw == "" else float(distance_raw)
        bedroom_raw, bathroom_raw = form.get("bedrooms", ""), form.get("bathrooms", "")
        bedrooms = None if bedroom_raw == "" else int(bedroom_raw)
        bathrooms = None if bathroom_raw == "" else int(bathroom_raw)
        selected, mandatory = form.getlist("amenities"), form.getlist("mandatory_amenities")
        if len(selected) != len(set(selected)) or len(mandatory) != len(set(mandatory)):
            raise ValueError("Remove repeated amenity selections and try again.")
        StudentPreferences(
            budget_cents=budget, distance_miles=distance, bedrooms=bedrooms,
            bathrooms=bathrooms, amenities=frozenset(selected),
            mandatory_amenities=frozenset(mandatory),
            distance_required=form.get("distance_required") == "on",
            bedrooms_required=form.get("bedrooms_required") == "on",
            bathrooms_required=form.get("bathrooms_required") == "on",
        )
    except (TypeError, ValueError) as error:
        return _render_questionnaire(errors=(str(error) or "Check your answers and try again.",), status=400)
    return redirect(url_for("pages.find", submitted="1"), code=303)


@pages.get("/results")
def results():
    return render_template("results.html", demo=current_app.config["DEMO_MODE"])
