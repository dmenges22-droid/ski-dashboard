#!/usr/bin/env python3
"""Refresh lift/trail counts for the seven Mid-Atlantic Vail resorts.

Reads Vail's embedded FR.TerrainStatusFeed JSON where available, then falls
back to visible page counters. Existing data is preserved for resorts that
cannot be read.
"""

from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data.json"

RESORTS = {
    "roundtop": "https://www.skiroundtop.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "liberty": "https://www.libertymountainresort.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "whitetail": "https://www.skiwhitetail.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "jfbb": "https://www.jfbb.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "laurelmountain": "https://www.laurelmountainski.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "hiddenvalley": "https://www.hiddenvalleyresort.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "7springs": "https://www.7springs.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
}

USER_AGENT = (
    "Mozilla/5.0 (compatible; SkiConditionsDashboard/1.0; "
    "+https://github.com/dmenges22-droid/ski-dashboard)"
)


class PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.in_script = 0
        self.scripts: list[str] = []
        self._script_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "script":
            self.in_script += 1
            if self.in_script == 1:
                self._script_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self.in_script:
            self.in_script -= 1
            if self.in_script == 0:
                self.scripts.append("".join(self._script_parts))

    def handle_data(self, data: str) -> None:
        if self.in_script:
            self._script_parts.append(data)
        else:
            self.parts.append(data)


def fetch_page(url: str) -> tuple[str, str]:
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    with urlopen(request, timeout=35) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        body = response.read().decode(charset, errors="replace")
        return body, response.geturl()


def looks_like_feed(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("Lifts"), list)
        and isinstance(value.get("GroomingAreas"), list)
    )


def walk_for_feed(value: Any) -> dict[str, Any] | None:
    if looks_like_feed(value):
        return value
    if isinstance(value, dict):
        for child in value.values():
            found = walk_for_feed(child)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = walk_for_feed(child)
            if found:
                return found
    return None


def extract_feed_from_text(
    text: str, scan_wrapped_json: bool = True
) -> dict[str, Any] | None:
    marker = re.search(r"FR\s*\.\s*TerrainStatusFeed", text)
    if marker:
        tail = text[marker.end():]
        equals = re.search(r"=\s*", tail)
        if equals:
            candidate = tail[equals.end():]
            start = candidate.find("{")
            if start >= 0:
                try:
                    parsed, _ = json.JSONDecoder().raw_decode(candidate[start:])
                    found = walk_for_feed(parsed)
                    if found:
                        return found
                    if looks_like_feed(parsed):
                        return parsed
                except json.JSONDecodeError:
                    pass

    if not scan_wrapped_json:
        return None

    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\[{]", text):
        try:
            parsed, _ = decoder.raw_decode(text[match.start():])
        except json.JSONDecodeError:
            continue
        found = walk_for_feed(parsed)
        if found:
            return found
    return None


def value_means_open(value: Any) -> bool | None:
    """Convert common boolean/status representations to True, False, or unknown."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    if value is None:
        return None

    normalized = str(value).strip().lower()
    if normalized in {"true", "1", "yes", "y", "open", "opened", "operating", "running"}:
        return True
    if normalized in {
        "false", "0", "no", "n", "closed", "close", "not operating",
        "not running", "hold", "on hold", "scheduled", "weather hold",
    }:
        return False
    return None


def item_is_open(item: dict[str, Any]) -> bool:
    """Recognize Vail lift/trail open flags and common status text fields."""
    # Prefer explicit boolean/open flags when present.
    for key in (
        "IsOpen", "isOpen", "is_open", "Open", "open",
        "IsRunning", "isRunning", "IsOperating", "isOperating",
    ):
        if key in item:
            answer = value_means_open(item.get(key))
            if answer is not None:
                return answer

    # Otherwise inspect status-like text fields.
    for key in (
        "Status", "status", "State", "state",
        "StatusDescription", "statusDescription", "Description",
    ):
        if key in item:
            answer = value_means_open(item.get(key))
            if answer is not None:
                return answer

    return False


def count_feed(feed: dict[str, Any]) -> dict[str, Any]:
    lifts = [item for item in feed.get("Lifts", []) if isinstance(item, dict)]

    trails: list[dict[str, Any]] = []
    for area in feed.get("GroomingAreas", []):
        if not isinstance(area, dict):
            continue
        area_name = area.get("Name", "")
        for trail in area.get("Trails", []) or []:
            if isinstance(trail, dict):
                trail_copy = dict(trail)
                trail_copy.setdefault("_area", area_name)
                trails.append(trail_copy)

    lifts_open = sum(1 for lift in lifts if item_is_open(lift))
    trails_open = sum(1 for trail in trails if item_is_open(trail))

    samples = []
    for trail in trails:
        name = trail.get("Name")
        if not name:
            continue
        difficulty = str(trail.get("Difficulty", "unknown")).lower()
        if difficulty not in {"green", "blue", "black", "double black", "terrain park"}:
            difficulty = "unknown"
        is_groomed = value_means_open(trail.get("IsGroomed")) is True
        samples.append(
            {
                "name": str(name),
                "difficulty": difficulty,
                "status": "Open" if item_is_open(trail) else "Closed",
                "groomed": is_groomed,
            }
        )
        if len(samples) >= 12:
            break

    return {
        "liftsOpen": lifts_open,
        "liftsTotal": len(lifts),
        "trailsOpen": trails_open,
        "trailsTotal": len(trails),
        "status": "Open" if lifts_open or trails_open else "Closed",
        "sampleTrails": samples,
        "sourceMethod": "embedded-json",
    }


def count_visible_page(html: str, parser: PageText) -> dict[str, Any] | None:
    visible = re.sub(r"\s+", " ", " ".join(parser.parts))
    lift_match = re.search(
        r"(\d+)\s*/\s*(\d+)\s*Lifts?\s*Open", visible, re.IGNORECASE
    )
    trail_match = re.search(
        r"(\d+)\s*/\s*(\d+)\s*Trails?\s*Open", visible, re.IGNORECASE
    )

    if not lift_match or not trail_match:
        lift_match = re.search(r"Lifts?\s*(\d+)\s*/\s*(\d+)", visible, re.IGNORECASE)
        trail_match = re.search(r"Trails?\s*(\d+)\s*/\s*(\d+)", visible, re.IGNORECASE)

    if not lift_match or not trail_match:
        return None

    lifts_open, lifts_total = map(int, lift_match.groups())
    trails_open, trails_total = map(int, trail_match.groups())

    return {
        "liftsOpen": lifts_open,
        "liftsTotal": lifts_total,
        "trailsOpen": trails_open,
        "trailsTotal": trails_total,
        "status": "Open" if lifts_open or trails_open else "Closed",
        "sourceMethod": "visible-page-counters",
    }


def scrape_resort(resort_id: str, url: str) -> dict[str, Any]:
    html, final_url = fetch_page(url)
    parser = PageText()
    parser.feed(html)

    feed = extract_feed_from_text(html, scan_wrapped_json=False)
    if not feed:
        for script in parser.scripts:
            feed = extract_feed_from_text(script)
            if feed:
                break

    if feed:
        lifts = [item for item in feed.get("Lifts", []) if isinstance(item, dict)]
        print(f"DEBUG {resort_id}: found {len(lifts)} lift records")
        if lifts:
            print(f"DEBUG {resort_id}: example lift record: {json.dumps(lifts[0], ensure_ascii=False)[:1500]}")
        result = count_feed(feed)
        result["sourceUrl"] = final_url
        return result

    visible_result = count_visible_page(html, parser)
    if visible_result:
        visible_result["sourceUrl"] = final_url
        return visible_result

    raise RuntimeError(
        f"Could not find structured lift/trail data or visible counters. "
        f"HTTP page length={len(html):,}; final URL={final_url}"
    )


def find_resort_records(root: Any) -> list[dict[str, Any]] | None:
    if isinstance(root, dict):
        for key in ("resorts", "Resorts", "data", "Data"):
            value = root.get(key)
            if isinstance(value, list) and any(
                isinstance(x, dict) and "id" in x for x in value
            ):
                return value
            if (
                isinstance(value, dict)
                and value
                and all(isinstance(x, dict) for x in value.values())
            ):
                if any(k in RESORTS for k in value):
                    for resort_id, record in value.items():
                        record.setdefault("id", resort_id)
                    return list(value.values())

        if (
            root
            and all(isinstance(x, dict) for x in root.values())
            and any(k in RESORTS for k in root)
        ):
            for resort_id, record in root.items():
                record.setdefault("id", resort_id)
            return list(root.values())

        for value in root.values():
            found = find_resort_records(value)
            if found:
                return found

    elif isinstance(root, list):
        if any(isinstance(x, dict) and "id" in x for x in root):
            return root
        for value in root:
            found = find_resort_records(value)
            if found:
                return found

    return None


def main() -> int:
    if not DATA_FILE.exists():
        print(f"ERROR: {DATA_FILE} does not exist", file=sys.stderr)
        return 1

    try:
        original_text = DATA_FILE.read_text(encoding="utf-8")
        data = json.loads(original_text)
    except Exception as exc:
        print(f"ERROR: Could not read data.json: {exc}", file=sys.stderr)
        return 1

    records = find_resort_records(data)
    if records is None:
        print(
            "ERROR: data.json does not contain a resort list with id fields",
            file=sys.stderr,
        )
        return 1

    by_id = {
        str(record.get("id")): record
        for record in records
        if isinstance(record, dict) and record.get("id")
    }

    successes = 0
    failures: list[dict[str, str]] = []

    for resort_id, url in RESORTS.items():
        record = by_id.get(resort_id)
        if record is None:
            failures.append(
                {"id": resort_id, "error": "No matching resort record in data.json"}
            )
            print(f"ERROR {resort_id}: no matching data.json record", file=sys.stderr)
            continue

        try:
            result = scrape_resort(resort_id, url)
            for field in (
                "liftsOpen", "liftsTotal", "trailsOpen",
                "trailsTotal", "status", "sampleTrails",
            ):
                if field in result:
                    record[field] = result[field]

            record["conditionsSource"] = result.get("sourceMethod")
            record["conditionsSourceUrl"] = result.get("sourceUrl")
            record["conditionsUpdatedAt"] = datetime.now(timezone.utc).isoformat()
            successes += 1

            print(
                f"OK {resort_id}: {result['liftsOpen']}/{result['liftsTotal']} lifts, "
                f"{result['trailsOpen']}/{result['trailsTotal']} trails "
                f"({result['sourceMethod']})"
            )

        except (
            HTTPError, URLError, TimeoutError, OSError, RuntimeError, ValueError
        ) as exc:
            failures.append({"id": resort_id, "error": str(exc)})
            print(f"ERROR {resort_id}: {exc}", file=sys.stderr)

        time.sleep(1.0)

    if successes == 0:
        print(
            "ERROR: No resort data was refreshed; data.json was left unchanged.",
            file=sys.stderr,
        )
        return 1

    if isinstance(data, dict):
        data["updatedAt"] = datetime.now(timezone.utc).isoformat()
        data["refreshSummary"] = {
            "successful": successes,
            "failed": len(failures),
            "errors": failures,
        }

    temp_file = DATA_FILE.with_suffix(".json.tmp")
    temp_file.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temp_file.replace(DATA_FILE)

    print(
        f"Refresh complete: {successes}/{len(RESORTS)} resorts updated; "
        f"{len(failures)} failed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
