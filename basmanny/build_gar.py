"""Build Moscow district address lists from the Federal Tax Service GAR snapshot."""

import argparse
import json
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET


DISTRICT_NAMES = {
    "Басманный район": "муниципальный округ Басманный",
    "Красносельский район": "муниципальный округ Красносельский",
    "район Лефортово": "муниципальный округ Лефортово",
    "район Сокольники": "муниципальный округ Сокольники",
    "Мещанский район": "муниципальный округ Мещанский",
    "Таганский район": "муниципальный округ Таганский",
    "Тверской район": "муниципальный округ Тверской",
    "район Марьина Роща": "муниципальный округ Марьина роща",
    "район Преображенское": "муниципальный округ Преображенское",
    "район Соколиная Гора": "муниципальный округ Соколиная гора",
}
GAR_URL = "https://www.nalog.gov.ru/opendata/7707329152-fias/"
TYPE_WORDS = {"влд.": "вл.", "двлд.": "домовладение"}


def records(directory, name, element, needle=None):
    path = directory / (name + ".deflate")
    inflater = zlib.decompressobj(-15)
    carried = b""
    tag = b"<" + element.encode() + b" "
    filters = (needle,) if isinstance(needle, bytes) else needle
    with path.open("rb") as compressed:
        for chunk in iter(lambda: compressed.read(256 * 1024), b""):
            lines = (carried + inflater.decompress(chunk)).split(b"/>")
            carried = lines.pop()
            for raw in lines:
                if filters and not any(term in raw for term in filters):
                    continue
                start = raw.find(tag)
                if start >= 0:
                    yield ET.fromstring(raw[start:] + b"/>").attrib
    if not inflater.eof:
        raise ValueError(f"Truncated archive member {path.name}")


def address_component(row):
    return " ".join(value for value in (row.get("NAME"), row.get("TYPENAME")) if value)


def read_gar(directory, districts, source_id):
    names = {
        item["OBJECTID"]: item for item in records(directory, "AS_ADDR_OBJ", "OBJECT")
        if item["ISACTUAL"] == "1" and item["ISACTIVE"] == "1"
    }
    districts_by_name = {DISTRICT_NAMES[district]: district for district in districts}
    ids = {key: districts_by_name[item["NAME"]] for key, item in names.items() if item["NAME"] in districts_by_name}
    assert set(ids.values()) == set(districts), ids
    path_filter = tuple(key.encode() for key in ids)
    paths = {}
    for item in records(directory, "AS_MUN_HIERARCHY", "ITEM", path_filter):
        route = item.get("PATH", "").split(".")
        district_id = next((part for part in route if part in ids), None)
        if item["ISACTIVE"] == "1" and district_id:
            paths[item["OBJECTID"]] = (route, district_id, item.get("OKTMO"))
    house_types = {
        item["ID"]: TYPE_WORDS.get(item["SHORTNAME"], item["SHORTNAME"])
        for item in records(directory, "AS_HOUSE_TYPES", "HOUSETYPE")
    }
    add_types = {
        item["ID"]: item["SHORTNAME"]
        for item in records(directory, "AS_ADDHOUSE_TYPES", "HOUSETYPE")
    }
    active_houses = {}
    for item in records(directory, "AS_HOUSES", "HOUSE", b'ISACTUAL="1" ISACTIVE="1"'):
        if item["OBJECTID"] not in paths or item["ISACTUAL"] != "1" or item["ISACTIVE"] != "1":
            continue
        route, district_id, oktmo = paths[item["OBJECTID"]]
        components = [
            address_component(names[object_id]) for object_id in route[route.index(district_id) + 1 :]
            if object_id in names
        ]
        street = ", ".join(components) or names[district_id]["NAME"]
        number = " ".join(value for value in (house_types.get(item.get("HOUSETYPE"), ""), item.get("HOUSENUM")) if value)
        parts = [street, number]
        for suffix in ("1", "2"):
            subtype = item.get("ADDTYPE" + suffix)
            subnumber = item.get("ADDNUM" + suffix)
            if subtype and subnumber:
                parts.append(" ".join((add_types.get(subtype, ""), subnumber)).strip())
        active_houses[item["OBJECTID"]] = {
            "id": "gar-" + item["OBJECTID"],
            "address": "Москва, " + ", ".join(part for part in parts if part),
            "addressSourceId": source_id,
            "fiasGuid": item["OBJECTGUID"],
            "district": ids[district_id],
            "oktmo": oktmo,
        }
    return sorted(active_houses.values(), key=lambda row: row["address"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("snapshot", help="Date of GAR snapshot in YYYY-MM-DD format")
    parser.add_argument("output", type=Path)
    parser.add_argument("--district", choices=DISTRICT_NAMES, action="append")
    args = parser.parse_args()
    source_id = f"gar-{args.snapshot}" if args.district else "gar"
    addresses = read_gar(args.source_dir, args.district or ["Басманный район"], source_id)
    output = {
        "sources": {
            source_id: {
                "title": "ФНС России · Государственный адресный реестр",
                "url": GAR_URL,
                "date": args.snapshot,
                "dateKind": "snapshot",
                "type": "public_record",
            },
        },
        "addresses": addresses,
    }
    args.output.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Active house and building entries: {len(addresses)}")
