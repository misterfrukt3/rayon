"""Convert an Overpass extract and the district boundary into geo.json."""

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from basmanny_service import address_key


PLACE_TYPES = {
    "playground": "Детская площадка",
    "park": "Парк или сквер",
    "pitch": "Спортивная площадка",
    "fitness_station": "Уличные тренажёры",
    "dog_park": "Площадка для собак",
    "subway": "Станция метро",
}


def inside_ring(lat, lon, ring):
    inside = False
    for (x, y), (next_x, next_y) in zip(ring, ring[1:]):
        if (y > lat) != (next_y > lat):
            if lon < x + (lat - y) * (next_x - x) / (next_y - y):
                inside = not inside
    return inside


def convert(raw, boundary, district):
    rings = boundary["geojson"]["coordinates"]
    date = datetime.fromisoformat(raw["osm3s"]["timestamp_osm_base"].replace("Z", "+00:00"))
    snapshot = date.astimezone(timezone(timedelta(hours=3))).date().isoformat()
    relation = boundary["osm_id"]
    source_id = f"osm-{relation}" if district else "osm"
    source = {
        "title": "© Участники OpenStreetMap",
        "url": f"https://www.openstreetmap.org/relation/{relation}",
        "date": snapshot,
        "dateKind": "snapshot",
        "type": "map",
        "license": "https://www.openstreetmap.org/copyright",
    }
    addresses = {}
    places = []
    for element in raw["elements"]:
        location = element.get("center", element)
        lat, lon = location["lat"], location["lon"]
        if not inside_ring(lat, lon, rings[0]) or any(inside_ring(lat, lon, hole) for hole in rings[1:]):
            continue
        tags = element.get("tags", {})
        osm_id = f"{element['type']}/{element['id']}"
        url = f"https://www.openstreetmap.org/{osm_id}"
        coords = {"lat": round(lat, 7), "lon": round(lon, 7)}

        if tags.get("addr:street") and tags.get("addr:housenumber"):
            address = f"Москва, {tags['addr:street']}, {tags['addr:housenumber']}"
            key = address_key(address)
            if key:
                rank = ("building" in tags, element["type"] != "node")
                previous = addresses.get(key)
                if previous is None or rank > previous[0]:
                    row = {
                        "id": "osm-" + osm_id,
                        "address": address,
                        "addressSourceUrl": url,
                        **coords,
                    }
                    if district:
                        row["district"] = district
                    if tags.get("building") in {"apartments", "residential", "house"}:
                        text = "В OpenStreetMap здание отмечено как жилое."
                        levels = tags.get("building:levels", "")
                        if levels.isdecimal() and 0 < int(levels) < 100:
                            text += f" В записи указано число этажей — {levels}."
                        row["facts"] = [{
                            "sourceId": source_id, "text": text, "url": url, "kind": "map_profile",
                        }]
                    addresses[key] = (rank, row)

        kind = tags.get("leisure") or tags.get("station")
        if kind in PLACE_TYPES and tags.get("access") not in {"private", "no"}:
            label = tags.get("name:ru") or tags.get("name") or PLACE_TYPES[kind]
            if kind == "subway" and (tags.get("name:ru") or tags.get("name")):
                label = f"Метро «{label}»"
            places.append({"kind": kind, "label": label, "url": url, **coords})

    return {
        "district": district,
        "sourceId": source_id,
        "source": source,
        "addresses": [row for _, row in sorted(addresses.values(), key=lambda value: value[1]["address"])],
        "places": places,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("overpass", type=Path)
    parser.add_argument("boundary", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--district")
    args = parser.parse_args()
    result = convert(json.loads(args.overpass.read_text()), json.loads(args.boundary.read_text())[0], args.district)
    args.output.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"OpenStreetMap addresses: {len(result['addresses'])}, public-access map candidates: {len(result['places'])}")
