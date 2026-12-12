"""Verify the read-only, evidence-based repost relation against disposable PostGIS."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from geoalchemy2.elements import WKTElement
from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from tests.test_persistence_integration import TEST_DATABASE_URL, _prepare
from wef_backend.database import create_database_resources
from wef_backend.features.admin.infrastructure.ai_enrichment_models import (
    OfferAiEnrichmentBatchRow,
    OfferAiEnrichmentItemRow,
    OfferAiFieldEventRow,
    OfferFieldOriginRow,
)
from wef_backend.features.catalog.infrastructure.models import LocationRow, OfferRow
from wef_backend.features.catalog.infrastructure.repost_groups import repost_groups
from wef_backend.features.contacts.infrastructure.models import ContactPointRow
from wef_backend.features.identity.infrastructure.models import UserRow
from wef_backend.features.identity.infrastructure.view_history_models import ViewedOfferRow
from wef_backend.features.ingestion.infrastructure.models import (
    MediaAssetRow,
    OfferMediaRow,
    OfferSourceRow,
    SourceChannelRow,
    SourceMessageRevisionRow,
    SourceMessageRow,
    StoredMediaObjectRow,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

REPOST_CHANNEL = uuid4()
_PHOTO = uuid4()
_PUBLISHED = datetime(2026, 8, 1, tzinfo=UTC)


async def _add_photo(
    session: AsyncSession,
    offer_id: UUID,
    message_id: UUID,
    original_id: UUID,
    *,
    position: int,
) -> None:
    await session.execute(
        pg_insert(StoredMediaObjectRow)
        .values(
            id=original_id,
            storage_backend="local",
            storage_class="restricted_original",
            storage_key=original_id.hex,
            checksum_sha256=original_id.hex * 2,
            mime_type="image/jpeg",
            byte_size=100,
        )
        .on_conflict_do_nothing(index_elements=["id"]),
    )
    asset_id = uuid4()
    await session.execute(
        insert(MediaAssetRow).values(
            id=asset_id,
            source_message_id=message_id,
            source_ordinal=position,
            source_descriptor_json={},
            stored_object_id=original_id,
            stored_object_storage_class="restricted_original",
            media_type="image",
            mime_type="image/jpeg",
            byte_size=100,
        ),
    )
    await session.execute(
        insert(OfferMediaRow).values(
            offer_id=offer_id,
            media_asset_id=asset_id,
            position=position,
            association_rule="same_message",
            association_confidence=1,
        ),
    )


async def add_repost(
    session: AsyncSession,
    *,
    published_at: datetime,
    location_id: UUID,
    visibility: str = "visible",
    relationship: str = "primary",
    original: str = "Post",
    channel_id: UUID = REPOST_CHANNEL,
    price: int = 10_000_000,
    photo_id: UUID = _PHOTO,
) -> UUID:
    """Create one independent synthetic publication with a keyed contact and photo."""
    offer_id, message_id, revision_id = uuid4(), uuid4(), uuid4()
    await session.flush()
    await session.execute(
        pg_insert(SourceChannelRow)
        .values(
            id=channel_id,
            platform="telegram",
            external_id=channel_id.hex,
            display_name="Test channel",
        )
        .on_conflict_do_nothing(index_elements=["id"]),
    )
    common = {
        "message_type": "message",
        "published_at": published_at,
        "text_original": original,
        "entities_json": [],
        "raw_payload_json": {},
        "raw_checksum": message_id.hex * 2,
    }
    await session.execute(
        insert(SourceMessageRow).values(
            id=message_id,
            source_channel_id=channel_id,
            external_message_id=message_id.int >> 65,
            current_revision_id=revision_id,
            ingested_at=published_at,
            **common,
        ),
    )
    await session.execute(
        insert(SourceMessageRevisionRow).values(
            id=revision_id,
            source_message_id=message_id,
            revision_number=1,
            captured_at=published_at,
            **common,
        ),
    )
    await session.execute(
        insert(OfferRow).values(
            id=offer_id,
            location_id=location_id,
            content_type="unit",
            market_type="secondary",
            property_type="apartment",
            visibility=visibility,
            published_at=published_at,
            latest_source_at=published_at,
            currency="PLN",
            price_min_minor=price,
            price_max_minor=price,
            area_min_sqm=45,
            area_max_sqm=45,
            rooms_min=2,
            rooms_max=2,
            source_text_excerpt="Masked",
            source_text_public_masked="Masked",
            canonical_fingerprint=offer_id.hex * 2,
            parser_version="test",
        ),
    )
    await session.execute(
        insert(OfferSourceRow).values(
            id=uuid4(),
            offer_id=offer_id,
            source_message_id=message_id,
            source_message_revision_id=revision_id,
            relationship=relationship,
            confidence=1,
            extraction_json={},
        ),
    )
    await session.execute(
        insert(ContactPointRow).values(
            id=uuid4(),
            offer_id=offer_id,
            source_message_id=message_id,
            kind="phone",
            value_ciphertext=offer_id.hex,
            masked_value="***",
            fingerprint_hmac="a" * 64,
        ),
    )
    await _add_photo(session, offer_id, message_id, photo_id, position=0)
    return offer_id


def test_relation_exposes_only_catalog_ids() -> None:
    groups = repost_groups()
    assert groups.c.keys() == ["offer_id", "group_id"]
    assert all(column.type.python_type is UUID for column in groups.c)
    assert not select(groups).compile().params


@pytest.fixture
async def postings() -> AsyncIterator[tuple[AsyncSession, UUID, UUID, UUID]]:
    """Keep all synthetic data in the test session's rolled-back transaction."""
    assert TEST_DATABASE_URL is not None
    await _prepare()
    database = create_database_resources(TEST_DATABASE_URL)
    async with database.session_factory() as session:
        location = uuid4()
        await session.execute(
            insert(LocationRow).values(
                id=location,
                display_name="Test building",
                display_address="Testowa 1",
                normalized_address="testowa 1",
                normalized_address_hash=location.hex * 2,
                point=WKTElement("POINT(21.0 52.2)", srid=4326),
                precision="street",
                confidence=1,
                review_status="accepted",
            ),
        )
        first = await add_repost(session, location_id=location, published_at=_PUBLISHED)
        later = await add_repost(
            session, location_id=location, published_at=_PUBLISHED + timedelta(days=5)
        )
        yield session, location, first, later


async def _groups(session: AsyncSession) -> dict[UUID, UUID]:
    members = (await session.execute(select(repost_groups()))).all()
    result = {row.offer_id: row.group_id for row in members}
    assert len(result) == len(members)
    return result


async def _revise_message(session: AsyncSession, message: UUID, number: int, body: str) -> UUID:
    """Advance the current revision without linking it to an offer."""
    revision = uuid4()
    await session.execute(
        insert(SourceMessageRevisionRow).values(
            id=revision,
            source_message_id=message,
            revision_number=number,
            captured_at=_PUBLISHED,
            message_type="message",
            published_at=_PUBLISHED,
            text_original=body,
            entities_json=[],
            raw_payload_json={},
            raw_checksum=revision.hex * 2,
        ),
    )
    await session.execute(
        update(SourceMessageRow)
        .where(SourceMessageRow.id == message)
        .values(current_revision_id=revision, text_original=body)
    )
    return revision


@pytest.mark.integration
@pytest.mark.skipif(TEST_DATABASE_URL is None, reason="Disposable PostGIS required")
class TestRepostEvidence:
    """Only complete and unambiguous groups survive across source revisions."""

    async def test_conflicting_terms_or_missing_evidence(
        self, postings: tuple[AsyncSession, UUID, UUID, UUID]
    ) -> None:
        session, _, first, later = postings
        expected = {offer: min(first, later) for offer in (first, later)}
        assert await _groups(session) == expected
        offer = update(OfferRow).where(OfferRow.id == first)
        contact = update(ContactPointRow).where(ContactPointRow.offer_id == first)
        message = select(OfferSourceRow.source_message_id).where(OfferSourceRow.offer_id == first)
        for change in (
            offer.values(visibility="hidden"),
            offer.values(visibility="needs_review"),
            offer.values(content_type="development"),
            offer.values(property_type="house"),
            offer.values(market_type="primary"),
            offer.values(price_min_minor=1, price_max_minor=1),
            offer.values(price_max_minor=None),
            offer.values(currency="EUR"),
            offer.values(area_max_sqm=50),
            offer.values(rooms_min=None, rooms_max=None),
            offer.values(floor_label="4"),
            offer.values(delivery_label="2028"),
            offer.values(storage_included_in_price=True),
            offer.values(parking_price_min_minor=1, parking_price_max_minor=1),
            update(LocationRow).values(precision="district"),
            update(LocationRow).values(review_status="needs_review"),
            contact.values(is_revealable=False),
            contact.values(fingerprint_hmac="b" * 64),
            contact.values(kind="telegram"),
            delete(ContactPointRow).where(ContactPointRow.offer_id == first),
            delete(OfferMediaRow).where(OfferMediaRow.offer_id == first),
            update(MediaAssetRow).values(media_type="video"),
            update(OfferSourceRow)
            .where(OfferSourceRow.offer_id == first)
            .values(relationship="possible_duplicate"),
            update(SourceMessageRow)
            .where(SourceMessageRow.id.in_(message))
            .values(deleted_at=_PUBLISHED),
        ):
            savepoint = await session.begin_nested()
            await session.execute(change)
            assert await _groups(session) == {}, str(change)
            await savepoint.rollback()
        assert await _groups(session) == expected

    async def test_no_subset_when_text_or_photo_has_another_owner(
        self, postings: tuple[AsyncSession, UUID, UUID, UUID]
    ) -> None:
        session, location, first, later = postings
        for body, photo, channel, visibility in (
            (" Post  ", uuid4(), REPOST_CHANNEL, "visible"),
            ("POST", uuid4(), REPOST_CHANNEL, "needs_review"),
            ("Other text", _PHOTO, REPOST_CHANNEL, "visible"),
            ("Other text", _PHOTO, REPOST_CHANNEL, "needs_review"),
            ("Post", _PHOTO, uuid4(), "visible"),
            ("Post", _PHOTO, REPOST_CHANNEL, "needs_review"),
        ):
            savepoint = await session.begin_nested()
            await add_repost(
                session,
                location_id=location,
                published_at=_PUBLISHED,
                original=body,
                photo_id=photo,
                channel_id=channel,
                visibility=visibility,
            )
            assert await _groups(session) == {}
            await savepoint.rollback()
        third = await add_repost(session, location_id=location, published_at=_PUBLISHED)
        ids = first, later, third
        assert await _groups(session) == dict.fromkeys(ids, min(ids))
        await session.execute(update(OfferRow).where(OfferRow.id == third).values(rooms_max=3))
        assert await _groups(session) == {}

    async def test_other_photo_owner_blocks_grouping_without_a_current_primary_link(
        self, postings: tuple[AsyncSession, UUID, UUID, UUID]
    ) -> None:
        session, location, first, later = postings
        third = await add_repost(
            session, location_id=location, published_at=_PUBLISHED, original="Other unit"
        )
        message = (
            await session.execute(
                select(OfferSourceRow.source_message_id).where(OfferSourceRow.offer_id == third)
            )
        ).scalar_one()
        await _revise_message(session, message, 2, "Announcement")
        assert await _groups(session) == {}
        owner = update(OfferRow).where(OfferRow.id == third)
        await session.execute(owner.values(visibility="needs_review"))
        assert await _groups(session) == {}
        await session.execute(owner.values(visibility="hidden"))
        assert await _groups(session) == dict.fromkeys((first, later), min(first, later))

    async def test_exact_media_sets_and_source_ownership(
        self, postings: tuple[AsyncSession, UUID, UUID, UUID]
    ) -> None:
        session, _, first, later = postings
        link = (
            await session.execute(select(OfferSourceRow).where(OfferSourceRow.offer_id == first))
        ).scalar_one()
        await _add_photo(session, first, link.source_message_id, _PHOTO, position=1)
        assert len(await _groups(session)) == 2
        savepoint = await session.begin_nested()
        await _add_photo(session, first, link.source_message_id, uuid4(), position=2)
        assert await _groups(session) == {}
        await savepoint.rollback()
        await session.execute(
            insert(OfferSourceRow).values(
                id=uuid4(),
                offer_id=later,
                source_message_id=link.source_message_id,
                source_message_revision_id=link.source_message_revision_id,
                relationship="primary",
                confidence=1,
                extraction_json={},
            )
        )
        assert await _groups(session) == {}

    async def test_only_the_current_exact_source_revision_counts(
        self, postings: tuple[AsyncSession, UUID, UUID, UUID]
    ) -> None:
        session, _, first, later = postings
        message = (
            await session.execute(
                select(OfferSourceRow.source_message_id).where(OfferSourceRow.offer_id == first)
            )
        ).scalar_one()
        for number, body in enumerate(("Post", "post", "Other"), start=2):
            revision = await _revise_message(session, message, number, body)
            assert await _groups(session) == {}
            await session.execute(
                insert(OfferSourceRow).values(
                    id=uuid4(),
                    offer_id=first,
                    source_message_id=message,
                    source_message_revision_id=revision,
                    relationship="primary",
                    confidence=1,
                    extraction_json={},
                )
            )
            expected = dict.fromkeys((first, later), min(first, later)) if body == "Post" else {}
            assert await _groups(session) == expected

    async def test_views_are_independent_but_protected_ai_values_block_grouping(
        self, postings: tuple[AsyncSession, UUID, UUID, UUID]
    ) -> None:
        session, _, first, later = postings
        account, batch, item, event = uuid4(), uuid4(), uuid4(), uuid4()
        await session.execute(
            insert(UserRow).values(
                id=account,
                username_normalized=account.hex,
                username_display="Owner",
                hashed_password="test",
                role="owner",
            )
        )
        await session.execute(
            insert(ViewedOfferRow).values(
                user_id=account,
                offer_id=first,
                first_viewed_at=_PUBLISHED,
                last_viewed_at=_PUBLISHED,
            )
        )
        expected = dict.fromkeys((first, later), min(first, later))
        assert await _groups(session) == expected
        model = {"model": "openai/gpt-oss-20b", "prompt_version": "test", "schema_version": "test"}
        await session.execute(
            insert(OfferAiEnrichmentBatchRow).values(
                id=batch,
                owner_user_id=account,
                scope_json={},
                candidate_count=1,
                state="completed",
                checkpoint_ordinal=1,
                processed_count=1,
                applied_count=1,
                skipped_count=0,
                failed_count=0,
                **model,
            )
        )
        await session.execute(
            insert(OfferAiEnrichmentItemRow).values(
                id=item,
                batch_id=batch,
                offer_id=first,
                ordinal=1,
                input_fingerprint="e" * 64,
                state="succeeded",
                attempt_count=1,
            )
        )
        await session.execute(
            insert(OfferAiFieldEventRow).values(
                id=event,
                batch_id=batch,
                batch_item_id=item,
                offer_id=first,
                field_name="rooms_min",
                outcome="applied",
                reason="test",
                actor_id=account.hex,
                **model,
            )
        )
        await session.execute(
            insert(OfferFieldOriginRow).values(
                offer_id=first,
                field_name="rooms_min",
                origin="ai",
                state="active",
                value_fingerprint="f" * 64,
                canonical_value=2,
                field_event_id=event,
            )
        )
        assert await _groups(session) == {}
        await session.execute(update(OfferFieldOriginRow).values(state="conflicting"))
        assert await _groups(session) == {}
        await session.execute(update(OfferFieldOriginRow).values(state="stale"))
        assert await _groups(session) == expected
