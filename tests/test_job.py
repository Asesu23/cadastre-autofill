import sqlite3

import pytest

import fias_job
from engine import Control, JobError, Stopped
from fias_sync import workflow
from fias_sync.models import FiasFlat, HouseInfo

from .helpers import create_project, house_location


class FakeProvider:
    name = "Fake"

    def find_house(self, query):
        return HouseInfo(guid="house", full_name="г Пермь, ул Ленина, д 5", postal_code="614000", provider=self.name)

    def list_flats(self, house, wanted, include_parking=False):
        return [FiasFlat(guid=f"g{n}", number=n, type_name="кв.", provider=self.name, postal_code=house.postal_code) for n in wanted]



@pytest.fixture
def project(tmp_path, monkeypatch):
    path = tmp_path / "plan.mdb"
    create_project(
        path,
        flats=[{"id": 1, "number": "кв 1", "location": 11}, {"id": 2, "number": "кв 2", "location": 12}],
        locations=[house_location(11, "1", guid="old"), house_location(12, "2", guid="g2", postal="614000")],
    )
    monkeypatch.setattr(workflow, "open_access", lambda p, driver=None, readonly=True: sqlite3.connect(p))
    monkeypatch.setattr(fias_job, "build_providers", lambda key: [FakeProvider()])
    return path


def guid_of(path, location_id):
    return sqlite3.connect(path).execute("SELECT Code_FIAS FROM Locations WHERE ID = ?", (location_id,)).fetchone()[0]


def make_control(answer=True):
    messages = []
    return Control(messages.append, lambda text: answer), messages


def test_confirmed_run_writes_and_reports(project):
    control, messages = make_control(True)
    result = fias_job.run(control, str(project), True, False, "")
    assert guid_of(project, 11) == "g1"
    assert "Записано адресов в проект: 1" in result
    assert list(project.parent.glob("fias_report_*.xlsx"))
    assert list(project.parent.glob("backup_*.mdb"))
    assert list(project.parent.glob("fias_changes_*.csv"))
    assert any("Читаю проект" in m for m in messages)


def test_declined_run_leaves_database_untouched(project):
    control, _ = make_control(False)
    result = fias_job.run(control, str(project), True, False, "")
    assert guid_of(project, 11) == "old"
    assert "Изменения в проект не записывались" in result
    assert not list(project.parent.glob("fias_changes_*.csv"))


def test_stop_requested_before_start(project):
    control, _ = make_control(True)
    control.stop()
    with pytest.raises(Stopped):
        fias_job.run(control, str(project), True, False, "")
    assert guid_of(project, 11) == "old"


def test_lock_file_blocks_writing(project):
    project.with_suffix(".ldb").write_bytes(b"")
    control, _ = make_control(True)
    with pytest.raises(JobError, match="блокировки"):
        fias_job.run(control, str(project), True, False, "")
    assert guid_of(project, 11) == "old"


def test_missing_file_is_job_error(tmp_path):
    control, _ = make_control(True)
    with pytest.raises(JobError, match="не найден"):
        fias_job.run(control, str(tmp_path / "none.mdb"), True, False, "")


def test_logger_handler_is_detached_after_run(project):
    import logging

    before = list(logging.getLogger("fias_sync").handlers)
    control, _ = make_control(False)
    fias_job.run(control, str(project), True, False, "")
    assert logging.getLogger("fias_sync").handlers == before


def test_confirm_without_ask_callback_declines():
    assert Control(lambda text: None).confirm("?") is False


def test_stopped_flag():
    control = Control(lambda text: None)
    assert control.stopped() is False
    control.stop()
    assert control.stopped() is True
