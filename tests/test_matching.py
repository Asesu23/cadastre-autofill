import pytest

from fias_sync.matching import (
    detect_kind,
    house_key_from_levels,
    house_key_from_text,
    index_flats,
    match_flat,
    normalize_flat_number,
    normalize_guid,
)
from fias_sync.models import FiasFlat, HouseKey


@pytest.mark.parametrize(
    "raw",
    ["кв 1", "кв. 1", "1", "помещение 1", "Кв.01", "пом. 1", "КВ1", "Квартира № 1", " 1 ", "помещ.1"],
)
def test_flat_number_variants_collapse_to_one(raw):
    assert normalize_flat_number(raw) == "1"


@pytest.mark.parametrize(
    "raw, expected",
    [("кв 12-А", "12а"), ("кв 12а", "12а"), ("12A", "12а"), ("кв 3/1", "3/1"), ("", ""), (None, "")],
)
def test_flat_number_letters_and_empty(raw, expected):
    assert normalize_flat_number(raw) == expected


@pytest.mark.parametrize(
    "raw, kind",
    [("кв 1", "кв"), ("Квартира", "кв"), ("помещ. 5", "пом"), ("Комната", "ком"), ("офис 3", "оф"), ("1", None)],
)
def test_detect_kind(raw, kind):
    assert detect_kind(raw) == kind


def test_normalize_guid():
    assert normalize_guid(" {ABCDEF12-0000-0000-0000-000000000001} ") == "abcdef12-0000-0000-0000-000000000001"
    assert normalize_guid(None) == ""


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Пермский край, г. Пермь, ул. Ленина, д. 5", HouseKey(house="5")),
        ("Пермский край, г. Пермь, ул. Ленина, д. 5 к. 1", HouseKey(house="5", korpus="1")),
        ("Пермский край, г. Пермь, ул. Ленина, д. 5, к. 1", HouseKey(house="5", korpus="1")),
        ("г Пермь, ул Ленина, д 5/1", HouseKey(house="5/1")),
        ("г Пермь, ул Ленина, д 5 к 2 стр 3", HouseKey(house="5", korpus="2", stroenie="3")),
        ("г Пермь, ул Ленина, д 5А", HouseKey(house="5а")),
        ("г Пермь, ул Ленина, д 5, кв 3", HouseKey()),
        ("г Пермь, ул Ленина, д 5, пом 12", HouseKey()),
        ("Пермский край, д. Ивановка", HouseKey()),
        ("г Пермь, д Ивановка, ул Мира, д 3", HouseKey(house="3")),
        ("", HouseKey()),
    ],
)
def test_house_key_from_text(text, expected):
    assert house_key_from_text(text) == expected


def test_house_key_from_levels_by_type_name():
    levels = [("Дом", "5"), ("Корпус", "1"), ("Строение", "2")]
    assert house_key_from_levels(levels) == HouseKey(house="5", korpus="1", stroenie="2")


def test_house_key_from_levels_positional_fallback():
    levels = [("101", "7"), ("102", "2"), ("", "")]
    assert house_key_from_levels(levels) == HouseKey(house="7", korpus="2")


def test_house_key_from_levels_abbreviations():
    levels = [("д", "10"), ("к", "А"), ("стр", "4")]
    assert house_key_from_levels(levels) == HouseKey(house="10", korpus="а", stroenie="4")


def _flat(guid, number, type_name=""):
    return FiasFlat(guid=guid, number=number, type_name=type_name)


def test_match_unique():
    index = index_flats([_flat("g1", "1", "кв."), _flat("g2", "2", "кв.")])
    flat, state = match_flat("2", "кв", index)
    assert state == "ok" and flat.guid == "g2"


def test_match_missing():
    index = index_flats([_flat("g1", "1", "кв.")])
    assert match_flat("9", None, index) == (None, "none")


def test_match_disambiguates_by_kind():
    index = index_flats([_flat("g1", "1", "кв."), _flat("g2", "1", "помещ.")])
    flat, state = match_flat("1", "пом", index)
    assert state == "ok" and flat.guid == "g2"
    assert match_flat("1", None, index) == (None, "ambiguous")


def test_index_deduplicates_same_guid():
    index = index_flats([_flat("g1", "кв. 1"), _flat("g1", "1")])
    assert len(index["1"]) == 1
