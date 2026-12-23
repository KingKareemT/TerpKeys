"""Database-backed entry point for the local UMD recommendation engine."""

from datetime import datetime, timedelta

from terpkeys.database.repository import HousingRepository
from .preferences import StudentPreferences
from .recommendations import Category, Recommendation, recommend


def get_recommendations(
    repository: HousingRepository, preferences: StudentPreferences, *,
    as_of: datetime, price_max_age: timedelta, fee_max_age: timedelta,
    review_max_age: timedelta, demo: bool = False,
) -> dict[Category, tuple[Recommendation, ...]]:
    """Assess a snapshot from the caller's repository under an explicit review policy."""
    if not isinstance(repository, HousingRepository):
        raise TypeError("repository must be a HousingRepository")
    if not isinstance(preferences, StudentPreferences):
        raise TypeError("preferences must be validated StudentPreferences")
    communities = repository.list_recommendation_communities(demo=demo)
    return recommend(communities, preferences, as_of=as_of, price_max_age=price_max_age,
                     fee_max_age=fee_max_age, review_max_age=review_max_age, demo=demo)
