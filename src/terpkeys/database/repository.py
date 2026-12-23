"""Validated SQLite persistence for housing facts and manual provenance."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
import sqlite3
from typing import Iterator

from terpkeys.domain.housing import (
    Amenity, AmenityObservation, Applicability, Community, ContactStatus, FeeItem,
    FeeScope, FeesReview, FieldEvidence, FloorPlan, Frequency, Inclusion,
    MandatoryStatus, Payer, Presence, PriceQualifier, PriceStatus, PricingBasis,
    RentalOffer, SourcePage,
)


@dataclass(frozen=True)
class OfferDetails:
    offer: RentalOffer
    applicable_fees: tuple[FeeItem, ...]


@dataclass(frozen=True)
class FloorPlanDetails:
    floor_plan: FloorPlan
    amenities: tuple[AmenityObservation, ...]
    common_fees: tuple[FeeItem, ...]
    offers: tuple[OfferDetails, ...]
    source_pages: tuple[SourcePage, ...]
    evidence: tuple[FieldEvidence, ...]


@dataclass(frozen=True)
class CommunityDetails:
    community: Community
    amenities: tuple[AmenityObservation, ...]
    community_fees: tuple[FeeItem, ...]
    floor_plans: tuple[FloorPlanDetails, ...]
    source_pages: tuple[SourcePage, ...]
    evidence: tuple[FieldEvidence, ...]


class HousingRepository:
    """Persistence boundary around a caller-owned SQLite connection.

    Individual writes are atomic. ``transaction()`` groups multiple operations
    and rolls the complete group back when an operation fails.
    """

    def __init__(self, connection: sqlite3.Connection):
        if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise ValueError("Repository connections must enforce foreign keys")
        self.connection = connection
        self._savepoint = 0

    @contextmanager
    def transaction(self) -> Iterator[None]:
        if self.connection.in_transaction:
            self._savepoint += 1
            name = f"repository_{self._savepoint}"
            self.connection.execute(f"SAVEPOINT {name}")
            try:
                yield
            except BaseException:
                self.connection.execute(f"ROLLBACK TO {name}")
                self.connection.execute(f"RELEASE {name}")
                raise
            else:
                self.connection.execute(f"RELEASE {name}")
            return
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.connection.rollback()
            raise
        else:
            self.connection.commit()

    @contextmanager
    def _write(self) -> Iterator[None]:
        owned = not self.connection.in_transaction
        if owned:
            self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            if owned:
                self.connection.rollback()
            raise
        else:
            if owned:
                self.connection.commit()

    @staticmethod
    def _id(value: int | None, label: str) -> int:
        if value is None:
            raise ValueError(f"Persist {label} before using it as a relationship")
        return value

    @staticmethod
    def _timestamp(value: datetime | None) -> str | None:
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("An explicit time zone is required")
        if value.microsecond:
            raise ValueError("SQLite review timestamps use whole seconds")
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _datetime(value: str | None) -> datetime | None:
        return None if value is None else datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)

    def _one(self, sql: str, parameters: tuple = ()) -> dict | None:
        cursor = self.connection.execute(sql, parameters)
        row = cursor.fetchone()
        if row is None:
            return None
        return dict(zip((column[0] for column in cursor.description), row, strict=True))

    def _all(self, sql: str, parameters: tuple = ()) -> list[dict]:
        cursor = self.connection.execute(sql, parameters)
        columns = tuple(column[0] for column in cursor.description)
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]

    def create_community(self, community: Community) -> Community:
        if not (community.slug or "").strip():
            raise ValueError("A persisted community requires a stable slug")
        with self._write():
            cursor = self.connection.execute(
                """INSERT INTO communities
                   (id, name, slug, is_demo, official_origin, address, leasing_phone,
                    leasing_notes, latitude, longitude, distance_miles,
                    geographic_provenance, active, approved_by, approved_at,
                    evidence_id, contact_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                self._community_values(community),
            )
        return self.get_community(cursor.lastrowid if community.id is None else community.id)

    def update_community(self, community: Community) -> Community:
        community_id = self._id(community.id, "community")
        if not (community.slug or "").strip():
            raise ValueError("A persisted community requires a stable slug")
        values = self._community_values(community)[1:]
        with self._write():
            cursor = self.connection.execute(
                """UPDATE communities SET name=?, slug=?, is_demo=?, official_origin=?,
                   address=?, leasing_phone=?, leasing_notes=?, latitude=?, longitude=?,
                   distance_miles=?, geographic_provenance=?, active=?, approved_by=?,
                   approved_at=?, evidence_id=?, contact_status=? WHERE id=?""",
                values + (community_id,),
            )
            self._found(cursor, "community", community_id)
        return self.get_community(community_id)

    def _community_values(self, community: Community) -> tuple:
        return (
            community.id, community.name, community.slug, int(community.is_demo),
            community.official_origin, community.address, community.leasing_phone,
            community.leasing_notes, community.latitude, community.longitude,
            community.distance_miles, community.geographic_provenance,
            int(community.active), community.approved_by,
            self._timestamp(community.approved_at), community.evidence_id,
            community.contact_status.value,
        )

    def get_community(self, community_id: int) -> Community:
        row = self._one("SELECT * FROM communities WHERE id=?", (community_id,))
        if row is None:
            raise LookupError(f"Community {community_id} does not exist")
        return Community(
            id=row["id"], name=row["name"], slug=row["slug"], is_demo=bool(row["is_demo"]),
            official_origin=row["official_origin"], address=row["address"],
            leasing_phone=row["leasing_phone"], leasing_notes=row["leasing_notes"],
            contact_status=ContactStatus(row["contact_status"]), latitude=row["latitude"],
            longitude=row["longitude"], distance_miles=row["distance_miles"],
            geographic_provenance=row["geographic_provenance"], active=bool(row["active"]),
            approved_by=row["approved_by"], approved_at=self._datetime(row["approved_at"]),
            evidence_id=row["evidence_id"],
        )

    def create_floor_plan(self, floor_plan: FloorPlan) -> FloorPlan:
        community_id = self._id(floor_plan.community.id, "community")
        with self._write():
            cursor = self.connection.execute(
                """INSERT INTO floor_plans
                   (id, community_id, name, bedrooms, bathroom_half_units, square_feet,
                    availability, active, approved_by, approved_at, evidence_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (floor_plan.id, community_id, floor_plan.name, floor_plan.bedrooms,
                 floor_plan.bathroom_half_units, floor_plan.square_feet,
                 floor_plan.availability, int(floor_plan.active), floor_plan.approved_by,
                 self._timestamp(floor_plan.approved_at), floor_plan.evidence_id),
            )
        return self.get_floor_plan(cursor.lastrowid if floor_plan.id is None else floor_plan.id)

    def update_floor_plan(self, floor_plan: FloorPlan) -> FloorPlan:
        floor_plan_id = self._id(floor_plan.id, "floor plan")
        community_id = self._id(floor_plan.community.id, "community")
        with self._write():
            cursor = self.connection.execute(
                """UPDATE floor_plans SET community_id=?, name=?, bedrooms=?,
                   bathroom_half_units=?, square_feet=?, availability=?, active=?,
                   approved_by=?, approved_at=?, evidence_id=? WHERE id=?""",
                (community_id, floor_plan.name, floor_plan.bedrooms,
                 floor_plan.bathroom_half_units, floor_plan.square_feet,
                 floor_plan.availability, int(floor_plan.active), floor_plan.approved_by,
                 self._timestamp(floor_plan.approved_at), floor_plan.evidence_id, floor_plan_id),
            )
            self._found(cursor, "floor plan", floor_plan_id)
        return self.get_floor_plan(floor_plan_id)

    def get_floor_plan(self, floor_plan_id: int) -> FloorPlan:
        row = self._one("SELECT * FROM floor_plans WHERE id=?", (floor_plan_id,))
        if row is None:
            raise LookupError(f"Floor plan {floor_plan_id} does not exist")
        return FloorPlan(
            id=row["id"], community=self.get_community(row["community_id"]), name=row["name"],
            bedrooms=row["bedrooms"], bathroom_half_units=row["bathroom_half_units"],
            square_feet=row["square_feet"], availability=row["availability"],
            active=bool(row["active"]), approved_by=row["approved_by"],
            approved_at=self._datetime(row["approved_at"]), evidence_id=row["evidence_id"],
        )

    def create_rental_offer(self, offer: RentalOffer) -> RentalOffer:
        floor_plan_id = self._id(offer.floor_plan.id, "floor plan")
        community_id = self._id(offer.floor_plan.community.id, "community")
        with self._write():
            cursor = self.connection.execute(
                """INSERT INTO rental_offers
                   (id, community_id, floor_plan_id, lease_context, pricing_basis,
                    advertised_cents, qualifier, price_status, fees_review,
                    fees_review_evidence_id, active, approved_by, approved_at,
                    evidence_id, legacy_option_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (offer.id, community_id, floor_plan_id, offer.lease_context,
                 offer.basis.value, offer.advertised_cents, offer.qualifier.value,
                 offer.status.value, offer.fees_review.value,
                 None if offer.mandatory_fee_review is None else offer.mandatory_fee_review.id,
                 int(offer.active), offer.approved_by, self._timestamp(offer.approved_at),
                 None if offer.evidence is None else offer.evidence.id, offer.legacy_option_id),
            )
        return self.get_rental_offer(cursor.lastrowid if offer.id is None else offer.id)

    def update_rental_offer(self, offer: RentalOffer) -> RentalOffer:
        offer_id = self._id(offer.id, "rental offer")
        floor_plan_id = self._id(offer.floor_plan.id, "floor plan")
        community_id = self._id(offer.floor_plan.community.id, "community")
        with self._write():
            cursor = self.connection.execute(
                """UPDATE rental_offers SET community_id=?, floor_plan_id=?, lease_context=?,
                   pricing_basis=?, advertised_cents=?, qualifier=?, price_status=?,
                   fees_review=?, fees_review_evidence_id=?, active=?, approved_by=?,
                   approved_at=?, evidence_id=?, legacy_option_id=? WHERE id=?""",
                (community_id, floor_plan_id, offer.lease_context, offer.basis.value,
                 offer.advertised_cents, offer.qualifier.value, offer.status.value,
                 offer.fees_review.value,
                 None if offer.mandatory_fee_review is None else offer.mandatory_fee_review.id,
                 int(offer.active), offer.approved_by, self._timestamp(offer.approved_at),
                 None if offer.evidence is None else offer.evidence.id,
                 offer.legacy_option_id, offer_id),
            )
            self._found(cursor, "rental offer", offer_id)
        return self.get_rental_offer(offer_id)

    def get_rental_offer(self, offer_id: int) -> RentalOffer:
        row = self._one("SELECT * FROM rental_offers WHERE id=?", (offer_id,))
        if row is None:
            raise LookupError(f"Rental offer {offer_id} does not exist")
        return RentalOffer(
            id=row["id"], floor_plan=self.get_floor_plan(row["floor_plan_id"]),
            basis=PricingBasis(row["pricing_basis"]), qualifier=PriceQualifier(row["qualifier"]),
            status=PriceStatus(row["price_status"]), advertised_cents=row["advertised_cents"],
            lease_context=row["lease_context"],
            evidence=self.get_field_evidence(row["evidence_id"]) if row["evidence_id"] else None,
            mandatory_fee_review=(self.get_field_evidence(row["fees_review_evidence_id"])
                                  if row["fees_review_evidence_id"] else None),
            fees_review=FeesReview(row["fees_review"]), active=bool(row["active"]),
            approved_by=row["approved_by"], approved_at=self._datetime(row["approved_at"]),
            legacy_option_id=row["legacy_option_id"],
        )

    def get_rental_offer_by_legacy_id(self, legacy_option_id: str) -> RentalOffer | None:
        row = self._one("SELECT id FROM rental_offers WHERE legacy_option_id=?", (legacy_option_id,))
        return None if row is None else self.get_rental_offer(row["id"])

    def create_fee_item(self, fee: FeeItem) -> FeeItem:
        owner_community_id, floor_plan_id, offer_id, community_id = self._fee_owner(fee)
        with self._write():
            cursor = self.connection.execute(
                """INSERT INTO fee_items
                   (id, community_id, owner_community_id, floor_plan_id, rental_offer_id,
                    name, amount_cents, frequency, scope, mandatory_status, inclusion,
                    applicability, payer, quantity, share_numerator, share_denominator,
                    active, approved_by, approved_at, evidence_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (fee.id, community_id, owner_community_id, floor_plan_id, offer_id,
                 fee.name, fee.amount_cents, fee.frequency.value, fee.scope.value,
                 fee.mandatory.value, fee.inclusion.value, fee.applicability.value,
                 fee.payer.value, fee.quantity, fee.share_numerator, fee.share_denominator,
                 int(fee.active), fee.approved_by, self._timestamp(fee.approved_at),
                 None if fee.evidence is None else fee.evidence.id),
            )
        return self.get_fee_item(cursor.lastrowid if fee.id is None else fee.id)

    def update_fee_item(self, fee: FeeItem) -> FeeItem:
        fee_id = self._id(fee.id, "fee")
        owner_community_id, floor_plan_id, offer_id, community_id = self._fee_owner(fee)
        with self._write():
            cursor = self.connection.execute(
                """UPDATE fee_items SET community_id=?, owner_community_id=?, floor_plan_id=?,
                   rental_offer_id=?, name=?, amount_cents=?, frequency=?, scope=?,
                   mandatory_status=?, inclusion=?, applicability=?, payer=?, quantity=?,
                   share_numerator=?, share_denominator=?, active=?, approved_by=?,
                   approved_at=?, evidence_id=? WHERE id=?""",
                (community_id, owner_community_id, floor_plan_id, offer_id, fee.name,
                 fee.amount_cents, fee.frequency.value, fee.scope.value, fee.mandatory.value,
                 fee.inclusion.value, fee.applicability.value, fee.payer.value, fee.quantity,
                 fee.share_numerator, fee.share_denominator, int(fee.active), fee.approved_by,
                 self._timestamp(fee.approved_at), None if fee.evidence is None else fee.evidence.id,
                 fee_id),
            )
            self._found(cursor, "fee", fee_id)
        return self.get_fee_item(fee_id)

    def _fee_owner(self, fee: FeeItem) -> tuple[int | None, int | None, int | None, int]:
        match fee.owner:
            case Community() as community:
                community_id = self._id(community.id, "community")
                return community_id, None, None, community_id
            case FloorPlan() as floor_plan:
                return (None, self._id(floor_plan.id, "floor plan"), None,
                        self._id(floor_plan.community.id, "community"))
            case RentalOffer() as offer:
                return (None, None, self._id(offer.id, "rental offer"),
                        self._id(offer.floor_plan.community.id, "community"))
            case _:
                raise ValueError("Unsupported fee owner")

    def get_fee_item(self, fee_id: int) -> FeeItem:
        row = self._one("SELECT * FROM fee_items WHERE id=?", (fee_id,))
        if row is None:
            raise LookupError(f"Fee {fee_id} does not exist")
        if row["owner_community_id"] is not None:
            owner = self.get_community(row["owner_community_id"])
        elif row["floor_plan_id"] is not None:
            owner = self.get_floor_plan(row["floor_plan_id"])
        else:
            owner = self.get_rental_offer(row["rental_offer_id"])
        return FeeItem(
            id=row["id"], owner=owner, name=row["name"], amount_cents=row["amount_cents"],
            frequency=Frequency(row["frequency"]), scope=FeeScope(row["scope"]),
            mandatory=MandatoryStatus(row["mandatory_status"]),
            inclusion=Inclusion(row["inclusion"]), applicability=Applicability(row["applicability"]),
            payer=Payer(row["payer"]), quantity=row["quantity"],
            share_numerator=row["share_numerator"], share_denominator=row["share_denominator"],
            evidence=self.get_field_evidence(row["evidence_id"]) if row["evidence_id"] else None,
            active=bool(row["active"]), approved_by=row["approved_by"],
            approved_at=self._datetime(row["approved_at"]),
        )

    def create_amenity(self, amenity: Amenity) -> Amenity:
        with self._write():
            cursor = self.connection.execute(
                "INSERT INTO amenities(id, code, label) VALUES (?, ?, ?)",
                (amenity.id, amenity.code, amenity.label),
            )
        return self.get_amenity(amenity.code)

    def get_amenity(self, code: str) -> Amenity:
        row = self._one("SELECT id, code, label FROM amenities WHERE code=?", (code,))
        if row is None:
            raise LookupError(f"Amenity {code!r} does not exist")
        return Amenity(id=row["id"], code=row["code"], label=row["label"])

    def associate_community_amenity(self, observation: AmenityObservation) -> AmenityObservation:
        if not isinstance(observation.owner, Community):
            raise ValueError("Expected a community amenity observation")
        self._associate_amenity("community_amenities", observation)
        return observation

    def associate_floor_plan_amenity(self, observation: AmenityObservation) -> AmenityObservation:
        if not isinstance(observation.owner, FloorPlan):
            raise ValueError("Expected a floor-plan amenity observation")
        self._associate_amenity("floor_plan_amenities", observation)
        return observation

    def _associate_amenity(self, table: str, observation: AmenityObservation) -> None:
        amenity_id = self._id(observation.amenity.id, "amenity")
        evidence_id = None if observation.evidence is None else observation.evidence.id
        if isinstance(observation.owner, Community):
            community_id = self._id(observation.owner.id, "community")
            columns = "community_id, amenity_id"
            identifiers = (community_id, amenity_id)
        else:
            community_id = self._id(observation.owner.community.id, "community")
            columns = "community_id, floor_plan_id, amenity_id"
            identifiers = (community_id, self._id(observation.owner.id, "floor plan"), amenity_id)
        with self._write():
            self.connection.execute(
                f"""INSERT INTO {table}
                    ({columns}, presence, active, approved_by, approved_at, evidence_id)
                    VALUES ({', '.join('?' for _ in identifiers)}, ?, ?, ?, ?, ?)""",
                identifiers + (observation.presence.value, int(observation.active),
                               observation.approved_by, self._timestamp(observation.approved_at),
                               evidence_id),
            )

    def record_source_page(self, source: SourcePage) -> SourcePage:
        community_id = self._id(source.community.id, "community")
        with self._write():
            cursor = self.connection.execute(
                """INSERT INTO source_pages
                   (id, community_id, official_origin, url, checked_by, checked_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (source.id, community_id, source.community.official_origin, source.url,
                 source.checked_by, self._timestamp(source.checked_at)),
            )
        return replace(source, id=cursor.lastrowid if source.id is None else source.id)

    def get_source_page(self, source_page_id: int) -> SourcePage:
        row = self._one("SELECT * FROM source_pages WHERE id=?", (source_page_id,))
        if row is None:
            raise LookupError(f"Source page {source_page_id} does not exist")
        return SourcePage(
            id=row["id"], community=self.get_community(row["community_id"]), url=row["url"],
            checked_by=row["checked_by"], checked_at=self._datetime(row["checked_at"]),
        )

    def record_field_evidence(self, evidence: FieldEvidence) -> FieldEvidence:
        source_id = self._id(evidence.source.id, "source page")
        community_id = self._id(evidence.source.community.id, "community")
        with self._write():
            cursor = self.connection.execute(
                """INSERT INTO field_evidence
                   (id, community_id, source_page_id, subject_kind, subject_key,
                    field_name, supporting_text, verified_by, verified_at,
                    financial_fingerprint)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (evidence.id, community_id, source_id, evidence.subject_kind,
                 evidence.subject_key, evidence.field_name, evidence.supporting_text,
                 evidence.verified_by, self._timestamp(evidence.verified_at),
                 evidence.financial_fingerprint),
            )
        return replace(evidence, id=cursor.lastrowid if evidence.id is None else evidence.id)

    def get_field_evidence(self, evidence_id: int) -> FieldEvidence:
        row = self._one("SELECT * FROM field_evidence WHERE id=?", (evidence_id,))
        if row is None:
            raise LookupError(f"Evidence {evidence_id} does not exist")
        return FieldEvidence(
            id=row["id"], source=self.get_source_page(row["source_page_id"]),
            subject_kind=row["subject_kind"], subject_key=row["subject_key"],
            field_name=row["field_name"], supporting_text=row["supporting_text"],
            verified_by=row["verified_by"], verified_at=self._datetime(row["verified_at"]),
            financial_fingerprint=row["financial_fingerprint"],
        )

    def get_applicable_fees(self, floor_plan_id: int, *, rental_offer_id: int | None = None,
                            include_inactive: bool = False) -> tuple[FeeItem, ...]:
        plan = self.get_floor_plan(floor_plan_id)
        parameters: list[object] = [plan.community.id, floor_plan_id]
        owner_sql = "owner_community_id=? OR floor_plan_id=?"
        if rental_offer_id is not None:
            offer = self.get_rental_offer(rental_offer_id)
            if offer.floor_plan.id != floor_plan_id:
                raise ValueError("Rental offer belongs to another floor plan")
            owner_sql += " OR rental_offer_id=?"
            parameters.append(rental_offer_id)
        sql = f"SELECT id FROM fee_items WHERE ({owner_sql})"
        if not include_inactive:
            sql += " AND active=1"
        rows = self._all(sql + " ORDER BY id", tuple(parameters))
        return tuple(self.get_fee_item(row["id"]) for row in rows)

    def get_floor_plan_details(self, floor_plan_id: int, *,
                               include_inactive: bool = False) -> FloorPlanDetails:
        plan = self.get_floor_plan(floor_plan_id)
        active = "" if include_inactive else " AND active=1"
        offer_rows = self._all(
            f"SELECT id FROM rental_offers WHERE floor_plan_id=?{active} ORDER BY id",
            (floor_plan_id,),
        )
        offers = tuple(
            OfferDetails(self.get_rental_offer(row["id"]),
                         self.get_applicable_fees(floor_plan_id, rental_offer_id=row["id"],
                                                  include_inactive=include_inactive))
            for row in offer_rows
        )
        common_fees = self.get_applicable_fees(floor_plan_id, include_inactive=include_inactive)
        amenities = self._floor_plan_amenities(plan, include_inactive)
        source_pages, evidence = self._provenance(plan.community.id)
        offer_ids = {str(item.offer.id) for item in offers}
        fee_ids = {str(fee.id) for fee in common_fees}
        fee_ids.update(str(fee.id) for item in offers for fee in item.applicable_fees)
        amenity_keys = {f"{floor_plan_id}:{item.amenity.id}" for item in amenities}
        evidence = tuple(item for item in evidence if (
            (item.subject_kind == "floor_plan" and item.subject_key == str(floor_plan_id))
            or (item.subject_kind == "rental_offer" and item.subject_key in offer_ids)
            or (item.subject_kind == "fee_item" and item.subject_key in fee_ids)
            or (item.subject_kind == "floor_plan_amenity" and item.subject_key in amenity_keys)
        ))
        source_ids = {item.source.id for item in evidence}
        return FloorPlanDetails(
            floor_plan=plan, amenities=amenities, common_fees=common_fees, offers=offers,
            source_pages=tuple(source for source in source_pages if source.id in source_ids),
            evidence=evidence,
        )

    def list_recommendation_communities(self, *, demo: bool = False) -> tuple[CommunityDetails, ...]:
        """Load complete active aggregates from one read snapshot, in community ID order."""
        if type(demo) is not bool:
            raise ValueError("demo must be a boolean")
        owns_snapshot = not self.connection.in_transaction
        if owns_snapshot:
            self.connection.execute("BEGIN DEFERRED")
        try:
            rows = self._all("SELECT id FROM communities WHERE active=1 AND is_demo=? ORDER BY id",
                             (int(demo),))
            return tuple(self.get_community_details(row["id"]) for row in rows)
        finally:
            if owns_snapshot and self.connection.in_transaction:
                self.connection.execute("ROLLBACK")  # Release our read-only snapshot.

    def get_community_details(self, community_id: int, *,
                              include_inactive: bool = False) -> CommunityDetails:
        community = self.get_community(community_id)
        active = "" if include_inactive else " AND active=1"
        plans = tuple(
            self.get_floor_plan_details(row["id"], include_inactive=include_inactive)
            for row in self._all(
                f"SELECT id FROM floor_plans WHERE community_id=?{active} ORDER BY id",
                (community_id,),
            )
        )
        source_pages, evidence = self._provenance(community_id)
        fee_rows = self._all(
            f"SELECT id FROM fee_items WHERE owner_community_id=?{active} ORDER BY id",
            (community_id,),
        )
        return CommunityDetails(
            community=community,
            amenities=self._community_amenities(community, include_inactive),
            community_fees=tuple(self.get_fee_item(row["id"]) for row in fee_rows),
            floor_plans=plans, source_pages=source_pages, evidence=evidence,
        )

    def _community_amenities(self, community: Community,
                             include_inactive: bool) -> tuple[AmenityObservation, ...]:
        active = "" if include_inactive else " AND ca.active=1"
        rows = self._all(
            f"""SELECT ca.*, a.code, a.label FROM community_amenities ca
                JOIN amenities a ON a.id=ca.amenity_id
                WHERE ca.community_id=?{active} ORDER BY a.code""",
            (community.id,),
        )
        return tuple(self._amenity_observation(row, community) for row in rows)

    def _floor_plan_amenities(self, plan: FloorPlan,
                              include_inactive: bool) -> tuple[AmenityObservation, ...]:
        active = "" if include_inactive else " AND fa.active=1"
        rows = self._all(
            f"""SELECT fa.*, a.code, a.label FROM floor_plan_amenities fa
                JOIN amenities a ON a.id=fa.amenity_id
                WHERE fa.floor_plan_id=?{active} ORDER BY a.code""",
            (plan.id,),
        )
        return tuple(self._amenity_observation(row, plan) for row in rows)

    def _amenity_observation(self, row: dict,
                             owner: Community | FloorPlan) -> AmenityObservation:
        return AmenityObservation(
            owner=owner, amenity=Amenity(id=row["amenity_id"], code=row["code"], label=row["label"]),
            presence=Presence(row["presence"]), active=bool(row["active"]),
            approved_by=row["approved_by"], approved_at=self._datetime(row["approved_at"]),
            evidence=self.get_field_evidence(row["evidence_id"]) if row["evidence_id"] else None,
        )

    def _provenance(self, community_id: int) -> tuple[tuple[SourcePage, ...], tuple[FieldEvidence, ...]]:
        sources = tuple(self.get_source_page(row["id"]) for row in self._all(
            "SELECT id FROM source_pages WHERE community_id=? ORDER BY checked_at, id",
            (community_id,),
        ))
        evidence = tuple(self.get_field_evidence(row["id"]) for row in self._all(
            "SELECT id FROM field_evidence WHERE community_id=? ORDER BY verified_at, id",
            (community_id,),
        ))
        return sources, evidence

    def deactivate_community(self, community_id: int) -> None:
        with self.transaction():
            self._require_exists("communities", community_id)
            self.connection.execute("UPDATE fee_items SET active=0 WHERE community_id=?", (community_id,))
            self.connection.execute("UPDATE community_amenities SET active=0 WHERE community_id=?", (community_id,))
            self.connection.execute("UPDATE floor_plan_amenities SET active=0 WHERE community_id=?", (community_id,))
            self.connection.execute("UPDATE rental_offers SET active=0 WHERE community_id=?", (community_id,))
            self.connection.execute("UPDATE floor_plans SET active=0 WHERE community_id=?", (community_id,))
            self.connection.execute("UPDATE communities SET active=0 WHERE id=?", (community_id,))

    def deactivate_floor_plan(self, floor_plan_id: int) -> None:
        with self.transaction():
            plan = self.get_floor_plan(floor_plan_id)
            self.connection.execute("UPDATE fee_items SET active=0 WHERE floor_plan_id=? OR rental_offer_id IN "
                                    "(SELECT id FROM rental_offers WHERE floor_plan_id=?)",
                                    (floor_plan_id, floor_plan_id))
            self.connection.execute("UPDATE floor_plan_amenities SET active=0 WHERE floor_plan_id=?",
                                    (floor_plan_id,))
            self.connection.execute("UPDATE rental_offers SET active=0 WHERE floor_plan_id=?", (floor_plan_id,))
            self.connection.execute("UPDATE floor_plans SET active=0 WHERE id=?", (floor_plan_id,))
            self.get_community(self._id(plan.community.id, "community"))

    def deactivate_rental_offer(self, offer_id: int) -> None:
        with self.transaction():
            self._require_exists("rental_offers", offer_id)
            self.connection.execute("UPDATE fee_items SET active=0 WHERE rental_offer_id=?", (offer_id,))
            self.connection.execute("UPDATE rental_offers SET active=0 WHERE id=?", (offer_id,))

    def deactivate_fee_item(self, fee_id: int) -> None:
        with self._write():
            cursor = self.connection.execute("UPDATE fee_items SET active=0 WHERE id=?", (fee_id,))
            self._found(cursor, "fee", fee_id)

    def _require_exists(self, table: str, identifier: int) -> None:
        if self.connection.execute(f"SELECT 1 FROM {table} WHERE id=?", (identifier,)).fetchone() is None:
            raise LookupError(f"{table} record {identifier} does not exist")

    @staticmethod
    def _found(cursor: sqlite3.Cursor, label: str, identifier: int) -> None:
        if cursor.rowcount != 1:
            raise LookupError(f"{label.title()} {identifier} does not exist")
