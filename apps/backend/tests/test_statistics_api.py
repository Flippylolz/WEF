"""HTTP contract, safety and filter translation for public catalog statistics."""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import status

from tests.fakes import FakeStatisticsQuery
from tests.test_api import api_client, create_test_app
from wef_backend.features.catalog.application.statistics import QueryStatistics, StatisticsCard
from wef_backend.features.catalog.domain import ContentType, FilterablePropertyType, MarketType

STATISTICS = "/api/v1/statistics"


async def test_public_statistics_returns_only_aggregates_and_uses_catalog_filters() -> None:
    app = create_test_app()
    card = StatisticsCard(
        published_at=datetime(2026, 3, 10, tzinfo=UTC),
        district="Wola",
        content_type=ContentType.UNIT,
        currency="PLN",
        price_min_minor=50_000_000,
        price_max_minor=50_000_000,
        area_min_sqm=Decimal(50),
        area_max_sqm=Decimal(50),
        rooms_min=2,
        rooms_max=2,
    )
    query = FakeStatisticsQuery(cards=(card,))
    app.state.query_statistics = QueryStatistics(query)
    async with api_client(app) as client:
        response = await client.get(
            STATISTICS,
            params={
                "rooms": ["2", "3"],
                "district": ["Wola", "Mokotów"],
                "price_min": "45000000",
                "price_max": "55000000",
                "area_min": "40.5",
                "area_max": "60",
                "market_type": "secondary",
                "content_type": "unit",
                "property_type": "apartment",
                "published_from": "2026-03-01T01:00:00+01:00",
                "published_to": "2026-04-01T00:00:00Z",
            },
        )
    assert response.status_code == status.HTTP_200_OK
    assert response.headers["cache-control"] == "public, max-age=30"
    assert response.json() == {
        "total_count": 1,
        "price_count": 1,
        "median_price_minor": 50_000_000,
        "sqm_count": 1,
        "median_sqm_price_minor": 1_000_000,
        "area_count": 1,
        "median_area_sqm": "50",
        "monthly": [
            {"month": "2026-03", "count": 1, "sqm_count": 1, "median_sqm_price_minor": 1_000_000}
        ],
        "districts": [
            {"district": "Wola", "count": 1, "sqm_count": 1, "median_sqm_price_minor": 1_000_000}
        ],
        "rooms": [{"rooms": 2, "count": 1}],
        "insights": {
            "leading_district": None,
            "leading_district_share_pct": None,
            "peak_month": None,
            "peak_month_count": None,
            "most_common_rooms": None,
            "most_common_rooms_count": None,
            "price_p25_minor": None,
            "price_p75_minor": None,
        },
    }
    filters = query.filters
    assert filters is not None
    assert filters.rooms == (2, 3)
    assert filters.districts == ("Wola", "Mokotów")
    assert (filters.price_min, filters.price_max) == (45_000_000, 55_000_000)
    assert (filters.area_min, filters.area_max) == (Decimal("40.5"), Decimal(60))
    assert filters.market_types == (MarketType.SECONDARY,)
    assert filters.content_types == (ContentType.UNIT,)
    assert filters.property_types == (FilterablePropertyType.APARTMENT,)
    assert filters.published_from == datetime(2026, 3, 1, tzinfo=UTC)
    assert filters.published_to == datetime(2026, 4, 1, tzinfo=UTC)


async def test_statistics_resolves_quick_filter_and_returns_empty_series() -> None:
    app = create_test_app()
    query = FakeStatisticsQuery()
    app.state.query_statistics = QueryStatistics(query)
    async with api_client(app) as client:
        response = await client.get(STATISTICS, params={"quick_filter": "last_day"})
    assert response.status_code == status.HTTP_200_OK
    assert query.filters is not None
    assert query.filters.quick_filter == "last_day"
    assert query.filters.published_from is not None
    payload = response.json()
    assert payload["total_count"] == 0
    assert payload["monthly"] == payload["rooms"] == payload["districts"] == []
    assert payload["median_area_sqm"] is None
    assert payload["median_sqm_price_minor"] is None
    assert payload["median_price_minor"] is None
    assert all(value is None for value in payload["insights"].values())


async def test_statistics_rejects_bad_filters_before_querying_or_reflecting_input() -> None:
    app = create_test_app()
    query = FakeStatisticsQuery()
    app.state.query_statistics = QueryStatistics(query)
    async with api_client(app) as client:
        for params in (
            {"bbox": "20.7,52.0,21.4,52.4"},
            {"cursor": "private-value"},
            {"rooms": "21"},
            {"price_min": "2", "price_max": "1"},
            {"area_min": "0"},
            {"property_type": "unknown"},
            {"published_from": "2026-03-01T12:00:00"},
            {"published_to": "2026-03-01T12:00:00", "published_from": "2026-02-01T00:00:00Z"},
            {"quick_filter": "private-value"},
            {"quick_filter": "last_day", "published_from": "2026-01-01T00:00:00Z"},
        ):
            response = await client.get(STATISTICS, params=params)
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, params
            assert response.headers["content-type"].startswith("application/problem+json")
            assert response.json()["code"] == "invalid_query"
            assert "private-value" not in response.text
    assert query.filters is None


async def test_statistics_throttle_is_documented_and_applies_to_anonymous_reads() -> None:
    class BlockStatistics:
        def allow(self, key: str, *, limit: int, window_seconds: int) -> bool:
            assert key.startswith(f"{STATISTICS}:")
            assert (limit, window_seconds) == (60, 60)
            return False

    app = create_test_app(public_rate_limiter=BlockStatistics())
    async with api_client(app) as client:
        response = await client.get(STATISTICS)
    assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert response.json()["code"] == "rate_limited"
    assert response.headers["x-request-id"] == response.json()["request_id"]
    paths = app.openapi()["paths"]
    operation = paths[STATISTICS]["get"]
    assert operation["operationId"] == "queryStatistics"
    assert {"200", "422", "429"} <= operation["responses"].keys()
    assert {param["name"] for param in operation["parameters"]} == {
        param["name"]
        for param in paths["/api/v1/map/locations"]["get"]["parameters"]
        if param["in"] == "query" and param["name"] != "bbox"
    }
