"""Extract exact-address yard passports from Moscow's 2022 archive."""

import argparse
import json
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf

from basmanny_service import DISTRICTS, address_book, normalized


SOURCE = "https://www.mos.ru/upload/content/files/Prilojenie1pochva2022%2805-09-227_21%29.pdf"
COLUMNS = (17, 40, 132, 164, 220, 275, 391)
DISTRICT_LABELS = {
    normalized(district).removeprefix("район ").removesuffix(" район"): district
    for district in DISTRICTS[4:]
}


def table_rows(page):
    words = page.get_text("words")
    if not any(
        COLUMNS[4] <= word[0] < COLUMNS[5] and
        any(normalized(word[4]) in district.split() for district in DISTRICT_LABELS)
        for word in words
    ):
        return
    edges = sorted({
        (top + bottom) / 2
        for path in page.get_cdrawings()
        for left, top, right, bottom in (path["rect"],)
        if right - left > 500 and bottom - top < 0.6
    })
    rows = defaultdict(lambda: [[] for _ in range(len(COLUMNS) - 1)])
    for left, top, _, bottom, word, *_ in words:
        column = bisect_right(COLUMNS, left) - 1
        row = bisect_right(edges, (top + bottom) / 2) - 1
        if 0 <= row < len(edges) - 1 and 0 <= column < len(COLUMNS) - 1:
            rows[row][column].append(word)
    for cells in rows.values():
        yield [" ".join(cell) for cell in cells]


def extract(document, book):
    result = []
    matched = set()
    for page in document:
        for number, address, passport, _, district_name, passport_type in table_rows(page):
            district = DISTRICT_LABELS.get(normalized(district_name))
            if not district or not number.isdigit() or not passport.isdigit() or "501-ПП" not in passport_type:
                continue
            clean = re.sub(r"^(?:дворовая территория по адресу[: ]+)", "", address, flags=re.IGNORECASE)
            key, _ = book.resolve(clean)
            if key is None:
                continue
            current = book.addresses[key]
            if current["district"] != district or (key, passport) in matched:
                continue
            matched.add((key, passport))
            result.append({
                "id": "yard-archive-" + number,
                "address": current["address"],
                "district": district,
                "scope": "yard",
                "kind": "passport",
                "status": "listed",
                "sourceType": "official_document",
                "sourceTitle": "Департамент природопользования Москвы — архивный реестр объектов, 2022",
                "sourceDate": None,
                "sourceUrl": f"{SOURCE}#page={page.number + 1}",
                "demo": False,
                "text": f"В московском реестре за 2022 год у территории по этому адресу указан паспорт благоустройства № {passport}.",
            })
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with pymupdf.open(args.pdf) as document:
        rows = extract(document, address_book())
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(dict(Counter(row["district"] for row in rows)))
