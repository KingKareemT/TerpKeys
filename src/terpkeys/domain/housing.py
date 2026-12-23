"""Housing facts for UMD College Park. All monetary amounts are integer cents."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
import json
from urllib.parse import urlsplit


class PricingBasis(StrEnum):
    PER_BEDROOM = "per_bedroom"
    PER_PERSON = "per_person"
    WHOLE_UNIT = "whole_unit"


class PriceQualifier(StrEnum):
    FIXED = "fixed"
    STARTING = "starting"
    OTHER = "other"
    UNKNOWN = "unknown"


class PriceStatus(StrEnum):
    FIXED = "published_fixed"
    STARTING = "published_starting"
    STALE = "stale"
    UNPUBLISHED = "not_published"
    UNAVAILABLE = "verification_unavailable"
    CONFLICTING = "conflicting"
    DEMO = "demo"


class Frequency(StrEnum):
    MONTHLY = "monthly"
    ONE_TIME = "one_time"
    ANNUAL = "annual"
    OTHER = "other"
    UNKNOWN = "unknown"


class FeeScope(StrEnum):
    PER_PERSON = "per_person"
    PER_BEDROOM = "per_bedroom"
    PER_UNIT = "per_unit"
    UNKNOWN = "unknown"


class MandatoryStatus(StrEnum):
    MANDATORY = "mandatory"
    OPTIONAL = "optional"
    UNKNOWN = "unknown"


class Inclusion(StrEnum):
    INCLUDED = "included"
    ADDITIONAL = "additional"
    UNKNOWN = "unknown"


class Applicability(StrEnum):
    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"


class Payer(StrEnum):
    LEASEHOLDER = "leaseholder"
    SPECIFIED_SHARE = "specified_share"
    WHOLE_UNIT = "whole_unit"
    UNKNOWN = "unknown"


class Presence(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    UNKNOWN = "unknown"


class ContactStatus(StrEnum):
    UNKNOWN = "unknown"
    VERIFIED = "verified"
    FICTIONAL_UNAVAILABLE = "fictional_unavailable"


class FeesReview(StrEnum):
    UNKNOWN = "unknown"
    COMPLETE = "complete"


def _integer(value: int | None, minimum: int = 1) -> None:
    if value is not None and (type(value) is not int or not minimum <= value <= 2**63 - 1):
        raise ValueError(f"Expected a SQLite integer >= {minimum}, or None")


def _enums(*pairs: tuple[StrEnum, type[StrEnum]]) -> None:
    for value, cls in pairs:
        if not isinstance(value, cls):
            raise ValueError(f"Expected {cls.__name__}, got {value!r}")


def _aware(value: datetime) -> None:
    if value.utcoffset() is None:
        raise ValueError("An explicit time zone is required")


@dataclass(frozen=True, kw_only=True)
class Community:
    id: int | None
    name: str
    is_demo: bool
    official_origin: str | None = None
    slug: str | None = None
    address: str | None = None
    leasing_phone: str | None = None
    leasing_notes: str | None = None
    contact_status: ContactStatus = ContactStatus.UNKNOWN
    latitude: float | None = None
    longitude: float | None = None
    distance_miles: float | None = None
    geographic_provenance: str | None = None
    active: bool = False
    approved_by: str | None = None
    approved_at: datetime | None = None
    evidence_id: int | None = None

    def __post_init__(self) -> None:
        _integer(self.id)
        _enums((self.contact_status, ContactStatus))
        if type(self.is_demo) is not bool or type(self.active) is not bool or not self.name.strip():
            raise ValueError("Community requires a name and explicit demo classification")
        if self.slug is not None and not self.slug.strip():
            raise ValueError("Community slug cannot be blank")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must both be known or unknown")
        if self.distance_miles is not None and self.distance_miles < 0:
            raise ValueError("Distance cannot be negative")
        if (self.latitude is not None or self.distance_miles is not None) and not (
                self.geographic_provenance or "").strip():
            raise ValueError("Geographic values require separate provenance")
        if (self.approved_by is None) != (self.approved_at is None):
            raise ValueError("Approval reviewer and time must be supplied together")
        if self.approved_at is not None:
            _aware(self.approved_at)
        if self.is_demo and (self.official_origin is not None
                             or self.contact_status is ContactStatus.VERIFIED):
            raise ValueError("Fictional communities cannot claim official sources or contacts")
        if not self.is_demo and self.contact_status is ContactStatus.FICTIONAL_UNAVAILABLE:
            raise ValueError("A real community cannot use fictional contact status")
        if self.contact_status is ContactStatus.VERIFIED and not (self.leasing_phone or "").strip():
            raise ValueError("Verified contact status requires a leasing phone")
        if self.official_origin is not None:
            url = urlsplit(self.official_origin)
            if (self.is_demo or url.scheme not in {"http", "https"} or not url.hostname
                    or url.username is not None or url.path or url.query or url.fragment):
                raise ValueError("Expected a real community's manually approved website origin")


@dataclass(frozen=True, kw_only=True)
class SourcePage:
    community: Community
    url: str
    checked_by: str
    checked_at: datetime
    id: int | None = None

    def __post_init__(self) -> None:
        origin = self.community.official_origin
        _integer(self.id)
        if not origin or not (self.url == origin or self.url.startswith(origin + "/")):
            raise ValueError("Source must belong to the community's official site")
        if not self.checked_by.strip():
            raise ValueError("Missing manual source reviewer")
        _aware(self.checked_at)


@dataclass(frozen=True, kw_only=True)
class FieldEvidence:
    source: SourcePage
    subject_kind: str
    subject_key: str
    field_name: str
    supporting_text: str
    verified_by: str
    verified_at: datetime
    id: int | None = None
    financial_fingerprint: str | None = None

    def __post_init__(self) -> None:
        if not all(s.strip() for s in (self.subject_kind, self.subject_key, self.field_name,
                                       self.supporting_text, self.verified_by)):
            raise ValueError("Incomplete manual verification")
        _integer(self.id)
        if self.financial_fingerprint is not None and not self.financial_fingerprint.strip():
            raise ValueError("Financial fingerprint cannot be blank")
        _aware(self.verified_at)
        if self.verified_at < self.source.checked_at:
            raise ValueError("Verification precedes source check")

    def require_field(self, community: Community, kind: str, key: int | str, field: str) -> None:
        if (self.source.community.id, self.subject_kind, self.subject_key, self.field_name) != (
                community.id, kind, str(key), field):
            raise ValueError("Evidence belongs to a different subject or field")


@dataclass(frozen=True, kw_only=True)
class FloorPlan:
    id: int | None
    community: Community
    name: str
    bedrooms: int | None = None
    bathroom_half_units: int | None = None
    square_feet: int | None = None
    availability: str | None = None
    active: bool = False
    approved_by: str | None = None
    approved_at: datetime | None = None
    evidence_id: int | None = None

    def __post_init__(self) -> None:
        _integer(self.id)
        _integer(self.bedrooms, 0)
        _integer(self.bathroom_half_units, 0)
        _integer(self.square_feet)
        if type(self.active) is not bool:
            raise ValueError("Floor-plan active state must be boolean")
        if (self.approved_by is None) != (self.approved_at is None):
            raise ValueError("Approval reviewer and time must be supplied together")
        if self.approved_at is not None:
            _aware(self.approved_at)

    @property
    def bathrooms(self) -> Decimal | None:
        """Three half-units represent 1.5 bathrooms. None preserves missing data."""
        return None if self.bathroom_half_units is None else Decimal(self.bathroom_half_units) / 2


@dataclass(frozen=True, kw_only=True)
class RentalOffer:
    id: int | None
    floor_plan: FloorPlan
    basis: PricingBasis
    qualifier: PriceQualifier
    status: PriceStatus
    advertised_cents: int | None = None
    lease_context: str | None = None
    evidence: FieldEvidence | None = None
    mandatory_fee_review: FieldEvidence | None = None
    fees_review: FeesReview = FeesReview.UNKNOWN
    active: bool = False
    approved_by: str | None = None
    approved_at: datetime | None = None
    legacy_option_id: str | None = None

    def __post_init__(self) -> None:
        _integer(self.id)
        _enums((self.basis, PricingBasis), (self.qualifier, PriceQualifier),
               (self.status, PriceStatus), (self.fees_review, FeesReview))
        _integer(self.advertised_cents)
        if type(self.active) is not bool:
            raise ValueError("Offer active state must be boolean")
        if (self.approved_by is None) != (self.approved_at is None):
            raise ValueError("Approval reviewer and time must be supplied together")
        if self.approved_at is not None:
            _aware(self.approved_at)
        if self.legacy_option_id is not None and not self.legacy_option_id.strip():
            raise ValueError("Legacy option identifier cannot be blank")
        community = self.floor_plan.community
        if self.mandatory_fee_review is not None:
            self.mandatory_fee_review.require_field(community, "rental_offer", self.id, "mandatory_fee_review")
        if (self.fees_review is FeesReview.COMPLETE) != (self.mandatory_fee_review is not None):
            raise ValueError("A complete fee review requires matching evidence")
        if (self.status is PriceStatus.DEMO) != community.is_demo:
            raise ValueError("Price status contradicts demo classification")
        if self.evidence is not None:
            self.evidence.require_field(community, "rental_offer", self.id, "price_terms")
            if self.evidence.financial_fingerprint != price_fingerprint(
                    advertised_cents=self.advertised_cents, basis=self.basis,
                    qualifier=self.qualifier, lease_context=self.lease_context):
                raise ValueError("Price evidence does not support the offer's financial values")
        elif self.status not in (PriceStatus.DEMO, PriceStatus.UNAVAILABLE):
            raise ValueError("Price status requires manual evidence")
        required = {PriceStatus.FIXED: PriceQualifier.FIXED, PriceStatus.STARTING: PriceQualifier.STARTING}
        if self.status in required and (self.advertised_cents is None or self.qualifier != required[self.status]):
            raise ValueError("Published price requires a matching qualifier and an amount")
        if self.status is PriceStatus.FIXED and not (self.lease_context or "").strip():
            raise ValueError("A verified fixed price requires its advertised lease context")
        if self.status in (PriceStatus.UNAVAILABLE, PriceStatus.UNPUBLISHED, PriceStatus.CONFLICTING):
            if self.advertised_cents is not None or self.qualifier != PriceQualifier.UNKNOWN:
                raise ValueError("Unresolved price requires a missing amount and unknown qualifier")

    def confirmed_cents(self, *, as_of: datetime, max_age: timedelta) -> int | None:
        """Current fixed base price only. A freshness window never establishes verification."""
        _aware(as_of)
        if max_age < timedelta(0):
            raise ValueError("Negative freshness window")
        if self.status is PriceStatus.FIXED and self.evidence is not None:
            if timedelta(0) <= as_of - self.evidence.verified_at <= max_age:
                return self.advertised_cents
        return None

    def primary_price_label(self, *, as_of: datetime, max_age: timedelta) -> str:
        cents = self.confirmed_cents(as_of=as_of, max_age=max_age)
        if cents is None:
            return "Contact Needed"
        return f"${cents // 100:,}.{cents % 100:02d} / month ({self.basis.value.replace('_', ' ')})"


@dataclass(frozen=True, kw_only=True)
class FeeItem:
    id: int | None
    name: str
    owner: Community | FloorPlan | RentalOffer
    amount_cents: int | None = None
    frequency: Frequency = Frequency.UNKNOWN
    scope: FeeScope = FeeScope.UNKNOWN
    mandatory: MandatoryStatus = MandatoryStatus.UNKNOWN
    inclusion: Inclusion = Inclusion.UNKNOWN
    applicability: Applicability = Applicability.UNKNOWN
    payer: Payer = Payer.UNKNOWN
    quantity: int | None = None
    share_numerator: int | None = None
    share_denominator: int | None = None
    evidence: FieldEvidence | None = None
    active: bool = False
    approved_by: str | None = None
    approved_at: datetime | None = None

    def __post_init__(self) -> None:
        _integer(self.id)
        _enums((self.frequency, Frequency), (self.scope, FeeScope),
               (self.mandatory, MandatoryStatus), (self.inclusion, Inclusion),
               (self.applicability, Applicability), (self.payer, Payer))
        for value in (self.amount_cents, self.quantity, self.share_numerator, self.share_denominator):
            _integer(value)
        if type(self.active) is not bool:
            raise ValueError("Fee active state must be boolean")
        if (self.approved_by is None) != (self.approved_at is None):
            raise ValueError("Approval reviewer and time must be supplied together")
        if self.approved_at is not None:
            _aware(self.approved_at)
        match self.owner:
            case Community() as community:
                pass
            case FloorPlan(community=community) | RentalOffer(floor_plan=FloorPlan(community=community)):
                pass
            case _:
                raise ValueError("Fee requires one community, floor plan or offer owner")
        if self.evidence is not None:
            self.evidence.require_field(community, "fee_item", self.id, "fee_terms")
            if self.evidence.financial_fingerprint != fee_fingerprint(self):
                raise ValueError("Fee evidence does not support the fee's financial values")
        elif self.payer != Payer.UNKNOWN or self.applicability != Applicability.UNKNOWN:
            raise ValueError("Payer and applicability determinations require evidence")
        if self.payer != Payer.UNKNOWN and self.scope == FeeScope.UNKNOWN:
            raise ValueError("Document the scope for a known payer")
        if self.payer == Payer.WHOLE_UNIT and self.scope != FeeScope.PER_UNIT:
            raise ValueError("Whole-unit billing requires per-unit scope")
        if self.quantity is not None and (self.payer == Payer.UNKNOWN or self.applicability != Applicability.APPLICABLE):
            raise ValueError("Quantity requires an applicable fee and documented payer")
        share = self.payer == Payer.SPECIFIED_SHARE
        if (self.share_numerator is not None) != share or (self.share_denominator is not None) != share:
            raise ValueError("Only a documented share has a numerator and denominator")
        if share and self.share_numerator > self.share_denominator:
            raise ValueError("Share exceeds the whole fee")


@dataclass(frozen=True, kw_only=True)
class Amenity:
    id: int | None = None
    code: str
    label: str

    def __post_init__(self) -> None:
        _integer(self.id)
        if not self.code.strip() or not self.label.strip():
            raise ValueError("Amenity code and label are required")


@dataclass(frozen=True, kw_only=True)
class AmenityObservation:
    owner: Community | FloorPlan
    amenity: Amenity
    presence: Presence
    active: bool = False
    approved_by: str | None = None
    approved_at: datetime | None = None
    evidence: FieldEvidence | None = None

    def __post_init__(self) -> None:
        _enums((self.presence, Presence))
        if type(self.active) is not bool:
            raise ValueError("Amenity active state must be boolean")
        if (self.approved_by is None) != (self.approved_at is None):
            raise ValueError("Approval reviewer and time must be supplied together")
        if self.approved_at is not None:
            _aware(self.approved_at)
        if self.evidence is not None:
            amenity_id = self.amenity.id
            if amenity_id is None:
                raise ValueError("Persist the amenity before attaching evidence")
            if isinstance(self.owner, Community):
                community = self.owner
                kind = "community_amenity"
                key = f"{community.id}:{amenity_id}"
            elif isinstance(self.owner, FloorPlan):
                community = self.owner.community
                kind = "floor_plan_amenity"
                key = f"{self.owner.id}:{amenity_id}"
            else:
                raise ValueError("Amenity owner must be a community or floor plan")
            self.evidence.require_field(community, kind, key, "presence")


def price_fingerprint(*, advertised_cents: int | None, basis: PricingBasis,
                      qualifier: PriceQualifier, lease_context: str | None) -> str:
    """Canonical values that a price-terms evidence record supports."""
    return json.dumps(
        ["price", advertised_cents, basis.value, qualifier.value, lease_context],
        ensure_ascii=False, separators=(",", ":"),
    )


def fee_fingerprint(fee: FeeItem) -> str:
    """Canonical owner and terms that a fee evidence record supports."""
    return fee_terms_fingerprint(
        owner=fee.owner, name=fee.name, amount_cents=fee.amount_cents,
        frequency=fee.frequency, scope=fee.scope, mandatory=fee.mandatory,
        inclusion=fee.inclusion, applicability=fee.applicability, payer=fee.payer,
        quantity=fee.quantity, share_numerator=fee.share_numerator,
        share_denominator=fee.share_denominator,
    )


def fee_terms_fingerprint(*, owner: Community | FloorPlan | RentalOffer, name: str,
                          amount_cents: int | None, frequency: Frequency,
                          scope: FeeScope, mandatory: MandatoryStatus,
                          inclusion: Inclusion, applicability: Applicability,
                          payer: Payer, quantity: int | None,
                          share_numerator: int | None,
                          share_denominator: int | None) -> str:
    """Create evidence values before constructing an evidence-backed fee."""
    match owner:
        case Community(id=owner_id):
            owner_kind = "community"
        case FloorPlan(id=owner_id):
            owner_kind = "floor_plan"
        case RentalOffer(id=owner_id):
            owner_kind = "rental_offer"
        case _:
            raise ValueError("Unsupported fee owner")
    return json.dumps(
        ["fee", owner_kind, owner_id, name, amount_cents, frequency.value,
         scope.value, mandatory.value, inclusion.value, applicability.value,
         payer.value, quantity, share_numerator, share_denominator],
        ensure_ascii=False, separators=(",", ":"),
    )
