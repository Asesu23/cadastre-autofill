from __future__ import annotations

import re
from typing import Iterable

from .models import FiasFlat, HouseKey

_LOOKALIKES = str.maketrans(
    {
        "a": "а",
        "b": "в",
        "c": "с",
        "e": "е",
        "h": "н",
        "k": "к",
        "m": "м",
        "o": "о",
        "p": "р",
        "t": "т",
        "x": "х",
        "y": "у",
    }
)

_FLAT_WORDS = (
    "квартира",
    "кв",
    "помещение",
    "помещ",
    "пом",
    "комната",
    "комн",
    "ком",
    "офис",
    "оф",
    "нежилое",
    "машино-место",
    "машиноместо",
    "мм",
)
_FLAT_WORDS_RE = re.compile(
    r"(?<![а-я])(?:" + "|".join(_FLAT_WORDS) + r")(?![а-я])\.?",
)

_KIND_PATTERNS = (
    ("кв", re.compile(r"(?<![а-я])(?:квартира|кв)(?![а-я])")),
    ("ком", re.compile(r"(?<![а-я])(?:комната|комн|ком)(?![а-я])")),
    ("оф", re.compile(r"(?<![а-я])(?:офис|оф)(?![а-я])")),
    ("мм", re.compile(r"(?<![а-я])(?:машино-?место|мм)(?![а-я])")),
    ("пом", re.compile(r"(?<![а-я])(?:помещение|помещ|пом|нежилое)(?![а-я])")),
)


def prepare_text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip().lower().replace("ё", "е")
    return text


def normalize_flat_number(raw: object) -> str:
    text = prepare_text(raw)
    if not text:
        return ""
    text = text.translate(_LOOKALIKES)
    text = text.replace("№", " ").replace("#", " ")
    text = _FLAT_WORDS_RE.sub(" ", text)
    text = re.sub(r"[\s.,;:]+", "", text)
    text = re.sub(r"(?<=\d)-(?=[а-я])", "", text)
    text = re.sub(r"^0+(?=\d)", "", text)
    return text


def detect_kind(*texts: object) -> str | None:
    for raw in texts:
        text = prepare_text(raw).translate(_LOOKALIKES)
        if not text:
            continue
        for kind, pattern in _KIND_PATTERNS:
            if pattern.search(text):
                return kind
    return None


def normalize_guid(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip().strip("{}").strip().lower()


def core_name(value: object) -> str:
    return re.sub(r"[^0-9a-zа-я]", "", prepare_text(value).translate(_LOOKALIKES))


_FLAT_SEGMENT_RE = re.compile(
    r"^(?:кв|квартира|пом|помещ|помещение|комн|комната|ком|оф|офис|мм|машино-?место)(?![а-я])",
)
_HOUSE_SEGMENT_RE = re.compile(
    r"^(?:дом|двлд|влд|вл|владение|домовладение|д|корпус|корп|к|строение|стр|с|"
    r"сооружение|соор|литера|литер|лит)(?![а-я])",
)

_HOUSE_RE = re.compile(
    r"(?<![а-я0-9])(?:домовладение|двлд|владение|влд|вл|дом|д)(?:\.\s*|\s+|(?=\d))([0-9][0-9а-я/\-]*)"
)
_KORPUS_RE = re.compile(
    r"(?<![а-я0-9])(?:корпус|корп|к)(?:\.\s*|\s+|(?=\d))([0-9а-я][0-9а-я/\-]*)"
)
_STROENIE_RE = re.compile(
    r"(?<![а-я0-9])(?:сооружение|соор|строение|стр|с)(?:\.\s*|\s+|(?=\d))([0-9а-я][0-9а-я/\-]*)"
)
_LITERA_RE = re.compile(
    r"(?<![а-я0-9])(?:литера|литер|лит)(?:\.\s*|\s+|(?=\d))([0-9а-я][0-9а-я/\-]*)"
)


def _clean_value(value: str) -> str:
    return re.sub(r"[\s.,;]+", "", value.translate(_LOOKALIKES)).strip("-")


def house_key_from_text(text: object) -> HouseKey:
    full = prepare_text(text)
    if not full:
        return HouseKey()
    segments = [s.strip() for s in full.split(",") if s.strip()]
    if not segments:
        return HouseKey()
    if _FLAT_SEGMENT_RE.match(segments[-1]):
        return HouseKey()
    tail: list[str] = []
    for segment in reversed(segments):
        if _HOUSE_SEGMENT_RE.match(segment):
            tail.append(segment)
        else:
            break
    if not tail:
        return HouseKey()
    tail.reverse()
    joined = " ".join(tail)
    return _parse_tail(joined)


def _parse_tail(joined: str) -> HouseKey:
    house = _HOUSE_RE.search(joined)
    korpus = _KORPUS_RE.search(joined)
    stroenie = _STROENIE_RE.search(joined)
    litera = _LITERA_RE.search(joined)
    return HouseKey(
        house=_clean_value(house.group(1)) if house else "",
        korpus=_clean_value(korpus.group(1)) if korpus else "",
        stroenie=_clean_value(stroenie.group(1)) if stroenie else "",
        litera=_clean_value(litera.group(1)) if litera else "",
    )


_LEVEL_TYPE_MAP = (
    ("house", ("домовладение", "владение", "дом", "двлд", "влд", "вл", "д")),
    ("korpus", ("корпус", "корп", "к")),
    ("stroenie", ("сооружение", "строение", "соор", "стр", "с")),
    ("litera", ("литера", "литер", "лит")),
)


def _level_slot(type_text: str) -> str | None:
    text = re.sub(r"[\s.]+", "", prepare_text(type_text))
    if not text:
        return None
    for slot, names in _LEVEL_TYPE_MAP:
        if text in names:
            return slot
    for slot, names in _LEVEL_TYPE_MAP:
        for name in names:
            if len(name) > 2 and text.startswith(name):
                return slot
    return None


def house_key_from_levels(levels: Iterable[tuple[str, str]]) -> HouseKey:
    values: dict[str, str] = {}
    positional = ("house", "korpus", "stroenie")
    for index, (type_text, value) in enumerate(levels):
        cleaned = _clean_value(prepare_text(value))
        if not cleaned:
            continue
        slot = _level_slot(type_text)
        if slot is None:
            slot = positional[index] if index < len(positional) else None
        if slot and slot not in values:
            values[slot] = cleaned
    return HouseKey(
        house=values.get("house", ""),
        korpus=values.get("korpus", ""),
        stroenie=values.get("stroenie", ""),
        litera=values.get("litera", ""),
    )


def house_keys_equal(left: HouseKey, right: HouseKey) -> bool:
    return (
        left.house == right.house
        and left.korpus == right.korpus
        and left.stroenie == right.stroenie
        and left.litera == right.litera
    )


def flat_number_from_item(name: object, full_name: object = "") -> str:
    direct = normalize_flat_number(name)
    if direct:
        return direct
    segments = [s for s in prepare_text(full_name).split(",") if s.strip()]
    if segments:
        return normalize_flat_number(segments[-1])
    return ""


def index_flats(flats: Iterable[FiasFlat]) -> dict[str, list[FiasFlat]]:
    index: dict[str, list[FiasFlat]] = {}
    for flat in flats:
        key = normalize_flat_number(flat.number)
        if not key:
            continue
        bucket = index.setdefault(key, [])
        if all(existing.guid != flat.guid for existing in bucket):
            bucket.append(flat)
    return index


def match_flat(
    number_norm: str,
    kind: str | None,
    index: dict[str, list[FiasFlat]],
) -> tuple[FiasFlat | None, str]:
    candidates = index.get(number_norm, [])
    if not candidates:
        return None, "none"
    if len(candidates) == 1:
        return candidates[0], "ok"
    if kind:
        narrowed = [c for c in candidates if detect_kind(c.type_name) == kind]
        if len(narrowed) == 1:
            return narrowed[0], "ok"
    return None, "ambiguous"
