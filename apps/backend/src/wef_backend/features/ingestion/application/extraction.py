"""Deterministic E2 listing-candidate detection and typed extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from wef_backend.features.catalog.domain import ContentType, MarketType, PropertyType
from wef_backend.features.ingestion.application.extraction_inventory import extract_inventory
from wef_backend.features.ingestion.application.extraction_numbers import (
    _FLAGS,
    _MAX_ROOM_COUNT,
    _NUMBER,
    _NUMBER_BODY,
    _NUMBER_PATTERN,
    _ROOM_SLUG,
    _ROOM_TAG_PATTERN,
    _decimal_range,
    _is_room_tag_list,
    _parsed_money,
    _room_range,
    _room_tag_range,
)
from wef_backend.features.ingestion.domain import (
    CandidateDecision,
    CandidateReason,
    CandidateSignal,
    Confidence,
    ContactKind,
    ContactSpan,
    DecimalRange,
    ExtractedValue,
    ExtractionResult,
    ExtractionWarning,
    ExtractionWarningCode,
    IntegerRange,
    LinkKind,
    LinkSpan,
    ListingCandidate,
    MoneyRange,
    RawMessage,
    RuleProvenance,
    SourceSpan,
)
from wef_backend.features.ingestion.domain.geocoding import (
    canonical_warsaw_district,
    looks_like_warsaw_address,
    warsaw_district_in,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

from wef_backend.features.ingestion.domain.nearby_locality import nearby_locality

PARSER_VERSION = "e2-v21"
CANDIDATE_THRESHOLD = 5

_VALUE_SUFFIX = r"[ \t]*(?:[:|][ \t]*|[\u2013\u2014-][ \t]+)(?P<value>\S[^\r\n]*)"
_LOCATION_LABEL = r"(?:lokalizacja|location|adres|локал[иі]зац[иі][яиії]|адреса?)"
_ROOM_HYPHEN_PATTERN = re.compile(
    r"\b(?P<rooms>\d+)\s*-\s*(?:комнат(?:ная|ные)|кімнат(?:на|ні))\b",
    _FLAGS,
)
_ROOM_SUMMARY_PATTERN = re.compile(
    r"(?m)\|[ \t]*(?P<rooms>\d+)[ \t]+комнат(?:\u0430|ы)?(?=[ \t]*(?:\||$))",
    _FLAGS,
)
_INCLUDED_PATTERN = re.compile(
    r"\b(?:included|w cenie|wliczon[eya]?|включен[аоы]?|"
    r"входит в (?:стоимость|цену)|входить \u0443 вартість)\b",
    _FLAGS,
)
_GOOGLE_MAPS_PATTERN = re.compile(
    r"https?://(?:maps\.app\.goo\.gl|goo\.gl/maps|(?:www\.)?google\.[^/\s]+/maps)"
    r"[^\s<>()]*",
    _FLAGS,
)
_PHONE_PATTERN = re.compile(r"(?<!\w)\+\d(?:[\d ()-]{7,}\d)(?!\w)")
_TELEGRAM_PATTERN = re.compile(r"(?<!\w)@[A-Za-z][A-Za-z0-9_]{4,}")


@dataclass(frozen=True, slots=True)
class _CandidateRule:
    reason: CandidateReason
    weight: int
    content_type: ContentType | None
    pattern: re.Pattern[str]


_CANDIDATE_RULES = (
    _CandidateRule(
        CandidateReason.DEVELOPMENT_HEADER,
        5,
        ContentType.DEVELOPMENT,
        re.compile(
            r"(?:\b(?:inwestycj[ae]|development|новостройк[аи]|инвестици[яи])\b"
            r"|квартиры\s+от\s+застройщика\b"
            r"|(?:rynek|рынок)\s+(?:pierwotny|первичн\w+))",
            _FLAGS,
        ),
    ),
    _CandidateRule(
        CandidateReason.PURCHASE_HEADER,
        5,
        ContentType.UNIT,
        re.compile(
            r"(?:^|\n)\s*(?:[\U0001F3D9\U0001F3E0\U0001F3E1]\ufe0f?\s*)?"
            r"(?:(?:покупка|продажа|купівля|kupno|for sale)\s*[|:\u2013\u2014-]"
            r"|sprzedam\s+(?:mieszkanie|apartament|dom)\b"
            r"|дом[ \t]+на[ \t]+продажу(?=[ \t]*(?:\||$)))",
            _FLAGS,
        ),
    ),
    _CandidateRule(
        CandidateReason.UNIT_MARKER,
        3,
        ContentType.UNIT,
        re.compile(r"\b(?:mieszkanie|apartament|квартир[аы]|апартамент[ыа]?)\b", _FLAGS),
    ),
    _CandidateRule(
        CandidateReason.LOCATION_MARKER,
        2,
        None,
        re.compile(rf"\b{_LOCATION_LABEL}\b", _FLAGS),
    ),
    _CandidateRule(
        CandidateReason.PRICE_MARKER,
        2,
        None,
        re.compile(r"\b(?:cena|price|цен[аы]|стоимость|ціна|вартість)\b", _FLAGS),
    ),
    _CandidateRule(
        CandidateReason.AREA_MARKER,
        2,
        None,
        re.compile(r"(?:\b(?:powierzchnia|area|площадь)\b|[mм][²2])", _FLAGS),
    ),
    _CandidateRule(
        CandidateReason.ROOM_MARKER,
        1,
        None,
        re.compile(
            rf"(?:#\s*\d+\s*[_ -]?\s*(?:pokoje?|rooms?|{_ROOM_SLUG})(?!\w)"
            r"|\b\d+\s*-\s*(?:комнат(?:ная|ные)|кімнат(?:на|ні))\b"
            r"|\b(?:pokoje?|rooms?|комнат[аы]?|pok\.)\s*"
            r"(?:[:|]|\u2013|\u2014|-))",
            _FLAGS,
        ),
    ),
    _CandidateRule(
        CandidateReason.GOOGLE_MAPS_LINK,
        1,
        None,
        _GOOGLE_MAPS_PATTERN,
    ),
)

_MARKET_PATTERN = re.compile(
    rf"(?:rynek|market|рынок|ринок){_VALUE_SUFFIX}",
    _FLAGS,
)
# Implicit PRIMARY signals: developer/new-build keywords without an explicit label.
_PRIMARY_IMPLICIT_PATTERN = re.compile(
    r"\b(?:"
    r"новостройк[аи]|новобудов[аи]|нов[аи]?\s+будов[аи]?"  # RU/UA new-build nouns
    r"|від\s+забудовник[аи]"  # UA "from developer"
    r"|від\s+завод[аи]?"  # UA "from factory" (rare)
    r"|deweloper\w*|inwestycj[ae]|budow[a-z]*\s+nowych"  # PL developer terms
    r"|от\s+застройщик[аи]|застройщик\w*"  # RU "from developer"
    r"|первичн\w+|первинн\w+"  # RU/UA "primary" standalone
    r"|pierwot\w+"  # PL "primary" standalone
    r"|nowe\s+budownictwo|nowe\s+mieszkan\w+"  # PL new construction
    r")\b",
    _FLAGS,
)
# Implicit SECONDARY signals: resale / pre-owned keywords without an explicit label.
_SECONDARY_IMPLICIT_PATTERN = re.compile(
    r"\b(?:"
    r"вторичн\w+|вторинн\w+"  # RU/UA "secondary"
    r"|від\s+власник[аи]|от\s+собственник[аи]"  # UA/RU "from owner"
    r"|od\s+w[łl]a[śs]ciciela"  # PL "from owner"
    r"|rynek\s+wtórny|wtórn\w+"  # PL secondary market
    r"|resale|после\s+(?:\w+\s+){0,2}ремонт\w*|після\s+(?:\w+\s+){0,2}ремонт\w*"
    r"|kapitaln\w+\s+remont|капитальн\w+\s+ремонт"  # major renovation (resale)
    r"|генеральн\w+\s+ремонт|комплексн\w+\s+ремонт"
    r"|вже\s+(?:заселен|обжит)|уже\s+(?:заселен|обжит)"  # UA/RU "already occupied"
    r")\b",
    _FLAGS,
)
_PROPERTY_TYPE_LABEL_PATTERN = re.compile(
    rf"(?:typ nieruchomo[śs]ci|property type|rodzaj nieruchomo[śs]ci|"
    rf"тип недвижимости|тип нерухомості){_VALUE_SUFFIX}",
    _FLAGS,
)
_SEMI_DETACHED_PATTERN = re.compile(
    r"\b(?:bli[źz]niak\w*|semi[\s-]?detached|twin\s+house|близнец\w*|близнюк\w*)\b",
    _FLAGS,
)
_APARTMENT_PATTERN = re.compile(
    r"\b(?:mieszkan\w*|apartament\w*|квартир\w*|апартамент\w*|"
    r"apartment|flat|studio\s+apartment|studio\s+flat)\b",
    _FLAGS,
)
_HOUSE_PATTERN = re.compile(
    r"\b(?:dom\s+(?:jednorodzinny|wolnostoj\w*)|jednorodzinny|detached\s+house|"
    r"standalone\s+house|частн\w+\s+дом|dom\s+particulier|will[ae]|villa|"
    r"дім\w*|особняк\w*|"
    r"дом\s+(?:\u0441\s+садом|под\s+\w+)|"
    r"\d+[\s-]*комнатн\w*\s+дом|"
    r"(?:сімейн\w*|приватн\w*)\s+будинок|"
    r"будинок\s+(?:на\s+продаж\w*|\u0437\s+садом))\b",
    _FLAGS,
)
_HOUSE_SALE_PATTERN = re.compile(r"\bдом\s+на\s+продаж\w*\b", _FLAGS)  # noqa: RUF001
_LOCATION_PATTERN = re.compile(
    rf"(?:{_LOCATION_LABEL}"
    r"[ \t]*(?:[:|][ \t]*|[\u2013\u2014-][ \t]+)"
    r"|(?:^|\n)[ \t]*(?:\U0001F4CD\ufe0f?[ \t]*)?"
    rf"{_LOCATION_LABEL}[ \t]*:[ \t]*\r?\n"
    r"[ \t]*(?=(?:ul(?:ica)?\.?|al(?:eja|eje)?\.?|ул(?:ица)?\.?|вул(?:иця)?\.?|street)"
    r"[ \t]+)"
    r"|(?:^|\n)[ \t]*(?=(?:улица|ulica|street)[ \t]*:[ \t]*\S))"
    r"(?P<value>\S[^\r\n]*)",
    _FLAGS,
)
_PIN_SPACE = r"[ \t\u00a0\u202f\u200b\ufeff]*"
_NAME_WORD = r"[A-ZĄĆĘŁŃÓŚŹŻ][A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż-]+"
_LOCALITY_STREET = (
    rf"{_NAME_WORD}(?: {_NAME_WORD})?,[ \t]+(?:ul|al|ул)\.[ \t]+"
    rf"{_NAME_WORD}(?: {_NAME_WORD}){{0,3}}(?:[ \t]+\d{{1,4}}[a-zA-Z]?)?"
)
_STREET_START = r"(?:ul(?:ica)?|al(?:eja|eje)?|ул(?:ица)?|вул(?:иця)?)\.?[^\S\r\n]+"
_PIN_HEADER = rf"(?:локац[иі]я|расположение){_PIN_SPACE}(?::{_PIN_SPACE})?"
_LOCATION_TEMPLATE_LINE_PATTERN = re.compile(
    rf"(?m)^[ \t]*(?:(?P<pin>\U0001F4CD)\ufe0f?{_PIN_SPACE}"
    rf"(?:{_PIN_HEADER}\r?\n{_PIN_SPACE}(?:[•*-][ \t]+)?"
    rf"(?={_STREET_START}|(?-i:{_LOCALITY_STREET}))"
    rf"|\r?\n(?!{_PIN_SPACE}📍){_PIN_SPACE})?"
    r"|[^\r\n|]*\b(?:квартир[аы]|апартамент[ыа]?|дом|будинок|"
    r"mieszkanie|apartament|dom|apartment|flat|house)\b[^\r\n|]*\|[ \t]*)"
    r"(?P<value>[^\r\n]+)",
    _FLAGS,
)
_LOCALITY_PIN = re.compile(rf"(?m)^[ \t]*📍\ufe0f?{_PIN_SPACE}{_LOCALITY_STREET}[ \t]*\r?$")
_COMPACT_ROOMS = re.compile(
    r"(?<![\w.,\u2013\u2014-])(?P<rooms>[1-9]|1\d|20)[ -]комнат[аы]?\b", _FLAGS
)
_STANDALONE_TOTAL = re.compile(
    r"(?m)^[^\w\r\n]*(?:цена|стоимость|ціна|вартість|price|cena)[ \t]*:[ \t]*"
    r"(?!0)(?:\d{6,7}|(?:\d[ \u00a0])?\d{3}[ \u00a0]\d{3})[ \t]*(?:zł|PLN)[ \t]*\r?$",
    _FLAGS,
)
_NON_SALE = re.compile(
    r"\b(?:аренд\w*|оренд\w*|wynaj\w*|najem|rent(?:al)?|usługi|ремонт квартир|послуги|"
    r"advertising services|parking na sprzedaż|sprzedaż garażu)\b",
    _FLAGS,
)
_PIN_FIELD_EMOJI_FLOOR = 0x1F000
_TEMPLATE_ADDRESS_START = re.compile(
    rf"^(?:{_STREET_START}|(?:Warszawa|Warsaw|Варшава)\b)",
    _FLAGS,
)
_DISTRICT_PATTERN = re.compile(
    rf"(?:dzielnica|district|район){_VALUE_SUFFIX}",
    _FLAGS,
)
_DEVELOPMENT_PATTERN = re.compile(
    rf"(?:inwestycja|development(?: name)?|название проекта|жилой комплекс|жк){_VALUE_SUFFIX}",
    _FLAGS,
)
_APARTMENT_PRICE_PATTERN = re.compile(
    rf"(?:cena(?: mieszkania)?|apartment price|price|"
    rf"цена(?: квартиры| апартамента| дома)?|стоимость(?: квартиры)?|"
    rf"(?m:^[ \t]*(?:[•*][ \t]*)?квартира)|"
    rf"ціна(?: квартири)?|вартість(?: квартири)?)"
    rf"{_VALUE_SUFFIX}",
    _FLAGS,
)
# The newly calibrated garage form is a complete labeled scalar quote. Do not
# interpret rental prose, availability, or a garage mention as a purchase price.
_GARAGE_PRICE_LABEL = (
    rf"(?m:^[ \t]*(?:[•*][ \t]*)?гараж"
    rf"(?=[ \t]*[:|\u2013\u2014-][ \t]*{_NUMBER}"
    rf"[ \t]*(?:PLN|zł|EUR|€|USD|GBP)[ \t]*$))"
)
_PARKING_PATTERN = re.compile(
    rf"(?:parking(?: price)?|паркинг|паркінг|паркоместо|miejsce postojowe|{_GARAGE_PRICE_LABEL})"
    rf"{_VALUE_SUFFIX}",
    _FLAGS,
)
_STORAGE_PATTERN = re.compile(
    rf"(?:storage(?: price)?|комора|кладов(?:ая|ка)(?:[ \t]+{_NUMBER_BODY}[ \t]*[mм][²2])?"
    rf"|kom[oó]rka lokatorska){_VALUE_SUFFIX}",
    _FLAGS,
)
_AREA_PATTERN = re.compile(rf"(?:powierzchnia|area|площа(?:дь)?){_VALUE_SUFFIX}", _FLAGS)
_AREA_UNIT = r"(?:[mм][²2]|кв\.?[ \t]*м)(?!\w)"
_AREA_EMOJI_PATTERN = re.compile(
    rf"\U0001F4D0\ufe0f?\s*(?P<value>{_NUMBER_BODY})\s*{_AREA_UNIT}",
    _FLAGS,
)
_ROOMS_PATTERN = re.compile(
    rf"(?:pokoje?|rooms?|комнат[аы]?|кімнат(?:на|ні|и|\u0430)?){_VALUE_SUFFIX}",
    _FLAGS,
)
_FLOOR_PATTERN = re.compile(rf"(?:pi[eę]tro|floor|этаж){_VALUE_SUFFIX}", _FLAGS)
_DELIVERY_PATTERN = re.compile(
    rf"(?:oddanie|delivery|completion|сдача|готовность){_VALUE_SUFFIX}",
    _FLAGS,
)


def _compact_listing_pin(text: str) -> re.Match[str] | None:
    """Count a locality pin only in a complete measured, priced room listing."""
    pin = _LOCALITY_PIN.search(text)
    if (
        pin
        and _AREA_EMOJI_PATTERN.search(text)
        and _COMPACT_ROOMS.search(text)
        and _STANDALONE_TOTAL.search(text)
        and not _NON_SALE.search(text)
    ):
        return pin
    return None


def detect_candidate(
    message: RawMessage,
) -> CandidateDecision:
    """Score one unchanged raw message against stable candidate evidence."""
    signals: list[CandidateSignal] = []
    if message.message_type == "message":
        for rule in _CANDIDATE_RULES:
            match = rule.pattern.search(message.text)
            if match is None and rule.reason is CandidateReason.LOCATION_MARKER:
                match = _compact_listing_pin(message.text)
            if match is not None:
                span = SourceSpan(*match.span())
                signals.append(
                    CandidateSignal(
                        reason=rule.reason,
                        weight=rule.weight,
                        provenance=_provenance(
                            f"candidate.{rule.reason.value}",
                            PARSER_VERSION,
                            Confidence.HIGH
                            if rule.weight >= CANDIDATE_THRESHOLD
                            else Confidence.MEDIUM,
                            span,
                        ),
                    )
                )
    score = sum(signal.weight for signal in signals)
    is_candidate = score >= CANDIDATE_THRESHOLD
    return CandidateDecision(
        parser_version=PARSER_VERSION,
        is_candidate=is_candidate,
        score=score,
        threshold=CANDIDATE_THRESHOLD,
        content_type=_decision_content_type(signals) if is_candidate else None,
        signals=tuple(signals),
    )


def extract_listing(
    message: RawMessage,
) -> ExtractionResult:
    """Detect and extract one listing without mutating its raw evidence."""
    decision = detect_candidate(message)
    if not decision.is_candidate:
        return ExtractionResult(decision=decision, listing=None)

    warnings: list[ExtractionWarning] = []
    content_type = _content_value(decision, warnings)
    market_type = _market_type(message.text, PARSER_VERSION, warnings, content_type)
    property_type = _property_type(message.text, PARSER_VERSION, warnings)
    location = _location_field(message.text, PARSER_VERSION, warnings)
    district = _district_field(message.text, PARSER_VERSION, warnings)
    development_name = _string_field(
        message.text,
        _DEVELOPMENT_PATTERN,
        "development_name",
        PARSER_VERSION,
        warnings,
    )
    apartment_price = _money_field(
        message.text,
        _APARTMENT_PRICE_PATTERN,
        "apartment_price",
        PARSER_VERSION,
        warnings,
    )
    parking_price, parking_included = _addon_fields(
        message.text,
        _PARKING_PATTERN,
        "parking",
        PARSER_VERSION,
        warnings,
    )
    storage_price, storage_included = _addon_fields(
        message.text,
        _STORAGE_PATTERN,
        "storage",
        PARSER_VERSION,
        warnings,
    )
    area = _area_field(message.text, PARSER_VERSION, warnings)
    rooms = _rooms_field(
        message.text,
        PARSER_VERSION,
        warnings,
    )
    if (
        content_type is not None
        and content_type.value is ContentType.DEVELOPMENT
        and not any(
            p.search(message.text)
            for p in (_APARTMENT_PRICE_PATTERN, _AREA_PATTERN, _ROOMS_PATTERN)
        )
        and (inventory := extract_inventory(message.text)) is not None
    ):
        provenance = _provenance(
            "extract.development_inventory", PARSER_VERSION, Confidence.MEDIUM, inventory.span
        )
        apartment_price = ExtractedValue(value=inventory.price, provenance=provenance)
        area = ExtractedValue(value=inventory.area, provenance=provenance)
        rooms = ExtractedValue(value=inventory.rooms, provenance=provenance)
    floor = _string_field(message.text, _FLOOR_PATTERN, "floor", PARSER_VERSION, warnings)
    delivery = _string_field(
        message.text,
        _DELIVERY_PATTERN,
        "delivery",
        PARSER_VERSION,
        warnings,
    )
    listing = ListingCandidate(
        source_message_id=message.external_message_id,
        source_checksum=message.checksum,
        parser_version=PARSER_VERSION,
        content_type=content_type,
        market_type=market_type,
        property_type=property_type,
        location=location,
        district=district,
        development_name=development_name,
        apartment_price=apartment_price,
        parking_price=parking_price,
        storage_price=storage_price,
        parking_included_in_price=parking_included,
        storage_included_in_price=storage_included,
        area_sqm=area,
        rooms=rooms,
        floor=floor,
        delivery=delivery,
        map_links=_map_links(message.text, PARSER_VERSION),
        contacts=_contacts(message.text, PARSER_VERSION),
    )
    return ExtractionResult(decision=decision, listing=listing, warnings=tuple(warnings))


def _decision_content_type(signals: Sequence[CandidateSignal]) -> ContentType | None:
    strong_types = {
        rule.content_type
        for rule in _CANDIDATE_RULES
        if rule.weight >= CANDIDATE_THRESHOLD
        and rule.content_type is not None
        and any(signal.reason is rule.reason for signal in signals)
    }
    if len(strong_types) == 1:
        return next(iter(strong_types))
    if len(strong_types) > 1:
        return None
    if any(signal.reason is CandidateReason.UNIT_MARKER for signal in signals):
        return ContentType.UNIT
    return None


def _content_value(
    decision: CandidateDecision,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[ContentType] | None:
    if decision.content_type is None:
        content_signals = tuple(
            signal
            for signal in decision.signals
            if signal.reason
            in {
                CandidateReason.DEVELOPMENT_HEADER,
                CandidateReason.PURCHASE_HEADER,
                CandidateReason.UNIT_MARKER,
            }
        )
        if len(content_signals) > 1:
            warnings.append(
                ExtractionWarning(
                    code=ExtractionWarningCode.CONFLICTING_CONTENT_TYPE,
                    field_name="content_type",
                    spans=tuple(signal.provenance.spans[0] for signal in content_signals),
                )
            )
        return None
    preferred_reason = (
        CandidateReason.DEVELOPMENT_HEADER
        if decision.content_type is ContentType.DEVELOPMENT
        else CandidateReason.PURCHASE_HEADER
    )
    signal = next(
        (item for item in decision.signals if item.reason is preferred_reason),
        None,
    )
    if signal is None:
        signal = next(
            item for item in decision.signals if item.reason is CandidateReason.UNIT_MARKER
        )
    return ExtractedValue(value=decision.content_type, provenance=signal.provenance)


def _market_type(
    text: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
    content_type: ExtractedValue[ContentType] | None = None,
) -> ExtractedValue[MarketType] | None:
    # 1. Explicit label ("rynek: pierwotny", "рынок — вторичный", …) — highest priority.
    explicit = _mapped_string_field(
        text,
        _MARKET_PATTERN,
        "market_type",
        parser_version,
        warnings,
        _parse_market_type,
    )
    if explicit is not None and explicit.value is not MarketType.UNKNOWN:
        return explicit

    # 2. Implicit PRIMARY keywords in the body text.
    primary_match = _PRIMARY_IMPLICIT_PATTERN.search(text)
    if primary_match is not None:
        span = SourceSpan(primary_match.start(), primary_match.end())
        return ExtractedValue(
            value=MarketType.PRIMARY,
            provenance=_provenance(
                "extract.market_type.implicit_primary",
                parser_version,
                Confidence.MEDIUM,
                span,
            ),
        )

    # 3. Implicit SECONDARY keywords in the body text.
    secondary_match = _SECONDARY_IMPLICIT_PATTERN.search(text)
    if secondary_match is not None:
        span = SourceSpan(secondary_match.start(), secondary_match.end())
        return ExtractedValue(
            value=MarketType.SECONDARY,
            provenance=_provenance(
                "extract.market_type.implicit_secondary",
                parser_version,
                Confidence.MEDIUM,
                span,
            ),
        )

    # 4. content_type = DEVELOPMENT strongly implies PRIMARY market.
    # Provenance re-uses the content_type evidence span.
    if (
        content_type is not None
        and content_type.value is ContentType.DEVELOPMENT
        and content_type.provenance.spans
    ):
        return ExtractedValue(
            value=MarketType.PRIMARY,
            provenance=_provenance(
                "extract.market_type.inferred_from_development",
                parser_version,
                Confidence.MEDIUM,
                content_type.provenance.spans[0],
            ),
        )

    return explicit  # None or UNKNOWN from explicit match


def _property_type(
    text: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[PropertyType] | None:
    """Classify property kind from explicit multilingual source phrases."""
    labeled = _property_type_labeled_field(text, parser_version, warnings)
    if labeled is not None:
        return labeled

    categories: dict[PropertyType, SourceSpan] = {}
    for pattern, ptype in (
        (_SEMI_DETACHED_PATTERN, PropertyType.SEMI_DETACHED),
        (_APARTMENT_PATTERN, PropertyType.APARTMENT),
        (_HOUSE_PATTERN, PropertyType.HOUSE),
    ):
        match = pattern.search(text)
        if match is not None and ptype not in categories:
            categories[ptype] = SourceSpan(*match.span())

    # A generic house-sale heading is compatible with a specific semi-detached
    # description. Explicit detached-house evidence still conflicts above.
    generic_house = _HOUSE_SALE_PATTERN.search(text)
    if generic_house is not None and PropertyType.SEMI_DETACHED not in categories:
        categories.setdefault(PropertyType.HOUSE, SourceSpan(*generic_house.span()))

    if len(categories) > 1:
        warnings.append(
            ExtractionWarning(
                code=ExtractionWarningCode.CONFLICTING_VALUES,
                field_name="property_type",
                spans=tuple(categories.values()),
            ),
        )
        return None
    if not categories:
        return None
    selected = next(iter(categories))
    span = categories[selected]
    return ExtractedValue(
        value=selected,
        provenance=_provenance(
            "extract.property_type",
            parser_version,
            Confidence.HIGH,
            span,
        ),
    )


def _property_type_labeled_field(
    text: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[PropertyType] | None:
    """Read one labeled property-type line when present."""
    parsed: list[tuple[PropertyType, SourceSpan]] = []
    for match in _PROPERTY_TYPE_LABEL_PATTERN.finditer(text):
        mapped = _parse_property_type_label(_trimmed_value(text, match))
        if mapped is not None:
            parsed.append((mapped, _trimmed_span(text, match)))
    if not parsed:
        return None
    if len({value for value, _ in parsed}) > 1:
        warnings.append(
            ExtractionWarning(
                code=ExtractionWarningCode.CONFLICTING_VALUES,
                field_name="property_type",
                spans=tuple(span for _, span in parsed),
            ),
        )
        return None
    value, span = parsed[0]
    return ExtractedValue(
        value=value,
        provenance=_provenance(
            "extract.property_type",
            parser_version,
            Confidence.HIGH,
            span,
        ),
    )


def _parse_property_type_label(value: str) -> PropertyType | None:
    folded = value.casefold()
    if any(token in folded for token in ("bli", "semi", "twin", "близ")):
        return PropertyType.SEMI_DETACHED
    if any(token in folded for token in ("mieszkan", "apart", "flat", "studio", "кварт", "апарт")):
        return PropertyType.APARTMENT
    if any(
        token in folded for token in ("dom", "house", "villa", "willa", "дом", "дім", "особняк")
    ):
        return PropertyType.HOUSE
    return None


def _location_field(
    text: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[str] | None:
    """Read labeled addresses and bounded multiline blocks before pin lines."""
    if _LOCATION_PATTERN.search(text) is not None:
        return _string_field(text, _LOCATION_PATTERN, "location", parser_version, warnings)
    pin = _template_line_field(
        text,
        "location",
        parser_version,
        warnings,
        lambda value: value if looks_like_warsaw_address(value) or nearby_locality(value) else None,
    )
    if pin is not None or any(warning.field_name == "location" for warning in warnings):
        return pin
    return _district_labeled_field(text, parser_version, warnings)


def _district_field(
    text: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[str] | None:
    """Prefer labeled district lines over an exact pin-line district segment."""
    if _DISTRICT_PATTERN.search(text) is not None:
        return _district_labeled_field(text, parser_version, warnings)
    return _template_line_field(
        text,
        "district",
        parser_version,
        warnings,
        warsaw_district_in,
    )


def _district_labeled_field(
    text: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[str] | None:
    """Store only reviewed canonical district names from labeled lines."""
    parsed: list[tuple[str, SourceSpan]] = []
    for match in _DISTRICT_PATTERN.finditer(text):
        for segment in re.split(r"[,|]", _trimmed_value(text, match)):
            canonical = canonical_warsaw_district(segment)
            if canonical is not None:
                parsed.append((canonical, _trimmed_span(text, match)))
    if not parsed:
        return None
    if len({value for value, _ in parsed}) > 1:
        warnings.append(
            ExtractionWarning(
                code=ExtractionWarningCode.CONFLICTING_VALUES,
                field_name="district",
                spans=tuple(span for _, span in parsed),
            ),
        )
        return None
    value, span = parsed[0]
    return ExtractedValue(
        value=value,
        provenance=_provenance(
            "extract.district",
            parser_version,
            Confidence.HIGH,
            span,
        ),
    )


def _template_line_field[T](
    text: str,
    field_name: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
    read_value: Callable[[str], T | None],
) -> ExtractedValue[T] | None:
    """Read bounded pin or listing-summary lines without scanning descriptive prose."""
    parsed: list[tuple[T, SourceSpan, str]] = []
    for match in _LOCATION_TEMPLATE_LINE_PATTERN.finditer(text):
        bounded = _pin_line_value(text, match)
        if bounded is None:
            continue
        value, span = bounded
        if match["pin"] and not (
            _TEMPLATE_ADDRESS_START.match(value)
            or warsaw_district_in(value.split("|")[0].split(",")[0])
            or nearby_locality(value)
            or re.fullmatch(_LOCALITY_STREET, value)
        ):
            continue
        mapped = read_value(value)
        if mapped is not None:
            parsed.append((mapped, span, "pin" if match["pin"] else "summary"))
    if pins := [item for item in parsed if item[2] == "pin"]:
        parsed = pins
    if not parsed:
        return None
    if len({item for item, _, _ in parsed}) > 1:
        warnings.append(
            ExtractionWarning(
                code=ExtractionWarningCode.CONFLICTING_VALUES,
                field_name=field_name,
                spans=tuple(span for _, span, _ in parsed),
            ),
        )
        return None
    selected, selected_span, rule = parsed[0]
    return ExtractedValue(
        value=selected,
        provenance=_provenance(
            f"extract.{field_name}_{rule}",
            parser_version,
            Confidence.MEDIUM,
            selected_span,
        ),
    )


def _pin_line_value(text: str, match: re.Match[str]) -> tuple[str, SourceSpan] | None:
    start, end = match.span("value")
    end = min(
        (index for index in range(start, end) if ord(text[index]) >= _PIN_FIELD_EMOJI_FLOOR),
        default=end,
    )
    while start < end and text[start].isspace():
        start += 1
    while end > start and (text[end - 1].isspace() or text[end - 1] in ",|"):
        end -= 1
    if start == end:
        return None
    if end - start > 1 and text[end - 1] == "." and text[end - 2].isdigit():
        end -= 1
    return text[start:end], SourceSpan(start, end)


def _parse_market_type(value: str) -> MarketType:
    folded = value.casefold()
    if any(token in folded for token in ("pierwot", "primary", "первич", "первин")):
        return MarketType.PRIMARY
    if any(token in folded for token in ("wtór", "wtor", "secondary", "вторич", "вторин")):
        return MarketType.SECONDARY
    return MarketType.UNKNOWN


def _string_field(
    text: str,
    pattern: re.Pattern[str],
    field_name: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[str] | None:
    return _mapped_string_field(
        text,
        pattern,
        field_name,
        parser_version,
        warnings,
        lambda value: value,
    )


def _mapped_string_field[T](  # noqa: PLR0913, PLR0917
    text: str,
    pattern: re.Pattern[str],
    field_name: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
    mapper: Callable[[str], T],
) -> ExtractedValue[T] | None:
    matches = tuple(pattern.finditer(text))
    values = tuple((_trimmed_value(text, match), match) for match in matches)
    values = tuple((value, match) for value, match in values if value)
    if not values:
        return None
    mapped = tuple((mapper(value), match) for value, match in values)
    if len({value for value, _ in mapped}) > 1:
        warnings.append(_conflict_warning(field_name, text, matches))
        return None
    value, match = mapped[0]
    span = _trimmed_span(text, match)
    return ExtractedValue(
        value=value,
        provenance=_provenance(
            f"extract.{field_name}",
            parser_version,
            Confidence.HIGH,
            span,
        ),
    )


def _money_field(
    text: str,
    pattern: re.Pattern[str],
    field_name: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[MoneyRange] | None:
    matches = tuple(pattern.finditer(text))
    parsed: list[tuple[MoneyRange, re.Match[str]]] = []
    invalid = False
    for match in matches:
        prefix = re.split(r"[\n;+|]", text[: match.start()])[-1]
        if field_name == "apartment_price" and re.search(
            r"(?:parking|storage|паркинг|паркінг|кладов\w*|kom[oó]rka)\s*$",
            prefix,
            _FLAGS,
        ):
            continue
        value = _trimmed_value(text, match)
        money = _parsed_money(value)
        if money is None:
            if _NUMBER_PATTERN.search(value):
                warnings.append(_invalid_range_warning(field_name, text, match))
                invalid = True
            continue
        if money.is_lower_bound and field_name != "apartment_price":
            warnings.append(_invalid_range_warning(field_name, text, match))
            invalid = True
            continue
        if money.currency is None:
            warnings.append(
                ExtractionWarning(
                    code=ExtractionWarningCode.UNKNOWN_CURRENCY,
                    field_name=field_name,
                    spans=(_trimmed_span(text, match),),
                )
            )
        parsed.append((money, match))
    if invalid:
        return None
    return _unique_parsed_value(text, parsed, field_name, parser_version, warnings)


def _addon_fields(
    text: str,
    pattern: re.Pattern[str],
    field_name: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> tuple[ExtractedValue[MoneyRange] | None, ExtractedValue[bool] | None]:
    matches = tuple(pattern.finditer(text))
    if any(
        re.search(
            r"(?:not\s+included|nie\s+wliczon\w*|не\s+включен\w*|не\s+входит)",
            _trimmed_value(text, match),
            _FLAGS,
        )
        for match in matches
    ):
        warnings.append(_conflict_warning(f"{field_name}_price", text, matches))
        return None, None
    included_matches = tuple(
        match for match in matches if _INCLUDED_PATTERN.search(_trimmed_value(text, match))
    )
    if included_matches:
        if len(matches) > len(included_matches) or any(
            _NUMBER_PATTERN.search(_trimmed_value(text, match)) for match in included_matches
        ):
            warnings.append(_conflict_warning(f"{field_name}_price", text, matches))
            return None, None
        match = included_matches[0]
        span = _trimmed_span(text, match)
        return (
            None,
            ExtractedValue(
                value=True,
                provenance=_provenance(
                    f"extract.{field_name}_included",
                    parser_version,
                    Confidence.HIGH,
                    span,
                ),
            ),
        )
    return (
        _money_field(text, pattern, f"{field_name}_price", parser_version, warnings),
        None,
    )


def _area_range(value: str) -> DecimalRange | None:
    # Separate units only in the parse copy. Spans still refer to the unchanged label.
    return _decimal_range(re.sub(rf"(?<=\d)(?={_AREA_UNIT})", " ", value, flags=_FLAGS))


def _area_field(
    text: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[DecimalRange] | None:
    """Prefer labeled area lines; fall back to the 📐 measurement template."""
    labeled = _range_field(
        text,
        _AREA_PATTERN,
        "area_sqm",
        parser_version,
        warnings,
        _area_range,
    )
    if labeled is not None:
        return labeled
    return _range_field(
        text,
        _AREA_EMOJI_PATTERN,
        "area_sqm",
        parser_version,
        warnings,
        _decimal_range,
    )


def _range_field[T](  # noqa: PLR0913, PLR0917
    text: str,
    pattern: re.Pattern[str],
    field_name: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
    parser: Callable[[str], T | None],
) -> ExtractedValue[T] | None:
    matches = tuple(pattern.finditer(text))
    parsed: list[tuple[T, re.Match[str]]] = []
    for match in matches:
        value = parser(_trimmed_value(text, match))
        if value is None:
            if _NUMBER_PATTERN.search(_trimmed_value(text, match)):
                warnings.append(_invalid_range_warning(field_name, text, match))
            continue
        parsed.append((value, match))
    return _unique_parsed_value(text, parsed, field_name, parser_version, warnings)


def _append_hyphenated_room_tags(
    matches: tuple[re.Match[str], ...],
    *,
    warnings: list[ExtractionWarning],
) -> list[tuple[IntegerRange, SourceSpan]]:
    """Parse N-комнатная room labels into bounded integer ranges."""
    parsed: list[tuple[IntegerRange, SourceSpan]] = []
    for match in matches:
        room = int(match.group("rooms"))
        span = SourceSpan(*match.span())
        if not 0 < room <= _MAX_ROOM_COUNT:
            warnings.append(
                ExtractionWarning(
                    code=ExtractionWarningCode.INVALID_RANGE,
                    field_name="rooms",
                    spans=(span,),
                )
            )
            continue
        parsed.append((IntegerRange(lower=room, upper=room), span))
    return parsed


def _room_summaries(text: str) -> tuple[re.Match[str], ...]:
    matches = tuple(_ROOM_SUMMARY_PATTERN.finditer(text))
    if matches or not _compact_listing_pin(text):
        return matches
    return tuple(_COMPACT_ROOMS.finditer(text))


def _rooms_field(
    text: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[IntegerRange] | None:
    labeled_matches = tuple(_ROOMS_PATTERN.finditer(text))
    tag_matches = tuple(_ROOM_TAG_PATTERN.finditer(text))
    hyphen_matches = tuple(_ROOM_HYPHEN_PATTERN.finditer(text))
    parsed: list[tuple[IntegerRange, SourceSpan]] = []
    for match in labeled_matches:
        if re.search(r"\d[ \t]+$", text[: match.start()]):
            # In '| 4 комнаты | Warsaw', the following segment is not a room value.
            continue
        value = _trimmed_value(text, match)
        if _is_room_tag_list(value):
            continue
        room_range = _room_range(_ROOM_TAG_PATTERN.sub("", value).strip(" \t,;|"))
        if room_range is None:
            warnings.append(_invalid_range_warning("rooms", text, match))
            continue
        parsed.append((room_range, _trimmed_span(text, match)))

    # Summary counts are a single stated total, not a list of room-tag options.
    # Keep them separate so disagreements with tags/labels remain conflicts.
    parsed.extend(_append_hyphenated_room_tags(_room_summaries(text), warnings=warnings))

    valid_tag_ranges: list[tuple[IntegerRange, SourceSpan]] = []
    for match in tag_matches:
        room_range = _room_tag_range(match.group())
        span = SourceSpan(*match.span())
        if room_range is None:
            warnings.append(
                ExtractionWarning(
                    code=ExtractionWarningCode.INVALID_RANGE,
                    field_name="rooms",
                    spans=(span,),
                )
            )
            continue
        valid_tag_ranges.append((room_range, span))
    valid_tag_ranges.extend(
        _append_hyphenated_room_tags(hyphen_matches, warnings=warnings),
    )
    if valid_tag_ranges:
        parsed.append(
            (
                IntegerRange(
                    lower=min(value.lower for value, _ in valid_tag_ranges),
                    upper=max(value.upper for value, _ in valid_tag_ranges),
                ),
                valid_tag_ranges[0][1],
            )
        )

    if not parsed:
        return None
    distinct = {value for value, _ in parsed}
    spans = tuple(
        dict.fromkeys(
            (
                *(span for _, span in parsed),
                *(span for _, span in valid_tag_ranges),
            )
        )
    )
    if len(distinct) > 1:
        warnings.append(
            ExtractionWarning(
                code=ExtractionWarningCode.CONFLICTING_VALUES,
                field_name="rooms",
                spans=spans,
            )
        )
        return None
    selected_range = parsed[0][0]
    return ExtractedValue(
        value=selected_range,
        provenance=_provenance(
            "extract.rooms",
            parser_version,
            Confidence.HIGH,
            *spans,
        ),
    )


def _unique_parsed_value[T](
    text: str,
    parsed: Sequence[tuple[T, re.Match[str]]],
    field_name: str,
    parser_version: str,
    warnings: list[ExtractionWarning],
) -> ExtractedValue[T] | None:
    if not parsed:
        return None
    if len({value for value, _ in parsed}) > 1:
        warnings.append(_conflict_warning(field_name, text, tuple(match for _, match in parsed)))
        return None
    value, match = parsed[0]
    return ExtractedValue(
        value=value,
        provenance=_provenance(
            f"extract.{field_name}",
            parser_version,
            Confidence.HIGH,
            _trimmed_span(text, match),
        ),
    )


def _map_links(text: str, parser_version: str) -> tuple[LinkSpan, ...]:
    links: list[LinkSpan] = []
    for match in _GOOGLE_MAPS_PATTERN.finditer(text):
        span = SourceSpan(*match.span())
        links.append(
            LinkSpan(
                kind=LinkKind.GOOGLE_MAPS,
                url=match.group(),
                span=span,
                provenance=_provenance(
                    "extract.google_maps_link",
                    parser_version,
                    Confidence.HIGH,
                    span,
                ),
            )
        )
    return tuple(links)


def _contacts(text: str, parser_version: str) -> tuple[ContactSpan, ...]:
    contacts: list[ContactSpan] = []
    for kind, pattern in (
        (ContactKind.PHONE, _PHONE_PATTERN),
        (ContactKind.TELEGRAM, _TELEGRAM_PATTERN),
    ):
        for match in pattern.finditer(text):
            span = SourceSpan(*match.span())
            contacts.append(
                ContactSpan(
                    kind=kind,
                    value=match.group(),
                    span=span,
                    provenance=_provenance(
                        f"extract.contact.{kind.value}",
                        parser_version,
                        Confidence.HIGH,
                        span,
                    ),
                )
            )
    return tuple(sorted(contacts, key=lambda item: item.span))


_REMAINING_DIGIT_RUN = re.compile(r"\d(?:[\s-]?\d){8,}")


def extract_contact_spans(text: str) -> tuple[ContactSpan, ...]:
    """Return parser-owned contact spans for one source description."""
    return _contacts(text, PARSER_VERSION)


def source_text_contains_unmasked_contacts(text: str) -> bool:
    """Return True when phone/handle-like material remains after masking."""
    if _PHONE_PATTERN.search(text) is not None or _TELEGRAM_PATTERN.search(text) is not None:
        return True
    return _REMAINING_DIGIT_RUN.search(text) is not None


def _trimmed_value(text: str, match: re.Match[str]) -> str:
    return _trimmed_span(text, match).extract(text)


def _trimmed_span(text: str, match: re.Match[str]) -> SourceSpan:
    start, end = match.span("value")
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return SourceSpan(start, end)


def _provenance(
    rule_id: str,
    rule_version: str,
    confidence: Confidence,
    *spans: SourceSpan,
) -> RuleProvenance:
    return RuleProvenance(
        rule_id=rule_id,
        rule_version=rule_version,
        confidence=confidence,
        spans=tuple(spans),
    )


def _conflict_warning(
    field_name: str,
    text: str,
    matches: Sequence[re.Match[str]],
) -> ExtractionWarning:
    return ExtractionWarning(
        code=ExtractionWarningCode.CONFLICTING_VALUES,
        field_name=field_name,
        spans=tuple(_trimmed_span(text, match) for match in matches),
    )


def _invalid_range_warning(
    field_name: str,
    text: str,
    match: re.Match[str],
) -> ExtractionWarning:
    return ExtractionWarning(
        code=ExtractionWarningCode.INVALID_RANGE,
        field_name=field_name,
        spans=(_trimmed_span(text, match),),
    )


def extract_source_property_type(text: str) -> ExtractedValue[PropertyType] | None:
    """Expose deterministic property evidence for guarded AI listing creation."""
    warnings: list[ExtractionWarning] = []
    result = _property_type(text, PARSER_VERSION, warnings)
    return None if warnings else result
