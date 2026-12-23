"""Transactional import of the canonical fictional terminal dataset.

Legacy amenity observations are mapped to floor plans because each source row
describes one rental option and does not establish community-wide facts. Sample
distances retain explicit fictional provenance. Sample phone numbers are omitted
from contact fields and the contact status prevents real contact actions.
"""

import argparse
import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from terpkeys.domain.housing import (
    Amenity, AmenityObservation, Community, ContactStatus, FeesReview, FloorPlan,
    Presence, PriceQualifier, PriceStatus, PricingBasis, RentalOffer,
)

from .connection import connect
from .migrations import initialize
from .repository import HousingRepository


AMENITIES = {
    "gym": "Gym",
    "study_rooms": "Study rooms",
    "parking": "Parking",
    "pool": "Pool",
    "furnished": "Furnished",
    "in_unit_laundry": "In-unit laundry",
}
EXPECTED_IDS = tuple(f"R{i:02d}" for i in range(1, 9))
EXPECTED_FIELDS = (
    "option_id", "community_name", "floor_plan", "monthly_rent", "rent_type",
    "bedrooms", "bathrooms", "distance_miles", *AMENITIES,
    "leasing_phone", "leasing_notes",
)
DISTANCE_PROVENANCE = "Fictional sample distance from legacy/terminal/apartments.txt; not geocoded"


class SeedDataError(ValueError):
    pass


class SeedConflictError(RuntimeError):
    pass


@dataclass(frozen=True)
class LegacyApartment:
    option_id: str
    community_name: str
    floor_plan: str
    monthly_cents: int
    pricing_basis: PricingBasis
    bedrooms: int
    bathroom_half_units: int
    distance_miles: float
    amenities: tuple[tuple[str, Presence], ...]
    leasing_notes: str


def _positive_integer(value: str, field: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise SeedDataError(f"{field} must be an integer") from error
    if parsed <= 0 or str(parsed) != value:
        raise SeedDataError(f"{field} must be a canonical positive integer")
    return parsed


def _decimal(value: str, field: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except InvalidOperation as error:
        raise SeedDataError(f"{field} must be decimal data") from error
    if not parsed.is_finite() or parsed < 0:
        raise SeedDataError(f"{field} must be a nonnegative finite decimal")
    return parsed


def _record(row: dict[str, str]) -> LegacyApartment:
    for field in EXPECTED_FIELDS:
        if row[field] is None or not row[field].strip():
            raise SeedDataError(f"{field} is required")
    amount = _decimal(row["monthly_rent"], "monthly_rent") * 100
    if amount != amount.to_integral_value() or amount <= 0:
        raise SeedDataError("monthly_rent must have at most two decimal places and be positive")
    bathrooms = _decimal(row["bathrooms"], "bathrooms") * 2
    if bathrooms != bathrooms.to_integral_value():
        raise SeedDataError("bathrooms must be representable in half-bathroom units")
    try:
        basis = PricingBasis(row["rent_type"])
    except ValueError as error:
        raise SeedDataError(f"Unsupported rental basis {row['rent_type']!r}") from error
    if basis is PricingBasis.PER_PERSON:
        raise SeedDataError("The canonical legacy dataset contains no per-person record")
    observations = []
    for code in AMENITIES:
        if row[code] not in {"yes", "no"}:
            raise SeedDataError(f"{code} must be yes or no")
        observations.append((code, Presence.PRESENT if row[code] == "yes" else Presence.ABSENT))
    return LegacyApartment(
        option_id=row["option_id"], community_name=row["community_name"],
        floor_plan=row["floor_plan"], monthly_cents=int(amount), pricing_basis=basis,
        bedrooms=_positive_integer(row["bedrooms"], "bedrooms"),
        bathroom_half_units=int(bathrooms),
        distance_miles=float(_decimal(row["distance_miles"], "distance_miles")),
        amenities=tuple(observations), leasing_notes=row["leasing_notes"],
    )


def read_legacy_apartments(source: str | Path) -> tuple[LegacyApartment, ...]:
    with Path(source).open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="|")
        if tuple(reader.fieldnames or ()) != EXPECTED_FIELDS:
            raise SeedDataError("Legacy dataset header differs from the canonical format")
        rows = tuple(_record(row) for row in reader)
    identifiers = tuple(row.option_id for row in rows)
    if identifiers != EXPECTED_IDS:
        raise SeedDataError(f"Expected canonical identifiers {EXPECTED_IDS}, received {identifiers}")
    return rows


def seed_database(database: str | Path, source: str | Path) -> int:
    """Initialize and import canonical demo records. Return the record count."""
    records = read_legacy_apartments(source)
    initialize(database)
    connection = connect(database)
    try:
        repository = HousingRepository(connection)
        with repository.transaction():
            amenities = _ensure_amenities(repository)
            for record in records:
                existing = repository.get_rental_offer_by_legacy_id(record.option_id)
                if existing is None:
                    _insert_record(repository, record, amenities)
                else:
                    _verify_record(repository, record, existing)
    finally:
        connection.close()
    return len(records)


def _ensure_amenities(repository: HousingRepository) -> dict[str, Amenity]:
    result = {}
    for code, label in AMENITIES.items():
        try:
            amenity = repository.get_amenity(code)
        except LookupError:
            amenity = repository.create_amenity(Amenity(code=code, label=label))
        if amenity.label != label:
            raise SeedConflictError(f"Amenity {code!r} has been manually changed")
        result[code] = amenity
    return result


def _insert_record(repository: HousingRepository, record: LegacyApartment,
                   amenities: dict[str, Amenity]) -> None:
    slug = f"legacy-{record.option_id.lower()}"
    community = repository.create_community(Community(
        id=None, name=record.community_name, slug=slug, is_demo=True, active=True,
        leasing_notes=record.leasing_notes, contact_status=ContactStatus.FICTIONAL_UNAVAILABLE,
        distance_miles=record.distance_miles, geographic_provenance=DISTANCE_PROVENANCE,
    ))
    plan = repository.create_floor_plan(FloorPlan(
        id=None, community=community, name=record.floor_plan, bedrooms=record.bedrooms,
        bathroom_half_units=record.bathroom_half_units, active=True,
    ))
    repository.create_rental_offer(RentalOffer(
        id=None, floor_plan=plan, basis=record.pricing_basis, qualifier=PriceQualifier.FIXED,
        status=PriceStatus.DEMO, advertised_cents=record.monthly_cents,
        fees_review=FeesReview.UNKNOWN, active=True, legacy_option_id=record.option_id,
    ))
    for code, presence in record.amenities:
        repository.associate_floor_plan_amenity(AmenityObservation(
            owner=plan, amenity=amenities[code], presence=presence, active=True,
        ))


def _verify_record(repository: HousingRepository, expected: LegacyApartment,
                   offer: RentalOffer) -> None:
    plan = offer.floor_plan
    community = plan.community
    actual = (
        offer.legacy_option_id, community.name, community.slug, community.is_demo,
        community.official_origin, community.leasing_phone, community.leasing_notes,
        community.contact_status, community.distance_miles, community.geographic_provenance,
        community.active, plan.name, plan.bedrooms, plan.bathroom_half_units, plan.active,
        offer.advertised_cents, offer.basis, offer.qualifier, offer.status,
        offer.fees_review, offer.active,
    )
    wanted = (
        expected.option_id, expected.community_name, f"legacy-{expected.option_id.lower()}", True,
        None, None, expected.leasing_notes, ContactStatus.FICTIONAL_UNAVAILABLE,
        expected.distance_miles, DISTANCE_PROVENANCE, True, expected.floor_plan,
        expected.bedrooms, expected.bathroom_half_units, True, expected.monthly_cents,
        expected.pricing_basis, PriceQualifier.FIXED, PriceStatus.DEMO,
        FeesReview.UNKNOWN, True,
    )
    details = repository.get_floor_plan_details(plan.id, include_inactive=True)
    community_details = repository.get_community_details(community.id, include_inactive=True)
    actual_amenities = tuple((item.amenity.code, item.presence) for item in details.amenities)
    exact_shape = (len(community_details.floor_plans) == 1
                   and len(details.offers) == 1
                   and details.offers[0].offer.id == offer.id)
    if actual != wanted or actual_amenities != tuple(sorted(expected.amenities)) or not exact_shape:
        raise SeedConflictError(
            f"Legacy record {expected.option_id} already exists with manual or contradictory changes"
        )
    if (details.common_fees or details.offers[0].applicable_fees
            or community_details.amenities or community_details.source_pages
            or community_details.evidence):
        raise SeedConflictError(
            f"Legacy record {expected.option_id} has manually added facts or provenance"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Initialize and seed an explicit TerpKeys demo database")
    parser.add_argument("--database", type=Path, required=True, help="Explicit SQLite database path")
    parser.add_argument("--source", type=Path, required=True,
                        help="Canonical legacy/terminal/apartments.txt path")
    arguments = parser.parse_args(argv)
    count = seed_database(arguments.database, arguments.source)
    print(f"Imported or verified {count} fictional apartment records in {arguments.database}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
