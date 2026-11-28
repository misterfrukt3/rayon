"""Attach exact-address public GIS ЖКХ registry facts to the housing index."""

import argparse
import json
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


SITE = "https://dom.gosuslugi.ru"
API = SITE + "/homemanagement/api/rest/services/houses/public/houses/searchByFiasHouseCodeList/"
SOURCE_ID = "gis-housing"
SOURCE = {
    "title": "ГИС ЖКХ — реестр объектов жилищного фонда",
    "url": SITE + "/#!/houses",
    "date": None,
    "dateKind": "updated",
}
BASMANNY_OKTMO = "45375000"
FIAS_GUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.I)


def houses_by_fias(guids):
    by_fias = defaultdict(list)
    for start in range(0, len(guids), 20):
        batch = guids[start:start + 20]
        url = API + ",".join(batch) + "?useReadOnlyDataSource=true"
        request = Request(url, headers={"Accept": "application/json"})
        for attempt in range(3):
            try:
                with urlopen(request, timeout=12) as response:
                    records = json.load(response)["houseList"]
                break
            except (TimeoutError, URLError):
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)
        for row in records:
            guid = (row.get("house") or {}).get("code")
            if guid in batch and row.get("status") == "APPROVED":
                by_fias[guid].append(row)
        time.sleep(0.25)
    return by_fias


def house_fact(row, kind, text):
    updated = row.get("lastUpdateDate")
    when = datetime.strptime(updated, "%d.%m.%Y").date().isoformat() if updated else None
    gis_guid = row["guid"]
    type_code = row["houseType"]["code"]
    return {
        "sourceId": SOURCE_ID,
        "kind": kind,
        "text": text,
        "url": f"{SITE}/#!/house-view?guid={gis_guid}&typeCode={type_code}",
        "date": when,
        "dateKind": "updated",
    }


def update_houses(catalog, by_fias):
    catalog["sources"][SOURCE_ID] = SOURCE
    status_counts = Counter()
    for house in catalog["addresses"]:
        facts = [fact for fact in house.get("facts", []) if fact["sourceId"] != SOURCE_ID]
        house["facts"] = facts
        oktmo = house.get("oktmo") or BASMANNY_OKTMO
        candidates = [
            row for row in by_fias.get(house.get("fiasGuid"), ())
            if (row.get("oktmo") or {}).get("code") == oktmo and row.get("houseType")
        ]
        if len(candidates) != 1:
            status_counts["no_exact_gis_record" if not candidates else "ambiguous_gis_record"] += 1
            continue
        row = candidates[0]
        house["gisGuid"] = row["guid"]
        condition = (row.get("houseCondition") or {}).get("value")
        if condition:
            status_counts[condition] += 1
            facts.insert(0, house_fact(row, "condition", f"В карточке ГИС ЖКХ указан статус дома «{condition}»."))
        else:
            status_counts["no_published_condition"] += 1
        if not any(fact["kind"] == "profile" for fact in facts):
            year = row.get("buildingYear")
            if year and str(year).isdigit() and int(year) > 0:
                facts.append(house_fact(row, "profile", f"В карточке ГИС ЖКХ указан {year} год постройки."))
    return status_counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path, nargs="?", default=Path(__file__).with_name("addresses.json"))
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    guids = sorted({
        house["fiasGuid"] for house in catalog["addresses"]
        if FIAS_GUID.fullmatch(house.get("fiasGuid") or "")
    })
    results = houses_by_fias(guids)
    counts = update_houses(catalog, results)
    pending = args.catalog.with_suffix(".json.tmp")
    pending.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(args.catalog)
    print(f"Exact GIS registry matches for {len(results)} FIAS GUIDs. {dict(counts)}")


if __name__ == "__main__":
    main()
