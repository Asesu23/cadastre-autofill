from __future__ import annotations

import argparse
import sys
from pathlib import Path

from fias_sync.db import DatabaseError, open_access

KEYWORDS = ("flat", "location", "address", "fias", "guid", "oks", "помещ", "адрес")
SAMPLE_ROWS = 3


def is_system(name: str) -> bool:
    return name.upper().startswith(("MSYS", "~"))


def pick_file() -> Path | None:
    try:
        import tkinter
        from tkinter import filedialog

        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        chosen = filedialog.askopenfilename(filetypes=[("MDB", "*.mdb"), ("Все файлы", "*.*")])
        root.destroy()
    except Exception:
        return None
    return Path(chosen) if chosen else None


def relevant(table: str, columns: list[str]) -> bool:
    haystack = " ".join([table, *columns]).lower()
    return any(word in haystack for word in KEYWORDS)


def main() -> int:
    parser = argparse.ArgumentParser(description="Структура базы .mdb проекта МИ-Сервис")
    parser.add_argument("project", nargs="?")
    parser.add_argument("--driver")
    parser.add_argument("--all-rows", action="store_true", help="показывать примеры строк для всех таблиц")
    args = parser.parse_args()

    path = Path(args.project) if args.project else pick_file()
    if path is None or not path.is_file():
        print("Файл не выбран или не найден.")
        return 2

    try:
        connection = open_access(path.resolve(), args.driver, readonly=True)
    except DatabaseError as exc:
        print(exc)
        return 1

    cursor = connection.cursor()
    tables = sorted(
        row.table_name
        for row in cursor.tables(tableType="TABLE")
        if not is_system(row.table_name)
    )
    print(f"Файл: {path}")
    print(f"Таблиц: {len(tables)}\n")

    for table in tables:
        columns = [(c.column_name, c.type_name, c.column_size) for c in cursor.columns(table=table)]
        try:
            cursor.execute(f"SELECT COUNT(*) FROM [{table}]")
            total = cursor.fetchone()[0]
        except Exception as exc:
            print(f"== {table}: ошибка чтения ({exc})")
            continue
        print(f"== {table}  (строк: {total})")
        for name, type_name, size in columns:
            print(f"   {name:<32} {type_name}({size})")
        if total and (args.all_rows or relevant(table, [c[0] for c in columns])):
            cursor.execute(f"SELECT TOP {SAMPLE_ROWS * 5} * FROM [{table}]")
            names = [c[0] for c in cursor.description]
            shown = 0
            for row in cursor.fetchall():
                filled = {n: v for n, v in zip(names, row) if v not in (None, "")}
                if not filled:
                    continue
                print(f"   пример {shown + 1}: {filled}")
                shown += 1
                if shown >= SAMPLE_ROWS:
                    break
        print()
    connection.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
