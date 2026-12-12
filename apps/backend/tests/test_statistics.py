"""Application tests for the catalog's samples, time buckets and comparisons."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

from wef_backend.features.catalog.application.map_query import BoundingBox, MapFilters
from wef_backend.features.catalog.application.statistics import (
    QueryStatistics,
    StatisticsCard,
    StatisticsDistrict,
    StatisticsInsights,
    StatisticsMonth,
    StatisticsRooms,
    summarize_statistics,
)
from wef_backend.features.catalog.domain import ContentType

_UNIT = StatisticsCard(
    published_at=datetime(2026, 2, 1, tzinfo=UTC),
    district="Wola",
    content_type=ContentType.UNIT,
    currency="PLN",
    price_min_minor=40_000_000,
    price_max_minor=40_000_000,
    area_min_sqm=Decimal("40.00"),
    area_max_sqm=Decimal("40.00"),
    rooms_min=2,
    rooms_max=2,
)
_NO_LEADER = StatisticsInsights(None, None, None, None, None, None, None, None)


async def test_empty_query_returns_null_measures_and_empty_breakdowns() -> None:
    requested = MapFilters(bbox=BoundingBox.parse("20.7,52.0,21.4,52.4"), rooms=(4,))

    class EmptyCatalog:
        """Check that the application passes the entire normalized query to the store."""

        async def query_statistics(self, filters: MapFilters) -> tuple[StatisticsCard, ...]:
            assert filters == requested
            return ()

    result = await QueryStatistics(EmptyCatalog())(requested)
    assert result.total_count == result.price_count == result.area_count == result.sqm_count == 0
    assert result.median_price_minor is None
    assert result.median_area_sqm is None
    assert result.median_sqm_price_minor is None
    assert result.monthly == ()
    assert result.districts == ()
    assert result.rooms == ()
    assert result.insights == _NO_LEADER


def test_price_area_and_room_samples_are_independent() -> None:
    result = summarize_statistics(
        (
            replace(_UNIT, price_max_minor=None, rooms_max=4),
            replace(_UNIT, price_max_minor=45_000_000, rooms_max=None),
            replace(_UNIT, currency="EUR", rooms_min=0, rooms_max=0),
            replace(_UNIT, price_min_minor=0, price_max_minor=0, rooms_min=None),
            replace(_UNIT, area_min_sqm=None, area_max_sqm=None),
            replace(_UNIT, area_max_sqm=Decimal("41.00")),
            replace(_UNIT, area_min_sqm=Decimal(0), area_max_sqm=Decimal(0)),
            replace(_UNIT, content_type=ContentType.DEVELOPMENT),
        )
    )
    assert result.total_count == 8
    assert (result.price_count, result.median_price_minor) == (3, 40_000_000)
    assert (result.area_count, result.median_area_sqm) == (4, Decimal(40))
    assert (result.sqm_count, result.median_sqm_price_minor) == (0, None)
    assert result.monthly == (StatisticsMonth("2026-02", 8, None, 0),)
    assert result.districts == (StatisticsDistrict("Wola", 8, None, 0),)
    assert result.rooms == (StatisticsRooms(2, 3), StatisticsRooms(None, 5))
    assert result.insights == _NO_LEADER


def test_round_only_the_final_median_of_individual_price_ratios() -> None:
    result = summarize_statistics(
        (
            replace(
                _UNIT,
                price_min_minor=10_000_001,
                price_max_minor=10_000_001,
                area_min_sqm=Decimal(10),
                area_max_sqm=Decimal(10),
            ),
            replace(
                _UNIT,
                price_min_minor=20_000_014,
                price_max_minor=20_000_014,
                area_min_sqm=Decimal(20),
                area_max_sqm=Decimal(20),
            ),
        )
    )
    assert result.median_price_minor == 15_000_008
    assert result.median_area_sqm == Decimal(15)
    # Individual ratios are 1,000,000.1 and 1,000,000.7 minor units per square metre.
    assert result.median_sqm_price_minor == 1_000_000
    assert result.monthly == (StatisticsMonth("2026-02", 2, 1_000_000, 2),)
    assert result.districts == (StatisticsDistrict("Wola", 2, 1_000_000, 2),)


def test_months_follow_utc_fill_internal_gaps_and_keep_unknown_groups_last() -> None:
    december = replace(_UNIT, published_at=datetime.fromisoformat("2026-01-01T00:15:00+01:00"))
    february = replace(_UNIT, district="Mokotów", rooms_min=1, rooms_max=1)
    unknown = replace(_UNIT, district=None, content_type=ContentType.DEVELOPMENT)
    result = summarize_statistics((february,) * 2 + (december,) * 3 + (unknown,) * 3)
    assert result.total_count == 8
    assert result.price_count == result.area_count == result.sqm_count == 5
    assert result.monthly == (
        StatisticsMonth("2025-12", 3, 1_000_000, 3),
        StatisticsMonth("2026-01", 0, None, 0),
        StatisticsMonth("2026-02", 5, 1_000_000, 2),
    )
    assert result.districts == (
        StatisticsDistrict("Wola", 3, 1_000_000, 3),
        StatisticsDistrict("Mokotów", 2, 1_000_000, 2),
        StatisticsDistrict(None, 3, None, 0),
    )
    assert result.rooms == (StatisticsRooms(1, 2), StatisticsRooms(2, 3), StatisticsRooms(None, 3))
    assert result.insights == StatisticsInsights(
        "Wola", 38, "2026-02", 5, 2, 3, 40_000_000, 40_000_000
    )


def test_price_quartiles_require_four_exact_prices_and_ignore_starting_quotes() -> None:
    cards = tuple(
        replace(_UNIT, price_min_minor=amount, price_max_minor=amount)
        for amount in (80_000_000, 20_000_000, 60_000_000, 40_000_000)
    )
    starting = replace(_UNIT, price_max_minor=None)
    assert summarize_statistics((*cards[:3], starting)).insights == _NO_LEADER
    result = summarize_statistics((*cards, starting))
    assert result.insights.price_p25_minor == 35_000_000
    assert result.insights.price_p75_minor == 65_000_000


def test_ties_have_stable_order_without_a_winner() -> None:
    other = replace(
        _UNIT,
        published_at=datetime(2026, 3, 1, tzinfo=UTC),
        district="Bemowo",
        rooms_min=3,
        rooms_max=3,
        area_min_sqm=Decimal("40.01"),
        area_max_sqm=Decimal("40.01"),
    )
    result = summarize_statistics((_UNIT, other))
    assert result.median_area_sqm == Decimal("40.005")
    assert [group.district for group in result.districts] == ["Bemowo", "Wola"]
    assert result.insights == _NO_LEADER
