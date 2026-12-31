#!/usr/bin/env python3
"""
Fetch lift/trail status from public Vail Resorts status pages and write data.json.
Best effort: if a page's embedded data format changes, keep its prior values and record an error.
"""
import json, re, os
from datetime import datetime, timezone
from urllib.request import Request, urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(ROOT, "data.json")
RESORTS = {
    "roundtop": "https://www.skiroundtop.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "liberty": "https://www.libertymountainresort.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "whitetail": "https://www.skiwhitetail.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "jfbb": "https://www.jfbb.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "laurelmountain": "https://www.laurelmountainski.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "hiddenvalley": "https://www.hiddenvalleyresort.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
    "7springs": "https://www.7springs.com/the-mountain/mountain-conditions/lift-and-terrain-status.aspx",
}
NOW = datetime.now(timezone.utc).isoformat(timespec="seconds")

def fetch_page(url):
    req = Request(url, headers={"User-Agent":"MidAtlanticSkiDashboard/1.0 (personal conditions dashboard)"})
    with urlopen(req, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")

def extract_status_json(html):
    # Vail CMS pages embed their terrain status JSON in a module script.
    scripts = re.findall(r'<script\b[^>]*type=["\']module["\'][^>]*>(.*?)</script>', html, re.I | re.S)
    for script in scripts:
        if "FR.TerrainStatusFeed" not in script:
            continue
        # Locate likely JSON object after the feed marker and parse by balanced braces.
        marker = script.find("FR.TerrainStatusFeed")
        tail = script[marker:]
        starts = [m.start() for m in re.finditer(r"[\{\[]", tail)]
        for start in starts:
            candidate = tail[start:]
            opening = candidate[0]
            closing = "}" if opening == "{" else "]"
            depth, in_string, escaped = 0, False, False
            for pos, ch in enumerate(candidate):
                if in_string:
                    if escaped: escaped = False
                    elif ch == "\\\\": escaped = True
                    elif ch == '"': in_string = False
                    continue
                if ch == '"': in_string = True
                elif ch == opening: depth += 1
                elif ch == closing:
                    depth -= 1
                    if depth == 0:
                        blob = candidate[:pos+1]
                        try:
                            obj = json.loads(blob)
                            if isinstance(obj, dict) and ("Lifts" in obj or "GroomingAreas" in obj):
                                return obj
                        except json.JSONDecodeError:
                            pass
                        break
    raise ValueError("Couldn't find the embedded Vail terrain-status JSON; site layout may have changed.")

def normalize_status(value):
    if isinstance(value, bool): return "Open" if value else "Closed"
    if isinstance(value, int):
        return {1:"Open", 2:"Closed", 3:"Scheduled", 4:"On Hold"}.get(value, "Unknown")
    text = str(value or "").strip().lower()
    if text in ("open","opened","true","1"): return "Open"
    if "hold" in text: return "On Hold"
    if "sched" in text: return "Scheduled"
    if "open" in text: return "Open"
    if "clos" in text or text in ("false","0"): return "Closed"
    return "Unknown"

def parse_resort(payload):
    lifts = payload.get("Lifts") or []
    trails = []
    for area in payload.get("GroomingAreas") or []:
        for trail in area.get("Trails") or []:
            trails.append(trail)
    # Deduplicate trail entries by ID/name (some resort feeds repeat area summaries).
    unique = {}
    for t in trails:
        key = str(t.get("Id") or t.get("Name") or "")
        if key: unique[key] = t
    trails = list(unique.values())
    if not lifts or not trails:
        raise ValueError(f"Feed had incomplete data (lifts={len(lifts)}, trails={len(trails)}).")
    open_lifts = sum(1 for x in lifts if normalize_status(x.get("Status")) == "Open")
    open_trails = sum(1 for x in trails if bool(x.get("IsOpen")))
    total_lifts, total_trails = len(lifts), len(trails)
    if open_trails > 0 or open_lifts > 0: status = "Open" if open_trails == total_trails else "Limited Terrain"
    else: status = "Closed"
    samples = []
    for t in trails[:8]:
        diff = t.get("Difficulty", 0)
        difficulty = {1:"green",2:"blue",3:"black",4:"black"}.get(diff, "blue")
        samples.append({
            "name": str(t.get("Name") or "Unnamed trail"),
            "difficulty": difficulty,
            "status": "Open" if bool(t.get("IsOpen")) else "Closed",
            "groomed": bool(t.get("IsGroomed"))
        })
    return {
        "status":status, "liftsOpen":open_lifts, "liftsTotal":total_lifts,
        "trailsOpen":open_trails, "trailsTotal":total_trails,
        "sampleTrails":samples, "updatedAt":NOW
    }

def main():
    with open(DATA_PATH, encoding="utf-8") as f: current = json.load(f)
    errors = {}
    for resort_id, url in RESORTS.items():
        try:
            html = fetch_page(url)
            parsed = parse_resort(extract_status_json(html))
            current.setdefault("resorts", {}).setdefault(resort_id, {}).update(parsed)
            current["resorts"][resort_id]["sourceUrl"] = url
            print(f"OK {resort_id}: {parsed['liftsOpen']}/{parsed['liftsTotal']} lifts, {parsed['trailsOpen']}/{parsed['trailsTotal']} trails")
        except Exception as exc:
            errors[resort_id] = str(exc)
            print(f"ERROR {resort_id}: {exc}")
    current["updatedAt"] = NOW
    current["source"] = "Official Vail Resorts status pages; fields not reported remain unchanged"
    current["errors"] = errors
    with open(DATA_PATH, "w", encoding="utf-8") as f: json.dump(current, f, indent=2)
    # Fail the action if every source failed, so GitHub marks the run as failed.
    if len(errors) == len(RESORTS):
        raise SystemExit("All resort scrapes failed; preserving previous data and reporting failure.")

if __name__ == "__main__": main()
