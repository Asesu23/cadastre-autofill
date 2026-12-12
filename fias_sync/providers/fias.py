from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Sequence

from ..matching import (
    core_name,
    flat_number_from_item,
    house_key_from_text,
    house_keys_equal,
    index_flats,
)
from ..models import FiasFlat, HouseInfo, HouseQuery
from .base import ProviderError
from .http import HttpClient

log = logging.getLogger("fias_sync.fias")

BASE_URL = "https://fias-public-service.nalog.ru/api/spas/v2.0"
TOKEN_URL = "https://fias.nalog.ru/Home/GetSpasSettings"
SITE_URL = "https://fias.nalog.ru/"

LEVEL_STREET = 8
LEVEL_HOUSE = 10
LEVEL_FLAT = 11
LEVEL_PARKING = 12

SUSPICIOUS_PAGE_SIZES = (50, 100, 200, 250, 500, 1000)
MAX_TARGETED_LOOKUPS = 150


@dataclass
class FiasItem:
    object_id: int | None
    guid: str
    name: str
    full_name: str
    type_name: str
    level: int | None
    path: str
    number: str = ""
    details: dict[str, Any] = field(default_factory=dict)


def _pick(data: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return None


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _last_hierarchy(data: dict[str, Any]) -> dict[str, Any]:
    hierarchy = data.get("hierarchy")
    if isinstance(hierarchy, list) and hierarchy and isinstance(hierarchy[-1], dict):
        return hierarchy[-1]
    return {}


def to_item(data: dict[str, Any]) -> FiasItem:
    last = _last_hierarchy(data)
    details = data.get("address_details")
    return FiasItem(
        object_id=_as_int(_pick(data, "object_id", "objectId", "id")),
        guid=_as_text(_pick(data, "object_guid", "objectGuid", "guid")),
        name=_as_text(_pick(data, "name") or last.get("name")),
        full_name=_as_text(_pick(data, "full_name", "fullName", "address", "text")),
        type_name=_as_text(
            _pick(data, "type", "type_name", "type_short", "typeShort")
            or last.get("type_name")
            or last.get("type_short_name")
        ),
        level=_as_int(_pick(data, "level", "object_level_id", "address_level")),
        path=_as_text(_pick(data, "path")),
        number=_as_text(last.get("number")),
        details=details if isinstance(details, dict) else {},
    )


def extract_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("addresses", "hints", "items", "result", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
        if _pick(payload, "object_id", "object_guid"):
            return [payload]
    return []


def extract_token(payload: Any) -> str | None:
    if isinstance(payload, str):
        return payload.strip() or None
    if isinstance(payload, dict):
        for key, value in payload.items():
            if "token" in key.lower() and isinstance(value, str) and value.strip():
                return value.strip()
        for value in payload.values():
            if isinstance(value, dict):
                found = extract_token(value)
                if found:
                    return found
    return None


class FiasProvider:
    name = "ФИАС"

    def __init__(
        self,
        http: HttpClient,
        address_type: int = 2,
        token: str | None = None,
        base_url: str = BASE_URL,
    ):
        self.http = http
        self.address_type = address_type
        self.name = "ФИАС (мун.)" if address_type == 2 else "ФИАС (адм.)"
        self.base_url = base_url.rstrip("/")
        self._token = token
        self._fixed_token = bool(token)

    def _load_token(self) -> str:
        if self._token:
            return self._token
        payload = self.http.json("GET", TOKEN_URL, params={"url": SITE_URL})
        token = extract_token(payload)
        if not token:
            raise ProviderError(
                "Не удалось получить токен ФИАС из ответа GetSpasSettings: "
                f"{str(payload)[:200]}"
            )
        self._token = token
        return token

    def _call(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}/{endpoint}"
        for attempt in (1, 2):
            kwargs: dict[str, Any] = {
                "headers": {
                    "accept": "application/json",
                    "Content-Type": "application/json",
                    "master-token": self._load_token(),
                }
            }
            if params:
                kwargs["params"] = params
            if body is not None:
                kwargs["json"] = body
            response = self.http.request(method, url, **kwargs)
            if response.status_code in (401, 403) and attempt == 1 and not self._fixed_token:
                self._token = None
                continue
            break
        if response.status_code >= 400:
            raise ProviderError(
                f"{endpoint}: HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{endpoint}: ответ не является JSON: {response.text[:200]}"
            ) from exc

    def _hints(self, text: str) -> list[FiasItem]:
        payload = self._call(
            "GET",
            "GetAddressHint",
            params={"search_string": text, "address_type": self.address_type},
        )
        return [to_item(d) for d in extract_items(payload)]

    def _children(
        self,
        path: str,
        level: int,
        name_part: str | None = None,
    ) -> list[FiasItem]:
        body: dict[str, Any] = {
            "path": path,
            "address_level": level,
            "address_type": self.address_type,
            "include_descendants": False,
        }
        if name_part:
            body["name_part"] = name_part
        payload = self._call("POST", "GetAddressItems", body=body)
        return [to_item(d) for d in extract_items(payload)]

    def _by_id(self, object_id: int) -> FiasItem | None:
        payload = self._call(
            "GET",
            "GetAddressItemById",
            params={"object_id": object_id, "address_type": self.address_type},
        )
        items = extract_items(payload)
        return to_item(items[0]) if items else None

    def _details(self, object_id: int) -> dict[str, Any]:
        payload = self._call("GET", "GetDetails", params={"object_id": object_id})
        if isinstance(payload, dict):
            details = payload.get("address_details")
            if isinstance(details, dict):
                return details
            return payload
        return {}

    def _complete(self, item: FiasItem) -> FiasItem:
        if item.guid and item.path:
            return item
        if item.object_id is None:
            return item
        full = self._by_id(item.object_id)
        if full is None:
            return item
        return FiasItem(
            object_id=item.object_id,
            guid=full.guid or item.guid,
            name=full.name or item.name,
            full_name=full.full_name or item.full_name,
            type_name=full.type_name or item.type_name,
            level=full.level if full.level is not None else item.level,
            path=full.path or item.path,
            number=full.number or item.number,
            details=full.details or item.details,
        )

    @staticmethod
    def _place_ok(item: FiasItem, query: HouseQuery) -> bool:
        haystack = core_name(item.full_name)
        if query.street_name and core_name(query.street_name) not in haystack:
            return False
        return all(core_name(p) in haystack for p in query.place_names)

    def _house_info(self, item: FiasItem) -> HouseInfo:
        item = self._complete(item)
        postal, oktmo = "", ""
        if item.object_id is not None:
            try:
                details = self._details(item.object_id)
                postal = _as_text(details.get("postal_code"))
                oktmo = _as_text(details.get("oktmo"))
            except ProviderError as exc:
                log.warning("Не удалось получить сведения о доме: %s", exc)
        return HouseInfo(
            guid=item.guid,
            full_name=item.full_name,
            object_id=item.object_id,
            path=item.path,
            postal_code=postal,
            oktmo=oktmo,
            provider=self.name,
        )

    def _house_by_guid(self, query: HouseQuery) -> HouseInfo | None:
        try:
            payload = self._call(
                "GET",
                "GetAddressItemByGuid",
                params={"object_guid": query.house_guid, "address_type": self.address_type},
            )
        except ProviderError as exc:
            log.warning("Дом по GUID из карточки ОКС не получен: %s", exc)
            return None
        for data in extract_items(payload):
            item = to_item(data)
            if not item.guid:
                item.guid = query.house_guid
            if house_keys_equal(house_key_from_text(item.full_name), query.house):
                return self._house_info(item)
        log.warning(
            "GUID дома из карточки ОКС не подтвердился адресом %s, ищу по тексту",
            query.title(),
        )
        return None

    def find_house(self, query: HouseQuery) -> HouseInfo | None:
        if query.house_guid:
            house = self._house_by_guid(query)
            if house is not None:
                return house
        for text in query.search_texts():
            for item in self._hints(text):
                if not self._place_ok(item, query):
                    continue
                if house_keys_equal(house_key_from_text(item.full_name), query.house):
                    return self._house_info(item)
        return self._find_house_via_street(query)

    def _find_house_via_street(self, query: HouseQuery) -> HouseInfo | None:
        if not query.street_name:
            return None
        tried = 0
        for text in query.street_texts():
            for hint in self._hints(text):
                if not self._place_ok(hint, query):
                    continue
                if not house_key_from_text(hint.full_name).is_empty():
                    continue
                street = self._complete(hint)
                if not street.path:
                    continue
                tried += 1
                houses = self._children(
                    street.path, LEVEL_HOUSE, name_part=query.house.house or None
                )
                for house in houses:
                    full_name = house.full_name or f"{street.full_name}, {house.name}"
                    if house_keys_equal(house_key_from_text(full_name), query.house):
                        house.full_name = full_name
                        return self._house_info(house)
                if tried >= 3:
                    return None
        return None

    def list_flats(
        self,
        house: HouseInfo,
        wanted: Sequence[str],
        include_parking: bool = False,
    ) -> list[FiasFlat]:
        if not house.path:
            raise ProviderError("У найденного дома нет пути (path) для запроса помещений.")
        levels = [LEVEL_FLAT] + ([LEVEL_PARKING] if include_parking else [])
        flats: list[FiasFlat] = []
        for level in levels:
            items = self._children(house.path, level)
            if items and len(items) in SUSPICIOUS_PAGE_SIZES:
                log.warning(
                    "Получено ровно %s объектов уровня %s: список мог быть обрезан, "
                    "недостающие номера будут запрошены отдельно.",
                    len(items),
                    level,
                )
            flats.extend(self._to_flat(i, house) for i in items)
        index = index_flats(flats)
        missing = [w for w in wanted if w and w not in index]
        if len(missing) > MAX_TARGETED_LOOKUPS:
            log.warning(
                "Не найдено %s номеров, точечно будут запрошены только первые %s.",
                len(missing),
                MAX_TARGETED_LOOKUPS,
            )
            missing = missing[:MAX_TARGETED_LOOKUPS]
        for number in missing:
            for level in levels:
                for item in self._children(house.path, level, name_part=number):
                    flats.append(self._to_flat(item, house))
        return flats

    def _to_flat(self, item: FiasItem, house: HouseInfo) -> FiasFlat:
        number = item.number or flat_number_from_item("", item.full_name)
        return FiasFlat(
            guid=item.guid,
            number=number,
            type_name=item.type_name,
            object_id=item.object_id,
            postal_code=_as_text(item.details.get("postal_code")) or house.postal_code,
            oktmo=_as_text(item.details.get("oktmo")) or house.oktmo,
            full_name=item.full_name,
            provider=self.name,
        )
