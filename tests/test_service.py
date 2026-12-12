import sqlite3

import pytest

from fias_sync.db import AccessStore
from fias_sync.models import (
    STATUS_AMBIGUOUS,
    STATUS_DIFF,
    STATUS_EMPTY,
    STATUS_ERROR,
    STATUS_HOUSE_NOT_FOUND,
    STATUS_MATCH,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED,
    FiasFlat,
    HouseInfo,
)
from fias_sync.providers.base import ProviderError
from fias_sync.service import SyncOptions, SyncService

from .helpers import create_project, house_location


class FakeProvider:
    def __init__(self, name="Fake", houses=None, flats=None, fail=False):
        self.name = name
        self.houses = houses if houses is not None else {"5": HouseInfo(guid="house", full_name="г Пермь, ул Ленина, д 5", postal_code="614000", oktmo="57701000", provider=name)}
        self.flats = flats or []
        self.fail = fail
        self.calls = 0

    def find_house(self, query):
        self.calls += 1
        if self.fail:
            raise ProviderError("сеть недоступна")
        return self.houses.get(query.house.house)

    def list_flats(self, house, wanted, include_parking=False):
        return [FiasFlat(guid=g, number=n, type_name=t, provider=self.name, postal_code=house.postal_code, oktmo=house.oktmo) for n, g, t in self.flats]



@pytest.fixture
def make_store(tmp_path):
    def build(flats, locations):
        path = tmp_path / "plan.mdb"
        create_project(path, flats, locations)
        return AccessStore(lambda: sqlite3.connect(path))

    return build


def run(store, provider, **options):
    return SyncService(store, [provider] if not isinstance(provider, list) else provider, SyncOptions(**options)).run()


def test_statuses_and_updates(make_store):
    store = make_store(
        flats=[{"id": i, "number": f"кв {i}", "location": 10 + i} for i in range(1, 6)],
        locations=[
            house_location(11, "1", guid="G1", postal="614000"),
            house_location(12, "2", guid="OLD"),
            house_location(13, "3"),
            house_location(14, "4"),
            house_location(15, "5", guid="{G5}"),
        ],
    )
    provider = FakeProvider(flats=[("1", "g1", "кв."), ("2", "g2", "кв."), ("3", "g3", "кв."), ("5", "g5", "кв.")])
    outcome = run(store, provider)
    statuses = {r.flat_id: r.status for r in outcome.rows}
    assert statuses == {1: STATUS_MATCH, 2: STATUS_DIFF, 3: STATUS_EMPTY, 4: STATUS_NOT_FOUND, 5: STATUS_MATCH}
    by_location = {u.location_id: u for u in outcome.updates}
    assert set(by_location) == {12, 13, 14 + 1}
    assert by_location[12].new == {"Code_FIAS": "g2", "Postal_Code": "614000"}
    assert by_location[12].old["Code_FIAS"] == "OLD"
    assert 11 not in by_location


def test_match_row_with_wrong_index_updates_only_index(make_store):
    store = make_store(
        flats=[{"id": 1, "number": "кв 1", "location": 11}],
        locations=[house_location(11, "1", guid="g1", postal="000000")],
    )
    outcome = run(store, FakeProvider(flats=[("1", "g1", "кв.")]))
    assert outcome.rows[0].status == STATUS_MATCH
    assert outcome.updates[0].new == {"Postal_Code": "614000"}


def test_no_index_option_and_oktmo_option(make_store):
    store = make_store(
        flats=[{"id": 1, "number": "кв 1", "location": 11}],
        locations=[house_location(11, "1")],
    )
    provider = FakeProvider(flats=[("1", "g1", "кв.")])
    assert run(store, provider, update_index=False).updates[0].new == {"Code_FIAS": "g1"}
    assert run(store, provider, update_oktmo=True).updates[0].new == {
        "Code_FIAS": "g1",
        "Postal_Code": "614000",
        "Code_OKTMO": "57701000",
    }


def test_flat_number_formats_match(make_store):
    def apartment(location_id, kind, value):
        return {**house_location(location_id, value), "Apartment_Type": kind}

    store = make_store(
        flats=[
            {"id": 1, "number": "0", "location": 11},
            {"id": 2, "number": "0", "location": 12},
            {"id": 3, "number": "0", "location": 13},
        ],
        locations=[
            apartment(11, "кв.", "7"),
            apartment(12, "Квартира", "кв 8"),
            apartment(13, "помещ.", "09"),
        ],
    )
    provider = FakeProvider(flats=[("7", "g7", "кв."), ("8", "g8", "кв."), ("9", "g9", "помещ.")])
    outcome = run(store, provider)
    assert [r.found_guid for r in outcome.rows] == ["g7", "g8", "g9"]


def test_numeric_flat_number_column_is_ignored(make_store):
    store = make_store(
        flats=[{"id": 1, "number": "0", "location": 11}],
        locations=[{**house_location(11, ""), "Apartment_Value": None, "Apartment_Type": None}],
    )
    row = run(store, FakeProvider(flats=[("1", "g1", "кв.")])).rows[0]
    assert row.status == STATUS_SKIPPED and "номер квартиры" in row.note


def test_house_not_found_and_error_statuses(make_store):
    store = make_store(
        flats=[{"id": 1, "number": "кв 1", "location": 11}],
        locations=[house_location(11, "1", house="99")],
    )
    assert run(store, FakeProvider()).rows[0].status == STATUS_HOUSE_NOT_FOUND
    failing = run(store, FakeProvider(fail=True)).rows[0]
    assert failing.status == STATUS_ERROR and "сеть недоступна" in failing.note


def test_skipped_rows(make_store):
    store = make_store(
        flats=[
            {"id": 1, "number": "кв 1", "location": None},
            {"id": 2, "number": "кв 2", "location": 12},
            {"id": 3, "number": "кв 3", "location": 13},
        ],
        locations=[
            {"ID": 12, "Region": "59"},
            {**house_location(13, "3"), "NumberRoom": "2"},
        ],
    )
    outcome = run(store, FakeProvider())
    assert [r.status for r in outcome.rows] == [STATUS_SKIPPED] * 3
    assert outcome.updates == []


def test_ambiguous_number_is_not_updated(make_store):
    store = make_store(
        flats=[{"id": 1, "number": "1", "location": 11}],
        locations=[{**house_location(11, "1"), "Apartment_Type": None}],
    )
    provider = FakeProvider(flats=[("1", "ga", "кв."), ("1", "gb", "помещ.")])
    outcome = run(store, provider)
    assert outcome.rows[0].status == STATUS_AMBIGUOUS
    assert outcome.updates == []


def test_flats_sharing_one_address_produce_single_update(make_store):
    store = make_store(
        flats=[
            {"id": 1, "number": "0", "location": 11},
            {"id": 2, "number": "0", "location": 11},
        ],
        locations=[house_location(11, "1")],
    )
    outcome = run(store, FakeProvider(flats=[("1", "g1", "кв.")]))
    assert len(outcome.updates) == 1
    assert outcome.updates[0].flat_ids == [1, 2]


def test_fallback_to_second_provider_for_leftovers(make_store):
    store = make_store(
        flats=[{"id": 1, "number": "кв 1", "location": 11}, {"id": 2, "number": "кв 2", "location": 12}],
        locations=[house_location(11, "1"), house_location(12, "2")],
    )
    first = FakeProvider(name="A", flats=[("1", "ga", "кв.")])
    second = FakeProvider(name="B", flats=[("2", "gb", "кв.")])
    outcome = run(store, [first, second])
    assert [(r.found_guid, r.source) for r in outcome.rows] == [("ga", "A"), ("gb", "B")]


def test_groups_flats_by_house_with_single_lookup(make_store):
    store = make_store(
        flats=[{"id": i, "number": f"кв {i}", "location": 10 + i} for i in range(1, 8)],
        locations=[house_location(10 + i, str(i)) for i in range(1, 8)],
    )
    provider = FakeProvider(flats=[(str(i), f"g{i}", "кв.") for i in range(1, 8)])
    outcome = run(store, provider)
    assert provider.calls == 1
    assert len(outcome.houses) == 1 and outcome.houses[0]["flats"] == 7


def test_aborts_after_consecutive_failures(make_store):
    locations = [house_location(10 + i, "1", house=str(i)) for i in range(1, 7)]
    flats = [{"id": i, "number": "кв 1", "location": 10 + i} for i in range(1, 7)]
    provider = FakeProvider(fail=True)
    outcome = run(make_store(flats, locations), provider)
    assert provider.calls == 3
    assert all(r.status == STATUS_ERROR for r in outcome.rows)


def test_limit_option(make_store):
    store = make_store(
        flats=[{"id": i, "number": f"кв {i}", "location": 10 + i} for i in range(1, 6)],
        locations=[house_location(10 + i, str(i)) for i in range(1, 6)],
    )
    outcome = run(store, FakeProvider(flats=[]), limit=2)
    assert len(outcome.rows) == 2


def test_house_address_fallback_to_oks_location(tmp_path):
    path = tmp_path / "plan.mdb"
    create_project(
        path,
        flats=[{"id": 1, "number": "кв 1", "location": 12}],
        locations=[house_location(11, "", house="5"), {"ID": 12, "Apartment_Value": "1", "Apartment_Type": "Квартира"}],
    )
    connection = sqlite3.connect(path)
    connection.execute("UPDATE OKS SET Location_OKS_ID = 11")
    connection.commit()
    connection.close()
    outcome = run(AccessStore(lambda: sqlite3.connect(path)), FakeProvider(flats=[("1", "g1", "кв.")]))
    assert outcome.rows[0].found_guid == "g1"
    assert "ОКС" in outcome.rows[0].note
