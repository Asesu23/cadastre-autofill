import sqlite3

import pytest

from fias_sync import cli, workflow
from fias_sync.report import FLAT_HEADERS

from .helpers import create_project, house_location
from .test_job import FakeProvider


@pytest.fixture
def project(tmp_path, monkeypatch):
    path = tmp_path / "plan.mdb"
    create_project(
        path,
        flats=[{"id": 1, "number": "кв 1", "location": 11}, {"id": 2, "number": "кв 2", "location": 12}],
        locations=[house_location(11, "1", guid="old"), house_location(12, "2")],
    )
    monkeypatch.setattr(workflow, "open_access", lambda p, driver=None, readonly=True: sqlite3.connect(p))
    monkeypatch.setattr(cli, "build_providers", lambda args, http: [FakeProvider()])
    return path


def guids(path):
    rows = sqlite3.connect(path).execute("SELECT ID, Code_FIAS FROM Locations ORDER BY ID").fetchall()
    return dict(rows)


def test_default_run_is_read_only_but_makes_backup_and_report(project):
    assert cli.main([str(project), "--no-prompt"]) == 0
    assert guids(project) == {11: "old", 12: ""}
    assert len(list(project.parent.glob("backup_*.mdb"))) == 1
    assert len(list(project.parent.glob("fias_report_*.xlsx"))) == 1


def test_fix_writes_changes_and_keeps_restorable_backup(project):
    original = project.read_bytes()
    assert cli.main([str(project), "--fix"]) == 0
    assert guids(project) == {11: "g1", 12: "g2"}
    backup = next(project.parent.glob("backup_*.mdb"))
    assert backup.read_bytes() == original


def test_fix_refuses_when_locked(project):
    project.with_suffix(".ldb").write_bytes(b"")
    assert cli.main([str(project), "--fix"]) == 1
    assert guids(project) == {11: "old", 12: ""}
    assert cli.main([str(project), "--fix", "--force"]) == 0
    assert guids(project) == {11: "g1", 12: "g2"}


def test_report_layout(project):
    from openpyxl import load_workbook

    report = project.parent / "custom.xlsx"
    cli.main([str(project), "--no-prompt", "--report", str(report)])
    workbook = load_workbook(report)
    assert workbook.sheetnames == ["Помещения", "Сводка", "Дома"]
    sheet = workbook["Помещения"]
    assert [c.value for c in sheet[1]] == list(FLAT_HEADERS)
    statuses = {sheet.cell(row=r, column=1).value: sheet.cell(row=r, column=5).value for r in (2, 3)}
    assert statuses == {1: "Не совпадает", 2: "Пусто в проекте"}


def test_missing_project_returns_error(tmp_path):
    assert cli.main([str(tmp_path / "nope.mdb")]) == 1
