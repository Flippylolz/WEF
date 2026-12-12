"""SQLAlchemy adapters for facets, location offers, and viewport listings."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

from sqlalchemy import and_, case, exists, func, literal, not_, or_, select

from wef_backend.features.catalog.application import (
    FacetQueryPort,
    FacetSnapshot,
    ListingBrowseRecord,
    ListingCursor,
    ListingLocationContext,
    LocationOfferQueryPort,
    MapFilters,
    OfferBrowseRecord,
    OfferBrowseSnapshot,
    OfferCursor,
    ViewportListingQueryPort,
    ViewportListingSnapshot,
)
from wef_backend.features.catalog.application.location_accuracy import POINT_PRECISIONS
from wef_backend.features.catalog.application.unmapped_listings import UnmappedListingQueryPort
from wef_backend.features.catalog.domain import (
    ContentType,
    FilterablePropertyType,
    LocationReviewStatus,
    MarketType,
    OfferVisibility,
    PropertyType,
)
from wef_backend.features.catalog.infrastructure.active_ai_origin import active_ai_origin_exists
from wef_backend.features.catalog.infrastructure.map_query_adapter import (
    SQLAlchemyMapQueryAdapter,
    highest_advertised_price,
)
from wef_backend.features.catalog.infrastructure.models import LocationRow, OfferRow
from wef_backend.features.ingestion.domain.geocoding import canonical_warsaw_district


def _ordered_property_type_facets(
    values: Sequence[object],
) -> tuple[FilterablePropertyType, ...]:
    """Return classified property facets in stable product order."""
    present = {PropertyType(str(value)) for value in values if value is not None}
    order = (
        PropertyType.APARTMENT,
        PropertyType.HOUSE,
        PropertyType.SEMI_DETACHED,
    )
    return tuple(FilterablePropertyType(item.value) for item in order if item in present)


def _canonical_district_facets(values: Sequence[object]) -> tuple[str, ...]:
    """Collapse raw stored district spellings onto the reviewed canonical list."""
    facets: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value is None:
            continue
        canonical = canonical_warsaw_district(str(value))
        if canonical is not None and canonical not in seen:
            seen.add(canonical)
            facets.append(canonical)
    return tuple(sorted(facets))


if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    from sqlalchemy.sql.elements import ColumnElement


class SQLAlchemyCatalogBrowseAdapter(
    FacetQueryPort,
    LocationOfferQueryPort,
    ViewportListingQueryPort,
    UnmappedListingQueryPort,
):
    """Aggregate visible facets and deterministic browse pages."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        """Store the lazy async session factory."""
        self._session_factory = session_factory

    async def query_facets(self) -> FacetSnapshot:
        """Return visible/in-scope canonical options and dataset bounds."""
        base = (
            LocationRow.out_of_scope.is_(False),
            OfferRow.visibility == OfferVisibility.VISIBLE.value,
        )
        bounds_statement = (
            select(
                func.min(OfferRow.price_min_minor),
                func.max(highest_advertised_price()),
                func.min(OfferRow.area_min_sqm),
                func.max(OfferRow.area_max_sqm),
                func.min(OfferRow.rooms_min),
                func.max(OfferRow.rooms_max),
                func.min(OfferRow.published_at),
                func.max(OfferRow.published_at),
            )
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
            .where(*base)
        )
        district_statement = (
            select(LocationRow.district)
            .join(OfferRow, OfferRow.location_id == LocationRow.id)
            .where(*base, LocationRow.district.is_not(None))
            .distinct()
            .order_by(LocationRow.district)
        )
        market_statement = (
            select(OfferRow.market_type)
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
            .where(*base)
            .distinct()
            .order_by(OfferRow.market_type)
        )
        content_statement = (
            select(OfferRow.content_type)
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
            .where(*base)
            .distinct()
            .order_by(OfferRow.content_type)
        )
        property_statement = (
            select(OfferRow.property_type)
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
            .where(*base, OfferRow.property_type != PropertyType.UNKNOWN.value)
            .distinct()
        )
        async with self._session_factory() as session:
            bounds = (await session.execute(bounds_statement)).one()
            districts = _canonical_district_facets(
                (await session.scalars(district_statement)).all(),
            )
            markets = tuple(
                MarketType(value) for value in (await session.scalars(market_statement)).all()
            )
            contents = tuple(
                ContentType(value) for value in (await session.scalars(content_statement)).all()
            )
            property_types = _ordered_property_type_facets(
                (await session.scalars(property_statement)).all(),
            )
        room_min, room_max = bounds[4], bounds[5]
        rooms = tuple(
            range(room_min, room_max + 1) if room_min is not None and room_max is not None else ()
        )
        return FacetSnapshot(
            districts=districts,
            rooms=rooms,
            market_types=markets,
            content_types=contents,
            property_types=property_types,
            price_min_minor=bounds[0],
            price_max_minor=bounds[1],
            area_min_sqm=bounds[2],
            area_max_sqm=bounds[3],
            published_from=bounds[6],
            published_to=bounds[7],
        )

    async def query_location_offers(
        self,
        *,
        location_id: UUID,
        filters: MapFilters,
        include_non_matching: bool,
        cursor: OfferCursor | None,
        limit: int,
    ) -> OfferBrowseSnapshot:
        """Return a matches-first page plus matching/total counts."""
        base = (*self._visible_base(), LocationRow.id == location_id)
        matching_conditions = SQLAlchemyMapQueryAdapter.filter_conditions(filters)
        matches = or_(and_(*matching_conditions), and_(*self._unmapped_conditions(filters)))
        match_rank = case((matches, 1), else_=0)
        page_conditions: list[ColumnElement[bool]] = list(base)
        if not include_non_matching:
            page_conditions.append(matches)
        if cursor is not None:
            page_conditions.append(
                self._after_cursor(
                    match_rank=match_rank,
                    cursor=cursor,
                ),
            )
        page_statement = (
            select(
                OfferRow.id,
                OfferRow.content_type,
                OfferRow.market_type,
                OfferRow.property_type,
                OfferRow.published_at,
                OfferRow.currency,
                OfferRow.price_min_minor,
                OfferRow.price_max_minor,
                OfferRow.parking_price_min_minor,
                OfferRow.parking_price_max_minor,
                OfferRow.parking_included_in_price,
                OfferRow.storage_price_min_minor,
                OfferRow.storage_price_max_minor,
                OfferRow.storage_included_in_price,
                OfferRow.area_min_sqm,
                OfferRow.area_max_sqm,
                OfferRow.rooms_min,
                OfferRow.rooms_max,
                OfferRow.floor_label,
                OfferRow.delivery_label,
                match_rank.label("match_rank"),
                active_ai_origin_exists(OfferRow.id).label("has_active_ai_origin"),
            )
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
            .where(*page_conditions)
            .order_by(
                match_rank.desc(),
                OfferRow.published_at.desc(),
                OfferRow.id.desc(),
            )
            .limit(limit)
        )
        count_statement = (
            select(
                func.count(OfferRow.id).filter(matches),
                func.count(OfferRow.id),
            )
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
            .where(*base)
        )
        location_statement = select(
            LocationRow, func.ST_X(LocationRow.point), func.ST_Y(LocationRow.point)
        ).where(
            LocationRow.id == location_id,
            LocationRow.out_of_scope.is_(False),
            exists(
                select(OfferRow.id).where(
                    OfferRow.location_id == LocationRow.id,
                    OfferRow.visibility == OfferVisibility.VISIBLE.value,
                )
            ),
        )
        async with self._session_factory() as session:
            location = (await session.execute(location_statement)).one_or_none()
            location_exists = location is not None
            matching_count, total_count = (await session.execute(count_statement)).one()
            rows = (await session.execute(page_statement)).all()
        return OfferBrowseSnapshot(
            location_exists=location_exists,
            location=ListingLocationContext(
                id=location[0].id,
                display_name=location[0].display_name,
                display_address=location[0].display_address,
                district=location[0].district,
                precision=location[0].precision,
                confidence=location[0].confidence,
                longitude=float(location[1]) if location[1] is not None else None,
                latitude=float(location[2]) if location[2] is not None else None,
                review_status=location[0].review_status,
            )
            if location is not None
            else None,
            records=tuple(
                OfferBrowseRecord(
                    id=row.id,
                    content_type=ContentType(row.content_type),
                    market_type=MarketType(row.market_type),
                    property_type=PropertyType(row.property_type),
                    published_at=row.published_at,
                    currency=row.currency,
                    price_min_minor=row.price_min_minor,
                    price_max_minor=row.price_max_minor,
                    parking_price_min_minor=row.parking_price_min_minor,
                    parking_price_max_minor=row.parking_price_max_minor,
                    parking_included_in_price=row.parking_included_in_price,
                    storage_price_min_minor=row.storage_price_min_minor,
                    storage_price_max_minor=row.storage_price_max_minor,
                    storage_included_in_price=row.storage_included_in_price,
                    area_min_sqm=row.area_min_sqm,
                    area_max_sqm=row.area_max_sqm,
                    rooms_min=row.rooms_min,
                    rooms_max=row.rooms_max,
                    floor_label=row.floor_label,
                    delivery_label=row.delivery_label,
                    matches_filters=bool(row.match_rank),
                    has_active_ai_origin=bool(row.has_active_ai_origin),
                )
                for row in rows
            ),
            matching_count=int(matching_count),
            total_count=int(total_count),
        )

    async def query_viewport_listings(
        self,
        *,
        filters: MapFilters,
        cursor: ListingCursor | None,
        limit: int,
    ) -> ViewportListingSnapshot:
        """Return a newest-first filtered page plus the filtered count."""
        return await self._query_listings(
            filters=filters, cursor=cursor, limit=limit, unmapped=False
        )

    async def query_unmapped_listings(
        self, *, filters: MapFilters, cursor: ListingCursor | None, limit: int
    ) -> ViewportListingSnapshot:
        """Apply ordinary filters without assigning point-less rows to the viewport."""
        return await self._query_listings(
            filters=filters, cursor=cursor, limit=limit, unmapped=True
        )

    async def _query_listings(
        self, *, filters: MapFilters, cursor: ListingCursor | None, limit: int, unmapped: bool
    ) -> ViewportListingSnapshot:
        conditions = (
            self._unmapped_conditions(filters)
            if unmapped
            else SQLAlchemyMapQueryAdapter.filter_conditions(filters)
        )
        page_conditions: list[ColumnElement[bool]] = list(conditions)
        if cursor is not None:
            page_conditions.append(self._after_listing_cursor(cursor))
        page_statement = (
            select(
                OfferRow.id,
                OfferRow.content_type,
                OfferRow.market_type,
                OfferRow.property_type,
                OfferRow.published_at,
                OfferRow.currency,
                OfferRow.price_min_minor,
                OfferRow.price_max_minor,
                OfferRow.parking_price_min_minor,
                OfferRow.parking_price_max_minor,
                OfferRow.parking_included_in_price,
                OfferRow.storage_price_min_minor,
                OfferRow.storage_price_max_minor,
                OfferRow.storage_included_in_price,
                OfferRow.area_min_sqm,
                OfferRow.area_max_sqm,
                OfferRow.rooms_min,
                OfferRow.rooms_max,
                OfferRow.floor_label,
                OfferRow.delivery_label,
                LocationRow.id.label("location_id"),
                LocationRow.display_name.label("location_display_name"),
                LocationRow.display_address.label("location_display_address"),
                LocationRow.district.label("location_district"),
                LocationRow.precision.label("location_precision"),
                LocationRow.confidence.label("location_confidence"),
                LocationRow.review_status.label("location_review_status"),
                (literal(None) if unmapped else func.ST_X(LocationRow.point)).label(
                    "location_longitude"
                ),
                (literal(None) if unmapped else func.ST_Y(LocationRow.point)).label(
                    "location_latitude"
                ),
                active_ai_origin_exists(OfferRow.id).label("has_active_ai_origin"),
            )
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
            .where(*page_conditions)
            .order_by(
                OfferRow.published_at.desc(),
                OfferRow.id.desc(),
            )
            .limit(limit)
        )
        count_statement = (
            select(func.count(OfferRow.id))
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
            .where(*conditions)
        )
        async with self._session_factory() as session:
            matching_count = await session.scalar(count_statement)
            mapped_count = (
                await session.scalar(
                    select(func.count(OfferRow.id))
                    .join(LocationRow, LocationRow.id == OfferRow.location_id)
                    .where(*SQLAlchemyMapQueryAdapter.filter_conditions(filters))
                )
                if unmapped
                else matching_count
            )
            rows = (await session.execute(page_statement)).all()
        return ViewportListingSnapshot(
            records=tuple(
                ListingBrowseRecord(
                    id=row.id,
                    content_type=ContentType(row.content_type),
                    market_type=MarketType(row.market_type),
                    property_type=PropertyType(row.property_type),
                    published_at=row.published_at,
                    currency=row.currency,
                    price_min_minor=row.price_min_minor,
                    price_max_minor=row.price_max_minor,
                    parking_price_min_minor=row.parking_price_min_minor,
                    parking_price_max_minor=row.parking_price_max_minor,
                    parking_included_in_price=row.parking_included_in_price,
                    storage_price_min_minor=row.storage_price_min_minor,
                    storage_price_max_minor=row.storage_price_max_minor,
                    storage_included_in_price=row.storage_included_in_price,
                    area_min_sqm=row.area_min_sqm,
                    area_max_sqm=row.area_max_sqm,
                    rooms_min=row.rooms_min,
                    rooms_max=row.rooms_max,
                    floor_label=row.floor_label,
                    delivery_label=row.delivery_label,
                    location=ListingLocationContext(
                        id=row.location_id,
                        display_name=row.location_display_name,
                        display_address=row.location_display_address,
                        district=row.location_district,
                        precision=row.location_precision,
                        confidence=row.location_confidence,
                        longitude=float(row.location_longitude)
                        if row.location_longitude is not None
                        else None,
                        latitude=float(row.location_latitude)
                        if row.location_latitude is not None
                        else None,
                        review_status=row.location_review_status,
                    ),
                    has_active_ai_origin=bool(row.has_active_ai_origin),
                )
                for row in rows
            ),
            matching_count=int(matching_count or 0),
            mapped_matching_count=int(mapped_count or 0),
        )

    @staticmethod
    def _unmapped_conditions(filters: MapFilters) -> tuple[ColumnElement[bool], ...]:
        """Complement eligible points; viewport coordinates never filter this set."""
        return (
            LocationRow.out_of_scope.is_(False),
            OfferRow.visibility == OfferVisibility.VISIBLE.value,
            not_(
                and_(
                    LocationRow.review_status == LocationReviewStatus.ACCEPTED.value,
                    LocationRow.point.is_not(None),
                    LocationRow.precision.in_(POINT_PRECISIONS),
                )
            ),
            *SQLAlchemyMapQueryAdapter.non_spatial_conditions(filters),
        )

    @staticmethod
    def _visible_base() -> tuple[ColumnElement[bool], ...]:
        """Return public catalog gates shared by both browse queries."""
        return (
            LocationRow.out_of_scope.is_(False),
            OfferRow.visibility == OfferVisibility.VISIBLE.value,
        )

    @staticmethod
    def _after_cursor(
        *,
        match_rank: ColumnElement[int],
        cursor: OfferCursor,
    ) -> ColumnElement[bool]:
        """Return rows after a descending rank/time/UUID position."""
        return or_(
            match_rank < cursor.match_rank,
            and_(
                match_rank == cursor.match_rank,
                OfferRow.published_at < cursor.published_at,
            ),
            and_(
                match_rank == cursor.match_rank,
                OfferRow.published_at == cursor.published_at,
                OfferRow.id < cursor.offer_id,
            ),
        )

    @staticmethod
    def _after_listing_cursor(cursor: ListingCursor) -> ColumnElement[bool]:
        """Return rows after a descending publication-time/UUID position."""
        return or_(
            OfferRow.published_at < cursor.published_at,
            and_(
                OfferRow.published_at == cursor.published_at,
                OfferRow.id < cursor.offer_id,
            ),
        )
