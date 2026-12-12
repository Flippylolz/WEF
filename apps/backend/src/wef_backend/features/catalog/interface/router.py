"""HTTP adapter for the grouped map query."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from wef_backend.errors import (
    NotFoundProblemResponse,
    ProblemResponse,
    QueryValidationError,
    ResourceNotFoundError,
    ThrottleProblemResponse,
)
from wef_backend.features.catalog.application.browse_catalog import CursorError
from wef_backend.features.catalog.application.map_query import (
    BoundingBox,
    MapFilterError,
    MapFilters,
)
from wef_backend.features.catalog.application.quick_filters import (
    apply_quick_filter,
    list_quick_filter_presets,
)
from wef_backend.features.catalog.domain import (
    ContentType,
    FilterablePropertyType,
    MarketType,
)
from wef_backend.features.catalog.interface.presenter import (
    FilterFacetsResponse,
    LocationMapResponse,
    LocationOfferPageResponse,
    OfferDetailResponse,
    QuickFilterListResponse,
    StatisticsResponse,
    UnmappedListingPageResponse,
    ViewportListingPageResponse,
    present_facets,
    present_location_map,
    present_location_offer_page,
    present_offer_detail,
    present_quick_filters,
    present_statistics,
    present_unmapped_listing_page,
    present_viewport_listing_page,
)

RoomValue = Annotated[int, Field(ge=0, le=20)]
DistrictValue = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
]


QuickFilterValue = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=32),
]


class _CatalogQueryParams(BaseModel):
    """Non-spatial filters shared by the catalog and its statistics."""

    model_config = ConfigDict(extra="forbid")

    price_min: int | None = Field(default=None, ge=0, le=10_000_000_00)
    price_max: int | None = Field(default=None, ge=0, le=10_000_000_00)
    area_min: Decimal | None = Field(default=None, gt=0, le=100_000)
    area_max: Decimal | None = Field(default=None, gt=0, le=100_000)
    rooms: list[RoomValue] = Field(default_factory=list, max_length=10)
    district: list[DistrictValue] = Field(default_factory=list, max_length=20)
    market_type: list[MarketType] = Field(default_factory=list, max_length=5)
    content_type: list[ContentType] = Field(default_factory=list, max_length=5)
    property_type: list[FilterablePropertyType] = Field(default_factory=list, max_length=5)
    published_from: datetime | None = None
    published_to: datetime | None = None
    quick_filter: QuickFilterValue | None = None

    def _filters(self, bbox: str, now: datetime | None) -> MapFilters:
        """Translate validated HTTP syntax to the application DTO."""
        try:
            filters = MapFilters(
                bbox=BoundingBox.parse(bbox),
                price_min=self.price_min,
                price_max=self.price_max,
                area_min=self.area_min,
                area_max=self.area_max,
                rooms=tuple(self.rooms),
                districts=tuple(self.district),
                market_types=tuple(self.market_type),
                content_types=tuple(self.content_type),
                property_types=tuple(self.property_type),
                published_from=self.published_from,
                published_to=self.published_to,
            )
            return apply_quick_filter(
                filters,
                preset_id=self.quick_filter,
                now=now or datetime.now(tz=UTC),
            )
        except MapFilterError as error:
            raise QueryValidationError(str(error)) from error


class _ViewportParams(BaseModel):
    """Keep the viewport first in the existing endpoint contracts."""

    bbox: str = Field(min_length=7, max_length=100)


class MapQueryParams(_CatalogQueryParams, _ViewportParams):
    """Strict transport syntax for the map filter set."""

    def to_filters(self, *, now: datetime | None = None) -> MapFilters:
        """Validate the requested viewport alongside offer filters."""
        return self._filters(self.bbox, now)


class StatisticsQueryParams(_CatalogQueryParams):
    """Strict non-spatial filters with explicit publication time zones."""

    published_from: Annotated[datetime, AwareDatetime] | None = None
    published_to: Annotated[datetime, AwareDatetime] | None = None

    def to_filters(self) -> MapFilters:
        """Supply the shared DTO's extent internally, without scoping statistics to it."""
        return self._filters("20.7,52.0,21.4,52.4", None)


class LocationOfferQueryParams(MapQueryParams):
    """Shared filters plus explicit history and cursor controls."""

    include_non_matching: bool = False
    cursor: str | None = Field(default=None, max_length=512)
    limit: int = Field(default=20, ge=1, le=50)


class ViewportListingQueryParams(MapQueryParams):
    """Shared filters plus cursor controls for the viewport projection."""

    cursor: str | None = Field(default=None, max_length=512)
    limit: int = Field(default=20, ge=1, le=50)


class UnmappedListingQueryParams(ViewportListingQueryParams):
    """Bbox scopes only the mapped count; uncertain offers ignore it."""

    bbox: str = Field(default="20.7,52.0,21.4,52.4", min_length=7, max_length=100)


router = APIRouter(prefix="/api/v1/map", tags=["map"])
facets_router = APIRouter(prefix="/api/v1", tags=["filters"])
listings_router = APIRouter(prefix="/api/v1", tags=["listings"])
locations_router = APIRouter(prefix="/api/v1/locations", tags=["locations"])
offers_router = APIRouter(prefix="/api/v1/offers", tags=["offers"])


@router.get(
    "/locations",
    response_model=LocationMapResponse,
    operation_id="queryMapLocations",
    summary="Query grouped map locations",
    responses={
        304: {"description": "The filtered projection has not changed."},
        422: {
            "model": ProblemResponse,
            "description": "The query is malformed, contradictory, or unsafe.",
        },
    },
)
async def query_map_locations(
    request: Request,
    response: Response,
    filters: Annotated[MapQueryParams, Query()],
    if_none_match: Annotated[str | None, Header()] = None,
) -> LocationMapResponse | Response:
    """Return grouped accepted locations for the normalized filter query."""
    result = await request.app.state.query_map(filters.to_filters())
    headers = {
        "Cache-Control": "public, max-age=30",
        "ETag": result.etag,
        "Vary": "If-None-Match",
    }
    if _etag_matches(if_none_match, result.etag):
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    return present_location_map(result, request_id=request.state.request_id)


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """Match a strong ETag in a bounded standard header list."""
    if if_none_match is None:
        return False
    values = {item.strip() for item in if_none_match.split(",")[:20]}
    return "*" in values or etag in values


@facets_router.get(
    "/quick-filters",
    operation_id="listQuickFilters",
    summary="List server-defined quick filter presets",
    responses={
        422: {
            "model": ProblemResponse,
            "description": "The query is malformed.",
        },
    },
)
async def get_quick_filters(response: Response) -> QuickFilterListResponse:
    """Return the supported quick-filter identifiers and label keys."""
    response.headers["Cache-Control"] = "public, max-age=60"
    return present_quick_filters(list_quick_filter_presets())


@facets_router.get(
    "/filter-facets",
    operation_id="getFilterFacets",
    summary="Get canonical visible filter facets",
    responses={
        422: {
            "model": ProblemResponse,
            "description": "The query is malformed.",
        },
    },
)
async def get_filter_facets(request: Request, response: Response) -> FilterFacetsResponse:
    """Return canonical options and visible dataset bounds."""
    response.headers["Cache-Control"] = "public, max-age=60"
    return present_facets(await request.app.state.query_facets())


@listings_router.get(
    "/statistics",
    operation_id="queryStatistics",
    summary="Summarize matching public offer cards across the catalog",
    responses={
        422: {"model": ProblemResponse, "description": "The catalog filters are invalid."},
        429: {"model": ThrottleProblemResponse, "description": "Too many requests."},
    },
)
async def query_statistics(
    request: Request,
    response: Response,
    query: Annotated[StatisticsQueryParams, Query()],
) -> StatisticsResponse:
    """Include uncertain locations and count each verified repost group once."""
    response.headers["Cache-Control"] = "public, max-age=30"
    return present_statistics(await request.app.state.query_statistics(query.to_filters()))


@locations_router.get(
    "/{location_id}/offers",
    operation_id="listLocationOffers",
    summary="List dated offers for a selected location",
    responses={
        404: {
            "model": NotFoundProblemResponse,
            "description": "The location is absent or not public.",
        },
        422: {
            "model": ProblemResponse,
            "description": "The filters or cursor are invalid.",
        },
    },
)
async def list_location_offers(
    location_id: UUID,
    request: Request,
    response: Response,
    query: Annotated[LocationOfferQueryParams, Query()],
) -> LocationOfferPageResponse:
    """Return matching offers first and optional non-matching history."""
    response.headers["Cache-Control"] = "public, max-age=30"
    try:
        page = await request.app.state.browse_location_offers(
            location_id=location_id,
            filters=query.to_filters(),
            include_non_matching=query.include_non_matching,
            cursor=query.cursor,
            limit=query.limit,
        )
    except CursorError as error:
        raise QueryValidationError(str(error)) from error
    if not page.location_exists:
        raise ResourceNotFoundError
    return present_location_offer_page(page)


@listings_router.get(
    "/listings",
    operation_id="listViewportListings",
    summary="List paginated offer cards for the current viewport",
    responses={
        422: {
            "model": ProblemResponse,
            "description": "The filters or cursor are invalid.",
        },
    },
)
async def list_viewport_listings(
    request: Request,
    response: Response,
    query: Annotated[ViewportListingQueryParams, Query()],
) -> ViewportListingPageResponse:
    """Return newest-first filter-matching listings with parent locations."""
    response.headers["Cache-Control"] = "public, max-age=30"
    try:
        page = await request.app.state.browse_viewport_listings(
            filters=query.to_filters(),
            cursor=query.cursor,
            limit=query.limit,
        )
    except CursorError as error:
        raise QueryValidationError(str(error)) from error
    return present_viewport_listing_page(page)


@listings_router.get(
    "/listings/uncertain",
    operation_id="listUnmappedListings",
    summary="Discover uncertain locations outside map results",
    responses={
        422: {"model": ProblemResponse, "description": "The filters or cursor are invalid."}
    },
)
async def list_unmapped_listings(
    request: Request, response: Response, query: Annotated[UnmappedListingQueryParams, Query()]
) -> UnmappedListingPageResponse:
    """Apply non-spatial offer/district filters and return separately scoped totals."""
    response.headers["Cache-Control"] = "public, max-age=30"
    try:
        page = await request.app.state.browse_unmapped_listings(
            filters=query.to_filters(), cursor=query.cursor, limit=query.limit
        )
    except CursorError as error:
        raise QueryValidationError(str(error)) from error
    return present_unmapped_listing_page(page)


@offers_router.get(
    "/{offer_id}",
    operation_id="getOfferDetail",
    summary="Get one public offer detail",
    responses={
        404: {
            "model": NotFoundProblemResponse,
            "description": "The offer is absent or not public.",
        },
    },
)
async def get_offer_detail(
    offer_id: UUID,
    request: Request,
    response: Response,
) -> OfferDetailResponse:
    """Return dated fields, masked text, media, confidence, and verified source action."""
    response.headers["Cache-Control"] = "public, max-age=30"
    detail = await request.app.state.get_offer_detail(offer_id)
    if detail is None:
        raise ResourceNotFoundError
    return present_offer_detail(detail)
