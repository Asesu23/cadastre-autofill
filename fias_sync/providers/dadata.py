from __future__ import annotations

import logging
from typing import Any, Sequence

from ..matching import (
    core_name,
    house_key_from_text,
    house_keys_equal,
    normalize_flat_number,
)
from ..models import FiasFlat, HouseInfo, HouseQuery
from .base import ProviderError
from .http import HttpClient

log = logging.getLogger("fias_sync.dadata")

SUGGEST_URL = "https://suggestions.dadata.ru/suggestions/api/4_1/rs/suggest/address"
FIND_BY_ID_URL = "https://suggestions.dadata.ru/suggestions/api/4_1/rs/findById/address"


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


class DadataProvider:
    name = "DaData"

    def __init__(self, http: HttpClient, api_key: str):
        self.http = http
        self.api_key = api_key
        self._flat_cache: dict[str, dict[str, FiasFlat]] = {}

    def _suggest(self, body: dict[str, Any], url: str = SUGGEST_URL) -> list[dict[str, Any]]:
        response = self.http.request(
            "POST",
            url,
            json=body,
            headers={
                "Authorization": f"Token {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        if response.status_code in (401, 403):
            raise ProviderError(f"DaData отклонила API-ключ (HTTP {response.status_code}).")
        if response.status_code >= 400:
            raise ProviderError(
                f"DaData: HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(f"DaData: ответ не является JSON: {response.text[:200]}") from exc
        suggestions = payload.get("suggestions") if isinstance(payload, dict) else None
        return [s for s in (suggestions or []) if isinstance(s, dict)]

    def _house_by_guid(self, query: HouseQuery) -> HouseInfo | None:
        try:
            suggestions = self._suggest({"query": query.house_guid}, FIND_BY_ID_URL)
        except ProviderError as exc:
            log.warning("Дом по GUID из карточки ОКС не получен: %s", exc)
            return None
        for suggestion in suggestions:
            data = suggestion.get("data") or {}
            value = _text(suggestion.get("value"))
            guid = _text(data.get("house_fias_id"))
            if guid.lower() != query.house_guid:
                continue
            if house_keys_equal(house_key_from_text(value), query.house):
                return HouseInfo(
                    guid=guid,
                    full_name=value,
                    postal_code=_text(data.get("postal_code")),
                    oktmo=_text(data.get("oktmo")),
                    provider=self.name,
                    extra={"query": value},
                )
        return None

    def find_house(self, query: HouseQuery) -> HouseInfo | None:
        if query.house_guid:
            house = self._house_by_guid(query)
            if house is not None:
                return house
        for text in query.search_texts():
            suggestions = self._suggest(
                {"query": text, "count": 10, "to_bound": {"value": "house"}}
            )
            for suggestion in suggestions:
                data = suggestion.get("data") or {}
                value = _text(suggestion.get("value"))
                guid = _text(data.get("house_fias_id"))
                if not guid:
                    continue
                if query.street_name and core_name(query.street_name) not in core_name(value):
                    continue
                if not all(core_name(p) in core_name(value) for p in query.place_names):
                    continue
                if not house_keys_equal(house_key_from_text(value), query.house):
                    continue
                return HouseInfo(
                    guid=guid,
                    full_name=value,
                    postal_code=_text(data.get("postal_code")),
                    oktmo=_text(data.get("oktmo")),
                    provider=self.name,
                    extra={"query": value},
                )
        return None

    def list_flats(
        self,
        house: HouseInfo,
        wanted: Sequence[str],
        include_parking: bool = False,
    ) -> list[FiasFlat]:
        cache = self._flat_cache.setdefault(house.guid, {})
        for number in wanted:
            if not number or number in cache:
                continue
            query = f"{house.extra.get('query') or house.full_name}, кв {number}"
            for suggestion in self._suggest({"query": query, "count": 10}):
                data = suggestion.get("data") or {}
                if _text(data.get("house_fias_id")) != house.guid:
                    continue
                flat_guid = _text(data.get("flat_fias_id"))
                flat_number = _text(data.get("flat"))
                if not flat_guid or not flat_number:
                    continue
                key = normalize_flat_number(flat_number)
                if key in cache:
                    continue
                cache[key] = FiasFlat(
                    guid=flat_guid,
                    number=flat_number,
                    type_name=_text(data.get("flat_type_full") or data.get("flat_type")),
                    postal_code=_text(data.get("postal_code")) or house.postal_code,
                    oktmo=_text(data.get("oktmo")) or house.oktmo,
                    full_name=_text(suggestion.get("value")),
                    provider=self.name,
                )
        return list(cache.values())

