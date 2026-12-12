from __future__ import annotations

import sqlite3
from pathlib import Path

LOCATION_COLUMNS = (
    "ID", "Code_FIAS", "Postal_Code", "Code_OKTMO", "Region", "District_Name", "District_Type",
    "City_Name", "City_Type", "SovietVillage_Name", "SovietVillage_Type", "Urban_District_Name",
    "Urban_District_Type", "PlanningElement_Name", "PlanningElement_Type", "Locality_Name",
    "Locality_Type", "Street_Name", "Street_Type", "Level1_Type", "Level1_Value", "Level2_Type",
    "Level2_Value", "Level3_Type", "Level3_Value", "Apartment_Type", "Apartment_Value", "NumberRoom",
)


def create_project(
    path: Path,
    flats: list[dict],
    locations: list[dict],
    guid_ids: bool = False,
    oks_location: str | None = None,
) -> None:
    connection = sqlite3.connect(path)
    cursor = connection.cursor()
    id_type = "TEXT PRIMARY KEY" if guid_ids else "INTEGER PRIMARY KEY"
    columns = ", ".join(f"{c} TEXT" if c != "ID" else f"ID {id_type}" for c in LOCATION_COLUMNS)
    cursor.execute(f"CREATE TABLE Locations ({columns})")
    cursor.execute(
        "CREATE TABLE Flats (ID INTEGER PRIMARY KEY, OKS_ID INTEGER, Nn INTEGER, Flat_Number TEXT, "
        "Flat_Type INTEGER, Flat_Name TEXT, Cadastral_Number TEXT, Location_ID TEXT)"
    )
    cursor.execute("CREATE TABLE OKS (ID INTEGER PRIMARY KEY, Location_OKS_ID TEXT)")
    cursor.execute("CREATE TABLE OKSLocations (ID INTEGER PRIMARY KEY, Oks_ID INTEGER, Nn INTEGER, Location_ID TEXT)")
    cursor.execute("CREATE TABLE d_RegionsRF (ID TEXT, Content TEXT)")
    cursor.execute("INSERT INTO d_RegionsRF VALUES ('59', 'Пермский край')")
    cursor.execute("INSERT INTO OKS VALUES (1, NULL)")
    if oks_location is not None:
        cursor.execute("INSERT INTO OKSLocations VALUES (1, 1, 1, ?)", (oks_location,))
    for location in locations:
        names = list(location)
        cursor.execute(
            f"INSERT INTO Locations ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
            [location[n] for n in names],
        )
    for flat in flats:
        cursor.execute(
            "INSERT INTO Flats (ID, OKS_ID, Nn, Flat_Number, Flat_Type, Flat_Name, Cadastral_Number, Location_ID) "
            "VALUES (?, 1, ?, ?, 0, ?, '', ?)",
            (flat["id"], flat["id"], flat["number"], flat.get("name", f"Помещение - {flat['id']}, жилое"), flat["location"]),
        )
    connection.commit()
    connection.close()


def house_location(location_id: int, apartment: str, guid: str = "", postal: str = "", house: str = "5") -> dict:
    return {
        "ID": location_id,
        "Code_FIAS": guid,
        "Postal_Code": postal,
        "Region": "59",
        "City_Name": "Пермь",
        "City_Type": "г",
        "Street_Name": "Ленина",
        "Street_Type": "ул",
        "Level1_Type": "Дом",
        "Level1_Value": house,
        "Apartment_Type": "Квартира",
        "Apartment_Value": apartment,
    }
