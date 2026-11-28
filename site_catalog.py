"""Load the public rental catalog and enforce the supported coverage."""

import json
import math
import os
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from basmanny_service import DISTRICTS, address_book


ROOT = Path(__file__).resolve().parent
PLATFORMS = {
    "cian.ru": ("Циан", re.compile(r"/rent/flat/\d+/?")),
    "www.cian.ru": ("Циан", re.compile(r"/rent/flat/\d+/?")),
    "realty.yandex.ru": ("Яндекс Недвижимость", re.compile(r"/offer/\d+/?")),
}


def validate_listings(raw):
    if not isinstance(raw, list):
        raise ValueError("The catalog must be a JSON array")
    accepted = {}
    seen_urls = set()
    for position, item in enumerate(raw, start=1):
        try:
            listing = validate_listing(item)
            if listing["id"] in accepted or listing["sourceUrl"] in seen_urls:
                raise ValueError("duplicate listing")
        except (ValueError, TypeError, KeyError) as error:
            raise ValueError(f"Catalog entry {position}: {error}") from error
        seen_urls.add(listing["sourceUrl"])
        accepted[listing["id"]] = listing
    return accepted


def validate_listing(item):
    identifier = item["id"]
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", identifier):
        raise ValueError("invalid id")
    district = item["district"]
    if district not in DISTRICTS:
        raise ValueError("district is not open")
    address = item["address"]
    if not isinstance(address, str) or not 1 <= len(address) <= 200:
        raise ValueError("invalid address")
    key, _ = address_book().resolve(address)
    house = address_book().addresses.get(key)
    if not house or house["district"] != district:
        raise ValueError("address must match a single house in that district")

    price, rooms, area = item["pricePerMonth"], item["rooms"], item["area"]
    if type(price) is not int or price <= 0 or type(rooms) is not int or not 0 <= rooms <= 15:
        raise ValueError("invalid rent or room count")
    if type(area) not in (int, float) or not math.isfinite(area) or area <= 0:
        raise ValueError("invalid floor area")
    if item.get("demo", False) is not False:
        raise ValueError("only sourced, real listings belong in this catalog")

    url = urlsplit(item["sourceUrl"])
    platform = PLATFORMS.get(url.hostname)
    if (url.scheme != "https" or not platform or not platform[1].fullmatch(url.path)
            or url.username is not None or url.password is not None or url.port not in (None, 443)):
        raise ValueError("a direct HTTPS listing URL on Cian or Yandex is required")
    released = date.fromisoformat(item["checkedAt"]).isoformat()
    result = {
        "id": identifier,
        "district": district,
        "address": address,
        "pricePerMonth": price,
        "rooms": rooms,
        "area": area,
        "demo": False,
        "source": platform[0],
        "sourceUrl": f"https://{url.hostname}{url.path.rstrip('/')}/",
        "checkedAt": released,
    }
    if house.get("lat") is not None and house.get("lon") is not None:
        result["location"] = [house["lat"], house["lon"]]
    return result


@lru_cache(maxsize=1)
def catalog_listings():
    path = Path(os.getenv("CATALOG_LISTINGS_FILE", ROOT / "catalog_listings.json"))
    return validate_listings(json.loads(path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    print(f"Verified catalog entries: {len(catalog_listings())}")
