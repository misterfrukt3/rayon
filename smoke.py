"""Check the running API and optionally save its responses for the demo."""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ITEM_FIELDS = {
    "summary", "scope", "sourceType", "sourceTitle", "sourceDate", "sourceUrl", "demo"
}


def post(base_url, payload, timeout):
    request = Request(
        f"{base_url.rstrip('/')}/api/analysis",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except HTTPError as response:
        with response:
            return response.code, response.read()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def expect_status(base_url, payload, expected_status, label, timeout):
    status, body = post(base_url, payload, timeout)
    require(status == expected_status, f"{label}: expected HTTP {expected_status}, got {status}: {body!r}")
    return body


def listing_payload(listing_id):
    return json.dumps({"listingId": listing_id}).encode("utf-8")


def expect_items(listing_id, result, metadata, summary_terms):
    require(isinstance(result, dict), f"{listing_id}: expected a JSON object")
    require(set(result) == {"status", "items"}, f"{listing_id}: unexpected response fields")
    items = result["items"]
    require(result["status"] == "ok" and isinstance(items, list) and items, f"{listing_id}: {result!r}")
    summaries = []
    for item in items:
        require(isinstance(item, dict) and set(item) == ITEM_FIELDS, f"{listing_id}: unexpected item fields")
        for field, expected in metadata.items():
            require(item[field] == expected, f"{listing_id}: unexpected {field}: {item[field]!r}")
        require(item["demo"] is True, f"{listing_id}: missing demo flag")
        summary = item["summary"]
        require(
            isinstance(summary, str) and summary.startswith("«") and summary.endswith("»"),
            f"{listing_id}: expected a quoted excerpt",
        )
        source_path = Path(__file__).resolve().parent / item["sourceUrl"].lstrip("/")
        source_text = " ".join(source_path.read_text(encoding="utf-8").split())
        require(summary[1:-1] in source_text, f"{listing_id}: excerpt is missing from source text")
        summaries.append(summary.lower())
    combined = " ".join(summaries)
    for alternatives in summary_terms:
        require(any(term in combined for term in alternatives), f"{listing_id}: {alternatives!r} missing in {combined!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765", help="URL of the running analysis service")
    parser.add_argument("--timeout", type=float, default=120, help="HTTP timeout in seconds")
    parser.add_argument("--capture", type=Path, help="Save the actual API response bodies as JSON")
    parser.add_argument("--unavailable-url", help="URL of a second service instance with an unreachable model")
    args = parser.parse_args()

    positive_cases = {
        "apt-01": (
            {
                "scope": "building",
                "sourceType": "resident_report",
                "sourceTitle": "Учебное сообщение жильца",
                "sourceDate": "2026-11-09",
                "sourceUrl": "/demo-sources/lift.txt",
            },
            (("лифт",), ("пока не знаю",)),
        ),
        "apt-02": (
            {
                "scope": "area",
                "sourceType": "local_publication",
                "sourceTitle": "Учебное сообщение о дорожных работах",
                "sourceDate": "2026-11-12",
                "sourceUrl": "/demo-sources/metro.txt",
            },
            (("обход",), ("срок может измениться",)),
        ),
        "apt-04": (
            {
                "scope": "building",
                "sourceType": "resident_report",
                "sourceTitle": "Учебное сообщение о дворе",
                "sourceDate": "2026-11-14",
                "sourceUrl": "/demo-sources/courtyard.txt",
            },
            (("ремонт",), ("через арку",)),
        ),
    }
    responses = {}
    for listing_id in ("apt-01", "apt-02", "apt-03", "apt-04", "apt-05"):
        body = expect_status(args.url, listing_payload(listing_id), 200, listing_id, args.timeout)
        result = json.loads(body)
        if listing_id in positive_cases:
            metadata, summary_terms = positive_cases[listing_id]
            expect_items(listing_id, result, metadata, summary_terms)
        else:
            require(result == {"status": "no_data", "items": []}, f"{listing_id}: {result!r}")
        responses[listing_id] = result
        print(f"{listing_id}: {result['status']}", flush=True)

    for payload in (b"{}", b'{"listingId": 1}', b'{"listingId": ""}', b"{"):
        expect_status(args.url, payload, 400, "invalid payload", args.timeout)
    print("Invalid payload: 400")

    expect_status(args.url, listing_payload("missing-listing"), 404, "unknown listing", args.timeout)
    print("Unknown listing: 404")

    if args.unavailable_url:
        body = expect_status(args.unavailable_url, listing_payload("apt-01"), 503, "unavailable model", args.timeout)
        require(json.loads(body) == {"error": "analysis_unavailable"}, f"unexpected error response: {body!r}")
        print("Unavailable model: 503")

    if args.capture:
        args.capture.write_text(json.dumps(responses, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Saved: {args.capture}")


if __name__ == "__main__":
    main()
