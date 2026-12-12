from __future__ import annotations

import logging
import shutil
import struct
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .models import FlatRow, LocationRow, LocationUpdate, id_key

log = logging.getLogger("fias_sync.db")

UPDATABLE_COLUMNS = ("Code_FIAS", "Postal_Code", "Code_OKTMO")

PREFERRED_DRIVERS = (
    "Microsoft Access Driver (*.mdb, *.accdb)",
    "Microsoft Access Driver (*.mdb)",
)


class DatabaseError(RuntimeError):
    pass


def python_bitness() -> int:
    return struct.calcsize("P") * 8


def driver_help(available: list[str]) -> str:
    bits = python_bitness()
    other = 32 if bits == 64 else 64
    lines = [
        f"Не найден драйвер ODBC для файлов .mdb (Python {bits}-бит).",
        f"Установленные драйверы: {', '.join(available) if available else 'нет'}.",
        "Разрядность Python должна совпадать с разрядностью драйвера Access.",
        "MapInfo Pro 15 x86 использует 32-битный Jet, поэтому проще всего запускать скрипт",
        "под 32-битным Python 3.10+ (установщик Windows installer (32-bit) с python.org):",
        "драйвер 'Microsoft Access Driver (*.mdb)' в 32-битном ODBC уже есть в Windows.",
        f"Альтернатива: поставить {bits}-битный 'Microsoft Access Database Engine 2016 Redistributable'",
        f"(AccessDatabaseEngine{'_X64' if bits == 64 else ''}.exe) или запустить {other}-битный Python.",
        "Конкретный драйвер можно задать флагом --driver.",
    ]
    return "\n".join(lines)


def pick_driver(preferred: str | None = None) -> str:
    import pyodbc

    available = list(pyodbc.drivers())
    if preferred:
        if preferred not in available:
            raise DatabaseError(
                f"Драйвер '{preferred}' не найден.\n{driver_help(available)}"
            )
        return preferred
    for name in PREFERRED_DRIVERS:
        if name in available:
            return name
    for name in available:
        lowered = name.lower()
        if "access" in lowered and ".mdb" in lowered:
            return name
    raise DatabaseError(driver_help(available))


def open_access(path: Path, driver: str | None = None, readonly: bool = True):
    import pyodbc

    chosen = pick_driver(driver)
    pyodbc.native_uuid = True
    conn_str = f"DRIVER={{{chosen}}};DBQ={path};ReadOnly={1 if readonly else 0};"
    try:
        connection = pyodbc.connect(conn_str, autocommit=False, timeout=30)
    except pyodbc.Error as exc:
        raise DatabaseError(
            f"Не удалось открыть базу '{path}': {exc}\n"
            "Проверьте, что проект не открыт в MapInfo и файл не заблокирован."
        ) from exc
    log.debug("Подключено через драйвер %s", chosen)
    return connection


def lock_file_for(path: Path) -> Path | None:
    for suffix in (".ldb", ".laccdb"):
        candidate = path.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return None


def make_backup(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = path.with_name(f"backup_{stamp}.mdb")
    counter = 1
    while target.exists():
        target = path.with_name(f"backup_{stamp}_{counter}.mdb")
        counter += 1
    shutil.copy2(path, target)
    if target.stat().st_size != path.stat().st_size:
        raise DatabaseError("Размер резервной копии не совпадает с исходным файлом.")
    return target


def _rows(cursor) -> list[dict[str, Any]]:
    columns = [c[0] for c in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class AccessStore:
    def __init__(self, connect: Callable[[], Any]):
        self._connect = connect

    def region_names(self) -> dict[str, str]:
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute("SELECT ID, Content FROM d_RegionsRF")
                rows = _rows(cursor)
            except Exception as exc:
                log.warning("Справочник регионов недоступен: %s", exc)
                return {}
            return {_text(r["ID"]): _text(r["Content"]) for r in rows}
        finally:
            connection.close()

    def load_flats(self) -> list[FlatRow]:
        connection = self._connect()
        try:
            cursor = connection.cursor()
            cursor.execute("SELECT * FROM Locations")
            locations = {
                id_key(r["ID"]): LocationRow(id=r["ID"], raw=r)
                for r in _rows(cursor)
                if id_key(r["ID"])
            }
            cursor.execute(
                "SELECT ID, OKS_ID, Nn, Flat_Number, Flat_Type, Flat_Name, "
                "Cadastral_Number, Location_ID FROM Flats"
            )
            flat_rows = _rows(cursor)
            oks_location: dict[int, Any] = {}
            try:
                cursor.execute("SELECT Oks_ID, Nn, Location_ID FROM OKSLocations")
                extra = sorted(
                    _rows(cursor),
                    key=lambda r: (_int(r["Nn"]) is None, _int(r["Nn"]) or 0),
                )
                for r in extra:
                    oks_id, loc_id = _int(r["Oks_ID"]), r["Location_ID"]
                    if oks_id is not None and id_key(loc_id):
                        oks_location.setdefault(oks_id, loc_id)
                cursor.execute("SELECT ID, Location_OKS_ID FROM OKS")
                for r in _rows(cursor):
                    oks_id, loc_id = _int(r["ID"]), r["Location_OKS_ID"]
                    if oks_id is not None and id_key(loc_id):
                        oks_location[oks_id] = loc_id
            except Exception as exc:
                log.warning("Адреса ОКС прочитать не удалось: %s", exc)
        finally:
            connection.close()

        flats = []
        for r in flat_rows:
            location = locations.get(id_key(r["Location_ID"]))
            location_id = location.id if location else None
            oks_id = _int(r["OKS_ID"])
            parent_id = oks_location.get(oks_id) if oks_id is not None else None
            flats.append(
                FlatRow(
                    flat_id=_int(r["ID"]) or 0,
                    oks_id=oks_id,
                    nn=_int(r["Nn"]),
                    number=_text(r["Flat_Number"]),
                    name=_text(r["Flat_Name"]),
                    flat_type=r["Flat_Type"],
                    cadastral_number=_text(r["Cadastral_Number"]),
                    location_id=location_id,
                    location=location,
                    parent_location=locations.get(id_key(parent_id)),
                )
            )
        flats.sort(key=lambda f: (f.nn is None, f.nn or 0, f.flat_id))
        return flats

    def apply(self, updates: Iterable[LocationUpdate]) -> int:
        updates = list(updates)
        if not updates:
            return 0
        connection = self._connect()
        try:
            cursor = connection.cursor()
            for update in updates:
                columns = [c for c in update.new if c in UPDATABLE_COLUMNS]
                if not columns:
                    continue
                assignments = ", ".join(f"{column} = ?" for column in columns)
                params = [update.new[column] for column in columns]
                params.append(update.location_id)
                cursor.execute(
                    f"UPDATE Locations SET {assignments} WHERE ID = ?", params
                )
                if cursor.rowcount == 0:
                    raise DatabaseError(
                        f"Запись Locations.ID={update.location_id} не обновлена."
                    )
            self._verify(cursor, updates)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return len(updates)

    @staticmethod
    def _verify(cursor, updates: list[LocationUpdate]) -> None:
        for update in updates:
            columns = [c for c in update.new if c in UPDATABLE_COLUMNS]
            if not columns:
                continue
            cursor.execute(
                f"SELECT {', '.join(columns)} FROM Locations WHERE ID = ?",
                [update.location_id],
            )
            row = cursor.fetchone()
            if row is None:
                raise DatabaseError(
                    f"После записи не найдена Locations.ID={update.location_id}."
                )
            for column, value in zip(columns, row):
                if _text(value) != update.new[column]:
                    raise DatabaseError(
                        f"Проверка записи не пройдена: Locations.ID={update.location_id}, "
                        f"{column}: ожидалось '{update.new[column]}', в базе '{_text(value)}'."
                    )
