"""Local JSON API backed only by the existing recommendation service."""

from datetime import UTC, datetime
import json

from flask import Blueprint, current_app, jsonify, request
from werkzeug.exceptions import BadRequest

from terpkeys.database.web import get_repository
from terpkeys.domain.housing import PricingBasis
from terpkeys.services.preferences import StudentPreferences
from terpkeys.services.recommendation_service import get_recommendations
from terpkeys.services.recommendations import Category
from terpkeys.config import get_freshness_policy


api = Blueprint("api", __name__, url_prefix="/api")
_FIELDS = frozenset({
    "budget_cents", "distance_miles", "bedrooms", "bathrooms", "amenities",
    "mandatory_amenities", "distance_required", "bedrooms_required", "bathrooms_required",
})


class PayloadError(ValueError):
    def __init__(self, field: str, message: str):
        self.field = field
        super().__init__(message)


def validate_preferences(payload: object) -> StudentPreferences:
    if type(payload) is not dict:
        raise PayloadError("request", "Send a JSON object of questionnaire answers.")
    unknown = set(payload) - _FIELDS
    if unknown:
        raise PayloadError("request", "The request contains unsupported fields.")
    data = dict(payload)
    for field in _FIELDS - data.keys():
        if field in {"amenities", "mandatory_amenities"}:
            data[field] = []
        elif field.endswith("_required"):
            data[field] = False
        else:
            data[field] = None
    for field in ("amenities", "mandatory_amenities"):
        value = data[field]
        if type(value) is not list or any(type(item) is not str for item in value):
            raise PayloadError(field, "Choose supported options from the list.")
        if len(value) != len(set(value)):
            raise PayloadError(field, "Repeated selections are not allowed.")
    for field in ("distance_required", "bedrooms_required", "bathrooms_required"):
        if type(data[field]) is not bool:
            raise PayloadError(field, "This setting must be true or false.")
    for field in ("budget_cents", "bedrooms", "bathrooms"):
        if data[field] is not None and type(data[field]) is not int:
            raise PayloadError(field, "Use a whole-number selection.")
    distance = data["distance_miles"]
    if distance is not None and type(distance) not in (int, float):
        raise PayloadError("distance_miles", "Choose a supported distance or null.")
    try:
        return StudentPreferences(
            budget_cents=data["budget_cents"], distance_miles=distance,
            bedrooms=data["bedrooms"], bathrooms=data["bathrooms"],
            amenities=data["amenities"], mandatory_amenities=data["mandatory_amenities"],
            distance_required=data["distance_required"],
            bedrooms_required=data["bedrooms_required"],
            bathrooms_required=data["bathrooms_required"],
        )
    except (TypeError, ValueError) as error:
        message = str(error)
        field = next((name for name in _FIELDS if name in message), "request")
        if "budget" in message:
            field = "budget_cents"
        raise PayloadError(field, message) from error


def _outcome(item):
    return {"field": item.field, "mandatory": item.mandatory,
            "match": item.match.value, "difference": item.difference,
            "reason": item.reason}


def _fee(item):
    return {"name": item.name, "amount_cents": item.amount_cents,
            "frequency": item.frequency.value, "scope": item.scope.value,
            "mandatory": item.mandatory.value, "inclusion": item.inclusion.value,
            "applicability": item.applicability.value}


def price_labels(financial, *, fictional, category=None):
    # Demo amounts are explicitly illustrations and never presented as verified.
    if fictional:
        amount = (f"${financial.demo_cents // 100:,}.{financial.demo_cents % 100:02d} / month"
                  if financial.demo_cents is not None else "Contact Needed")
        base = ("Illustrative whole-unit price: " if financial.basis is PricingBasis.WHOLE_UNIT
                else "Illustrative base price: ") + amount
        if financial.demo_cents is None and category is None:
            base = "Contact Needed"
        if financial.basis is PricingBasis.WHOLE_UNIT:
            total = "Whole-unit rental. Your individual monthly cost has not been established."
        elif category is Category.DEMO_EXACT:
            total = "Illustrative base-budget match only; fees and complete affordability are unverified."
        elif category is Category.DEMO_ALTERNATIVE:
            total = "Illustrative base-budget alternative; fees and complete affordability are unverified."
        elif category is None:
            total = "Illustrative price only; fees and complete affordability are unverified."
        else:
            total = "Illustrative price unknown; confirm current pricing and fees."
    else:
        base = financial.base_label
        total = (financial.total_label if financial.total_label != "Contact Needed"
                 else "Total cost: Contact Needed")
    return base, total


def _card(row):
    offer = row.details.offer
    plan = offer.floor_plan
    community = plan.community
    financial = row.financial
    base, total = price_labels(financial, fictional=row.fictional, category=row.category)
    fee_evidence_dates = [
        {"name": fee.name, "verified_at": fee.evidence.verified_at.isoformat()}
        for fee in row.details.applicable_fees if fee.evidence is not None
    ]
    return {
        "offer_id": offer.id,
        "floor_plan_id": plan.id,
        "community_id": community.id,
        "name": community.name,
        "floor_plan": plan.name,
        "bedrooms": plan.bedrooms,
        "bathrooms": None if plan.bathrooms is None else str(plan.bathrooms),
        "distance_miles": (community.distance_miles if row.distance_disclosure else None),
        "distance_disclosure": row.distance_disclosure,
        "pricing_basis": financial.basis.value,
        "category": row.category.value,
        "fictional": row.fictional,
        "base_label": base,
        "total_label": total,
        "verified_base_cents": financial.verified_base_cents,
        "starting_cents": financial.starting_cents,
        "verified_monthly_fee_subtotal_cents": financial.verified_monthly_fee_subtotal_cents,
        "individual_lower_bound_cents": financial.individual_lower_bound_cents,
        "individual_total_cents": financial.individual_total_cents,
        "whole_unit_total_cents": financial.whole_unit_total_cents,
        "financial_reasons": list(financial.reasons),
        "financial_issues": list(financial.issues),
        "disclosure": financial.disclosure,
        "nonmonthly_charges": [_fee(item) for item in financial.nonmonthly_charges],
        "preference_outcomes": [_outcome(item) for item in row.preferences],
        "price_evidence_at": (offer.evidence.verified_at.isoformat() if offer.evidence else None),
        "fee_review_at": (offer.mandatory_fee_review.verified_at.isoformat()
                           if offer.mandatory_fee_review else None),
        "fee_evidence_dates": fee_evidence_dates,
    }


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PayloadError("request", "Duplicate JSON fields are not allowed.")
        result[key] = value
    return result


@api.post("/recommendations")
def recommendations():
    if request.mimetype != "application/json":
        return jsonify(error="unsupported_media_type",
                       message="Send questionnaire answers as application/json."), 415
    try:
        payload = json.loads(request.get_data(as_text=True), object_pairs_hook=unique_object)
    except PayloadError as error:
        return jsonify(error="validation_error", field_errors={error.field: str(error)}), 400
    except (BadRequest, json.JSONDecodeError, UnicodeDecodeError):
        return jsonify(error="invalid_json", message="The request body is not valid JSON."), 400
    try:
        preferences = validate_preferences(payload)
    except PayloadError as error:
        return jsonify(error="validation_error", field_errors={error.field: str(error)}), 400

    policy = get_freshness_policy()
    rows = get_recommendations(
        get_repository(), preferences, as_of=datetime.now(UTC), **policy,
        demo=current_app.config["DEMO_MODE"],
    )
    return jsonify(
        mode="demo" if current_app.config["DEMO_MODE"] else "real",
        disclaimer=("Illustrative fictional records; not real housing information."
                    if current_app.config["DEMO_MODE"]
                    else "Real mode includes only approved, reviewed records in the configured database."),
        preferences={"budget_cents": preferences.budget_cents,
                     "distance_miles": preferences.distance_miles,
                     "bedrooms": preferences.bedrooms, "bathrooms": preferences.bathrooms,
                     "amenities": sorted(preferences.amenities),
                     "mandatory_amenities": sorted(preferences.mandatory_amenities),
                     "distance_required": preferences.distance_required,
                     "bedrooms_required": preferences.bedrooms_required,
                     "bathrooms_required": preferences.bathrooms_required},
        categories=[{"name": category.value,
                     "results": [_card(row) for row in rows[category]]}
                    for category in rows],
    )
