import sqlite3

from fias_sync.db import AccessStore
from fias_sync.models import STATUS_DIFF, FiasFlat, HouseInfo
from fias_sync.service import SyncOptions, SyncService

from .helpers import create_project

HOUSE_GUID = "5E78D77D-0A27-40ED-AAB7-37522A9D9D09"
HOUSE_LOCATION = "{6C594922-D607-7549-AE74-FB389DDF71E5}"
FLAT_LOCATIONS = {
    "1": "50f4de65-3488-da49-8019-c0834ee93fe8",
    "2": "43eeafcd-0949-6046-b358-17d9a85f7f05",
    "3": "74a97b5c-33db-fb42-a8b9-c000767da136",
}


def address(location_id, apartment=None):
    row = {
        "ID": location_id,
        "Code_FIAS": HOUSE_GUID,
        "Postal_Code": "614070",
        "Code_OKTMO": "57701000001",
        "Region": "59",
        "District_Name": "Пермский",
        "District_Type": "г.о.",
        "City_Name": "Пермь",
        "City_Type": "г.",
        "Street_Name": "КИМ",
        "Street_Type": "ул.",
        "Level1_Type": "д.",
        "Level1_Value": "99а",
    }
    if apartment:
        row["Apartment_Type"] = "кв."
        row["Apartment_Value"] = apartment
    return row


class RecordingProvider:
    name = "Fake"

    def __init__(self):
        self.queries = []

    def find_house(self, query):
        self.queries.append(query)
        return HouseInfo(guid=HOUSE_GUID.lower(), full_name="г. Пермь, ул. КИМ, д. 99а", postal_code="614070", oktmo="57701000001", provider=self.name)

    def list_flats(self, house, wanted, include_parking=False):
        return [FiasFlat(guid=f"flat-guid-{n}", number=n, type_name="кв.", provider=self.name, postal_code="614070") for n in wanted]



def build(tmp_path):
    path = tmp_path / "Тех_план.mdb"
    create_project(
        path,
        flats=[{"id": i, "number": "", "name": "", "location": FLAT_LOCATIONS[str(i)]} for i in (1, 2, 3)],
        locations=[address(HOUSE_LOCATION)] + [address(loc, apartment) for apartment, loc in FLAT_LOCATIONS.items()],
        guid_ids=True,
        oks_location=HOUSE_LOCATION.strip("{}").lower(),
    )
    return path


def test_real_project_layout(tmp_path):
    path = build(tmp_path)
    store = AccessStore(lambda: sqlite3.connect(path))
    provider = RecordingProvider()
    outcome = SyncService(store, [provider], SyncOptions()).run()

    assert [r.number for r in outcome.rows] == ["кв. 1", "кв. 2", "кв. 3"]
    assert [r.status for r in outcome.rows] == [STATUS_DIFF] * 3
    assert [r.found_guid for r in outcome.rows] == ["flat-guid-1", "flat-guid-2", "flat-guid-3"]
    assert len(provider.queries) == 1
    query = provider.queries[0]
    assert query.house_guid == HOUSE_GUID.lower()
    assert query.region == "Пермский край"
    assert query.house.house == "99а"
    assert len(outcome.updates) == 3
    assert all(set(u.new) == {"Code_FIAS"} for u in outcome.updates)

    store.apply(outcome.updates)
    stored = dict(sqlite3.connect(path).execute("SELECT ID, Code_FIAS FROM Locations").fetchall())
    assert stored[FLAT_LOCATIONS["1"]] == "flat-guid-1"
    assert stored[HOUSE_LOCATION] == HOUSE_GUID


def test_house_card_is_never_touched(tmp_path):
    path = build(tmp_path)
    store = AccessStore(lambda: sqlite3.connect(path))
    outcome = SyncService(store, [RecordingProvider()], SyncOptions()).run()
    updated_ids = {u.location_id for u in outcome.updates}
    assert HOUSE_LOCATION not in updated_ids
