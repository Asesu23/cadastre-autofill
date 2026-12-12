from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

STATUS_MATCH = "Совпадает"
STATUS_DIFF = "Не совпадает"
STATUS_EMPTY = "Пусто в проекте"
STATUS_NOT_FOUND = "Не найдено в ФИАС"
STATUS_HOUSE_NOT_FOUND = "Дом не найден в ФИАС"
STATUS_AMBIGUOUS = "Неоднозначно"
STATUS_SKIPPED = "Пропущено"
STATUS_ERROR = "Ошибка запроса"

FIXABLE_STATUSES = (STATUS_DIFF, STATUS_EMPTY)


def id_key(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().strip("{}").strip().lower()


@dataclass(frozen=True)
class HouseKey:
    house: str = ""
    korpus: str = ""
    stroenie: str = ""
    litera: str = ""

    def is_empty(self) -> bool:
        return not (self.house or self.korpus or self.stroenie or self.litera)

    def label(self) -> str:
        parts = []
        if self.house:
            parts.append(f"д {self.house}")
        if self.korpus:
            parts.append(f"к {self.korpus}")
        if self.stroenie:
            parts.append(f"стр {self.stroenie}")
        if self.litera:
            parts.append(f"лит {self.litera}")
        return " ".join(parts)


@dataclass
class LocationRow:
    id: Any
    raw: dict[str, Any]

    def get(self, column: str) -> str:
        value = self.raw.get(column)
        if value is None:
            return ""
        return str(value).strip()

    @property
    def code_fias(self) -> str:
        return self.get("Code_FIAS")

    @property
    def postal_code(self) -> str:
        return self.get("Postal_Code")

    @property
    def code_oktmo(self) -> str:
        return self.get("Code_OKTMO")


@dataclass
class FlatRow:
    flat_id: int
    oks_id: int | None
    nn: int | None
    number: str
    name: str
    flat_type: Any
    cadastral_number: str
    location_id: Any
    location: LocationRow | None = None
    parent_location: LocationRow | None = None


@dataclass
class HouseQuery:
    region: str
    area_parts: list[str]
    place_names: list[str]
    street_type: str
    street_name: str
    house: HouseKey
    source_note: str = ""
    house_guid: str = ""

    def search_texts(self) -> list[str]:
        house_text = self.house.label()
        street = " ".join(p for p in (self.street_type, self.street_name) if p)
        variants = [
            [self.region, *self.area_parts, street, house_text],
            [self.region, *self.area_parts[-1:], street, house_text],
            [*self.area_parts[-1:], street, house_text],
        ]
        texts: list[str] = []
        for variant in variants:
            text = ", ".join(p for p in variant if p)
            if text and text not in texts:
                texts.append(text)
        return texts

    def street_texts(self) -> list[str]:
        street = " ".join(p for p in (self.street_type, self.street_name) if p)
        variants = [
            [self.region, *self.area_parts, street],
            [self.region, *self.area_parts[-1:], street],
        ]
        texts: list[str] = []
        for variant in variants:
            text = ", ".join(p for p in variant if p)
            if text and text not in texts:
                texts.append(text)
        return texts

    def group_key(self) -> tuple:
        return (
            self.region.lower(),
            tuple(p.lower() for p in self.area_parts),
            self.street_type.lower(),
            self.street_name.lower(),
            self.house,
            self.house_guid,
        )

    def title(self) -> str:
        parts = [self.region, *self.area_parts]
        street = " ".join(p for p in (self.street_type, self.street_name) if p)
        if street:
            parts.append(street)
        label = self.house.label()
        if label:
            parts.append(label)
        return ", ".join(p for p in parts if p)


@dataclass
class HouseInfo:
    guid: str
    full_name: str
    object_id: int | None = None
    path: str = ""
    postal_code: str = ""
    oktmo: str = ""
    provider: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class FiasFlat:
    guid: str
    number: str
    type_name: str = ""
    object_id: int | None = None
    postal_code: str = ""
    oktmo: str = ""
    full_name: str = ""
    provider: str = ""


@dataclass
class ResultRow:
    flat_id: int
    number: str
    name: str
    location_id: Any
    current_guid: str
    found_guid: str
    status: str
    current_index: str = ""
    found_index: str = ""
    current_oktmo: str = ""
    found_oktmo: str = ""
    house_address: str = ""
    source: str = ""
    note: str = ""
    applied: str = ""


@dataclass
class LocationUpdate:
    location_id: Any
    new: dict[str, str]
    old: dict[str, str]
    flat_ids: list[int] = field(default_factory=list)
