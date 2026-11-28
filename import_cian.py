"""Build a public catalog from an agency's own Cian feed and account."""

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from getpass import getpass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from basmanny_service import DISTRICTS, address_book
from site_catalog import validate_listings


API = "https://public-api.cian.ru"
PAGE_SIZE = 50
DETAIL_BATCH_SIZE = 20
FEED_BYTES = 48 * 1024 * 1024
API_BYTES = 1024 * 1024
MOSCOW_ADDRESS = re.compile(r"^(?:россия\s*,\s*)?(?:(?:г\.?|город)\s+)?москва(?=[\s,])", re.IGNORECASE)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CianClient:
    def __init__(self, token):
        self._token = token
        self._opener = build_opener(NoRedirect())

    def get(self, path, query):
        request = Request(
            f"{API}{path}?{urlencode(query, doseq=True)}",
            headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
        )
        with self._opener.open(request, timeout=20) as response:
            raw = response.read(API_BYTES + 1)
        if len(raw) > API_BYTES:
            raise ValueError("Ответ API превышает допустимый размер.")
        return json.loads(raw)["result"]


def published_uploads(get):
    page = 1
    seen = set()
    published = {}
    total = None
    while total is None or len(seen) < total:
        response = get("/v2/get-my-offers", {
            "page": page, "pageSize": PAGE_SIZE, "statuses": "published", "source": "upload",
        })
        expected = response["totalCount"]
        if type(expected) is not int or expected < 0 or (total is not None and expected != total):
            raise ValueError("Список объявлений изменился во время синхронизации. Повторите импорт.")
        total = expected
        announcements = response["announcements"]
        if not isinstance(announcements, list) or len(seen) + len(announcements) > total:
            raise ValueError("API вернул неполную или некорректную страницу.")
        if not announcements and len(seen) < total:
            raise ValueError("API вернул пустую страницу раньше конца списка.")
        for offer in announcements:
            identifier, owner = offer["id"], offer["userId"]
            if type(identifier) is not int or identifier < 1 or identifier in seen or type(owner) is not int:
                raise ValueError("API вернул некорректный или повторный ID объявления.")
            seen.add(identifier)
            if offer["status"] == "published" and offer["source"] == "upload":
                published[identifier] = owner
        page += 1
    return published


def published_details(get, uploads):
    identifiers = list(uploads)
    for index in range(0, len(identifiers), DETAIL_BATCH_SIZE):
        batch = identifiers[index:index + DETAIL_BATCH_SIZE]
        offers = get("/v1/get-my-offers-detail", {"offerIds": batch})["offers"]
        if not isinstance(offers, list):
            raise ValueError("Детали объявлений получены в неожиданном формате.")
        by_id = {offer["id"]: offer for offer in offers}
        if set(by_id) != set(batch) or len(offers) != len(batch):
            raise ValueError("Не удалось сверить все ID опубликованных объявлений. Повторите импорт.")
        for identifier, offer in by_id.items():
            if offer["userId"] != uploads[identifier]:
                raise ValueError("В ответах Циана расходится владелец объявления.")
            yield offer


def read_feed(path):
    with path.open("rb") as feed:
        buffer = feed.read(FEED_BYTES + 1)
    if len(buffer) > FEED_BYTES:
        raise ValueError("XML-фид превышает 48 МБ.")
    text = buffer.decode("utf-8-sig")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise ValueError("В XML-фиде найдены внешние определения.")
    root = ElementTree.fromstring(text)
    if root.tag != "Feed":
        raise ValueError("Ожидается XML-фид Циана с корневым тегом Feed.")
    records = {}
    for item in root.findall("Object"):
        external = item.findtext("ExternalId", "").strip()
        if not external or external in records:
            raise ValueError("В XML-фиде найден пустой или повторный ExternalId.")
        records[external] = item
    return records


def feed_apartment(item, stats):
    if item.findtext("IsInHiddenBase", "false").strip().lower() not in ("false", "0"):
        stats["закрытая база Циана"] += 1
        return None
    if (item.findtext("Category", "").strip() != "flatRent"
            or item.findtext("BargainTerms/LeaseTermType", "longTerm").strip() != "longTerm"
            or item.findtext("IsApartments", "false").strip().lower() not in ("false", "0")):
        stats["другая категория"] += 1
        return None
    address = item.findtext("Address", "").strip()
    if not MOSCOW_ADDRESS.match(address):
        stats["адрес вне покрытия или требует уточнения"] += 1
        return None
    key, _ = address_book().resolve(address)
    house = address_book().addresses.get(key)
    if not house or house["district"] not in DISTRICTS:
        stats["адрес вне покрытия или требует уточнения"] += 1
        return None
    try:
        rooms = int(item.findtext("FlatRoomsCount", ""))
        price = Decimal(item.findtext("BargainTerms/Price", ""))
        area = float(item.findtext("TotalArea", ""))
        currency = item.findtext("BargainTerms/Currency", "rur").strip().lower()
        if (rooms not in (1, 2, 3, 4, 5, 9) or currency != "rur"
                or not price.is_finite() or not 0 < price <= 1_000_000_000
                or price != price.to_integral_value() or not 0 < area < float("inf")):
            raise ValueError
    except (ValueError, InvalidOperation):
        stats["некорректные цена, площадь или комнаты"] += 1
        return None
    return {
        "address": house["address"],
        "district": house["district"],
        "rooms": 0 if rooms == 9 else rooms,
        "pricePerMonth": int(price),
        "area": area,
    }


def build_catalog(get, records, checked_date):
    uploads = published_uploads(get)
    seen_external = set()
    rows = []
    stats = Counter()
    for offer in published_details(get, uploads):
        external = offer.get("externalId")
        if not isinstance(external, str) or external.strip() not in records:
            stats["нет в локальном фиде"] += 1
            continue
        external = external.strip()
        if external in seen_external:
            raise ValueError("Два активных объявления Циана связаны с одним ExternalId.")
        seen_external.add(external)
        apartment = feed_apartment(records[external], stats)
        if not apartment:
            continue
        identifier = offer["id"]
        source_url = offer["url"]
        if not isinstance(source_url, str):
            raise ValueError("API вернул некорректную ссылку объявления.")
        url = urlsplit(source_url)
        if url.hostname not in ("cian.ru", "www.cian.ru") or url.path.rstrip("/") != f"/rent/flat/{identifier}":
            raise ValueError("Ссылка Циана расходится с ID объявления.")
        rows.append({**apartment, "id": f"cian-{identifier}",
                     "sourceUrl": source_url, "checkedAt": checked_date})
    if uploads and records and not seen_external:
        raise ValueError("Фид и аккаунт Циана не содержат совпадающих ExternalId.")
    accepted = validate_listings(rows)
    return list(accepted.values()), stats


def write_catalog(path, rows):
    temp_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temp_path = Path(output.name)
            json.dump(rows, output, ensure_ascii=False, indent=2)
            output.write("\n")
        temp_path.chmod(0o644)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed", type=Path, required=True, help="Локальный XML-фид агентства")
    parser.add_argument("--output", type=Path, default=Path("catalog.local.json"))
    parser.add_argument("--dry-run", action="store_true", help="Проверить импорт без записи")
    parser.add_argument("--allow-empty", action="store_true", help="Записать пустой каталог, если нет подходящих объявлений")
    args = parser.parse_args()
    try:
        if args.feed.resolve() == args.output.resolve():
            raise ValueError("Фид и итоговый каталог должны быть разными файлами.")
        records = read_feed(args.feed)
        token = os.getenv("CIAN_API_KEY", "").strip()
        if not token and sys.stdin.isatty():
            token = getpass("Ключ API Циана: ").strip()
        if not token:
            raise ValueError("Укажите ключ API Циана во вводе или в CIAN_API_KEY.")
        today = datetime.now(timezone(timedelta(hours=3))).date().isoformat()
        rows, stats = build_catalog(CianClient(token).get, records, today)
        print(f"Подходящих опубликованных квартир: {len(rows)}")
        for reason, count in sorted(stats.items()):
            print(f"{reason}: {count}")
        if args.dry_run:
            return 0
        if not rows and not args.allow_empty:
            raise ValueError("Каталог был сохранён без изменений. Для записи пустого массива используйте --allow-empty.")
        write_catalog(args.output, rows)
        print(f"Готовая выгрузка: {args.output}")
        return 0
    except HTTPError as error:
        print(f"Импорт остановлен. Циан ответил HTTP {error.code}.", file=sys.stderr)
    except (OSError, ValueError, ElementTree.ParseError, KeyError, TypeError) as error:
        print(f"Импорт остановлен. {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
