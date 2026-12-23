"""Read-only listing details and server-validated comparison."""

from datetime import UTC, datetime
import json
import re
from urllib.parse import urlsplit

from flask import Blueprint, current_app, render_template, request
from werkzeug.exceptions import BadRequest

from terpkeys.config import get_freshness_policy
from terpkeys.database.web import get_repository
from terpkeys.domain.housing import ContactStatus
from terpkeys.routes.api import price_labels, unique_object, validate_preferences
from terpkeys.services.affordability import assess_listing_costs, has_official_source
from terpkeys.services.recommendations import DISTANCE_DISCLOSURE, display_distance, is_approved, linked_evidence
from terpkeys.services.recommendation_service import get_recommendations

listings = Blueprint("listings", __name__)
_ID = re.compile(r"^[1-9][0-9]{0,17}$")



def _selected_ids(values):
    if not 2 <= len(values) <= 3 or any(not _ID.fullmatch(value) for value in values):
        raise ValueError("Choose two or three valid listings to compare.")
    ids = [int(value) for value in values]
    if len(ids) != len(set(ids)):
        raise ValueError("A listing can only appear once in a comparison.")
    return ids


def _offer_rows(groups):
    return {row.details.offer.id: row for group in groups.values() for row in group}


def _evidence_date(evidence):
    return evidence.verified_at.strftime("%b %d, %Y") if evidence else None


def _money(cents):
    if cents is not None:
        return f"${cents // 100:,}.{cents % 100:02d}"


def _observations(records, community, now):
    result = []
    for obs in records:
        supported = community.is_demo or (
            is_approved(obs, now) and has_official_source(obs.evidence, community)
            and obs.evidence.verified_at <= now
        )
        result.append({"code": obs.amenity.code, "name": obs.amenity.label,
                       "presence": obs.presence.value if supported else "unknown"})
    return result


def _listing(details, plan_details, aggregate, financial, now, policy, category=None):
    offer = details.offer
    plan = plan_details.floor_plan
    community = aggregate.community
    demo = community.is_demo

    def evidence(kind, key, *fields):
        return max((e for e in aggregate.evidence if e.subject_kind == kind
                    and e.subject_key == str(key) and e.field_name in fields
                    and has_official_source(e, community) and e.verified_at <= now),
                   key=lambda e: e.verified_at, default=None)

    available = evidence("floor_plan", plan.id, "availability")
    floor_amenities = _observations(plan_details.amenities, community, now)
    furnished = next((a["presence"] for a in floor_amenities if a["code"] == "furnished"), "unknown")
    base, total = price_labels(financial, fictional=demo, category=category)
    miles = display_distance(community)
    fees = []
    for fee in details.applicable_fees:
        verified = (is_approved(fee, now) and has_official_source(fee.evidence, community)
                    and fee.evidence.verified_at <= now
                    and now - fee.evidence.verified_at <= policy["fee_max_age"])
        if not (verified or demo):
            continue
        fees.append({"name": fee.name, "amount": _money(fee.amount_cents),
                     "frequency": fee.frequency.value.replace("_", " "),
                     "mandatory": fee.mandatory.value, "applicability": fee.applicability.value,
                     "scope": fee.scope.value.replace("_", " "), "inclusion": fee.inclusion.value,
                     "evidence_date": _evidence_date(fee.evidence)})
    phone = re.sub(r"[ ()-]", "", community.leasing_phone or "")
    phone_ok = (not demo and community.contact_status is ContactStatus.VERIFIED
                and evidence("community", community.id, "leasing_phone")
                and re.fullmatch(r"\+?[0-9]{7,15}", phone))
    website = community.official_origin
    website_ok = bool(not demo and website and _safe_url(website))
    return {
        "offer_id": offer.id, "community_id": community.id, "floor_plan_id": plan.id,
        "name": community.name, "floor_plan": plan.name, "fictional": demo,
        "address": community.address if evidence("community", community.id, "address") else None,
        "distance": f"{miles:g} miles" if miles is not None else None,
        "distance_disclosure": "Fictional sample distance." if demo else DISTANCE_DISCLOSURE if miles is not None else None,
        "bedrooms": plan.bedrooms if demo or evidence("floor_plan", plan.id, "layout", "bedrooms") else None,
        "bathrooms": plan.bathrooms if demo or evidence("floor_plan", plan.id, "layout", "bathroom_half_units") else None,
        "square_feet": plan.square_feet if demo or evidence("floor_plan", plan.id, "square_feet") else None,
        "availability": plan.availability if available else None, "availability_verified": _evidence_date(available),
        "basis": offer.basis.value.replace("_", " "), "base_label": base, "total_label": total,
        "starting": _money(financial.starting_cents), "fee_review": _evidence_date(offer.mandatory_fee_review),
        "fees": fees, "financial_issues": financial.issues, "financial_reasons": financial.reasons,
        "community_amenities": _observations(aggregate.amenities, community, now),
        "floor_plan_amenities": floor_amenities, "furnished": furnished,
        "price_verified": _evidence_date(offer.evidence),
        "source_url": website if website_ok else None, "contact_verified": website_ok,
        "contact_phone": phone if phone_ok else None, "fictional_contact_note": demo,
    }


def _safe_url(value):
    if not isinstance(value, str) or not value.isascii() or any(
        c.isspace() or ord(c) < 32 or c in "\\\\@?#" for c in value
    ):
        return False
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        labels = host.split(".")
        valid_host = (
            len(host) <= 253 and len(labels) >= 2
            and re.fullmatch(r"[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{2,59}", labels[-1])
            and labels[-1].lower() not in {"localhost", "local", "internal"}
            and all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                    for label in labels)
        )
        return bool(parsed.scheme in {"http", "https"} and parsed.path == ""
                    and not parsed.netloc.endswith(":") and valid_host
                    and (parsed.port is None or parsed.port > 0))
    except ValueError:
        return False


@listings.get("/apartments/<int:offer_id>")
def apartment_detail(offer_id):
    demo = current_app.config["DEMO_MODE"]
    now = datetime.now(UTC)
    policy = get_freshness_policy()
    repository = get_repository()
    try:
        if not 0 < offer_id <= 2**63 - 1:
            raise LookupError
        # The request owns this read-only connection; teardown releases the snapshot.
        repository.connection.execute("BEGIN DEFERRED")
        offer = repository.get_rental_offer(offer_id)
        floor = offer.floor_plan
        root = floor.community
        if root.is_demo != demo or not all(row.active for row in (root, floor, offer)):
            raise LookupError
        aggregate = repository.get_community_details(root.id)
        plan = next(p for p in aggregate.floor_plans if p.floor_plan == floor)
        details = next(d for d in plan.offers if d.offer == offer)
        if not demo and (
            not all(is_approved(row, now) for row in (root, floor, offer))
            or not linked_evidence(root, aggregate.evidence, root, "community", now)
            or not linked_evidence(floor, plan.evidence, root, "floor_plan", now)
            or not has_official_source(offer.evidence, root) or offer.evidence.verified_at > now
        ):
            raise LookupError
        financial = assess_listing_costs(details, demo=demo, as_of=now, **policy)
        item = _listing(details, plan, aggregate, financial, now, policy)
        return render_template("apartment_detail.html", item=item, demo=demo)
    except (LookupError, StopIteration):
        return render_template("listing_unavailable.html", demo=demo), 404


@listings.route("/compare", methods=["GET", "POST"])
def compare():
    demo = current_app.config["DEMO_MODE"]
    if request.method == "GET":
        return render_template("compare.html", demo=demo, items=None)
    try:
        if (set(request.form) != {"offer_ids", "preferences"}
                or len(request.form.getlist("preferences")) != 1 or request.files):
            raise ValueError("Choose offers from your current recommendations.")
        ids = _selected_ids(request.form.getlist("offer_ids"))
        payload = json.loads(request.form["preferences"], object_pairs_hook=unique_object)
        preferences = validate_preferences(payload)
    except (ValueError, BadRequest, RecursionError):
        return render_template("compare.html", demo=demo, items=None,
                               error="Invalid selection or answers. Choose two or three distinct offers from a current search."), 400

    now = datetime.now(UTC)
    policy = get_freshness_policy()
    repository = get_repository()
    repository.connection.execute("BEGIN DEFERRED")
    rows = _offer_rows(get_recommendations(repository, preferences, demo=demo, as_of=now, **policy))
    if any(identifier not in rows for identifier in ids):
        return render_template("compare.html", demo=demo, items=None, refresh=True,
                               error="A selected offer is no longer eligible. Submit your answers again for current results."), 400
    items = []
    communities = {}
    for identifier in ids:
        row = rows[identifier]
        floor = row.details.offer.floor_plan
        if floor.community.id not in communities:
            communities[floor.community.id] = repository.get_community_details(floor.community.id)
        aggregate = communities[floor.community.id]
        plan = next(p for p in aggregate.floor_plans if p.floor_plan.id == floor.id)
        items.append(_listing(row.details, plan, aggregate, row.financial, now, policy, row.category))
    return render_template("compare.html", demo=demo, items=items)
