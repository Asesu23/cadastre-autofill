from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Protocol, Sequence

from .address import display_number, flat_number_and_kind, has_room_part, query_for_flat
from .matching import index_flats, match_flat, normalize_guid
from .models import (
    FIXABLE_STATUSES,
    STATUS_AMBIGUOUS,
    STATUS_DIFF,
    STATUS_EMPTY,
    STATUS_ERROR,
    STATUS_HOUSE_NOT_FOUND,
    STATUS_MATCH,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED,
    FiasFlat,
    FlatRow,
    HouseInfo,
    HouseQuery,
    LocationUpdate,
    ResultRow,
    id_key,
)
from .providers.base import AddressProvider, ProviderError

log = logging.getLogger("fias_sync")

MAX_CONSECUTIVE_FAILURES = 3

APPLIED_PLANNED = "Предложено"
APPLIED_DONE = "Записано"
APPLIED_FAILED = "Ошибка записи"


class SyncCancelled(Exception):
    pass


class FlatStore(Protocol):
    def load_flats(self) -> list[FlatRow]: ...

    def region_names(self) -> dict[str, str]: ...


@dataclass
class SyncOptions:
    update_index: bool = True
    update_oktmo: bool = False
    limit: int | None = None


@dataclass
class _Entry:
    flat: FlatRow
    row: ResultRow
    number: str
    kind: str | None


@dataclass
class SyncOutcome:
    rows: list[ResultRow] = field(default_factory=list)
    houses: list[dict] = field(default_factory=list)
    updates: list[LocationUpdate] = field(default_factory=list)


def _row_for(flat: FlatRow) -> ResultRow:
    location = flat.location
    return ResultRow(
        flat_id=flat.flat_id,
        number=display_number(flat),
        name=flat.name,
        location_id=flat.location_id,
        current_guid=location.code_fias if location else "",
        found_guid="",
        status="",
        current_index=location.postal_code if location else "",
        current_oktmo=location.code_oktmo if location else "",
    )


def _skip(row: ResultRow, reason: str) -> None:
    row.status = STATUS_SKIPPED
    row.note = reason


class SyncService:
    def __init__(
        self,
        store: FlatStore,
        providers: Sequence[AddressProvider],
        options: SyncOptions | None = None,
        cancelled: Callable[[], bool] | None = None,
    ):
        self.store = store
        self.providers = list(providers)
        self.options = options or SyncOptions()
        self.cancelled = cancelled or (lambda: False)

    def run(self) -> SyncOutcome:
        flats = self.store.load_flats()
        if self.options.limit:
            flats = flats[: self.options.limit]
        region_names = self.store.region_names()
        outcome = SyncOutcome()
        groups: dict[tuple, tuple[HouseQuery, list[_Entry]]] = {}

        for flat in flats:
            row = _row_for(flat)
            outcome.rows.append(row)
            if flat.location is None:
                _skip(row, "У помещения нет привязанного адреса")
                continue
            if has_room_part(flat):
                _skip(row, "Комната в квартире: сверка не поддерживается")
                continue
            query = query_for_flat(flat, region_names)
            if query is None:
                _skip(row, "В адресе не заполнены улица, населенный пункт или дом")
                continue
            number, kind = flat_number_and_kind(flat)
            if not number:
                _skip(row, "Не удалось определить номер помещения")
                continue
            row.note = query.source_note
            key = query.group_key()
            groups.setdefault(key, (query, []))[1].append(_Entry(flat, row, number, kind))

        log.info(
            "Помещений: %s, домов для проверки: %s", len(flats), len(groups)
        )
        failures = 0
        for position, (query, entries) in enumerate(groups.values(), start=1):
            if self.cancelled():
                raise SyncCancelled()
            log.info(
                "[%s/%s] %s: помещений %s",
                position,
                len(groups),
                query.title(),
                len(entries),
            )
            if failures >= MAX_CONSECUTIVE_FAILURES:
                for entry in entries:
                    entry.row.status = STATUS_ERROR
                    entry.row.note = "Пропущено: API недоступно, обработка прервана"
                continue
            had_error, house = self._process_group(query, entries)
            failures = failures + 1 if had_error and house is None else 0
            outcome.houses.append(
                {
                    "query": query.title(),
                    "flats": len(entries),
                    "found": house.full_name if house else "",
                    "guid": house.guid if house else "",
                    "provider": house.provider if house else "",
                    "index": house.postal_code if house else "",
                }
            )
            if failures >= MAX_CONSECUTIVE_FAILURES:
                log.error(
                    "Подряд %s неудачных запросов, остальные дома не проверяются.",
                    failures,
                )

        outcome.updates = plan_updates(outcome.rows, self.options)
        return outcome

    def _process_group(
        self,
        query: HouseQuery,
        entries: list[_Entry],
    ) -> tuple[bool, HouseInfo | None]:
        unresolved = list(entries)
        ambiguous: set[int] = set()
        house_found: HouseInfo | None = None
        errors: list[str] = []
        include_parking = any(e.kind == "мм" for e in entries)

        for provider in self.providers:
            if not unresolved:
                break
            try:
                house = provider.find_house(query)
                if house is None:
                    log.warning("%s: дом не найден", provider.name)
                    continue
                if house_found is None:
                    house_found = house
                wanted = sorted({e.number for e in unresolved})
                fias_flats = provider.list_flats(house, wanted, include_parking)
            except ProviderError as exc:
                log.error("%s: %s", provider.name, exc)
                errors.append(f"{provider.name}: {exc}")
                continue
            log.info(
                "%s: дом найден (%s), получено помещений: %s",
                provider.name,
                house.full_name,
                len(fias_flats),
            )
            index = index_flats(fias_flats)
            still: list[_Entry] = []
            for entry in unresolved:
                matched, state = match_flat(entry.number, entry.kind, index)
                if matched is None:
                    if state == "ambiguous":
                        ambiguous.add(entry.flat.flat_id)
                    still.append(entry)
                    continue
                self._fill_match(entry.row, matched, house)
                ambiguous.discard(entry.flat.flat_id)
            unresolved = still

        for entry in unresolved:
            row = entry.row
            if house_found is None:
                if errors:
                    row.status = STATUS_ERROR
                    row.note = "; ".join(errors)[:500]
                else:
                    row.status = STATUS_HOUSE_NOT_FOUND
            else:
                row.house_address = house_found.full_name
                row.source = house_found.provider
                if entry.flat.flat_id in ambiguous:
                    row.status = STATUS_AMBIGUOUS
                    row.note = "В ФИАС несколько помещений с таким номером"
                else:
                    row.status = STATUS_NOT_FOUND
        return bool(errors), house_found

    @staticmethod
    def _fill_match(row: ResultRow, flat: FiasFlat, house: HouseInfo) -> None:
        row.found_guid = normalize_guid(flat.guid)
        row.found_index = flat.postal_code or house.postal_code
        row.found_oktmo = flat.oktmo or house.oktmo
        row.house_address = house.full_name
        row.source = flat.provider or house.provider
        current = normalize_guid(row.current_guid)
        if not current:
            row.status = STATUS_EMPTY
        elif current == row.found_guid:
            row.status = STATUS_MATCH
        else:
            row.status = STATUS_DIFF


def _same(left: str, right: str) -> bool:
    return left.strip() == right.strip()


def plan_updates(rows: list[ResultRow], options: SyncOptions) -> list[LocationUpdate]:
    candidates: dict[str, list[ResultRow]] = {}
    for row in rows:
        if row.location_id is None or not row.found_guid:
            continue
        if row.status not in (STATUS_MATCH, STATUS_DIFF, STATUS_EMPTY):
            continue
        candidates.setdefault(id_key(row.location_id), []).append(row)

    updates: list[LocationUpdate] = []
    for group in candidates.values():
        location_id = group[0].location_id
        targets = {(r.found_guid, r.found_index, r.found_oktmo) for r in group}
        if len(targets) > 1:
            for row in group:
                row.note = (
                    f"Один адрес (Locations.ID={location_id}) привязан к нескольким "
                    "помещениям с разными GUID, запись пропущена"
                )
            continue
        row = group[0]
        new: dict[str, str] = {}
        old: dict[str, str] = {}
        if row.status in FIXABLE_STATUSES:
            new["Code_FIAS"] = row.found_guid
            old["Code_FIAS"] = row.current_guid
        if options.update_index and row.found_index and not _same(
            row.found_index, row.current_index
        ):
            new["Postal_Code"] = row.found_index.strip()
            old["Postal_Code"] = row.current_index
        if options.update_oktmo and row.found_oktmo and not _same(
            row.found_oktmo, row.current_oktmo
        ):
            new["Code_OKTMO"] = row.found_oktmo.strip()
            old["Code_OKTMO"] = row.current_oktmo
        if not new:
            continue
        updates.append(
            LocationUpdate(
                location_id=location_id,
                new=new,
                old=old,
                flat_ids=[r.flat_id for r in group],
            )
        )
        for r in group:
            r.applied = APPLIED_PLANNED
    return updates


def mark_applied(rows: list[ResultRow], updates: list[LocationUpdate], ok: bool) -> None:
    flat_ids = {fid for u in updates for fid in u.flat_ids}
    label = APPLIED_DONE if ok else APPLIED_FAILED
    for row in rows:
        if row.flat_id in flat_ids:
            row.applied = label
