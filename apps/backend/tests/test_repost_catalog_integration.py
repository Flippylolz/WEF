"""Verify public repost grouping through the PostGIS catalog adapters."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from geoalchemy2.elements import WKTElement
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.test_persistence_integration import TEST_DATABASE_URL, _prepare
from tests.test_repost_groups import add_repost
from wef_backend.database import create_database_resources
from wef_backend.features.catalog.application import (
    BoundingBox,
    BrowseLocationOffers,
    BrowseViewportListings,
    GetOfferDetail,
    MapFilters,
    QueryFacets,
    QueryMapLocations,
)
from wef_backend.features.catalog.application.statistics import QueryStatistics
from wef_backend.features.catalog.application.unmapped_listings import BrowseUnmappedListings
from wef_backend.features.catalog.infrastructure import (
    LocationRow,
    SQLAlchemyCatalogBrowseAdapter,
    SQLAlchemyMapQueryAdapter,
    SQLAlchemyOfferDetailAdapter,
)
from wef_backend.features.catalog.infrastructure.statistics_adapter import (
    SQLAlchemyStatisticsAdapter,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from uuid import UUID

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(TEST_DATABASE_URL is None, reason="PostGIS is required"),
]
WARSAW = BoundingBox.parse("20.7,52.0,21.4,52.4")
FIRST = datetime(2026, 1, 1, tzinfo=UTC)
LATEST = FIRST + timedelta(days=3)
ALL = MapFilters(bbox=WARSAW)
HISTORICAL = MapFilters(bbox=WARSAW, published_to=FIRST)


@dataclass(frozen=True)
class _Catalog:
    sessions: async_sessionmaker[AsyncSession]
    location_id: UUID
    first: UUID
    latest: UUID
    other_latest: UUID
    hidden: UUID


@pytest.fixture
async def catalog() -> AsyncIterator[_Catalog]:
    """Interleave two distinct repost groups at one building and roll back every write."""
    assert TEST_DATABASE_URL is not None
    await _prepare()
    database = create_database_resources(TEST_DATABASE_URL)
    async with database.engine.connect() as connection:
        await connection.begin()
        sessions = async_sessionmaker[AsyncSession](
            bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        location_id = uuid4()
        async with sessions.begin() as session:
            session.add(
                LocationRow(
                    id=location_id,
                    display_name="Test building",
                    display_address="Testowa 1",
                    normalized_address="testowa 1",
                    normalized_address_hash="1" * 64,
                    point=WKTElement("POINT(21.0 52.2)", srid=4326),
                    precision="building",
                    confidence=Decimal("0.95"),
                    review_status="accepted",
                )
            )
            await session.flush()
            first = await add_repost(session, location_id=location_id, published_at=FIRST)
            latest = await add_repost(session, location_id=location_id, published_at=LATEST)
            hidden = await add_repost(
                session,
                location_id=location_id,
                published_at=LATEST + timedelta(days=1),
                visibility="hidden",
            )
            other_photo = uuid4()
            for day in (1, 2):
                other_latest = await add_repost(
                    session,
                    location_id=location_id,
                    published_at=FIRST + timedelta(days=day),
                    original="Other unit",
                    price=20_000_000,
                    photo_id=other_photo,
                )
        yield _Catalog(sessions, location_id, first, latest, other_latest, hidden)
        await connection.rollback()


async def test_map_and_viewport_count_groups_before_pagination(catalog: _Catalog) -> None:
    query = QueryMapLocations(SQLAlchemyMapQueryAdapter(catalog.sessions))
    browse = SQLAlchemyCatalogBrowseAdapter(catalog.sessions)
    viewport = BrowseViewportListings(browse)
    facets = await QueryFacets(browse)()
    assert (facets.published_from, facets.published_to) == (FIRST, LATEST)

    (pin,) = (await query(ALL)).records
    assert pin.id == catalog.location_id
    assert (pin.matching_offer_count, pin.total_offer_count) == (2, 2)
    assert pin.latest_published_at == LATEST
    first = await viewport(filters=ALL, cursor=None, limit=1)
    assert first.next_cursor is not None
    second = await viewport(filters=ALL, cursor=first.next_cursor, limit=1)
    assert first.matching_count == second.matching_count == 2
    assert [item.id for item in first.items] == [catalog.latest]
    assert [item.id for item in second.items] == [catalog.other_latest]
    assert second.next_cursor is None

    (pin,) = (await query(HISTORICAL)).records
    assert (pin.matching_offer_count, pin.total_offer_count) == (1, 2)
    assert pin.latest_published_at == FIRST
    assert pin.price_max_minor == 10_000_000
    earlier = await viewport(filters=HISTORICAL, cursor=None, limit=1)
    assert earlier.matching_count == 1
    (item,) = earlier.items
    assert (item.id, item.published_at) == (catalog.first, FIRST)
    assert earlier.next_cursor is None


async def test_statistics_counts_the_latest_matching_month_without_a_viewport(
    catalog: _Catalog,
) -> None:
    query = QueryStatistics(SQLAlchemyStatisticsAdapter(catalog.sessions))
    async with catalog.sessions.begin() as session:
        await session.execute(
            update(LocationRow).where(LocationRow.id == catalog.location_id).values(district="wola")
        )
        await add_repost(
            session, location_id=catalog.location_id, published_at=datetime(2026, 3, 1, tzinfo=UTC)
        )
    outside = BoundingBox.parse("20.5,51.8,20.6,51.9")
    current = await query(MapFilters(bbox=outside, districts=("Wola",)))
    assert current.total_count == current.sqm_count == 2
    assert current.median_price_minor == 15_000_000
    assert current.median_sqm_price_minor == 333_333
    assert [(row.month, row.count) for row in current.monthly] == [
        ("2026-01", 1),
        ("2026-02", 0),
        ("2026-03", 1),
    ]
    (district,) = current.districts
    assert (district.district, district.count) == ("Wola", 2)

    historical = await query(HISTORICAL)
    assert historical.total_count == 1
    assert historical.median_price_minor == 10_000_000
    (month,) = historical.monthly
    assert month.month == "2026-01"
    assert (await query(MapFilters(bbox=WARSAW, districts=("Mokotów",)))).total_count == 0


async def test_statistics_district_drilldown_matches_displayed_counts_and_map(
    catalog: _Catalog,
) -> None:
    statistics = QueryStatistics(SQLAlchemyStatisticsAdapter(catalog.sessions))
    pins = QueryMapLocations(SQLAlchemyMapQueryAdapter(catalog.sessions))
    location = update(LocationRow).where(LocationRow.id == catalog.location_id)
    for stored, name in (
        ("  PRAGA\u00a0  POŁUDNIE\t", "Praga-Południe"),
        ("MOKOTO\u0301W", "Mokotów"),
    ):
        async with catalog.sessions.begin() as session:
            await session.execute(location.values(district=stored))
        (row,) = (await statistics(ALL)).districts
        assert row.district == name
        selected = MapFilters(bbox=WARSAW, districts=(name,))
        (pin,) = (await pins(selected)).records
        assert row.count == 2
        assert (await statistics(selected)).total_count == pin.matching_offer_count == row.count

    async with catalog.sessions.begin() as session:
        await session.execute(location.values(district="Unreviewed"))
    assert (await statistics(MapFilters(bbox=WARSAW, districts=("Unreviewed",)))).total_count == 2
    assert (await statistics(MapFilters(bbox=WARSAW, districts=("unreviewed",)))).total_count == 0


async def test_statistics_includes_uncertain_locations_but_only_public_in_scope_offers(
    catalog: _Catalog,
) -> None:
    query = QueryStatistics(SQLAlchemyStatisticsAdapter(catalog.sessions))
    location = update(LocationRow).where(LocationRow.id == catalog.location_id)
    async with catalog.sessions.begin() as session:
        await session.execute(location.values(review_status="needs_review", point=None))
        await add_repost(
            session,
            location_id=catalog.location_id,
            published_at=FIRST,
            visibility="needs_review",
        )
    # Four public posts remain separate once the building is no longer verified.
    assert (await query(ALL)).total_count == 4
    filtered = await query(MapFilters(bbox=WARSAW, price_max=10_000_000, rooms=(2,)))
    assert filtered.total_count == 2
    assert filtered.median_price_minor == 10_000_000
    async with catalog.sessions.begin() as session:
        await session.execute(location.values(out_of_scope=True))
    assert (await query(ALL)).total_count == 0


async def test_location_paginates_matches_before_newer_nonmatches(catalog: _Catalog) -> None:
    drawer = BrowseLocationOffers(SQLAlchemyCatalogBrowseAdapter(catalog.sessions))
    first = await drawer(
        location_id=catalog.location_id,
        filters=HISTORICAL,
        include_non_matching=True,
        cursor=None,
        limit=1,
    )
    (matching,) = first.items
    assert matching.matches_filters
    assert (matching.id, matching.published_at) == (catalog.first, FIRST)
    assert first.next_cursor is not None
    second = await drawer(
        location_id=catalog.location_id,
        filters=HISTORICAL,
        include_non_matching=True,
        cursor=first.next_cursor,
        limit=1,
    )
    (other,) = second.items
    assert not other.matches_filters
    assert other.id == catalog.other_latest
    assert second.next_cursor is None
    assert first.matching_count == second.matching_count == 1
    assert first.total_count == second.total_count == 2


async def test_empty_pages_keep_location_totals_without_exposing_hidden_posts(
    catalog: _Catalog,
) -> None:
    filters = MapFilters(bbox=WARSAW, published_from=LATEST + timedelta(days=1))
    browse = SQLAlchemyCatalogBrowseAdapter(catalog.sessions)
    drawer = await BrowseLocationOffers(browse)(
        location_id=catalog.location_id,
        filters=filters,
        include_non_matching=False,
        cursor=None,
        limit=1,
    )
    assert drawer.location_exists
    assert drawer.total_count == 2
    viewport = await BrowseViewportListings(browse)(filters=filters, cursor=None, limit=1)
    assert drawer.matching_count == viewport.matching_count == 0
    assert drawer.items == ()
    assert viewport.items == ()
    assert drawer.next_cursor is viewport.next_cursor is None


async def test_unverified_address_splits_reposts_in_unmapped_results(catalog: _Catalog) -> None:
    discover = BrowseUnmappedListings(SQLAlchemyCatalogBrowseAdapter(catalog.sessions))
    before = await discover(filters=ALL, cursor=None, limit=2)
    assert (before.matching_count, before.mapped_matching_count) == (0, 2)
    async with catalog.sessions.begin() as session:
        await session.execute(
            update(LocationRow)
            .where(LocationRow.id == catalog.location_id)
            .values(review_status="needs_review", point=None)
        )
    first = await discover(filters=ALL, cursor=None, limit=2)
    assert first.next_cursor is not None
    second = await discover(filters=ALL, cursor=first.next_cursor, limit=2)
    assert first.matching_count == second.matching_count == 4
    assert first.mapped_matching_count == second.mapped_matching_count == 0
    assert [item.id for item in first.items] == [catalog.latest, catalog.other_latest]
    assert second.items[-1].id == catalog.first
    assert second.next_cursor is None


async def test_detail_keeps_each_primary_and_all_verified_repost_dates(catalog: _Catalog) -> None:
    middle_date = FIRST + timedelta(hours=12)
    async with catalog.sessions.begin() as session:
        middle_id = await add_repost(
            session, location_id=catalog.location_id, published_at=middle_date
        )
    detail = GetOfferDetail(SQLAlchemyOfferDetailAdapter(catalog.sessions))
    assert await detail(catalog.hidden) is None
    first = await detail(catalog.first)
    middle = await detail(middle_id)
    latest = await detail(catalog.latest)
    assert first is not None
    assert middle is not None
    assert latest is not None
    assert (first.id, first.published_at) == (catalog.first, FIRST)
    assert (middle.id, middle.published_at) == (middle_id, middle_date)
    assert (latest.id, latest.published_at) == (catalog.latest, LATEST)
    assert len({first.source_message_id, middle.source_message_id, latest.source_message_id}) == 3
    for requested, newer, older in (
        (first, latest, middle),
        (middle, latest, first),
        (latest, middle, first),
    ):
        assert [
            (entry.relationship, entry.source_message_id, entry.published_at)
            for entry in requested.source_history
        ] == [
            ("primary", requested.source_message_id, requested.published_at),
            ("repost", newer.source_message_id, newer.published_at),
            ("repost", older.source_message_id, older.published_at),
        ]
