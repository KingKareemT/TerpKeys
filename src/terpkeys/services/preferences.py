"""Validated answers to the UMD student questionnaire."""

from dataclasses import dataclass


BUDGETS_CENTS = frozenset({90000, 120000, 150000, 180000, 230000})
AMENITY_CODES = frozenset({
    "gym", "study_rooms", "parking", "pool", "furnished", "in_unit_laundry",
})


def validate_budget(cents: int) -> None:
    if type(cents) is not int or cents not in BUDGETS_CENTS:
        raise ValueError("budget_cents must be a supported integer-cent budget")


@dataclass(frozen=True, slots=True, kw_only=True)
class StudentPreferences:
    budget_cents: int
    distance_miles: float | None = None
    bedrooms: int | None = None
    bathrooms: int | None = None
    amenities: frozenset[str] = frozenset()
    mandatory_amenities: frozenset[str] = frozenset()
    distance_required: bool = False
    bedrooms_required: bool = False
    bathrooms_required: bool = False

    def __post_init__(self) -> None:
        validate_budget(self.budget_cents)
        if self.distance_miles is not None and (
            type(self.distance_miles) not in (int, float) or self.distance_miles not in (0.5, 1, 2)
        ):
            raise ValueError("distance_miles must be 0.5, 1, 2 or None")
        for field in ("bedrooms", "bathrooms"):
            value = getattr(self, field)
            if value is not None and (type(value) is not int or value not in range(1, 5)):
                raise ValueError(f"{field} must be an integer from 1 to 4 or None")
        for field, value in (("distance_required", self.distance_miles),
                             ("bedrooms_required", self.bedrooms),
                             ("bathrooms_required", self.bathrooms)):
            required = getattr(self, field)
            if type(required) is not bool or (required and value is None):
                raise ValueError(f"{field} requires a boolean and a selection when true")
        for field in ("amenities", "mandatory_amenities"):
            codes = getattr(self, field)
            if type(codes) not in (set, frozenset, tuple, list) or any(
                type(code) is not str or code not in AMENITY_CODES for code in codes
            ):
                raise ValueError(f"{field} must contain supported amenity codes")
            if len(frozenset(codes)) != len(codes):
                raise ValueError(f"{field} contains duplicate selections")
            object.__setattr__(self, field, frozenset(codes))
        if not self.mandatory_amenities <= self.amenities:
            raise ValueError("mandatory_amenities must be selected amenities")

    @property
    def bathroom_half_units(self) -> int | None:
        return None if self.bathrooms is None else 2 * self.bathrooms
