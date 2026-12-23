"""Deterministic offer matching over complete, caller-supplied community aggregates."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from math import isfinite

from terpkeys.database.repository import CommunityDetails, OfferDetails
from terpkeys.domain.housing import Presence, PriceStatus, PricingBasis
from .affordability import BudgetAssessment, FinancialAssessment, assess_affordability, has_official_source
from .preferences import StudentPreferences


class Category(StrEnum):
    BEST = "Best Matches"
    ALTERNATIVE = "Worth Considering"
    WHOLE = "Whole-Unit Rentals to Explore"
    CONTACT = "Contact Needed"
    DEMO_EXACT = "Illustrative base-budget matches"
    DEMO_ALTERNATIVE = "Illustrative base-budget alternatives"
    DEMO_WHOLE = "Illustrative whole-unit exploration"
    DEMO_UNKNOWN = "Illustrative price unknown"


class Match(StrEnum):
    MATCH = "match"
    DEVIATION = "deviation"
    UNKNOWN = "unknown"


DISTANCE_DISCLOSURE = "Approximate straight-line distance from McKeldin Library."


def display_distance(root):
    """Use the approved community's stored measurement and separate provenance.

    Manual geographic review establishes the real measurement method. Free-text
    provenance has no standardized format for machine verification.
    """
    miles = root.distance_miles
    provenance = (root.geographic_provenance or "").strip()
    if type(miles) not in (int, float) or not isfinite(miles) or miles < 0 or not provenance:
        return None
    if not root.is_demo:
        note = provenance.casefold().replace("-", " ")
        if "mckeldin library" not in note or not any(m in note for m in ("straight line", "haversine")):
            return None
    return miles


@dataclass(frozen=True)
class PreferenceOutcome:
    field: str  # distance, bedrooms, bathroom_half_units, or an amenity code
    mandatory: bool
    match: Match
    difference: int | float | None  # absolute layout difference or excess miles
    reason: str


@dataclass(frozen=True)
class Recommendation:
    details: OfferDetails  # offer.id, offer.floor_plan.id and offer.floor_plan.community.id
    financial: FinancialAssessment
    category: Category
    preferences: tuple[PreferenceOutcome, ...]
    distance_disclosure: str | None

    @property
    def fictional(self) -> bool:
        return self.details.offer.floor_plan.community.is_demo

    @property
    def reasons(self) -> tuple[str, ...]:
        return (*self.financial.reasons, *self.financial.issues,
                *(outcome.reason for outcome in self.preferences))


def is_approved(row, as_of):
    return (row.active and bool((row.approved_by or "").strip())
            and row.approved_at is not None and row.approved_at <= as_of)


def linked_evidence(row, evidence, community, kind, as_of):
    matches = [item for item in evidence if item.id == row.evidence_id]
    if len(matches) == 1:
        item = matches[0]
        if (has_official_source(item, community) and item.subject_kind == kind
                and item.subject_key == str(row.id) and item.verified_at <= as_of):
            return item
    return None


def _amenity(code, community, plan, demo, as_of):
    """Shared amenities may use either scope. In-unit features require plan evidence.

    Active observations must agree. Unsupported or explicitly unknown active
    observations leave the answer unresolved. Inactive history is ignored.
    """
    states = set()
    plan_observed = False
    for owner, observations in ((community.community, community.amenities),
                                (plan.floor_plan, plan.amenities)):
        for obs in observations:
            if obs.amenity.code != code or not obs.active:
                continue
            if obs.owner != owner:
                return Presence.UNKNOWN
            if not demo and (not is_approved(obs, as_of) or not has_official_source(obs.evidence, community.community)
                             or obs.evidence.verified_at > as_of):
                return Presence.UNKNOWN
            states.add(obs.presence)
            plan_observed |= owner == plan.floor_plan
    if code in {"furnished", "in_unit_laundry"} and not plan_observed:
        return Presence.UNKNOWN
    return states.pop() if len(states) == 1 else Presence.UNKNOWN


def _preferences(prefs, community, plan, layout, demo, as_of):
    root = community.community
    floor = plan.floor_plan
    outcomes = []
    if prefs.distance_miles is not None:
        miles = display_distance(root)
        required = prefs.distance_required
        if miles is None:
            outcomes.append(PreferenceOutcome("distance", required, Match.UNKNOWN, None,
                                              "Distance could not be established."))
        else:
            # Compare stored miles directly. The supported thresholds are exactly
            # representable floats. Decimal formatting is only for the explanation.
            excess = max(0, miles - prefs.distance_miles)
            if excess:
                display = Decimal(str(miles)) - Decimal(str(prefs.distance_miles))
                unit = "mile" if display == 1 else "miles"
                reason = f"{display} {unit} beyond your preferred distance."
            else:
                unit = "mile" if miles == 1 else "miles"
                reason = f"Within your preferred distance ({miles:g} {unit})."
            outcomes.append(PreferenceOutcome("distance", required, Match.DEVIATION if excess else Match.MATCH,
                                              excess, reason))
    for field, wanted, required in (("bedrooms", prefs.bedrooms, prefs.bedrooms_required),
                                    ("bathroom_half_units", prefs.bathroom_half_units, prefs.bathrooms_required)):
        if wanted is None:
            continue
        value = getattr(floor, field)
        label, unit = (("Bedroom count", "bedroom") if field == "bedrooms"
                       else ("Bathroom count", "bathroom"))
        if value is None or (not demo and layout.field_name not in ("layout", field)):
            outcomes.append(PreferenceOutcome(field, required, Match.UNKNOWN, None,
                                              f"{label} could not be established."))
            continue
        difference = abs(value - wanted)
        divisor = 1 if field == "bedrooms" else 2
        actual, requested = Decimal(value) / divisor, Decimal(wanted) / divisor
        plural = "" if actual == 1 else "s"
        requested_plural = "" if requested == 1 else "s"
        if difference == 0:
            reason = f"Matches your requested layout: {actual} {unit}{plural}."
        else:
            direction = "more" if actual > requested else "fewer"
            amount = Decimal(difference) / divisor
            reason = f"{actual} {unit}{plural}, {amount} {direction} than your requested {requested}."
        outcomes.append(PreferenceOutcome(field, required, Match.DEVIATION if difference else Match.MATCH,
                                          difference, reason))
    for code in sorted(prefs.amenities):
        presence = _amenity(code, community, plan, demo, as_of)
        match, description = {
            Presence.PRESENT: (Match.MATCH, "present"), Presence.ABSENT: (Match.DEVIATION, "absent"),
            Presence.UNKNOWN: (Match.UNKNOWN, "unconfirmed"),
        }[presence]
        scope = ""
        if presence is not Presence.UNKNOWN:
            local = any(o.active and o.amenity.code == code for o in plan.amenities)
            scope = " (floor plan)" if local else " (community)"
        amenity_label = {
            "gym": "Gym", "study_rooms": "Study rooms", "parking": "Parking",
            "pool": "Pool", "furnished": "Furnished", "in_unit_laundry": "In-unit laundry",
        }[code]
        outcomes.append(PreferenceOutcome(code, code in prefs.mandatory_amenities, match, None,
                                          f"{amenity_label}{scope}: {description}."))
    return tuple(outcomes)


def _category(financial, exact, budget):
    if financial.budget is BudgetAssessment.OVER:
        return None
    if financial.budget is BudgetAssessment.DEMO:
        if financial.basis is PricingBasis.WHOLE_UNIT:
            return Category.DEMO_WHOLE
        if financial.demo_cents is None:
            return Category.DEMO_UNKNOWN
        if financial.demo_cents > budget:
            return None
        return Category.DEMO_EXACT if exact else Category.DEMO_ALTERNATIVE
    if financial.budget is BudgetAssessment.WITHIN:
        return Category.BEST if exact else Category.ALTERNATIVE
    if financial.whole_unit_total_cents is not None:
        return Category.WHOLE
    return Category.CONTACT


def _sort_key(row):
    """Within each group use comparable terms only. Unknown distances/deltas sort last."""
    offer = row.details.offer
    outcomes = {item.field: item for item in row.preferences}
    if row.category is Category.BEST:
        # All selected attributes are established for this group.
        distance = offer.floor_plan.community.distance_miles if "distance" in outcomes else 0
        return row.financial.individual_total_cents, distance, offer.id
    numeric = ("bedrooms", "bathroom_half_units", "distance")
    amenities = [v for k, v in outcomes.items() if k not in numeric and v.match is not Match.MATCH]
    categories = sum(k in outcomes and outcomes[k].match is not Match.MATCH for k in numeric) + bool(amenities)
    deltas = tuple((outcomes[k].difference is None, outcomes[k].difference or 0)
                   if k in outcomes else (False, 0) for k in numeric)
    cost = row.financial.individual_total_cents if row.category is Category.ALTERNATIVE else 0
    return categories, len(amenities), sum(a.match is Match.UNKNOWN for a in amenities), *deltas, cost, offer.id


def recommend(communities: Iterable[CommunityDetails], preferences: StudentPreferences, *,
              as_of: datetime, price_max_age: timedelta, fee_max_age: timedelta,
              review_max_age: timedelta, demo: bool = False) -> dict[Category, tuple[Recommendation, ...]]:
    """Return ordered groups, including empty groups, for one explicit execution mode."""
    if type(demo) is not bool or not isinstance(as_of, datetime) or as_of.utcoffset() is None:
        raise ValueError("Expected a boolean demo setting and an aware reference datetime")
    if any(not isinstance(age, timedelta) or age < timedelta(0)
           for age in (price_max_age, fee_max_age, review_max_age)):
        raise ValueError("Review windows require nonnegative timedeltas")
    categories = ((Category.DEMO_EXACT, Category.DEMO_ALTERNATIVE, Category.DEMO_WHOLE, Category.DEMO_UNKNOWN)
                  if demo else (Category.BEST, Category.ALTERNATIVE, Category.WHOLE, Category.CONTACT))
    groups = {category: [] for category in categories}
    as_of = as_of.astimezone(UTC)
    seen_communities, seen_plans, seen_offers = set(), set(), set()
    for community in communities:
        root = community.community
        if any(type(rows) is not tuple for rows in
               (community.floor_plans, community.amenities, community.evidence)):
            raise ValueError("Community details require repeatable tuples of plans, amenities and evidence")
        for plan in community.floor_plans:
            if any(type(rows) is not tuple for rows in (plan.offers, plan.amenities, plan.evidence)):
                raise ValueError("Floor plan details require repeatable tuples of offers, amenities and evidence")
        # Validate identities before eligibility can hide a contradictory copy.
        for kind, keys, seen in (
            ("community", (root.id,), seen_communities),
            ("floor plan", (p.floor_plan.id for p in community.floor_plans), seen_plans),
            ("offer", (o.offer.id for p in community.floor_plans for o in p.offers), seen_offers),
        ):
            for key in keys:
                if key is not None:
                    if key in seen:
                        raise ValueError(f"Duplicate recommendation {kind} ID {key}")
                    seen.add(key)
        if root.id is None or not root.active or root.is_demo != demo:
            continue
        if not demo and (not is_approved(root, as_of) or
                         not linked_evidence(root, community.evidence, root, "community", as_of)):
            continue
        for plan in community.floor_plans:
            floor = plan.floor_plan
            if floor.id is None or not floor.active or floor.community != root:
                continue
            layout = linked_evidence(floor, plan.evidence, root, "floor_plan", as_of)
            if not demo and (not is_approved(floor, as_of) or layout is None):
                continue
            outcomes = _preferences(preferences, community, plan, layout, demo, as_of)
            if any(o.mandatory and o.match is not Match.MATCH for o in outcomes):
                continue
            exact = all(o.match is Match.MATCH for o in outcomes)
            for details in plan.offers:
                offer = details.offer
                if offer.id is None or not offer.active or offer.floor_plan != floor:
                    continue
                if (offer.status is PriceStatus.DEMO) != demo:
                    continue
                if not demo and (not is_approved(offer, as_of) or not has_official_source(offer.evidence, root)):
                    continue
                financial = assess_affordability(details, budget_cents=preferences.budget_cents, as_of=as_of,
                                                 price_max_age=price_max_age, fee_max_age=fee_max_age,
                                                 review_max_age=review_max_age, demo=demo)
                category = _category(financial, exact, preferences.budget_cents)
                if category is None:
                    continue
                disclosure = "Fictional sample distance." if demo else DISTANCE_DISCLOSURE
                groups[category].append(Recommendation(details, financial, category, outcomes,
                                                       disclosure if display_distance(root) is not None else None))
    return {category: tuple(sorted(rows, key=_sort_key)) for category, rows in groups.items()}
