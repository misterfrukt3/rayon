"""Extract Basmanny rows from the March 2026 DZM appendix using PyMuPDF."""

import argparse
from bisect import bisect_right
import json
from pathlib import Path
import re

import pymupdf


SOURCE_URL = "https://www.mos.ru/upload/documents/files/4577/2Prilojenie_1_k_prikazy_303_17_03_26.pdf"
SOURCE_DATE = "2026-03-17"
# The numbered columns of this Excel export use fixed bounds in PDF points.
COLUMNS = (
    50.46, 85.08, 108.12, 149.16, 193.80, 253.08, 291.96,
    409.32, 483.72, 506.04, 524.76, 545.64, 633.96, 716.10,
)
DISTRICT = "Басманный"
DISTRICT_NAMES = {
    DISTRICT: "Басманный район",
    "Красносельский": "Красносельский район",
    "Лефортово": "район Лефортово",
    "Сокольники": "район Сокольники",
}


def clinic_rows(page, districts):
    page_text = page.get_textpage()
    text = page_text.extractText()
    if not any(district in text for district in districts):
        return []

    words = page_text.extractWORDS()
    markers = [word for word in words if (
        word[4] in districts and COLUMNS[4] <= word[0] < COLUMNS[5]
    )]
    if not markers:
        return []

    row_edges = sorted({
        (top + bottom) / 2
        for path in page.get_cdrawings()
        for left, top, right, bottom in (path["rect"],)
        if right - left > 620 and bottom - top <= 0.4
    })
    rows = []
    for marker in markers:
        next_edge = bisect_right(row_edges, (marker[1] + marker[3]) / 2)
        if not 0 < next_edge < len(row_edges):
            raise ValueError(f"Cannot locate a district row on page {page.number + 1}")
        y0, y1 = row_edges[next_edge - 1:next_edge + 1]
        columns = [[] for _ in COLUMNS[1:]]
        for left, top, _, bottom, word, *_ in words:
            column = bisect_right(COLUMNS, left) - 1
            if y0 <= (top + bottom) / 2 < y1 and 0 <= column < len(columns):
                columns[column].append(word)
        cells = [" ".join(column) for column in columns]
        if cells[4] != marker[4] or not cells[0].isdigit() or not cells[1].isdigit() or not cells[8]:
            raise ValueError(f"Unexpected cells on page {page.number + 1}: {cells}")
        rows.append(cells)
    return rows


def build(document, districts):
    addresses = {}
    sources = {}
    used_ids = set()
    input_rows = 0
    for page in document:
        for row in clinic_rows(page, districts):
            input_rows += 1
            row_number, unom, _, _, district, _, address, street, house, building, structure, adult, child = row
            source_id = f"dzm-clinics-20260317-p{page.number + 1}"
            sources[source_id] = {
                "title": "Департамент здравоохранения Москвы — реестр зон обслуживания, файл за март 2026 года",
                "url": f"{SOURCE_URL}#page={page.number + 1}",
                "date": SOURCE_DATE,
                "dateKind": "snapshot",
                "type": "official_document",
            }
            address = re.sub(r"^город Москва,\s*", "Москва, ", address)
            key = address.casefold().replace("ё", "е")
            if key not in addresses:
                address_id = f"dzm-{unom}"
                if address_id in used_ids:
                    address_id = f"{address_id}-row-{row_number}"
                used_ids.add(address_id)
                addresses[key] = {
                    "id": address_id,
                    "unom": unom,
                    "address": address,
                    "district": DISTRICT_NAMES[district],
                    "street": street,
                    "house": house,
                    "building": building,
                    "structure": structure,
                    "facts": [],
                }
            record = addresses[key]
            services = []
            if adult:
                services.append(f"для взрослых — {adult}")
            if child:
                services.append(f"для детей — {child}")
            if not services:
                continue
            text = "Файл реестра зон обслуживания за март 2026 года указывает для этого адреса поликлиники " + ", ".join(services) + "."
            if any(fact["text"] == text for fact in record["facts"]):
                continue
            record["facts"].append({"kind": "service", "sourceId": source_id, "text": text, "registryRow": int(row_number)})

    if not addresses:
        raise ValueError("The appendix contained no addresses in the selected districts")
    return {"sources": sources, "addresses": sorted(addresses.values(), key=lambda record: record["address"])}, input_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, help="The original public DZM PDF")
    parser.add_argument("--district", choices=DISTRICT_NAMES, action="append")
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("clinics.json"))
    args = parser.parse_args()
    with pymupdf.open(args.pdf) as doc:
        data, input_rows = build(doc, args.district or [DISTRICT])
    path = args.output
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    partial.replace(path)
    print(f"{input_rows} rows, {len(data['addresses'])} distinct addresses")


if __name__ == "__main__":
    main()
