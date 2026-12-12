import json

import pytest

from fias_sync.matching import house_key_from_text, house_keys_equal
from fias_sync.models import HouseInfo, HouseKey, HouseQuery
from fias_sync.providers.base import ProviderError
from fias_sync.providers.dadata import DadataProvider
from fias_sync.providers.fias import FiasProvider, extract_token, to_item


class FakeResponse:
    def __init__(self, payload, status=200):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload, ensure_ascii=False) if not isinstance(payload, str) else payload

    def json(self):
        if isinstance(self._payload, str):
            raise ValueError("not json")
        return self._payload


class FakeHttp:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.handler(method, url, kwargs)

    def json(self, method, url, **kwargs):
        response = self.request(method, url, **kwargs)
        return response.json()


def query(house="5"):
    return HouseQuery(
        region="Пермский край",
        area_parts=["г Пермь"],
        place_names=["Пермь"],
        street_type="ул",
        street_name="Ленина",
        house=HouseKey(house=house),
    )


HOUSE_HINT = {
    "object_id": 100,
    "object_guid": "house-guid",
    "full_name": "Пермский край, г. Пермь, ул. Ленина, д. 5",
    "level": 10,
    "path": "1.2.3.100",
}


def fias_handler(extra=None, flats=None):
    flats = flats if flats is not None else []

    def handler(method, url, kwargs):
        if url.endswith("GetSpasSettings"):
            return FakeResponse({"Token": "tok-1"})
        if url.endswith("GetAddressHint"):
            text = kwargs["params"]["search_string"]
            return FakeResponse({"hints": [HOUSE_HINT] if "Ленина" in text else []})
        if url.endswith("GetDetails"):
            return FakeResponse({"address_details": {"postal_code": "614000", "oktmo": "57701000"}})
        if url.endswith("GetAddressItems"):
            body = kwargs["json"]
            if extra:
                result = extra(body)
                if result is not None:
                    return FakeResponse({"addresses": result})
            if body["address_level"] == 11:
                part = body.get("name_part")
                items = [f for f in flats if not part or f["hierarchy"][-1]["number"].startswith(part)]
                return FakeResponse({"addresses": items})
            return FakeResponse({"addresses": []})
        return FakeResponse({}, 404)

    return handler


def flat_item(number, guid, type_name="Квартира", postal="614000"):
    return {
        "object_id": int(number) + 1000,
        "object_level_id": 11,
        "object_guid": guid,
        "full_name": f"Пермский край, городской округ Пермский, город Пермь, улица Ленина, дом 5, квартира {number}",
        "path": f"1.2.3.100.{int(number) + 1000}",
        "address_details": {"postal_code": postal, "oktmo": "57701000001"},
        "hierarchy": [
            {"object_type": "house", "number": "5", "object_level_id": 10},
            {"object_type": "apartment", "number": str(number), "type_name": type_name, "type_short_name": "кв.", "object_level_id": 11},
        ],
    }


def test_extract_token_variants():
    assert extract_token({"Token": "abc"}) == "abc"
    assert extract_token({"data": {"masterToken": "xyz"}}) == "xyz"
    assert extract_token({"Url": "x"}) is None


def test_find_house_by_hint_sends_master_token_header():
    http = FakeHttp(fias_handler())
    provider = FiasProvider(http, address_type=2)
    house = provider.find_house(query())
    assert house.guid == "house-guid"
    assert house.postal_code == "614000" and house.oktmo == "57701000"
    hint_call = next(c for c in http.calls if c[1].endswith("GetAddressHint"))
    assert hint_call[2]["headers"]["master-token"] == "tok-1"
    assert hint_call[2]["params"]["address_type"] == 2


def test_find_house_rejects_other_house_number():
    provider = FiasProvider(FakeHttp(fias_handler()), address_type=2)
    assert provider.find_house(query(house="7")) is None


def test_find_house_via_street_fallback():
    street_hint = {"object_id": 50, "object_guid": "street-guid", "full_name": "Пермский край, г. Пермь, ул. Ленина", "level": 8, "path": "1.2.3.50"}

    def handler(method, url, kwargs):
        if url.endswith("GetSpasSettings"):
            return FakeResponse({"Token": "t"})
        if url.endswith("GetAddressHint"):
            return FakeResponse({"hints": [street_hint]})
        if url.endswith("GetAddressItems"):
            body = kwargs["json"]
            assert body["path"] == "1.2.3.50" and body["address_level"] == 10
            return FakeResponse({"addresses": [
                {"object_id": 101, "object_guid": "other", "name": "4", "full_name": "Пермский край, г. Пермь, ул. Ленина, д. 4", "path": "1.2.3.50.101"},
                {"object_id": 100, "object_guid": "house-guid", "name": "5", "full_name": "Пермский край, г. Пермь, ул. Ленина, д. 5", "path": "1.2.3.50.100"},
            ]})
        if url.endswith("GetDetails"):
            return FakeResponse({"address_details": {"postal_code": "614000"}})
        return FakeResponse({}, 404)

    house = FiasProvider(FakeHttp(handler)).find_house(query())
    assert house.guid == "house-guid" and house.path == "1.2.3.50.100"


def test_list_flats_bulk_and_parking_flag():
    flats = [flat_item(1, "g1"), flat_item(2, "g2")]
    http = FakeHttp(fias_handler(flats=flats))
    provider = FiasProvider(http)
    house = provider.find_house(query())
    result = provider.list_flats(house, ["1", "2"])
    assert {f.guid for f in result} == {"g1", "g2"}
    assert all(f.postal_code == "614000" for f in result)
    levels = [c[2]["json"]["address_level"] for c in http.calls if c[1].endswith("GetAddressItems")]
    assert levels == [11]


def test_list_flats_targeted_lookup_for_missing_numbers():
    pages = {"calls": 0}

    def extra(body):
        if body["address_level"] == 11 and not body.get("name_part"):
            pages["calls"] += 1
            return [flat_item(1, "g1")]
        if body.get("name_part") == "7":
            return [flat_item(7, "g7")]
        return None

    http = FakeHttp(fias_handler(extra=extra))
    provider = FiasProvider(http)
    house = provider.find_house(query())
    result = provider.list_flats(house, ["1", "7", "99"])
    assert {f.guid for f in result} == {"g1", "g7"}
    named = [c[2]["json"].get("name_part") for c in http.calls if c[1].endswith("GetAddressItems")]
    assert named == [None, "7", "99"]


def test_token_refreshed_once_on_403():
    state = {"tokens": 0, "first": True}

    def handler(method, url, kwargs):
        if url.endswith("GetSpasSettings"):
            state["tokens"] += 1
            return FakeResponse({"Token": f"t{state['tokens']}"})
        if state["first"]:
            state["first"] = False
            return FakeResponse({"error": "forbidden"}, 403)
        return FakeResponse({"hints": []})

    provider = FiasProvider(FakeHttp(handler))
    assert provider._hints("x") == []
    assert state["tokens"] == 2


def test_http_error_becomes_provider_error():
    def handler(method, url, kwargs):
        if url.endswith("GetSpasSettings"):
            return FakeResponse({"Token": "t"})
        return FakeResponse("boom", 500)

    with pytest.raises(ProviderError):
        FiasProvider(FakeHttp(handler))._hints("x")


def test_non_json_response_becomes_provider_error():
    def handler(method, url, kwargs):
        if url.endswith("GetSpasSettings"):
            return FakeResponse({"Token": "t"})
        return FakeResponse("<html>", 200)

    with pytest.raises(ProviderError):
        FiasProvider(FakeHttp(handler))._hints("x")


def dadata_handler(method, url, kwargs):
    assert kwargs["headers"]["Authorization"] == "Token KEY"
    body = kwargs["json"]
    if body.get("to_bound"):
        return FakeResponse({"suggestions": [{
            "value": "г Пермь, ул Ленина, д 5",
            "data": {"house_fias_id": "house-guid", "postal_code": "614000", "oktmo": "57701000"},
        }]})
    number = body["query"].rsplit(" ", 1)[-1]
    return FakeResponse({"suggestions": [{
        "value": f"г Пермь, ул Ленина, д 5, кв {number}",
        "data": {"house_fias_id": "house-guid", "flat_fias_id": f"flat-{number}", "flat": number, "flat_type": "кв", "postal_code": "614000"},
    }]})


def test_dadata_house_and_flats_with_cache():
    http = FakeHttp(dadata_handler)
    provider = DadataProvider(http, "KEY")
    house = provider.find_house(query())
    assert house.guid == "house-guid" and house.postal_code == "614000"
    flats = provider.list_flats(house, ["1", "2"])
    assert {f.guid for f in flats} == {"flat-1", "flat-2"}
    calls_before = len(http.calls)
    provider.list_flats(house, ["1", "2"])
    assert len(http.calls) == calls_before


def test_dadata_bad_key():
    provider = DadataProvider(FakeHttp(lambda m, u, k: FakeResponse({}, 403)), "KEY")
    with pytest.raises(ProviderError):
        provider.find_house(query())


GUID_HOUSE = "5e78d77d-0a27-40ed-aab7-37522a9d9d09"


def test_fias_house_found_by_guid_without_text_search():
    calls = []

    def handler(method, url, kwargs):
        calls.append(url.rsplit("/", 1)[-1])
        if url.endswith("GetSpasSettings"):
            return FakeResponse({"Token": "t"})
        if url.endswith("GetAddressItemByGuid"):
            assert kwargs["params"]["object_guid"] == GUID_HOUSE
            return FakeResponse({"addresses": [{**HOUSE_HINT, "object_guid": GUID_HOUSE}]})
        if url.endswith("GetDetails"):
            return FakeResponse({"address_details": {"postal_code": "614070"}})
        return FakeResponse({}, 404)

    q = query()
    q.house_guid = GUID_HOUSE
    house = FiasProvider(FakeHttp(handler)).find_house(q)
    assert house.guid == GUID_HOUSE and house.postal_code == "614070"
    assert "GetAddressHint" not in calls


def test_fias_guid_pointing_to_other_house_falls_back_to_text_search():
    http = FakeHttp(lambda m, u, k: (
        FakeResponse({"Token": "t"}) if u.endswith("GetSpasSettings")
        else FakeResponse({"addresses": [{**HOUSE_HINT, "full_name": "Пермский край, г. Пермь, ул. Ленина, д. 77"}]}) if u.endswith("GetAddressItemByGuid")
        else fias_handler()(m, u, k)
    ))
    q = query()
    q.house_guid = GUID_HOUSE
    house = FiasProvider(http).find_house(q)
    assert house.full_name.endswith("д. 5")
    assert any(c[1].endswith("GetAddressHint") for c in http.calls)


def test_dadata_house_by_guid():
    def handler(method, url, kwargs):
        assert url.endswith("findById/address") and kwargs["json"] == {"query": GUID_HOUSE}
        return FakeResponse({"suggestions": [{
            "value": "г Пермь, ул Ленина, д 5",
            "data": {"house_fias_id": GUID_HOUSE.upper(), "postal_code": "614070", "oktmo": "57701000001"},
        }]})

    q = query()
    q.house_guid = GUID_HOUSE
    house = DadataProvider(FakeHttp(handler), "KEY").find_house(q)
    assert house.postal_code == "614070" and house.oktmo == "57701000001"


def test_flat_item_in_real_response_shape():
    item = {
        "object_id": 63056865,
        "object_level_id": 11,
        "object_guid": "53dbd9e7-39f5-4856-a154-87ca646d0433",
        "full_name": "Пермский край, городской округ Пермский, город Пермь, улица КИМ, дом 99а, квартира 60",
        "path": "1446971.95247217.1026752.1022623.63047057.63056865",
        "address_details": {"postal_code": "614070", "oktmo": "57701000001"},
        "hierarchy": [
            {"object_type": "region", "name": "Пермский", "object_level_id": 1},
            {"object_type": "apartment", "number": "60", "type_name": "Квартира", "type_short_name": "кв.", "object_level_id": 11},
        ],
    }
    provider = FiasProvider(FakeHttp(lambda m, u, k: FakeResponse({})))
    house = HouseInfo(guid="h", full_name="x", path="p", postal_code="000000", oktmo="1")
    flat = provider._to_flat(to_item(item), house)
    assert (flat.number, flat.type_name, flat.guid) == ("60", "Квартира", "53dbd9e7-39f5-4856-a154-87ca646d0433")
    assert flat.postal_code == "614070" and flat.oktmo == "57701000001"


def test_house_hint_in_real_response_shape_is_recognised():
    hint = {
        "object_id": 63047057,
        "path": "1446971.95247217.1026752.1022623.63047057",
        "full_name": "Пермский край, г.о. Пермский, г. Пермь, ул. КИМ, д. 99а",
        "full_name_html": "<span class='highlight'>Пермский</span> край",
    }
    flat_hint = {**hint, "object_id": 63062040, "full_name": hint["full_name"] + ", кв. 2"}
    item = to_item(hint)
    assert item.guid == "" and item.level is None and item.path.endswith("63047057")
    q = HouseQuery(
        region="Пермский край",
        area_parts=["г.о. Пермский", "г. Пермь"],
        place_names=["Пермь"],
        street_type="ул.",
        street_name="КИМ",
        house=HouseKey(house="99а"),
    )
    assert FiasProvider._place_ok(item, q)
    assert house_keys_equal(house_key_from_text(item.full_name), q.house)
    assert house_key_from_text(to_item(flat_hint).full_name).is_empty()


REAL_HOUSE_BY_GUID = {"addresses": [{
    "object_id": 63047057,
    "object_level_id": 10,
    "object_guid": "5e78d77d-0a27-40ed-aab7-37522a9d9d09",
    "address_type": 2,
    "full_name": "Пермский край, городской округ Пермский, город Пермь, улица КИМ, дом 99а",
    "path": "1446971.95247217.1026752.1022623.63047057",
    "address_details": {"postal_code": "614070", "oktmo": "57701000001"},
    "hierarchy": [{"object_type": "house", "number": "99а", "type_name": "Дом", "type_short_name": "д.", "object_level_id": 10}],
}]}


def test_house_found_by_guid_from_real_response():
    calls = []

    def handler(method, url, kwargs):
        calls.append(url.rsplit("/", 1)[-1])
        if url.endswith("GetSpasSettings"):
            return FakeResponse({"Url": "https://fias-public-service.nalog.ru", "Token": "bfa2407b-1dc4-4714-9346-b678408eb099"})
        if url.endswith("GetAddressItemByGuid"):
            return FakeResponse(REAL_HOUSE_BY_GUID)
        if url.endswith("GetDetails"):
            return FakeResponse({"address_details": REAL_HOUSE_BY_GUID["addresses"][0]["address_details"]})
        return FakeResponse({}, 404)

    q = HouseQuery(
        region="Пермский край",
        area_parts=["г.о. Пермский", "г. Пермь"],
        place_names=["Пермь"],
        street_type="ул.",
        street_name="КИМ",
        house=HouseKey(house="99а"),
        house_guid="5e78d77d-0a27-40ed-aab7-37522a9d9d09",
    )
    house = FiasProvider(FakeHttp(handler)).find_house(q)
    assert house.guid == "5e78d77d-0a27-40ed-aab7-37522a9d9d09"
    assert house.path == "1446971.95247217.1026752.1022623.63047057"
    assert (house.postal_code, house.oktmo) == ("614070", "57701000001")
    assert "GetAddressHint" not in calls
