from __future__ import annotations

from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import (
    STATUS_AMBIGUOUS,
    STATUS_DIFF,
    STATUS_EMPTY,
    STATUS_ERROR,
    STATUS_HOUSE_NOT_FOUND,
    STATUS_MATCH,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED,
    ResultRow,
)

STATUS_ORDER = (
    STATUS_MATCH,
    STATUS_DIFF,
    STATUS_EMPTY,
    STATUS_NOT_FOUND,
    STATUS_HOUSE_NOT_FOUND,
    STATUS_AMBIGUOUS,
    STATUS_SKIPPED,
    STATUS_ERROR,
)

STATUS_FILLS = {
    STATUS_MATCH: "C6EFCE",
    STATUS_DIFF: "FFC7CE",
    STATUS_EMPTY: "FFEB9C",
    STATUS_NOT_FOUND: "F8CBAD",
    STATUS_HOUSE_NOT_FOUND: "F8CBAD",
    STATUS_AMBIGUOUS: "DDEBF7",
    STATUS_SKIPPED: "EDEDED",
    STATUS_ERROR: "F4B084",
}

FLAT_HEADERS = (
    "ID помещения",
    "Номер в проекте",
    "Наименование",
    "Текущий ФИАС в проекте",
    "Актуальный ФИАС с сайта",
    "Статус",
    "Индекс в проекте",
    "Индекс",
    "ОКТМО в проекте",
    "ОКТМО по ФИАС",
    "Адрес дома по ФИАС",
    "Источник",
    "Запись в базу",
    "Комментарий",
)

FLAT_WIDTHS = (13, 16, 30, 40, 40, 22, 16, 11, 16, 16, 60, 11, 16, 50)

HOUSE_HEADERS = ("Адрес из проекта", "Помещений", "Найденный дом", "GUID дома", "Источник", "Индекс")
HOUSE_WIDTHS = (60, 11, 60, 40, 11, 11)

HEADER_FILL = PatternFill("solid", fgColor="1F3864")
HEADER_FONT = Font(bold=True, color="FFFFFF")


def _style_header(sheet, widths) -> None:
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for cell in sheet[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def build_report(
    rows: list[ResultRow],
    houses: list[dict],
    path: Path,
    project_name: str = "",
) -> Path:
    workbook = Workbook()
    flats = workbook.active
    flats.title = "Помещения"
    flats.append(list(FLAT_HEADERS))
    for row in rows:
        flats.append(
            [
                row.flat_id,
                row.number,
                row.name,
                row.current_guid,
                row.found_guid,
                row.status,
                row.current_index,
                row.found_index,
                row.current_oktmo,
                row.found_oktmo,
                row.house_address,
                row.source,
                row.applied,
                row.note,
            ]
        )
    _style_header(flats, FLAT_WIDTHS)
    for excel_row in flats.iter_rows(min_row=2):
        fill = STATUS_FILLS.get(excel_row[5].value)
        if fill:
            excel_row[5].fill = PatternFill("solid", fgColor=fill)
        for cell in excel_row:
            cell.number_format = "@"
        excel_row[0].number_format = "0"

    summary = workbook.create_sheet("Сводка")
    counts = Counter(row.status for row in rows)
    summary.append(["Проект", project_name])
    summary.append(["Всего помещений", len(rows)])
    summary.append([])
    summary.append(["Статус", "Количество"])
    for status in STATUS_ORDER:
        if counts.get(status):
            summary.append([status, counts[status]])
    planned = sum(1 for row in rows if row.applied)
    summary.append([])
    summary.append(["Помещений с изменениями в базе", planned])
    summary.column_dimensions["A"].width = 36
    summary.column_dimensions["B"].width = 40
    for cell in summary[4]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
    for excel_row in summary.iter_rows(min_row=5, max_col=1):
        fill = STATUS_FILLS.get(excel_row[0].value)
        if fill:
            excel_row[0].fill = PatternFill("solid", fgColor=fill)

    house_sheet = workbook.create_sheet("Дома")
    house_sheet.append(list(HOUSE_HEADERS))
    for house in houses:
        house_sheet.append(
            [
                house["query"],
                house["flats"],
                house["found"] or "не найден",
                house["guid"],
                house["provider"],
                house["index"],
            ]
        )
    _style_header(house_sheet, HOUSE_WIDTHS)

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path
