"""Search indexed publications and configured VK walls for an exact house."""

import base64
import binascii
import hashlib
import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import partial
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from basmanny_service import ADDRESS_PATTERN, STREET_TYPES, address_key, normalized


YANDEX_ENDPOINT = "https://searchapi.api.cloud.yandex.net/v2/web/search"
VK_ENDPOINT = "https://api.vk.com/method/wall.search"
PUBLISHERS = (
    ("mosvedomosti.ru", "Московские ведомости"),
    ("moskvichmag.ru", "Москвич Mag"),
    ("cipkr.ru", "ЦИПКР — мониторинг жалоб на ЖКХ"),
)
VK_HOSTS = {"vk.com", "m.vk.com", "www.vk.com", "vk.ru", "m.vk.ru"}
EXCLUDED_HOSTS = {"t.me", "telegram.me", "telegram.org", "t.iss.one", "tgstat.ru", "tgstat.com", "telemetr.io", "search-t.me"}
REQUEST_TIMEOUT = 4
MAX_RESPONSE_BYTES = 512_000
MAX_RESULTS = 6
MAX_EXCERPT_WORDS = 22
MOSCOW_TIME = timezone(timedelta(hours=3))

CITY_PATTERN = re.compile(r"\b(?:москв(?:а|е|ы|у|ой|ою)|москвич[а-я]*|басманн[а-я]+ район[а-я]*)\b")
HOUSING_PATTERN = re.compile(
    r"\b(?:двор|лифт|подъез|убор|благоустрой|вывоз|жильц|жител|шум|протеч|запах|парков|"
    r"контейнер|тротуар|детск|жалоб|ремонт|ржав|горяч[а-я]+ вод|карниз|фасад|обруш)"
)
PROBLEM_PATTERN = re.compile(
    r"\b(?:жалоб|жалу|пожалова|возму|несогласован|прорв|обруш|зато[пл]|протеч|полом|слом|ржав|"
    r"неисправ|шум|торчит|провис|развал|не (?:работ|убир|вывоз)|выш[её]л из строя|выходит из строя)"
)
STREET_TYPE_PATTERN = "|".join(re.escape(key) for key in sorted(STREET_TYPES, key=len, reverse=True))
FRAGMENT_SEPARATOR = re.compile(r"(?:\.{2,}|…)\s*|[!?]+\s+|(?<=[а-яё]{4})\.\s+(?=[А-ЯЁ])")
UNIT_SUFFIX = re.compile(r"^[\s,]*(?:и\s+|[/]\s*)?(?:корпус|корп|строение|стр|[ксkc])\.?\s*\d")
OTHER_LOCATION = re.compile(
    r"\b(?:дом|д\.|корпус|корп\.|строение|стр\.|к\.|с\.)\s*\d"
    r"|\bсоседн[а-я]+\s+(?:дом|корпус|строен|подъезд)"
)
PHONE_OR_EMAIL = re.compile(r"(?:\+7|8)(?:[\s()\-]*\d){10}\b|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}")


def clean_text(text):
    return " ".join(text.split())


def location_pattern(target):
    street, _, _, _, _ = target
    street_name = r"\s+".join(re.escape(word) for word in street.split())
    street_form = rf"(?:(?:{STREET_TYPE_PATTERN})\.?\s+)?{street_name}(?:\s+(?:{STREET_TYPE_PATTERN})\.?)?"
    # All house, корпус and строение tokens use the same grammar as the primary address lookup.
    return re.compile(
        r"(?<![\w-])"
        + ADDRESS_PATTERN.pattern.replace(r"(?P<street>.+?)", f"(?P<street>{street_form})")
        + r"(?![\w-]|\s*[/.-]\s*\d)"
    )


def matching_excerpt(text, target, pattern, *, context="", local_wall=False, problem_only=False):
    text = clean_text(text)
    if not local_wall and not CITY_PATTERN.search(normalized(text + " " + context)):
        return None
    for fragment in FRAGMENT_SEPARATOR.split(text):
        phrase = normalized(fragment)
        if not HOUSING_PATTERN.search(phrase):
            continue
        matches = list(pattern.finditer(phrase))
        if len(matches) != 1:
            continue
        hit = matches[0]
        detected = address_key(hit.group())
        if not detected or detected[0] != target[0] or detected[2:] != target[2:]:
            continue
        if detected[1] and detected[1] != target[1]:
            continue
        if UNIT_SUFFIX.match(phrase[hit.end():]):
            continue
        surrounding = phrase[:hit.start()] + " " + phrase[hit.end():]
        if OTHER_LOCATION.search(surrounding):
            continue
        # A short contiguous excerpt keeps the address and nearby context together.
        words = list(re.finditer(r"\S+", fragment))
        address_end = sum(match.start() < hit.end() for match in words)
        start = max(0, address_end - MAX_EXCERPT_WORDS // 2)
        end = min(len(words), start + MAX_EXCERPT_WORDS)
        if end - start < MAX_EXCERPT_WORDS:
            start = max(0, end - MAX_EXCERPT_WORDS)
        excerpt = fragment[words[start].start():words[end - 1].end()].strip(" ,;")
        if problem_only and end < len(words) and ";" in excerpt:
            complete = excerpt.rsplit(";", 1)[0]
            if hit.end() <= words[start].start() + len(complete) and PROBLEM_PATTERN.search(normalized(complete)):
                excerpt = complete
        if len(excerpt) < 24 or PHONE_OR_EMAIL.search(excerpt):
            continue
        if problem_only and not PROBLEM_PATTERN.search(normalized(excerpt)):
            continue
        return ("…" if start else "") + excerpt + ("…" if end < len(words) else "")
    return None


def public_url(value):
    try:
        url = urlsplit(value)
        host = url.hostname
        if (
            url.scheme != "https" or not host or "." not in host
            or url.username is not None or url.password is not None or url.port not in (None, 443)
            or any(host == domain or host.endswith("." + domain) for domain in EXCLUDED_HOSTS)
        ):
            return None
    except ValueError:
        return None
    query = urlencode([
        (key, value) for key, value in parse_qsl(url.query)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "yclid"}
    ])
    return urlunsplit(("https", host, url.path or "/", query, "")), host


def report(url, provider, text, date=None):
    link = public_url(url)
    if not link:
        return None
    url, host = link
    title = "Публикация ВКонтакте" if host in VK_HOSTS else f"Публикация на {host}"
    return {
        "id": "report-" + hashlib.sha256(url.encode()).hexdigest()[:16],
        "sourceTitle": title,
        "sourceUrl": url,
        "sourceDate": date,
        "dateKind": "publication" if date else None,
        "text": text,
        "sourceType": "public_search",
        "provider": provider,
        "sourceKind": "community_post" if provider == "vk" else "search_snippet",
        "verified": False,
    }


def request_json(request):
    with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("Search response exceeds the size limit")
    return json.loads(raw)


class ArticleText(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.parts = []
        self.skipped_tag = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if not self.skipped_tag and tag in ("script", "style", "figure"):
            self.skipped_tag = tag
        if not self.skipped_tag and tag in ("p", "li", "br", "blockquote", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == self.skipped_tag:
            self.skipped_tag = None
        if not self.skipped_tag and tag in ("p", "li", "blockquote"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipped_tag:
            self.parts.append(re.sub(r"[\r\n\t]+", " ", data))

    def paragraphs(self):
        return [clean_text(line) for line in "".join(self.parts).splitlines() if line.strip()]


def search_publisher(host, title, target, pattern, district):
    street, _, house, _, _ = target
    # WordPress matches substrings. Search common street adjectives without their case ending.
    street_query = re.sub(r"([а-я]{4,})(?:ая|яя)\b", r"\1", street)
    query = urlencode({
        "search": f"{street_query} {house.removeprefix('вл-')}",
        "per_page": "5",
        "_fields": "date,link,title,content",
    })
    request = Request(
        f"https://{host}/wp-json/wp/v2/posts?{query}",
        headers={"Accept": "application/json", "User-Agent": "MASH-RAYON/1.0"},
    )
    posts = request_json(request)
    if not isinstance(posts, list):
        raise ValueError("Expected a list of public articles")
    reports = []
    for post in posts:
        link = public_url(post["link"])
        content = post["content"]
        if not link or link[1] != host or content.get("protected"):
            continue
        paragraphs = ArticleText(content["rendered"]).paragraphs()
        # For a Moscow publication use the introduction as location context.
        headline = clean_text(unescape(post["title"]["rendered"]))
        context = headline + " " + " ".join(paragraphs[:3])[:900]
        district_name = normalized(district).removeprefix("район ").removesuffix(" район")
        for paragraph in paragraphs:
            if host == "cipkr.ru":
                # The national roundup names each location. Use only a paragraph headed by the exact district.
                if not normalized(paragraph).startswith((district_name + ",", district_name + ":")):
                    continue
                context = "Москва"
            text = matching_excerpt(paragraph, target, pattern, context=context, problem_only=True)
            if not text:
                continue
            date = post["date"][:10]
            date = date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else None
            item = report(link[0], "publisher", text, date)
            item.update(sourceTitle=title, sourceKind="article_excerpt")
            reports.append(item)
            break
    return reports


def parse_yandex_result(response, target, pattern, *, vk_only):
    xml = base64.b64decode(response["rawData"], validate=True)
    if re.search(br"<!\s*(?:ENTITY|DOCTYPE)", xml, re.IGNORECASE):
        raise ValueError("Unexpected XML definition in search result")
    root = ElementTree.fromstring(xml)
    error = root.find(".//error")
    if error is not None:
        if error.get("code") == "15":
            return []
        raise ValueError("Search returned an XML error")
    reports = []
    for node in root.findall(".//doc"):
        link = public_url(node.findtext("url") or "")
        if not link:
            continue
        url, host = link
        if vk_only and host not in VK_HOSTS:
            continue
        title = node.find("title")
        context = "".join(title.itertext()) if title is not None else ""
        for passage in node.findall("./passages/passage"):
            text = matching_excerpt("".join(passage.itertext()), target, pattern, context=context)
            if text:
                reports.append(report(url, "yandex", text))
                break
    return reports


def search_yandex(address, key, folder, target, pattern, *, vk_only):
    query = f"{address} (жалоба | отзыв | шум | лифт | мусор | парковка | двор)"
    if vk_only:
        query += " (site:vk.com | site:vk.ru)"
    request = Request(
        YANDEX_ENDPOINT,
        data=json.dumps({
            "query": {
                "searchType": "SEARCH_TYPE_RU",
                "queryText": query,
                "fixTypoMode": "FIX_TYPO_MODE_OFF",
                "familyMode": "FAMILY_MODE_MODERATE",
            },
            "groupSpec": {"groupMode": "GROUP_MODE_FLAT", "groupsOnPage": "12", "docsInGroup": "1"},
            "maxPassages": "3",
            "region": "213",
            "folderId": folder,
            "responseFormat": "FORMAT_XML",
        }, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Api-Key " + key, "Content-Type": "application/json"},
    )
    return parse_yandex_result(request_json(request), target, pattern, vk_only=vk_only)


def search_vk(domain, token, target, pattern):
    street, _, house, _, _ = target
    request = Request(
        VK_ENDPOINT,
        data=urlencode({
            "domain": domain,
            "query": f"{street} {house.removeprefix('вл-')}",
            "count": "15",
            "v": "5.199",
            "access_token": token,
        }).encode("ascii"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    posts = request_json(request)["response"]["items"]
    reports = []
    for post in posts:
        # The configuration lists community walls. Ignore personal-profile walls and linked repost content.
        owner, post_id = post.get("owner_id"), post.get("id")
        if type(owner) is not int or owner >= 0 or type(post_id) is not int or post_id <= 0:
            continue
        text = matching_excerpt(post.get("text") or "", target, pattern, local_wall=True)
        if not text:
            continue
        timestamp = post.get("date")
        date = (
            datetime.fromtimestamp(timestamp, MOSCOW_TIME).date().isoformat()
            if type(timestamp) is int and 0 < timestamp <= 4_102_444_800
            else None
        )
        reports.append(report(f"https://vk.com/wall{owner}_{post_id}", "vk", text, date))
    return reports


def search_public_reports(address, district):
    """Accept a canonical Moscow house address from the local registry."""
    target = address_key(address)
    if not target:
        return {"status": "no_data", "items": []}
    pattern = location_pattern(target)
    key = os.getenv("YANDEX_SEARCH_API_KEY")
    folder = os.getenv("YANDEX_SEARCH_FOLDER_ID")
    token = os.getenv("VK_SEARCH_TOKEN")
    communities = dict.fromkeys(os.getenv("VK_SEARCH_COMMUNITIES", "").split(","))
    jobs = []
    if token:
        domains = [domain for item in communities if re.fullmatch(r"[a-zA-Z0-9_.]{3,64}", domain := item.strip())]
        jobs.extend(("vk", partial(search_vk, domain, token, target, pattern)) for domain in domains[:4])
    if key and folder:
        jobs.extend(
            ("yandex", partial(search_yandex, address, key, folder, target, pattern, vk_only=only))
            for only in (True, False)
        )
    if os.getenv("PUBLICATION_SEARCH", "1") != "0":
        jobs.extend(
            (host, partial(search_publisher, host, title, target, pattern, district))
            for host, title in PUBLISHERS
        )
    if not jobs:
        return {"status": "not_configured", "items": []}

    items = {}
    failures = 0
    with ThreadPoolExecutor(max_workers=len(jobs)) as executor:
        running = [(provider, executor.submit(job)) for provider, job in jobs]
        for provider, future in running:
            try:
                for item in future.result():
                    items.setdefault(item["sourceUrl"], item)
            except HTTPError as error:
                failures += 1
                logging.info("Public search provider=%s HTTP status=%d", provider, error.code)
            except (OSError, HTTPException, ValueError, ElementTree.ParseError, binascii.Error, KeyError, TypeError) as error:
                failures += 1
                logging.info("Public search provider=%s failure=%s", provider, type(error).__name__)
    reports = list(items.values())[:MAX_RESULTS]
    if failures == len(jobs):
        return {"status": "unavailable", "items": []}
    return {"status": "ok" if reports else "no_data", "items": reports, "partial": bool(failures)}
