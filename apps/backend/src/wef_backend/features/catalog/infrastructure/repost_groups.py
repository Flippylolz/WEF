"""Verify isolated repost groups without changing offers or their source links."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Uuid, text

if TYPE_CHECKING:
    from sqlalchemy.sql.selectable import CTE

# Check isolation before applying any caller's filters. Normalization only
# broadens the conflict check. A collision or a change to whitespace can veto
# a match, never create one. Sort only small keys in the cardinality window.
_GROUPS = r"""
WITH live AS MATERIALIZED (
    SELECT os.offer_id, os.source_message_id, s.source_channel_id, s.current_revision_id
    FROM offer_sources os
    JOIN source_messages s ON s.id = os.source_message_id
        AND s.current_revision_id = os.source_message_revision_id
    JOIN offers o ON o.id = os.offer_id
    WHERE os.relationship = 'primary' AND s.deleted_at IS NULL
        AND o.visibility IN ('visible', 'needs_review')
),
repeated AS (
    SELECT live.*, count(*) OVER (PARTITION BY hashtextextended(
        lower(replace(replace(replace(replace(replace(replace(replace(replace(
            r.text_original, ' ', ''), E'\n', ''), E'\r', ''), E'\t', ''), E'\f', ''),
            E'\013', ''), E'\u00a0', ''), E'\u202f', '')), 0
    )) AS expected
    FROM live JOIN source_message_revisions r ON r.id = live.current_revision_id
),
candidates AS MATERIALIZED (
    SELECT r.*
    FROM repeated r
    WHERE r.expected > 1
        AND NOT EXISTS (
            SELECT 1 FROM offer_sources other
            WHERE other.offer_id = r.offer_id AND (
                other.source_message_id <> r.source_message_id OR other.relationship <> 'primary'
            )
        )
        AND NOT EXISTS (
            SELECT 1 FROM offer_sources other
            WHERE other.source_message_id = r.source_message_id AND other.offer_id <> r.offer_id
        )
        AND NOT EXISTS (
            SELECT 1 FROM offer_field_origins f WHERE f.offer_id = r.offer_id
                AND f.origin = 'ai' AND f.state IN ('active', 'conflicting')
        )
),
matching_terms AS MATERIALIZED (
    SELECT array_agg(o.id ORDER BY o.id) AS members
    FROM candidates c
    JOIN source_message_revisions r ON r.id = c.current_revision_id
    JOIN offers o ON o.id = c.offer_id
    JOIN locations l ON l.id = o.location_id
    WHERE r.text_original ~ '[^[:space:]]'
        AND o.visibility = 'visible' AND o.content_type = 'unit'
        AND o.price_min_minor = o.price_max_minor AND o.currency IS NOT NULL
        AND o.area_min_sqm = o.area_max_sqm AND o.rooms_min = o.rooms_max
        AND l.review_status = 'accepted' AND NOT l.out_of_scope
        AND l.point IS NOT NULL AND l.precision IN ('building', 'street')
    GROUP BY c.expected, c.source_channel_id, r.text_original, o.location_id,
        o.market_type, o.property_type, o.price_min_minor, o.currency,
        o.area_min_sqm, o.rooms_min, o.floor_label, o.delivery_label,
        o.parking_price_min_minor, o.parking_price_max_minor, o.parking_included_in_price,
        o.storage_price_min_minor, o.storage_price_max_minor, o.storage_included_in_price
    HAVING count(*) = c.expected
),
-- Look up encrypted contact keys and gallery evidence only for matched units.
verified AS MATERIALIZED (
    SELECT m.members, gallery.originals
    FROM matching_terms m CROSS JOIN LATERAL unnest(m.members) AS item(id)
    CROSS JOIN LATERAL (
        SELECT array_agg((c.kind, c.fingerprint_hmac, c.is_revealable)
            ORDER BY c.kind, c.fingerprint_hmac) AS contact_set
        FROM contact_points c WHERE c.offer_id = item.id
        HAVING bool_and(c.fingerprint_hmac <> '')
    ) contacts
    CROSS JOIN LATERAL (
        SELECT array_agg(DISTINCT a.stored_object_id ORDER BY a.stored_object_id) AS originals
        FROM offer_media om LEFT JOIN media_assets a ON a.id = om.media_asset_id
        WHERE om.offer_id = item.id
        HAVING bool_or(a.media_type = 'image') AND count(*) = count(a.stored_object_id)
    ) gallery
    GROUP BY m.members, contacts.contact_set, gallery.originals
    HAVING count(*) = cardinality(m.members)
),
-- Expand only the verified galleries for an equality join on originals.
-- An offer still owns its photos after a non-listing source edit leaves its
-- primary link on an older revision. Check every non-hidden gallery.
group_objects AS (
    SELECT members, unnest(originals) AS original_id FROM verified
),
conflicts AS MATERIALIZED (
    SELECT g.members[1] AS group_id
    FROM group_objects g JOIN media_assets a ON a.stored_object_id = g.original_id
    JOIN offer_media om ON om.media_asset_id = a.id
    JOIN offers o ON o.id = om.offer_id
    WHERE o.visibility IN ('visible', 'needs_review') AND om.offer_id <> ALL(g.members)
)
SELECT unnest(v.members) AS offer_id, v.members[1] AS group_id FROM verified v
WHERE NOT EXISTS (SELECT 1 FROM conflicts WHERE conflicts.group_id = v.members[1])
"""


def repost_groups() -> CTE:
    """Return one UUID pair per verified member, keyed by the smallest member ID."""
    return text(_GROUPS).columns(offer_id=Uuid(), group_id=Uuid()).cte("repost_groups")
