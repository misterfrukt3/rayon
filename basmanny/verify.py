"""Audit coverage and exercise real address requests against a running service."""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from basmanny_service import DISTRICT, DISTRICTS, SCOPES, address_book, load_json


def audit():
    book = address_book()
    registry = [
        row for name in ("gar.json", "gar_neighbors.json", "gar_sokolniki.json", "gar_extended.json")
        for row in load_json(name, {"addresses": []})["addresses"]
    ]
    by_district = {
        district: {"addresses": 0, "garAddresses": 0, "houseCondition": 0, "yardFacts": 0, "areaFacts": 0}
        for district in DISTRICTS
    }
    for row in registry:
        key, _ = book.resolve(row["address"])
        assert key is not None and book.addresses[key]["fiasGuid"] == row["fiasGuid"], row["address"]
        district = row.get("district", DISTRICT)
        assert book.addresses[key]["district"] == district, row
        by_district[district]["garAddresses"] += 1
    stats = {
        "indexedAddresses": len(book.addresses),
        "garAddresses": len(registry),
        "buildingFacts": 0,
        "buildingCondition": 0,
        "yardFacts": 0,
        "yardCondition": 0,
        "communityAddresses": 0,
        "communityDistricts": sorted({
            *(book.addresses[key]["district"] for key in book.community),
            *(district for district, reports in book.district_community.items() if reports),
        }),
        "areaFacts": 0,
        "allScopes": 0,
        "unmatchedYardAddresses": sorted(book.unmatched_yard_addresses),
        "conflictingRegistryLinks": len(book.identity_conflicts),
        "unconfirmedHousingAddresses": sorted(book.unconfirmed_housing_addresses),
        "districts": by_district,
    }
    for key, row in book.addresses.items():
        assert book.resolve(row["address"])[0] == key, row["address"]
        registry_facts = book.registry_facts(row)
        building = [item for item in registry_facts if item["scope"] == "building"]
        yard = book.yards.get(key, ())
        area = [item for item in registry_facts if item["scope"] == "area"] + book.area_facts(row)
        stats["buildingFacts"] += bool(building)
        stats["buildingCondition"] += any(item["kind"] == "condition" for item in building)
        stats["yardFacts"] += bool(yard)
        stats["yardCondition"] += any(item["kind"] == "condition" for item in yard)
        stats["communityAddresses"] += bool(book.community.get(key))
        stats["areaFacts"] += bool(area)
        stats["allScopes"] += bool(building and yard and area)
        local = by_district[row["district"]]
        local["addresses"] += 1
        local["houseCondition"] += any(item["kind"] == "condition" for item in building)
        local["yardFacts"] += bool(yard)
        local["areaFacts"] += bool(area)
        for item in [*building, *yard, *area]:
            assert item["demo"] is False, item
            assert urlsplit(item["sourceUrl"]).scheme == "https", item["sourceUrl"]
    assert stats["areaFacts"] == stats["indexedAddresses"]
    assert all(row["garAddresses"] and row["houseCondition"] and row["yardFacts"] for row in by_district.values())
    assert set(stats["communityDistricts"]) == set(DISTRICTS)
    return stats


def post(base_url, address, endpoint="/api/address-analysis"):
    request = Request(
        base_url.rstrip("/") + endpoint,
        data=json.dumps({"address": address}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        response = urlopen(request, timeout=60)
    except HTTPError as error:
        response = error
    with response:
        return response.code, json.load(response)


def live(base_url):
    book = address_book()
    observed_yard = next(
        book.addresses[key]["address"] for key, facts in book.yards.items()
        if any(fact["kind"] == "condition" for fact in facts)
    )
    examples = {
        "browser_default": ("Гороховский переулок, 21", 200),
        "full_profile": ("Бауманская улица 33/2с1", 200),
        "dated_works": ("Покровка 35/17с1", 200),
        "dated_yard_observation": (observed_yard, 200),
        "street_without_building_details": ("Нижняя Красносельская 35", 422),
        "exact_building": ("Нижняя Красносельская 35с1", 200),
        "another_structure": ("Нижняя Красносельская 35с2", 200),
        "sparse_yard": ("Казарменный переулок, 8", 200),
        "outside_district": ("улица Арбат, 10", 404),
        "outside_district_from_mislabeled_dataset": ("Никитинская улица, 5", 404),
        "invalid": ("", 400),
    }
    district_examples = [
        "Гороховский переулок, 21",
        "1-й Басманный переулок, 5/20, стр. 1",
        "Красноказарменная улица, 12, корп. 1",
        "улица Олений Вал, 24, корп. 1",
        "1-й Коптельский переулок, 9, стр. 1",
        "1-й Гончарный переулок, 7",
        "1-й Колобовский переулок, 10, стр. 1",
        "1-я Ямская улица, 10",
        "1-й Зборовский переулок, 11",
        "1-й Кирпичный переулок, 15",
    ]
    for index, address in enumerate(district_examples, start=1):
        examples[f"district_{index}"] = (address, 200)
    examples["same_street_other_district"] = ("1-й Басманный переулок, 12", 200)
    results = {}
    for name, (address, expected) in examples.items():
        status, data = post(base_url, address)
        assert status == expected, (status, expected, address, data)
        results[name] = {"query": address, "httpStatus": status, "response": data}
        if status != 200:
            continue
        assert data["modelStatus"] == "ok", data
        assert set(data["coverage"]) == set(SCOPES)
        highlighted = [item["scope"] for item in data["items"] if item["highlight"]]
        populated = [scope for scope in SCOPES if data["coverage"][scope]["status"] == "ok"]
        assert highlighted == populated, (address, highlighted, populated)
        assert all(item["demo"] is False for item in data["items"])
        indexed = {item["id"]: item for item in data["items"]}
        assert len(indexed) == len(data["items"]), address
        assert set(data["brief"]) == set(SCOPES), address
        for scope, entries in data["brief"].items():
            assert bool(entries) == (scope in populated) and len(entries) <= 2, (address, scope)
            assert all(indexed[entry["itemId"]]["scope"] == scope and entry["text"] for entry in entries)
            if data["coverage"][scope].get("conditionStatus") == "documented":
                assert indexed[entries[0]["itemId"]]["kind"] == "condition", (address, scope)
        key, options = book.resolve(address)
        assert not options and data["addressId"] == book.addresses[key]["id"]
        assert data["district"] == book.addresses[key]["district"]
        expected_yards = {(item["text"], item["sourceUrl"]) for item in book.yards.get(key, ())}
        returned_yards = {(item["summary"], item["sourceUrl"]) for item in data["items"] if item["scope"] == "yard"}
        assert expected_yards == returned_yards, address
    assert results["full_profile"]["response"]["coverage"]["building"]["conditionStatus"] == "documented"
    assert results["dated_yard_observation"]["response"]["coverage"]["yard"]["conditionStatus"] == "documented"
    assert results["browser_default"]["response"]["coverage"]["building"]["conditionStatus"] == "documented"
    assert results["sparse_yard"]["response"]["coverage"]["yard"]["status"] == "no_data"
    assert results["exact_building"]["response"]["addressId"] != results["another_structure"]["response"]["addressId"]
    assert results["street_without_building_details"]["response"]["suggestions"]
    for index, expected in enumerate(DISTRICTS, start=1):
        response = results[f"district_{index}"]["response"]
        assert response["district"] == expected
        assert all(scope["status"] == "ok" for scope in response["coverage"].values())
    assert results["same_street_other_district"]["response"]["district"] == DISTRICT
    status, reports = post(base_url, "Гороховский переулок, 21", "/api/public-reports")
    assert status == 200 and reports["status"] == "ok" and reports["searchStatus"]
    assert all(item["verified"] is False for item in reports["items"])
    assert any(item["sourceUrl"] == "https://t.me/basmannoesamoupravlenie/11816" for item in reports["items"])
    official_links = {item["sourceUrl"] for item in results["browser_default"]["response"]["items"]}
    assert official_links.isdisjoint(item["sourceUrl"] for item in reports["items"])
    results["public_reports"] = {"query": "Гороховский переулок, 21", "httpStatus": status, "response": reports}
    report_cases = (
        ("vk_sokolniki", "Сокольническая площадь, 9", "sokolniki-9-vk-couriers", "https://vk.ru/wall431439125_3434"),
        ("vk_lefortovo", "Боровая улица, 10, корп. 2", "borovaya-10k2-vk-elevator", "https://vk.com/wall-71385713_92036"),
        ("published_lift_complaint", "Колпачный переулок, 6, стр. 4", "kolpachny-6s4-elevator", None),
        ("meschansky_hot_water", "Трифоновская улица, 55", "trifonovskaya-55-hot-water", None),
        ("tagansky_roadworks", "Большая Андроньевская улица, 20", "bolshaya-andronyevskaya-20-roadworks", None),
    )
    for name, query, identifier, original in report_cases:
        status, result = post(base_url, query, "/api/public-reports")
        assert status == 200 and result["status"] == "ok"
        item = next(item for item in result["items"] if item["id"] == identifier)
        assert item["scope"] == "address" and item["reportKind"] == "complaint" and item["verified"] is False
        assert item.get("originalUrl") == original
        results[name] = {"query": query, "httpStatus": status, "response": result}
    status, neighbor = post(base_url, "Боровая улица, 10, корп. 1", "/api/public-reports")
    assert status == 200
    assert all(item["id"] != "borovaya-10k2-vk-elevator" for item in neighbor["items"])
    if neighbor["brief"]:
        assert neighbor["brief"]["itemId"] != "borovaya-10k2-vk-elevator"
    address = "Большая Черкизовская улица, 5, корп. 1"
    status, repaired = post(base_url, address, "/api/public-reports")
    assert status == 200 and repaired["modelStatus"] == "ok"
    item = next(item for item in repaired["items"] if item["id"] == repaired["brief"]["itemId"])
    assert item["id"] == "bolshaya-cherkizovskaya-5k1-lift" and repaired["brief"]["topic"] == "Лифт"
    assert "об остановке лифта" in item["text"] and "восстановила работу лифта" in item["text"]
    assert item["sourceDate"] is None and item["verified"] is False
    results["community_repaired_lift"] = {"query": address, "httpStatus": status, "response": repaired}
    return results


def live_publishers(base_url):
    cases = (
        ("publisher_lift", "Матросская Тишина, 19, корп. 2", "Матросская Тишина, 19, корп. 1",
         "https://cipkr.ru/2026/05/05/monitoring-intsidentov-zhkh-v-rossii-i-obshhestvennaya-reaktsiya/", "2026-05-05"),
        ("publisher_facade", "Старая Басманная улица, 25, стр. 5", "Старая Басманная улица, 25, стр. 2",
         "https://mosvedomosti.ru/2021/07/24/", "2021-07-24"),
    )
    results = {}
    for name, address, neighbor, source, date in cases:
        status, response = post(base_url, address, "/api/public-reports")
        assert status == 200 and response["searchStatus"] == "ok", response
        item = next(item for item in response["items"] if item["sourceUrl"].startswith(source))
        assert item["provider"] == "publisher" and item["sourceKind"] == "article_excerpt"
        assert item["sourceDate"] == date and item["scope"] == "address" and item["verified"] is False
        assert response["modelStatus"] == "ok" and response["brief"]["itemId"] == item["id"]
        if name == "publisher_lift":
            assert response["brief"]["topic"] == "Лифт"
        assert not any(
            item["sourceUrl"].startswith(source) for entries in address_book().community.values() for item in entries
        )
        status_neighbor, neighbor_response = post(base_url, neighbor, "/api/public-reports")
        assert status_neighbor == 200 and neighbor_response["searchStatus"] in ("ok", "no_data")
        assert all(not item["sourceUrl"].startswith(source) for item in neighbor_response["items"])
        results[name] = {"query": address, "httpStatus": status, "response": response}
        results[name + "_neighbor"] = {"query": neighbor, "httpStatus": status_neighbor, "response": neighbor_response}
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Run live model requests through this service")
    parser.add_argument("--publisher-search", action="store_true", help="Also query public publishers over the network")
    parser.add_argument("--capture", type=Path, help="Write the actual results and coverage audit to JSON")
    args = parser.parse_args()
    result = {"coverage": audit()}
    print(json.dumps(result["coverage"], ensure_ascii=False, indent=2))
    if args.url:
        result["requests"] = live(args.url)
        print("All live address checks passed.")
        if args.publisher_search:
            result["requests"].update(live_publishers(args.url))
            print("Both live publication sources and neighbor checks passed.")
    if args.capture:
        args.capture.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
