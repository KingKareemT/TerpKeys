"""Pure monthly cost assessment for a complete repository offer aggregate."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
import json

from terpkeys.database.repository import OfferDetails
from terpkeys.domain.housing import (
    Applicability, Community, FeeItem, FeeScope, FeesReview, FieldEvidence, FloorPlan, Frequency,
    Inclusion, MandatoryStatus, Payer, PriceStatus, PricingBasis, RentalOffer, fee_fingerprint,
)
from .preferences import validate_budget


class BudgetAssessment(StrEnum):
    NOT_ASSESSED = "not_assessed"
    WITHIN = "within_budget"
    OVER = "over_budget"
    UNCONFIRMED = "unconfirmed"
    WHOLE_UNIT = "whole_unit"
    DEMO = "fictional"


@dataclass(frozen=True, kw_only=True)
class FinancialAssessment:
    basis: PricingBasis
    stored_status: PriceStatus
    base_label: str
    verified_base_cents: int | None = None
    starting_cents: int | None = None
    demo_cents: int | None = None
    verified_monthly_fee_subtotal_cents: int | None = None
    individual_lower_bound_cents: int | None = None
    individual_total_cents: int | None = None
    whole_unit_total_cents: int | None = None
    budget: BudgetAssessment
    issues: tuple[str, ...] = ()
    nonmonthly_charges: tuple[FeeItem, ...] = ()
    reasons: tuple[str, ...]
    disclosure: str = "Confirm pricing, fees, availability, and lease terms with the leasing office."

    @property
    def base_confirmed(self) -> bool:
        return self.verified_base_cents is not None

    @property
    def total_label(self) -> str:
        cents = (self.whole_unit_total_cents if self.basis is PricingBasis.WHOLE_UNIT
                 else self.individual_total_cents)
        return "Contact Needed" if cents is None else f"${cents // 100:,}.{cents % 100:02d} / month"


def _associated_fees(details: OfferDetails) -> tuple[FeeItem, ...]:
    if type(details.applicable_fees) is not tuple:
        raise ValueError("Expected a complete, repeatable tuple of applicable fees")
    offer = details.offer
    plan = offer.floor_plan
    community = plan.community
    fees: dict[int, FeeItem] = {}
    for fee in details.applicable_fees:
        owner = fee.owner
        if isinstance(owner, RentalOffer):
            related = (owner.id == offer.id and owner.floor_plan == plan
                       and _offer_terms(owner) == _offer_terms(offer))
        else:
            related = owner == plan or owner == community
        if fee.id is None or owner.id is None or not related:
            raise ValueError("Expected an identified fee belonging to this offer hierarchy")
        if fee.id in fees and fee != fees[fee.id]:
            raise ValueError("Conflicting versions of the same fee")
        fees[fee.id] = fee
    return tuple(fees[key] for key in sorted(fees))


def _offer_terms(offer: RentalOffer) -> tuple:
    return (offer.basis.value, offer.lease_context, offer.advertised_cents, offer.qualifier.value,
            offer.status.value, offer.evidence.id if offer.evidence else None)


def has_official_source(evidence: FieldEvidence | None, community: Community) -> bool:
    """Check the linked observation against this community's approved source origin."""
    return (evidence is not None and evidence.id is not None and evidence.source.id is not None
            and evidence.source.community.id == community.id
            and evidence.source.community.official_origin == community.official_origin
            and evidence.source.checked_at.astimezone(UTC) <= evidence.verified_at.astimezone(UTC))


def fee_review_fingerprint(details: OfferDetails) -> str:
    """Record in mandatory_fee_review.financial_fingerprint at manual review.

    Pass the full current OfferDetails from the repository at review and at read.
    Immutable evidence IDs identify the reviewed terms, including fee ownership.
    """
    offer = details.offer
    rows = [(fee.id, fee_fingerprint(fee), fee.evidence.id if fee.evidence else None, fee.active,
             fee.approved_by, fee.approved_at.astimezone(UTC).isoformat() if fee.approved_at else None)
            for fee in _associated_fees(details)]
    return json.dumps(["mandatory_fees_v2", offer.floor_plan.community.id, offer.floor_plan.id,
                       offer.id, _offer_terms(offer), rows],
                      separators=(",", ":"))


def _approved(row: Community | FloorPlan | RentalOffer | FeeItem, as_of: datetime) -> bool:
    return bool(row.active and row.approved_by and row.approved_by.strip()
                and row.approved_at is not None and row.approved_at <= as_of)


def _monthly_amount(fee: FeeItem, basis: PricingBasis) -> int | None:
    """Resolve a verified monthly obligation to exact payable cents."""
    amount = fee.amount_cents
    if amount is None or fee.payer is Payer.UNKNOWN or fee.scope is FeeScope.UNKNOWN:
        return None
    if basis is PricingBasis.WHOLE_UNIT:
        # A personal quantity or share alone does not establish a unit-wide count.
        if (fee.scope is FeeScope.PER_UNIT and fee.quantity in (None, 1)
                and fee.payer in (Payer.WHOLE_UNIT, Payer.LEASEHOLDER)):
            return amount
        return None
    if fee.payer is Payer.WHOLE_UNIT:
        return None
    if fee.scope is FeeScope.PER_BEDROOM and basis is not PricingBasis.PER_BEDROOM:
        return None
    if fee.scope is FeeScope.PER_PERSON:
        if fee.quantity is None:
            return None
        amount *= fee.quantity
    elif fee.quantity not in (None, 1):
        return None
    if fee.payer is Payer.SPECIFIED_SHARE:
        payable, remainder = divmod(amount * fee.share_numerator, fee.share_denominator)
        return None if remainder else payable
    return amount


def _fee_review_issue(details: OfferDetails, as_of: datetime, max_age: timedelta) -> str | None:
    offer = details.offer
    review = offer.mandatory_fee_review
    if offer.fees_review is not FeesReview.COMPLETE or not has_official_source(review, offer.floor_plan.community):
        return "Mandatory fees have not been completely reviewed."
    if not timedelta(0) <= as_of - review.verified_at <= max_age:
        return "Mandatory-fee review falls outside the review window."
    if review.financial_fingerprint != fee_review_fingerprint(details):
        return "Mandatory-fee review does not identify the current fee set."
    if offer.evidence.verified_at.astimezone(UTC) > review.verified_at.astimezone(UTC):
        return "Price terms were verified after the mandatory-fee review."
    if any(stamp is not None and stamp.astimezone(UTC) > review.verified_at.astimezone(UTC)
           for fee in details.applicable_fees
           for stamp in (fee.approved_at, fee.evidence.verified_at if fee.evidence else None)):
        return "Applicable fee terms were reviewed or approved after the mandatory-fee review."
    return None


def assess_affordability(details: OfferDetails, *, budget_cents: int, as_of: datetime,
                         price_max_age: timedelta, fee_max_age: timedelta,
                         review_max_age: timedelta, demo: bool = False) -> FinancialAssessment:
    """Assess one complete offer aggregate using the caller's three review windows."""
    validate_budget(budget_cents)
    financial = assess_listing_costs(details, as_of=as_of, price_max_age=price_max_age,
                                     fee_max_age=fee_max_age, review_max_age=review_max_age, demo=demo)
    if financial.budget is not BudgetAssessment.NOT_ASSESSED:
        return financial
    if financial.individual_lower_bound_cents is not None and financial.individual_lower_bound_cents > budget_cents:
        return replace(financial, budget=BudgetAssessment.OVER,
                       reasons=(*financial.reasons, "Known individual monthly costs exceed the selected budget."))
    if financial.individual_total_cents is not None:
        return replace(financial, budget=BudgetAssessment.WITHIN,
                       reasons=(*financial.reasons, "Verified individual monthly cost is within budget."))
    return replace(financial, budget=BudgetAssessment.UNCONFIRMED)


def assess_listing_costs(details: OfferDetails, *, as_of: datetime, price_max_age: timedelta,
                        fee_max_age: timedelta, review_max_age: timedelta,
                        demo: bool = False) -> FinancialAssessment:
    """Assess current rent and fees independently of any student's preferences."""
    if not isinstance(as_of, datetime) or as_of.utcoffset() is None:
        raise ValueError("as_of requires a timezone-aware datetime")
    if any(not isinstance(age, timedelta) or age < timedelta(0)
           for age in (price_max_age, fee_max_age, review_max_age)):
        raise ValueError("Review windows require nonnegative timedeltas")
    as_of = as_of.astimezone(UTC)
    offer = details.offer
    plan = offer.floor_plan
    if type(demo) is not bool or demo != plan.community.is_demo:
        raise ValueError("Offer classification differs from the requested assessment mode")
    label = offer.primary_price_label(as_of=as_of, max_age=price_max_age)
    if demo:
        return FinancialAssessment(basis=offer.basis, stored_status=offer.status, base_label=label,
                                   demo_cents=offer.advertised_cents, budget=BudgetAssessment.DEMO,
                                   reasons=("Fictional sample rent. Mandatory costs are unconfirmed.",))
    if not all(_approved(row, as_of) for row in (plan.community, plan, offer)):
        raise ValueError("Real assessment requires an active, approved offer hierarchy")
    if (plan.community.evidence_id is None or plan.evidence_id is None
            or not has_official_source(offer.evidence, plan.community)
            or any(row.id is None for row in (plan.community, plan, offer))):
        raise ValueError("Real assessment requires identified records with linked approval evidence")

    base = offer.confirmed_cents(as_of=as_of, max_age=price_max_age)
    starting = None
    if base is not None:
        reason = "Verified monthly base rent."
    elif offer.status in (PriceStatus.FIXED, PriceStatus.STARTING):
        if not timedelta(0) <= as_of - offer.evidence.verified_at <= price_max_age:
            reason = "Price evidence falls outside the review window."
        elif not (offer.lease_context or "").strip():
            reason = "Starting rate has no established lease context."
        else:
            starting = offer.advertised_cents
            reason = "Official listing provides a starting amount. Exact rent needs confirmation."
    else:
        reason = {PriceStatus.STALE: "Previously observed price is stale.",
                  PriceStatus.UNPUBLISHED: "Price was not published.",
                  PriceStatus.UNAVAILABLE: "Current price could not be verified.",
                  PriceStatus.CONFLICTING: "Official price information conflicts."}[offer.status]
    review_issue = _fee_review_issue(details, as_of, review_max_age)
    issues = [review_issue] if review_issue else []
    nonmonthly = []
    amounts = []
    for fee in _associated_fees(details):
        evidence = fee.evidence
        if (not _approved(fee, as_of) or not has_official_source(evidence, plan.community)
                or not timedelta(0) <= as_of - evidence.verified_at <= fee_max_age):
            issues.append(f"Fee {fee.id}: active approval and current fee evidence required.")
            continue
        if fee.frequency in (Frequency.ONE_TIME, Frequency.ANNUAL):
            nonmonthly.append(fee)
            continue
        if (fee.inclusion is Inclusion.INCLUDED or fee.mandatory is MandatoryStatus.OPTIONAL
                or fee.applicability is Applicability.NOT_APPLICABLE):
            continue
        if (fee.frequency is not Frequency.MONTHLY or fee.inclusion is not Inclusion.ADDITIONAL
                or fee.mandatory is not MandatoryStatus.MANDATORY
                or fee.applicability is not Applicability.APPLICABLE):
            issues.append(f"Fee {fee.id}: mandatory additional monthly obligation is unresolved.")
            continue
        amount = _monthly_amount(fee, offer.basis)
        if amount is None:
            issues.append(f"Fee {fee.id}: payable amount, quantity or allocation needs confirmation.")
        else:
            amounts.append(amount)

    subtotal = sum(amounts) if amounts or not issues else None
    total = base + subtotal if base is not None and not issues else None
    whole = offer.basis is PricingBasis.WHOLE_UNIT
    lower = None
    reasons = [reason]
    if whole:
        budget = BudgetAssessment.WHOLE_UNIT
        reasons.append("Advertised rent covers the entire apartment.")
    else:
        components = [n for n in (base, starting, *amounts) if n is not None]
        lower = sum(components) if components else None
        budget = BudgetAssessment.NOT_ASSESSED
    return FinancialAssessment(
        basis=offer.basis, stored_status=offer.status, base_label=label, verified_base_cents=base,
        starting_cents=starting, verified_monthly_fee_subtotal_cents=subtotal,
        individual_lower_bound_cents=lower, individual_total_cents=None if whole else total,
        whole_unit_total_cents=total if whole else None, budget=budget, issues=tuple(issues),
        nonmonthly_charges=tuple(nonmonthly), reasons=tuple(reasons),
    )
