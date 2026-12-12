"""Background recurring geocoding for live-ingested pending locations."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: TC002

from wef_backend.features.catalog.infrastructure.promote_public_catalog_adapter import (
    SQLAlchemyPromotePublicCatalogAdapter,
)
from wef_backend.features.ingestion.application.complete_import import (
    PIPELINE_VERSION,
    DurableBudgetedGeocoder,
    ProviderBatchLimitError,
    ProviderDailyBudgetError,
    ProviderPauseError,
)
from wef_backend.features.ingestion.application.location_revalidation import (
    LimitedGeocoder,
    RevalidateLocations,
)
from wef_backend.features.ingestion.application.recurring_geocode import (
    RecurringDeferAction,
    classify_recurring_budget_error,
)
from wef_backend.features.ingestion.application.telegram_live import source_identity_from_channel
from wef_backend.features.ingestion.domain.geocoding import GeocodeProvider
from wef_backend.features.ingestion.domain.telegram_worker_ops import safe_error_category
from wef_backend.features.ingestion.infrastructure import HostedGeocoder, HTTPXJSONTransport
from wef_backend.features.ingestion.infrastructure.complete_import_repository import (
    SQLAlchemyCompleteImportRepository,
)
from wef_backend.features.ingestion.infrastructure.geocoder_adapters import ProviderPolicy
from wef_backend.features.ingestion.infrastructure.location_validation_store import (
    SQLAlchemyLocationValidationStore,
)
from wef_backend.location_resolution import build_location_resolver
from wef_backend.settings import Settings  # noqa: TC001

if TYPE_CHECKING:
    from uuid import UUID

    from wef_backend.features.ingestion.domain.telegram_channel import TelegramChannelIdentity

logger = structlog.get_logger("wef.recurring_geocode")

_TRANSIENT_DEFER = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class RecurringGeocodeCycleResult:
    """Redacted outcome for one background geocode cycle."""

    processed: int
    pending: int
    skipped: bool
    defer_action: RecurringDeferAction | None
    locations_accepted: int = 0
    offers_promoted: int = 0


@dataclass(slots=True)
class RecurringGeocodeWorker:
    """Resolve pending live locations under the recurring Geoapify budget."""

    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    channel: TelegramChannelIdentity
    _defer_until: datetime | None = None
    _next_location_id: UUID | None = None

    async def process_once(self) -> RecurringGeocodeCycleResult:
        """Geocode up to one batch of pending locations, deferring on budget errors."""
        api_key = self.settings.geoapify_api_key
        if api_key is None or not api_key.get_secret_value():
            return RecurringGeocodeCycleResult(
                processed=0,
                pending=0,
                skipped=True,
                defer_action=None,
            )

        repository = SQLAlchemyCompleteImportRepository(self.session_factory)
        channel_id = await repository.resolve_source_channel_id(
            source_identity_from_channel(self.channel),
        )
        if channel_id is None:
            return RecurringGeocodeCycleResult(
                processed=0,
                pending=0,
                skipped=True,
                defer_action=None,
            )

        pending = await repository.pending_locations()
        cycle_cap = min(self.settings.telegram_recurring_geocode_batch_size, 25)
        start = next(
            (i for i, item in enumerate(pending) if item.location_id == self._next_location_id),
            0,
        )
        batch = pending[start : start + cycle_cap]
        repair_share = (
            (cycle_cap // 2 if batch else cycle_cap)
            if self.settings.geocode_revalidation_enabled
            else 0
        )
        processed = 0
        defer_action: RecurringDeferAction | None = None
        try:
            if batch or self.settings.geocode_revalidation_enabled:
                budgeted = await self._budgeted_geocoder(repository, channel_id, cycle_cap)
                resolver = build_location_resolver(
                    self.session_factory,
                    LimitedGeocoder(budgeted, cycle_cap - repair_share),
                    self.settings,
                )
                for index, item in enumerate(batch, start=start):
                    # Remember the successor before lookup. A persistent failure must
                    # leave the item pending without blocking every later location.
                    self._next_location_id = (
                        pending[index + 1].location_id if index + 1 < len(pending) else None
                    )
                    try:
                        await resolver(
                            source_query=item.address,
                            district=item.district,
                            location_id=item.location_id,
                        )
                        processed += 1
                    except ProviderBatchLimitError:
                        continue  # Municipal cache/geometry may still resolve later items.
                    except (ProviderDailyBudgetError, ProviderPauseError) as error:
                        defer_action = classify_recurring_budget_error(error)
                        self._apply_defer(defer_action, now=datetime.now(UTC))
                        # The durable hosted/AI budget still defers its own requests;
                        # it must not stop unrelated municipal matches.
                if self.settings.geocode_revalidation_enabled:
                    await self._run_revalidation(budgeted, repair_share)
        finally:
            # A provider outage must not withhold offers whose pins are already accepted.
            locations_accepted, offers_promoted = await self._refresh_live_catalog()
        if processed:
            logger.info(
                "recurring_geocode_cycle",
                processed=processed,
                pending=max(len(pending) - processed, 0),
            )

        return RecurringGeocodeCycleResult(
            processed=processed,
            pending=len(pending) - processed,
            skipped=False,
            defer_action=defer_action,
            locations_accepted=locations_accepted,
            offers_promoted=offers_promoted,
        )

    async def _run_revalidation(self, budgeted: DurableBudgetedGeocoder, repair_share: int) -> None:
        """Observe or apply persisted repair work inside its shared request allowance."""
        stats = await RevalidateLocations(
            SQLAlchemyLocationValidationStore(self.session_factory),
            build_location_resolver(
                self.session_factory, LimitedGeocoder(budgeted, repair_share), self.settings
            ),
            independent_lookups=True,
        ).run()
        if any(stats.values()):
            logger.info("location_revalidation_cycle", **stats)

    async def _budgeted_geocoder(
        self,
        repository: SQLAlchemyCompleteImportRepository,
        channel_id: UUID,
        cycle_cap: int,
    ) -> DurableBudgetedGeocoder:
        """Compose one shared durable budget for foreground and repair forms."""
        run_id = await repository.recurring_geocode_run_id(
            source_channel_id=channel_id,
            pipeline_version=PIPELINE_VERSION,
            now=datetime.now(UTC),
        )
        key = self.settings.geoapify_api_key
        return DurableBudgetedGeocoder(
            geocoder=HostedGeocoder(
                provider=GeocodeProvider.GEOAPIFY,
                transport=HTTPXJSONTransport(),
                policy=ProviderPolicy(
                    requests_per_second=self.settings.geoapify_requests_per_second,
                    quota=cycle_cap,
                    retries=0,
                    timeout_seconds=15,
                    identifying_user_agent="WEF recurring geocoder/1.0",
                ),
                api_key=key.get_secret_value() if key else None,
            ),
            budget=repository,
            run_id=run_id,
            account_identity=self.settings.geoapify_account_identity,
            daily_limit=self.settings.geoapify_daily_quota,
            minimum_interval=timedelta(
                seconds=float(Decimal(1) / self.settings.geoapify_requests_per_second)
            ),
            max_provider_requests=cycle_cap,
            clock=lambda: datetime.now(UTC),
        )

    async def _refresh_live_catalog(self) -> tuple[int, int]:
        """Publish offers only after the resolver's address-aware acceptance."""
        promoted = await SQLAlchemyPromotePublicCatalogAdapter(
            self.session_factory,
        ).promote_map_ready_offers()
        if promoted:
            logger.info(
                "recurring_catalog_refresh",
                locations_accepted=0,
                offers_promoted=promoted,
            )
        return 0, promoted

    def _apply_defer(self, action: RecurringDeferAction, *, now: datetime) -> None:
        if action is RecurringDeferAction.DEFER_UNTIL_NEXT_UTC_DAY:
            day = now.astimezone(UTC).date()
            self._defer_until = datetime.combine(
                day + timedelta(days=1),
                datetime.min.time(),
                tzinfo=UTC,
            )
        elif action is RecurringDeferAction.DEFER_TRANSIENT:
            self._defer_until = now + _TRANSIENT_DEFER


async def maintain_recurring_geocode(
    worker: RecurringGeocodeWorker,
    *,
    stop: asyncio.Event,
    interval: float,
) -> None:
    """Repeat bounded geocode cycles until the worker stops."""
    while not stop.is_set():
        with suppress(asyncio.CancelledError):
            try:
                await worker.process_once()
            except Exception as error:  # noqa: BLE001
                logger.error(  # noqa: TRY400
                    "recurring_geocode_cycle_failed",
                    category=safe_error_category(error),
                )
        await asyncio.sleep(interval)


__all__ = [
    "RecurringGeocodeCycleResult",
    "RecurringGeocodeWorker",
    "maintain_recurring_geocode",
]
