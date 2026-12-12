from __future__ import annotations

from .matching import (
    core_name,
    detect_kind,
    house_key_from_levels,
    normalize_flat_number,
    normalize_guid,
)
from .models import FlatRow, HouseQuery, LocationRow

_AREA_COLUMNS = (
    ("District_Type", "District_Name"),
    ("Urban_District_Type", "Urban_District_Name"),
    ("City_Type", "City_Name"),
    ("SovietVillage_Type", "SovietVillage_Name"),
    ("Locality_Type", "Locality_Name"),
    ("PlanningElement_Type", "PlanningElement_Name"),
)

_PLACE_COLUMNS = ("City_Name", "Locality_Name")

_LEVEL_COLUMNS = (
    ("Level1_Type", "Level1_Value"),
    ("Level2_Type", "Level2_Value"),
    ("Level3_Type", "Level3_Value"),
)


def _join(type_text: str, name: str) -> str:
    return " ".join(p for p in (type_text, name) if p)


def resolve_region(location: LocationRow, region_names: dict[str, str]) -> str:
    value = location.get("Region")
    if not value:
        return ""
    if value in region_names:
        return region_names[value]
    padded = value.zfill(2)
    if padded in region_names:
        return region_names[padded]
    return value


def query_from_location(
    location: LocationRow | None,
    region_names: dict[str, str],
) -> HouseQuery | None:
    if location is None:
        return None
    street_name = location.get("Street_Name")
    levels = [(location.get(t), location.get(v)) for t, v in _LEVEL_COLUMNS]
    house = house_key_from_levels(levels)
    if house.is_empty():
        return None
    area_parts = []
    for type_col, name_col in _AREA_COLUMNS:
        name = location.get(name_col)
        if name:
            area_parts.append(_join(location.get(type_col), name))
    place_names = [location.get(col) for col in _PLACE_COLUMNS if location.get(col)]
    if not street_name and not area_parts:
        return None
    return HouseQuery(
        region=resolve_region(location, region_names),
        area_parts=area_parts,
        place_names=place_names,
        street_type=location.get("Street_Type") if street_name else "",
        street_name=street_name,
        house=house,
    )


def query_for_flat(
    flat: FlatRow,
    region_names: dict[str, str],
) -> HouseQuery | None:
    parent_query = query_from_location(flat.parent_location, region_names)
    parent_guid = _house_guid(flat.parent_location)
    query = query_from_location(flat.location, region_names)
    if query is not None:
        if (
            parent_query is not None
            and parent_guid
            and parent_query.house == query.house
            and core_name(parent_query.street_name) == core_name(query.street_name)
        ):
            query.house_guid = parent_guid
        return query
    if parent_query is not None:
        parent_query.source_note = "адрес дома взят из карточки ОКС"
        parent_query.house_guid = parent_guid
    return parent_query


def _house_guid(parent: LocationRow | None) -> str:
    if parent is None or parent.get("Apartment_Value") or parent.get("NumberRoom"):
        return ""
    return normalize_guid(parent.code_fias)


def display_number(flat: FlatRow) -> str:
    if flat.number:
        return flat.number
    location = flat.location
    if location is None:
        return ""
    return " ".join(p for p in (location.get("Apartment_Type"), location.get("Apartment_Value")) if p)


def flat_number_and_kind(flat: FlatRow) -> tuple[str, str | None]:
    location = flat.location
    apartment_value = location.get("Apartment_Value") if location else ""
    apartment_type = location.get("Apartment_Type") if location else ""
    raw_number = apartment_value or flat.number
    number = normalize_flat_number(raw_number)
    if not number and flat.number:
        number = normalize_flat_number(flat.number)
    kind = detect_kind(apartment_type, flat.number)
    return number, kind


def has_room_part(flat: FlatRow) -> bool:
    location = flat.location
    return bool(location and location.get("NumberRoom"))
