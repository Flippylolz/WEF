"""SQLAlchemy/PostGIS grouped map query implementation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import and_, case, func, literal_column, or_, select, true
from sqlalchemy.dialects.postgresql import distinct_on

from wef_backend.features.catalog.application import (
    MapFilters,
    MapLocationRecord,
    MapQueryPort,
    MapQuerySnapshot,
)
from wef_backend.features.catalog.application.location_accuracy import POINT_PRECISIONS
from wef_backend.features.catalog.domain import LocationReviewStatus, OfferVisibility
from wef_backend.features.catalog.infrastructure.models import LocationRow, OfferRow
from wef_backend.features.catalog.infrastructure.repost_groups import repost_groups
from wef_backend.features.ingestion.domain.geocoding import (
    canonical_warsaw_district,
    district_match_values,
)

if TYPE_CHECKING:
    from sqlalchemy import CTE
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    from sqlalchemy.sql.elements import ColumnElement


def highest_advertised_price() -> ColumnElement[int | None]:
    """Use the quoted start when no upper price was advertised."""
    return func.coalesce(OfferRow.price_max_minor, OfferRow.price_min_minor)


def _district_condition(districts: tuple[str, ...]) -> ColumnElement[bool]:
    """Match the canonical facet and statistics labels while keeping unknowns exact."""
    reviewed = {
        spelling.casefold()
        for district in districts
        if canonical_warsaw_district(district) is not None
        for spelling in district_match_values(district)
    }
    # PostgreSQL expects the normalization form as a keyword, not a string.
    normalized = func.normalize(LocationRow.district, literal_column("NFKC"))
    folded = func.lower(func.btrim(func.regexp_replace(normalized, r"\s+", " ", "g")))
    return or_(LocationRow.district.in_(districts), folded.in_(sorted(reviewed)))


def representative_offers(*conditions: ColumnElement[bool], matches: ColumnElement[bool]) -> CTE:
    """Choose one visible publication per group before counting or entering a cursor page.

    PostgreSQL DISTINCT ON keeps the newest matching publication, falling back
    to the newest nonmatch for location history and unfiltered pin totals.
    """
    groups = repost_groups()
    group_id = func.coalesce(groups.c.group_id, OfferRow.id)
    match_rank = case((matches, 1), else_=0).label("match_rank")
    return (
        select(OfferRow.id.label("offer_id"), OfferRow.published_at, match_rank)
        .join(LocationRow, LocationRow.id == OfferRow.location_id)
        .outerjoin(groups, groups.c.offer_id == OfferRow.id)
        .where(*conditions)
        .ext(distinct_on(group_id))
        .order_by(group_id, match_rank.desc(), OfferRow.published_at.desc(), OfferRow.id.desc())
        .cte("representative_offers")
    )


class SQLAlchemyMapQueryAdapter(MapQueryPort):
    """Apply M1 filter semantics and group matches in PostgreSQL."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        """Store the lazy session factory."""
        self._session_factory = session_factory

    async def query_map(self, filters: MapFilters) -> MapQuerySnapshot:
        """Return accepted in-scope points with matching and total counts."""
        cards = representative_offers(
            *self._viewport_conditions(filters),
            matches=and_(true(), *self.non_spatial_conditions(filters)),
        )
        matches = cards.c.match_rank == 1
        matching_count = func.count().filter(matches)
        statement = (
            select(
                LocationRow.id,
                func.ST_X(LocationRow.point).label("longitude"),
                func.ST_Y(LocationRow.point).label("latitude"),
                LocationRow.display_name,
                LocationRow.display_address,
                LocationRow.district,
                LocationRow.precision,
                LocationRow.confidence,
                matching_count.label("matching_offer_count"),
                func.count().label("total_offer_count"),
                func.max(OfferRow.published_at).filter(matches).label("latest_published_at"),
                func.min(OfferRow.price_min_minor).filter(matches).label("price_min_minor"),
                func.max(OfferRow.price_max_minor).filter(matches).label("price_max_minor"),
                func.min(OfferRow.area_min_sqm).filter(matches).label("area_min_sqm"),
                func.max(OfferRow.area_max_sqm).filter(matches).label("area_max_sqm"),
                func.max(OfferRow.updated_at).filter(matches).label("data_version"),
            )
            .select_from(LocationRow)
            .join(OfferRow, OfferRow.location_id == LocationRow.id)
            .join(cards, cards.c.offer_id == OfferRow.id)
            .group_by(
                LocationRow.id,
                LocationRow.point,
                LocationRow.display_name,
                LocationRow.display_address,
                LocationRow.district,
                LocationRow.precision,
                LocationRow.confidence,
            )
            .having(matching_count > 0)
            .order_by(LocationRow.id)
        )

        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()

        records = tuple(
            MapLocationRecord(
                id=row.id,
                longitude=float(row.longitude),
                latitude=float(row.latitude),
                display_name=row.display_name,
                display_address=row.display_address,
                district=row.district,
                precision=row.precision,
                confidence=row.confidence,
                matching_offer_count=int(row.matching_offer_count),
                total_offer_count=int(row.total_offer_count),
                latest_published_at=row.latest_published_at,
                price_min_minor=row.price_min_minor,
                price_max_minor=row.price_max_minor,
                area_min_sqm=row.area_min_sqm,
                area_max_sqm=row.area_max_sqm,
            )
            for row in rows
        )
        versions = tuple(row.data_version for row in rows if row.data_version is not None)
        return MapQuerySnapshot(
            records=records,
            data_version=max(versions, default=None),
        )

    @classmethod
    def filter_conditions(cls, filters: MapFilters) -> tuple[ColumnElement[bool], ...]:
        """Build one SQL predicate set for all M1 filter groups."""
        return cls._viewport_conditions(filters) + cls.non_spatial_conditions(filters)

    @staticmethod
    def _viewport_conditions(filters: MapFilters) -> tuple[ColumnElement[bool], ...]:
        """Select all public offers at eligible points in the viewport."""
        return (
            LocationRow.review_status == LocationReviewStatus.ACCEPTED.value,
            LocationRow.out_of_scope.is_(False),
            LocationRow.point.is_not(None),
            LocationRow.precision.in_(POINT_PRECISIONS),
            OfferRow.visibility == OfferVisibility.VISIBLE.value,
            func.ST_Intersects(
                LocationRow.point,
                func.ST_MakeEnvelope(
                    filters.bbox.min_lng,
                    filters.bbox.min_lat,
                    filters.bbox.max_lng,
                    filters.bbox.max_lat,
                    4326,
                ),
            ),
        )

    @staticmethod
    def non_spatial_conditions(filters: MapFilters) -> tuple[ColumnElement[bool], ...]:
        """Share non-spatial filters with honest list-only discovery."""
        return (
            SQLAlchemyMapQueryAdapter._range_conditions(filters)
            + SQLAlchemyMapQueryAdapter._group_conditions(filters)
            + SQLAlchemyMapQueryAdapter._date_conditions(filters)
        )

    @staticmethod
    def _range_conditions(filters: MapFilters) -> tuple[ColumnElement[bool], ...]:
        """Build inclusive overlap predicates for requested numeric ranges."""
        conditions: list[ColumnElement[bool]] = []
        if filters.price_min is not None:
            conditions.append(highest_advertised_price() >= filters.price_min)
        if filters.price_max is not None:
            conditions.append(OfferRow.price_min_minor <= filters.price_max)
        if filters.area_min is not None:
            conditions.append(OfferRow.area_max_sqm >= filters.area_min)
        if filters.area_max is not None:
            conditions.append(OfferRow.area_min_sqm <= filters.area_max)
        return tuple(conditions)

    @staticmethod
    def _group_conditions(filters: MapFilters) -> tuple[ColumnElement[bool], ...]:
        """Build OR-within-group predicates for repeated values."""
        conditions: list[ColumnElement[bool]] = []
        if filters.rooms:
            conditions.append(
                or_(
                    *(
                        and_(
                            OfferRow.rooms_min <= room,
                            OfferRow.rooms_max >= room,
                        )
                        for room in filters.rooms
                    ),
                ),
            )
        if filters.districts:
            conditions.append(_district_condition(filters.districts))
        if filters.market_types:
            conditions.append(
                OfferRow.market_type.in_(tuple(item.value for item in filters.market_types)),
            )
        if filters.content_types:
            conditions.append(
                OfferRow.content_type.in_(tuple(item.value for item in filters.content_types)),
            )
        if filters.property_types:
            conditions.append(
                OfferRow.property_type.in_(tuple(item.value for item in filters.property_types)),
            )
        return tuple(conditions)

    @staticmethod
    def _date_conditions(filters: MapFilters) -> tuple[ColumnElement[bool], ...]:
        """Build inclusive publication-time predicates."""
        conditions: list[ColumnElement[bool]] = []
        if filters.published_from is not None:
            conditions.append(OfferRow.published_at >= filters.published_from)
        if filters.published_to is not None:
            conditions.append(OfferRow.published_at <= filters.published_to)
        return tuple(conditions)
