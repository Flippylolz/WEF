"""Current-revision backfill includes missed offers without changing source checkpoints."""

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text, update

from tests.test_current_offer_templates import APARTMENT, COMPACT
from tests.test_listing_extraction import _message
from tests.test_persistence_integration import TEST_DATABASE_URL, _prepare, _purge, _settings
from wef_backend import offer_backfill_command
from wef_backend.database import create_database_resources
from wef_backend.features.catalog.infrastructure.models import LocationRow, OfferRow
from wef_backend.features.ingestion.application.extraction import extract_listing
from wef_backend.features.ingestion.application.persistence import (
    PersistableMessage,
    PersistHistoricalIngestion,
    RunMetadata,
)
from wef_backend.features.ingestion.infrastructure.models import SourceMessageRow
from wef_backend.features.ingestion.infrastructure.persistence_adapter import (
    SQLAlchemyIngestionPersistence,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(TEST_DATABASE_URL is None, reason="PostGIS required"),
]


@pytest.mark.parametrize(
    "address_block",
    [
        "📍 Локализация:\nDistrict: Wola, Mirów\nStreet: Przykładowa",
        "📍\nul. Przykładowa | Wola",
        "Локалізація: ul. Przykładowa\nDistrict: Wola",
        "Apartment | ul. Przykładowa | Wola",
        "📍\u00a0Локация\nul. Przykładowa, Wola",  # noqa: RUF001
        "📍 Расположение\n• ul. Przykładowa, Wola",
    ],
)
async def test_multiline_address_recovery_relocates_only_unresolved_sentinel_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
    address_block: str,
) -> None:
    await _prepare()
    settings = _settings()
    monkeypatch.setattr(offer_backfill_command, "load_settings", lambda: settings)
    monkeypatch.setattr(offer_backfill_command, "build_contact_cipher", lambda _: None)
    database = create_database_resources(settings.database_url)
    try:
        raw = _message(f"For sale: Apartment\n{address_block}\nPrice: 800000 PLN\nArea: 45 m²")
        extraction = extract_listing(raw)
        assert extraction.listing is not None
        old = replace(extraction, listing=replace(extraction.listing, location=None, district=None))
        await PersistHistoricalIngestion(SQLAlchemyIngestionPersistence(database.session_factory))(
            channel=raw.source,
            messages=[PersistableMessage(raw, old)],
            metadata=RunMetadata(parser_version="old"),
        )
        async with database.session_factory() as session:
            offer = (await session.scalars(select(OfferRow))).one()
            offer_id, sentinel_id = offer.id, offer.location_id
            source = (await session.scalars(select(SourceMessageRow))).one()
            source_identity = (source.raw_checksum, source.current_revision_id)
        dry = await offer_backfill_command.run(
            channel=raw.source.channel_id,
            after_id=0,
            through_id=raw.external_message_id,
            limit=1,
            apply=False,
        )
        assert dry["counts"] == {"update_candidate": 1}
        for _ in range(2):
            applied = await offer_backfill_command.run(
                channel=raw.source.channel_id,
                after_id=0,
                through_id=raw.external_message_id,
                limit=1,
                apply=True,
            )
            assert applied["counts"] == {"update_candidate": 1}
            async with database.session_factory() as session:
                offer = (await session.scalars(select(OfferRow))).one()
                assert offer.id == offer_id
                assert offer.location_id != sentinel_id
                assert offer.visibility == "needs_review"
                location = await session.get(LocationRow, offer.location_id)
                assert location is not None
                assert location.display_address == "ul. Przykładowa, Wola, Warszawa"
                assert location.district == "Wola"
                assert location.review_status == "ungeocoded"
                assert location.point is None
                source = (await session.scalars(select(SourceMessageRow))).one()
                assert (source.raw_checksum, source.current_revision_id) == source_identity
                assert await session.scalar(select(func.count()).select_from(LocationRow)) == 2
                assert (
                    await session.scalar(text("SELECT count(*) FROM telegram_channel_progress"))
                    == 0
                )
    finally:
        await database.engine.dispose()
        await _purge()


@pytest.mark.parametrize(
    ("source", "price", "area"),
    [(APARTMENT, 81200000, "38.6"), (COMPACT, 82000000, "96.5")],
)
async def test_dry_run_apply_and_resume_preserve_identity_visibility_and_live_cursor(
    monkeypatch: pytest.MonkeyPatch,
    source: str,
    price: int,
    area: str,
) -> None:
    await _prepare()
    settings = _settings()
    monkeypatch.setattr(offer_backfill_command, "load_settings", lambda: settings)
    monkeypatch.setattr(offer_backfill_command, "build_contact_cipher", lambda _: None)
    database = create_database_resources(settings.database_url)
    try:
        raw = _message(source)
        extraction = extract_listing(raw)
        missed = replace(
            extraction,
            listing=None,
            decision=replace(
                extraction.decision, is_candidate=False, score=0, signals=(), content_type=None
            ),
        )
        await PersistHistoricalIngestion(SQLAlchemyIngestionPersistence(database.session_factory))(
            channel=raw.source,
            messages=[PersistableMessage(raw, missed)],
            metadata=RunMetadata(parser_version="old"),
        )
        dry = await offer_backfill_command.run(
            channel=raw.source.channel_id,
            after_id=0,
            through_id=raw.external_message_id,
            limit=1,
            apply=False,
        )
        assert dry["counts"] == {"create_candidate": 1}
        async with database.session_factory() as session:
            assert await session.scalar(select(func.count()).select_from(OfferRow)) == 0
            before = (
                await session.execute(
                    text("SELECT raw_checksum,current_revision_id FROM source_messages")
                )
            ).all()
        applied = await offer_backfill_command.run(
            channel=raw.source.channel_id,
            after_id=0,
            through_id=raw.external_message_id,
            limit=1,
            apply=True,
        )
        assert applied["counts"] == {"create_candidate": 1}
        assert applied["next_after_id"] == raw.external_message_id
        async with database.session_factory() as session, session.begin():
            offer = (await session.scalars(select(OfferRow))).one()
            offer_id = offer.id
            assert offer.visibility == "needs_review"
            assert offer.area_min_sqm == offer.area_max_sqm == Decimal(area)
            protected_location_id = offer.location_id
            await session.execute(
                text(
                    "UPDATE locations SET display_name='Unknown location', "
                    "normalized_address_hash=:hash, "
                    "point=ST_SetSRID(ST_MakePoint(21.01,52.23),4326)"
                ),
                {"hash": "0" * 64},
            )
            await session.execute(
                update(OfferRow).values(
                    visibility="hidden", parser_version="old", area_min_sqm=None, area_max_sqm=None
                )
            )
        replay = await offer_backfill_command.run(
            channel=raw.source.channel_id,
            after_id=0,
            through_id=raw.external_message_id,
            limit=1,
            apply=True,
        )
        assert replay["counts"] == {"update_candidate": 1}
        async with database.session_factory() as session:
            offer = (await session.scalars(select(OfferRow))).one()
            assert offer.id == offer_id
            assert offer.visibility == "hidden"
            assert offer.location_id == protected_location_id
            assert offer.area_min_sqm == offer.area_max_sqm == Decimal(area)
            assert await session.scalar(select(func.count()).select_from(LocationRow)) == 1
            assert offer.price_min_minor == price
            after = (
                await session.execute(
                    text("SELECT raw_checksum,current_revision_id FROM source_messages")
                )
            ).all()
            assert before == after
            assert await session.scalar(text("SELECT count(*) FROM source_message_revisions")) == 1
            assert await session.scalar(text("SELECT count(*) FROM telegram_channel_progress")) == 0
        async with database.session_factory() as session, session.begin():
            await session.execute(update(SourceMessageRow).values(deleted_at=func.now()))
        exhausted = await offer_backfill_command.run(
            channel=raw.source.channel_id,
            after_id=0,
            through_id=raw.external_message_id,
            limit=1,
            apply=False,
        )
        assert exhausted["scanned"] == 0
        assert exhausted["exhausted"] is True
    finally:
        await database.engine.dispose()
        await _purge()
