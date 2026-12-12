"""Single-snapshot statistics projection over the public catalog."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select, true

from wef_backend.features.catalog.application.statistics import StatisticsCard
from wef_backend.features.catalog.domain import ContentType, OfferVisibility
from wef_backend.features.catalog.infrastructure.map_query_adapter import (
    SQLAlchemyMapQueryAdapter,
    representative_offers,
)
from wef_backend.features.catalog.infrastructure.models import LocationRow, OfferRow
from wef_backend.features.ingestion.domain.geocoding import canonical_warsaw_district

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from wef_backend.features.catalog.application.map_query import MapFilters


class SQLAlchemyStatisticsAdapter:
    """Include in-scope uncertain locations without assigning them a viewport."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        """Store the lazy async session factory."""
        self._session_factory = session_factory

    async def query_statistics(self, filters: MapFilters) -> tuple[StatisticsCard, ...]:
        """Apply filters before choosing the newest matching publication per group."""
        cards = representative_offers(
            LocationRow.out_of_scope.is_(False),
            OfferRow.visibility == OfferVisibility.VISIBLE.value,
            *SQLAlchemyMapQueryAdapter.non_spatial_conditions(filters),
            matches=true(),
        )
        statement = (
            select(
                cards.c.published_at,
                LocationRow.district,
                OfferRow.content_type,
                OfferRow.currency,
                OfferRow.price_min_minor,
                OfferRow.price_max_minor,
                OfferRow.area_min_sqm,
                OfferRow.area_max_sqm,
                OfferRow.rooms_min,
                OfferRow.rooms_max,
            )
            .select_from(cards)
            .join(OfferRow, OfferRow.id == cards.c.offer_id)
            .join(LocationRow, LocationRow.id == OfferRow.location_id)
        )
        async with self._session_factory() as session:
            rows = await session.execute(statement)
            return tuple(
                StatisticsCard(
                    published_at=row.published_at,
                    district=canonical_warsaw_district(row.district),
                    content_type=ContentType(row.content_type),
                    currency=row.currency,
                    price_min_minor=row.price_min_minor,
                    price_max_minor=row.price_max_minor,
                    area_min_sqm=row.area_min_sqm,
                    area_max_sqm=row.area_max_sqm,
                    rooms_min=row.rooms_min,
                    rooms_max=row.rooms_max,
                )
                for row in rows
            )
