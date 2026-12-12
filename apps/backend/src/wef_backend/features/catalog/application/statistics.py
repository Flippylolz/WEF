"""Descriptive statistics over dated, visible catalog cards."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC
from decimal import ROUND_HALF_UP, Decimal
from operator import itemgetter
from statistics import median, quantiles
from typing import TYPE_CHECKING, Protocol

from wef_backend.features.catalog.domain import ContentType

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime

    from wef_backend.features.catalog.application.map_query import MapFilters

_MIN_COMPARABLE_GROUPS = 2
_MIN_QUARTILE_SAMPLE = 4


@dataclass(frozen=True, slots=True)
class StatisticsCard:
    """Public measures for one matching card, with its canonical district."""

    published_at: datetime
    district: str | None
    content_type: ContentType
    currency: str | None
    price_min_minor: int | None
    price_max_minor: int | None
    area_min_sqm: Decimal | None
    area_max_sqm: Decimal | None
    rooms_min: int | None
    rooms_max: int | None


class StatisticsQueryPort(Protocol):
    """Read the entire filtered cohort in one snapshot."""

    async def query_statistics(self, filters: MapFilters) -> tuple[StatisticsCard, ...]:
        """Return one publication per matching card without pagination."""
        ...


@dataclass(frozen=True, slots=True)
class StatisticsMonth:
    """Card volume and comparable unit prices for one UTC publication month."""

    month: str
    count: int
    median_sqm_price_minor: int | None
    sqm_count: int


@dataclass(frozen=True, slots=True)
class StatisticsDistrict:
    """Volume and comparable unit prices, retaining an unknown district group."""

    district: str | None
    count: int
    median_sqm_price_minor: int | None
    sqm_count: int


@dataclass(frozen=True, slots=True)
class StatisticsRooms:
    """Unit room count or a separate bucket for cards without an exact count."""

    rooms: int | None
    count: int


@dataclass(frozen=True, slots=True)
class StatisticsInsights:
    """Price quartiles and unique leaders among comparable categories."""

    leading_district: str | None
    leading_district_share_pct: int | None
    peak_month: str | None
    peak_month_count: int | None
    most_common_rooms: int | None
    most_common_rooms_count: int | None
    price_p25_minor: int | None
    price_p75_minor: int | None


@dataclass(frozen=True, slots=True)
class Statistics:
    """Independent sample counts keep each median interpretable."""

    total_count: int
    price_count: int
    median_price_minor: int | None
    sqm_count: int
    median_sqm_price_minor: int | None
    area_count: int
    median_area_sqm: Decimal | None
    monthly: tuple[StatisticsMonth, ...]
    districts: tuple[StatisticsDistrict, ...]
    rooms: tuple[StatisticsRooms, ...]
    insights: StatisticsInsights


def _rounded(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def _median_minor(values: list[Decimal]) -> int | None:
    return _rounded(median(values)) if values else None


@dataclass(slots=True)
class _Bucket:
    """All cards count toward volume, including those without a usable quote."""

    count: int = 0
    prices: list[Decimal] = field(default_factory=list)

    def add(self, sqm_price: Decimal | None) -> None:
        self.count += 1
        if sqm_price is not None:
            self.prices.append(sqm_price)


def _monthly(buckets: defaultdict[int, _Bucket]) -> tuple[StatisticsMonth, ...]:
    if not buckets:
        return ()
    result = []
    for index in range(min(buckets), max(buckets) + 1):
        year, month = divmod(index, 12)
        bucket = buckets[index]
        result.append(
            StatisticsMonth(
                f"{year:04d}-{month + 1:02d}",
                bucket.count,
                _median_minor(bucket.prices),
                len(bucket.prices),
            )
        )
    return tuple(result)


def _leader[Key](groups: Iterable[tuple[Key, int]]) -> tuple[Key | None, int | None]:
    leaders = sorted(groups, key=itemgetter(1), reverse=True)[:_MIN_COMPARABLE_GROUPS]
    if len(leaders) < _MIN_COMPARABLE_GROUPS or leaders[0][1] == leaders[1][1]:
        return None, None
    return leaders[0]


def _insights(
    total: int,
    prices: list[Decimal],
    monthly: tuple[StatisticsMonth, ...],
    districts: tuple[StatisticsDistrict, ...],
    rooms: tuple[StatisticsRooms, ...],
) -> StatisticsInsights:
    district, count = _leader((d.district, d.count) for d in districts if d.district is not None)
    month, volume = _leader((m.month, m.count) for m in monthly if m.count)
    size, frequency = _leader((r.rooms, r.count) for r in rooms if r.rooms is not None)
    lower = upper = None
    if len(prices) >= _MIN_QUARTILE_SAMPLE:
        q1, _, q3 = quantiles(prices, n=4, method="inclusive")
        lower, upper = _rounded(q1), _rounded(q3)
    return StatisticsInsights(
        leading_district=district,
        leading_district_share_pct=_rounded(Decimal(count * 100) / total) if count else None,
        peak_month=month,
        peak_month_count=volume,
        most_common_rooms=size,
        most_common_rooms_count=frequency,
        price_p25_minor=lower,
        price_p75_minor=upper,
    )


def _exact[Value: (int, Decimal)](low: Value | None, high: Value | None) -> Value | None:
    return low if low is not None and low > 0 and low == high else None


def summarize_statistics(cards: tuple[StatisticsCard, ...]) -> Statistics:
    """Use exact unit amounts and round only after taking each median."""
    prices: list[Decimal] = []
    areas: list[Decimal] = []
    overall = _Bucket()
    by_month: defaultdict[int, _Bucket] = defaultdict(_Bucket)
    by_district: defaultdict[str | None, _Bucket] = defaultdict(_Bucket)
    by_rooms: Counter[int | None] = Counter()
    for card in cards:
        unit = card.content_type == ContentType.UNIT
        price = (
            _exact(card.price_min_minor, card.price_max_minor)
            if unit and card.currency == "PLN"
            else None
        )
        area = _exact(card.area_min_sqm, card.area_max_sqm) if unit else None
        rooms = _exact(card.rooms_min, card.rooms_max) if unit else None
        if price is not None:
            prices.append(Decimal(price))
        if area is not None:
            areas.append(area)
        sqm_price = price / area if price is not None and area is not None else None
        published = card.published_at.astimezone(UTC)
        overall.add(sqm_price)
        by_month[published.year * 12 + published.month - 1].add(sqm_price)
        by_district[card.district].add(sqm_price)
        by_rooms[rooms] += 1

    monthly = _monthly(by_month)
    districts = tuple(
        StatisticsDistrict(name, bucket.count, _median_minor(bucket.prices), len(bucket.prices))
        for name, bucket in sorted(
            by_district.items(), key=lambda pair: (pair[0] is None, -pair[1].count, pair[0] or "")
        )
    )
    room_counts = tuple(
        StatisticsRooms(size, by_rooms[size])
        for size in sorted(by_rooms, key=lambda value: (value is None, value or 0))
    )
    return Statistics(
        total_count=overall.count,
        price_count=len(prices),
        median_price_minor=_median_minor(prices),
        sqm_count=len(overall.prices),
        median_sqm_price_minor=_median_minor(overall.prices),
        area_count=len(areas),
        median_area_sqm=median(areas) if areas else None,
        monthly=monthly,
        districts=districts,
        rooms=room_counts,
        insights=_insights(overall.count, prices, monthly, districts, room_counts),
    )


class QueryStatistics:
    """Compute statistics over all visible cards matching the non-spatial query."""

    def __init__(self, query_port: StatisticsQueryPort) -> None:
        """Store the catalog statistics reader."""
        self._query_port = query_port

    async def __call__(self, filters: MapFilters) -> Statistics:
        """Return the public aggregate without exposing individual records."""
        return summarize_statistics(await self._query_port.query_statistics(filters))
