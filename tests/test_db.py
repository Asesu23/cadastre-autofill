import sqlite3

import pytest

from fias_sync.db import AccessStore, DatabaseError, lock_file_for, make_backup
from fias_sync.models import LocationUpdate

from .helpers import create_project, house_location


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "plan.mdb"
    create_project(
        path,
        flats=[
            {"id": 1, "number": "кв 1", "location": 10},
            {"id": 2, "number": "кв 2", "location": 11},
            {"id": 3, "number": "кв 3", "location": None},
        ],
        locations=[house_location(10, "1", guid="AAA"), house_location(11, "2", postal="614000")],
    )
    return path


def store_for(path):
    return AccessStore(lambda: sqlite3.connect(path))


def test_load_flats_joins_locations(project):
    flats = store_for(project).load_flats()
    assert [f.flat_id for f in flats] == [1, 2, 3]
    assert flats[0].location.code_fias == "AAA"
    assert flats[1].location.postal_code == "614000"
    assert flats[2].location is None


def test_region_names(project):
    assert store_for(project).region_names() == {"59": "Пермский край"}


def test_apply_updates_and_verifies(project):
    store = store_for(project)
    update = LocationUpdate(10, {"Code_FIAS": "new-guid", "Postal_Code": "614990"}, {"Code_FIAS": "AAA"}, [1])
    assert store.apply([update]) == 1
    row = sqlite3.connect(project).execute("SELECT Code_FIAS, Postal_Code FROM Locations WHERE ID = 10").fetchone()
    assert row == ("new-guid", "614990")


def test_apply_rolls_back_on_missing_row(project):
    store = store_for(project)
    good = LocationUpdate(10, {"Code_FIAS": "changed"}, {}, [1])
    bad = LocationUpdate(999, {"Code_FIAS": "x"}, {}, [2])
    with pytest.raises(DatabaseError):
        store.apply([good, bad])
    row = sqlite3.connect(project).execute("SELECT Code_FIAS FROM Locations WHERE ID = 10").fetchone()
    assert row == ("AAA",)


def test_apply_ignores_non_whitelisted_columns(project):
    store = store_for(project)
    update = LocationUpdate(10, {"Street_Name": "Hacked", "Code_FIAS": "ok"}, {}, [1])
    store.apply([update])
    row = sqlite3.connect(project).execute("SELECT Street_Name, Code_FIAS FROM Locations WHERE ID = 10").fetchone()
    assert row == ("Ленина", "ok")


def test_apply_is_parameterized(project):
    store = store_for(project)
    payload = "x'; DROP TABLE Flats; --"
    store.apply([LocationUpdate(10, {"Code_FIAS": payload}, {}, [1])])
    connection = sqlite3.connect(project)
    assert connection.execute("SELECT COUNT(*) FROM Flats").fetchone() == (3,)
    assert connection.execute("SELECT Code_FIAS FROM Locations WHERE ID = 10").fetchone() == (payload,)


def test_backup_is_identical_copy(project):
    backup = make_backup(project)
    assert backup.name.startswith("backup_") and backup.suffix == ".mdb"
    assert backup.read_bytes() == project.read_bytes()
    second = make_backup(project)
    assert second != backup


def test_lock_file_detection(project):
    assert lock_file_for(project) is None
    project.with_suffix(".ldb").write_bytes(b"")
    assert lock_file_for(project).suffix == ".ldb"
