"""Build a housing index from the FRT Moscow CSV exports.

Download КР 1.1, КР 1.2 and КР 1.3 for Moscow from the FRT open-data page.
Then pass the three ZIP paths in that order. Use --neighbors for the
Krasnoselsky, Lefortovo and Sokolniki districts.
"""

import argparse
import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile


FRT_BASE = "https://xn--80adsazqn.xn--p1aee.xn--p1ai"
FRT_REPORTS = {
    "frt-profile": (184, "ППК ФРТ — многоквартирные дома в программе капремонта (КР 1.1)"),
    "frt-elements": (269, "ППК ФРТ — конструктивные элементы и инженерные системы (КР 1.2)"),
    "frt-repair": (354, "ППК ФРТ — работы по капитальному ремонту (КР 1.3)"),
}
BASMANNY = {("Басманный", "45375000"): "Басманный район"}
NEIGHBORS = {
    ("Красносельский", "45378000"): "Красносельский район",
    ("Лефортово", "45388000"): "район Лефортово",
    ("Сокольники", "45315000"): "район Сокольники",
}
EXTENDED = {
    ("Мещанский", "45379000"): "Мещанский район",
    ("Таганский", "45381000"): "Таганский район",
    ("Тверской", "45382000"): "Тверской район",
    ("Марьина Роща", "45357000"): "район Марьина Роща",
    ("Марьина роща", "45357000"): "район Марьина Роща",
    ("Преображенское", "45316000"): "район Преображенское",
    ("Соколиная Гора", "45314000"): "район Соколиная Гора",
    ("Соколиная гора", "45314000"): "район Соколиная Гора",
}
EMPTY_GUID = "00000000-0000-0000-0000-000000000000"
ENTRANCE_SUFFIX = re.compile(r"\s+\(подъезд(?:ы)?\s+[\d-]+\)$", re.IGNORECASE)
ADDRESS = re.compile(
    r"^(?P<street>.+?)\s+(?P<house>\d+[а-яa-z]?(?:[/-]\d+[а-яa-z]?)*)"
    r"(?:\s+к\.\s*(?P<building>\d+[а-яa-z]?(?:-\d+[а-яa-z]?)*|[а-яa-z]))?"
    r"(?:\s+с\.\s*(?P<structure>\d+[а-яa-z]?))?$",
    re.IGNORECASE,
)
STREET_TYPES = {
    "ул.": "улица",
    "пер.": "переулок",
    "пр.": "проезд",
    "наб.": "набережная",
    "бульв.": "бульвар",
    "туп.": "тупик",
    "пл.": "площадь",
    "шоссе": "шоссе",
}
STREET_ADJECTIVES = {
    "Б.": ("Большой", "Большая"),
    "М.": ("Малый", "Малая"),
    "Нов.": ("Новый", "Новая"),
    "Стар.": ("Старый", "Старая"),
    "Нижн.": ("Нижний", "Нижняя"),
    "Верхн.": ("Верхний", "Верхняя"),
}


def archive_rows(path, report, districts):
    with ZipFile(path) as archive:
        names = archive.namelist()
        match = re.fullmatch(rf"export-kr1_{report}-77-(\d{{8}})\.csv", names[0]) if len(names) == 1 else None
        if not match:
            raise ValueError(f"Expected FRT Moscow export КР 1.{report}: {path}")
        snapshot = datetime.strptime(match[1], "%Y%m%d").date()
        with io.TextIOWrapper(archive.open(names[0]), encoding="utf-8-sig") as source:
            rows = csv.DictReader(source, delimiter=";")
            return snapshot, [
                row for row in rows if (row["mun_obr"], row["mun_obr_oktmo"]) in districts
            ]


def display_street(street):
    if street == "Почтовая Б.":
        street += " ул."
    name, short_type = street.rsplit(" ", 1)
    if name == "Сокольническ.Слободка":
        name = "Сокольническая Слободка"
    street_type = STREET_TYPES[short_type]
    parts = name.split()
    if parts[-1] in STREET_ADJECTIVES:
        masculine, feminine = STREET_ADJECTIVES[parts.pop()]
        parts.insert(0, feminine if street_type in {"улица", "набережная", "площадь"} else masculine)
    if re.fullmatch(r"\d+-(?:й|я)", parts[-1]) or parts[-1] == "Академика":
        parts.insert(0, parts.pop())
    name = " ".join(parts)
    return f"{street_type} {name}" if street_type in {"улица", "набережная", "площадь", "шоссе"} else f"{name} {street_type}"


def address_fields(raw_address):
    matched = ADDRESS.fullmatch(raw_address)
    if not matched:
        raise ValueError(f"Unexpected FRT address: {raw_address}")
    fields = {name: value for name, value in matched.groupdict().items() if value}
    fields["street"] = display_street(fields["street"])
    parts = ["Москва", fields["street"], f"д. {fields['house']}"]
    if "building" in fields:
        parts.append(f"корп. {fields['building']}")
    if "structure" in fields:
        parts.append(f"стр. {fields['structure']}")
    fields["address"] = ", ".join(parts)
    fields["aliases"] = [raw_address]
    return fields


def fact(source_id, kind, text):
    return {"sourceId": source_id, "kind": kind, "text": text}


def fias_guid(value):
    return value if value and value != EMPTY_GUID else None


def profile_facts(row):
    year = row["commission_year"]
    floors = row["number_floors_max"]
    area = row["total_sq"].removesuffix(",00")
    text = f"Год ввода дома в эксплуатацию по выгрузке ФРТ — {year}. Этажность (максимум) — {floors}."
    if area and float(area.replace(",", ".")) > 0:
        text += f" Общая площадь здания — {area} м²."
    yield fact("frt-profile", "profile", text)

    included = row["inclusion_date_to_program"]
    excluded = row["exclude_date_from_program"]
    if excluded:
        yield fact("frt-profile", "repair_program", f"Дата исключения дома из региональной программы капремонта — {excluded}.")
    elif included:
        yield fact("frt-profile", "repair_program", f"Дата включения дома в региональную программу капремонта — {included}.")


def element_fact(rows):
    lifts = {
        row["construction_element_code"]: row["lift_type"]
        for row in rows
        if row["lift_type"] and not row["decommissioning_date"]
    }
    lift_types = Counter(lifts.values())
    details = []
    if lift_types:
        lift_list = "; ".join(f"{kind} — {count}" for kind, count in sorted(lift_types.items()))
        details.append(f"Лифты без указанной в реестре даты вывода из эксплуатации ({lift_list}).")
    roofs = {row["roof_type"] for row in rows if row["roof_type"]}
    if len(roofs) == 1:
        details.append(f"Тип кровли — {roofs.pop()}.")
    if details:
        return fact("frt-elements", "facilities", " ".join(details))


def parse_work_date(value):
    return datetime.strptime(value, "%d.%m.%Y").date()


def repair_facts(rows, snapshot):
    completed = defaultdict(set)
    pending = defaultdict(set)
    for row in rows:
        work = row["service_type"].strip()
        if not work.startswith(("ремонт", "замена", "установка", "восстановление")):
            continue
        # Engineering inventories can contain repeated records for different parts of the same work.
        actual_date = row["fact_date_services_finished"]
        if actual_date:
            when = parse_work_date(actual_date)
            if when <= snapshot:
                completed[when].add(work)
        elif row["service_date"].isdigit() and int(row["service_date"]) >= snapshot.year:
            pending[int(row["service_date"])].add(work)

    if completed:
        when = max(completed)
        work = "; ".join(sorted(completed[when])[:3])
        text = f"В выгрузке указано фактическое завершение работ {when:%d.%m.%Y} ({work})."
        yield fact("frt-repair", "repair", text)
    if pending:
        year = min(pending)
        work = "; ".join(sorted(pending[year])[:3])
        text = f"В программе указан {year} год ({work}). Для этих работ в выгрузке нет даты завершения."
        yield fact("frt-repair", "repair_plan", text)


def build(profiles_path, elements_path, repairs_path, districts=BASMANNY, registry=None):
    snapshot, profiles = archive_rows(profiles_path, 1, districts)
    elements_date, elements = archive_rows(elements_path, 2, districts)
    repairs_date, repairs = archive_rows(repairs_path, 3, districts)
    if snapshot != elements_date or snapshot != repairs_date:
        raise ValueError("Pass three exports from the same date")
    elements_by_house = defaultdict(list)
    repairs_by_house = defaultdict(list)
    for row in elements:
        elements_by_house[row["mkd_code"]].append(row)
    for row in repairs:
        repairs_by_house[row["mkd_code"]].append(row)

    sources = {
        source_id: {"title": title, "url": f"{FRT_BASE}/opendata/export/{number}", "date": snapshot.isoformat(), "dateKind": "snapshot"}
        for source_id, (number, title) in FRT_REPORTS.items()
    }
    addresses = []
    split_records = defaultdict(list)
    if registry is not None:
        by_guid = {row["fiasGuid"]: row for row in registry["addresses"]}
        unique = Counter(row["houseguid"] for row in profiles)
    for row in profiles:
        code = row["mkd_code"]
        district = districts[row["mun_obr"], row["mun_obr_oktmo"]]
        if registry is not None:
            house_guid = row["houseguid"]
            registered = by_guid.get(house_guid)
            if not registered or registered["district"] != district or unique[house_guid] != 1:
                continue
            if ENTRANCE_SUFFIX.search(row["address"]):
                continue
            address = {"address": registered["address"]}
        elif ENTRANCE_SUFFIX.search(row["address"]):
            raw_address = ENTRANCE_SUFFIX.sub("", row["address"])
            split_records[district, raw_address].append(row)
            continue
        else:
            address = address_fields(row["address"])
        facts = list(profile_facts(row))
        facilities = element_fact(elements_by_house[code])
        if facilities:
            facts.append(facilities)
        facts.extend(repair_facts(repairs_by_house[code], snapshot))
        addresses.append({
            "id": f"frt-{code}", **address, "district": district,
            "fiasGuid": fias_guid(row["houseguid"]), "facts": facts,
        })
    for (district, raw_address), rows in split_records.items():
        guids = {row["houseguid"] for row in rows}
        years = {row["commission_year"] for row in rows}
        floors = {row["number_floors_max"] for row in rows}
        if any(len(values) != 1 for values in (guids, years, floors)):
            raise ValueError(f"Conflicting house identifiers or profiles for {raw_address}")
        # Entrance-specific areas and works do not describe the whole building.
        text = (
            f"Для всех учтённых в выгрузке подъездов указан {years.pop()} год ввода "
            f"и одинаковая максимальная этажность — {floors.pop()}."
        )
        addresses.append({
            "id": f"frt-{min(row['mkd_code'] for row in rows)}", **address_fields(raw_address),
            "district": district, "fiasGuid": fias_guid(guids.pop()),
            "facts": [fact("frt-profile", "profile", text)],
        })
    if not addresses or len({entry["id"] for entry in addresses}) != len(addresses):
        raise ValueError("Empty or non-unique housing index")
    return {"sources": sources, "addresses": addresses}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", type=Path)
    parser.add_argument("elements", type=Path)
    parser.add_argument("repairs", type=Path)
    parser.add_argument("--neighbors", action="store_true")
    parser.add_argument("--extended-registry", type=Path, help="GAR snapshot for the six additional districts")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    mode, districts = ("addresses_neighbors.json", NEIGHBORS) if args.neighbors else ("addresses.json", BASMANNY)
    registry = None
    if args.extended_registry:
        mode, districts = "addresses_extended.json", EXTENDED
        registry = json.loads(args.extended_registry.read_text(encoding="utf-8"))
    result = build(args.profiles, args.elements, args.repairs, districts, registry)
    output = args.output or Path(__file__).with_name(mode)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(result['addresses'])} addresses → {output}")


if __name__ == "__main__":
    main()
