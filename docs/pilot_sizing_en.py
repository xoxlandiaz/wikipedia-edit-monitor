"""One-off sizing pilot for the Wikipedia Edit Behaviour Monitor scope.

Purpose: replace the *assumed* volumes in the scope table with measured numbers
in a few minutes, without waiting for days of stream collection.

It reads public recent-changes metadata through the MediaWiki Action API for a
window that is old enough (3-7 days) for the `mw-reverted` tag to have settled,
and prints only aggregate counts. Raw rows are NOT saved and are NOT project
data: this is for sizing the plan only, and the report should say so.

Usage:
    python pilot_sizing.py "your-email-or-contact"            # enwiki, 4 days
    python pilot_sizing.py "your-email-or-contact" --days 2   # faster

The contact string goes into the User-Agent header, as the Wikimedia
User-Agent policy requires.
"""
import argparse
import math
import json
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

WIKIS = {"en": "https://en.wikipedia.org/w/api.php"}
DELAY_S = 0.5  # serial requests with a pause, per API etiquette


def fetch(api, params, ua):
    url = api + "?" + urllib.parse.urlencode(params)
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as exc:  # network or HTTP error: back off and retry
            wait = 2 ** (attempt + 1)
            print(f"  request failed ({exc}); retry in {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError("API request failed after retries")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def editor_category(rc):
    """Rough category for sizing only; the real rule is validated in the pilot."""
    # formatversion=2 returns flags as booleans, so test the value, not the key.
    user = rc.get("user", "")
    if rc.get("anon") and not rc.get("temp"):
        return "ip"
    if rc.get("temp") or user.startswith("~"):
        return "temporary?"
    return "named"


def summarise(rows):
    """rows: iterable of recentchanges dicts -> per-wiki aggregate numbers."""
    days = defaultdict(lambda: {"edits": 0, "editors": set(), "reverted": 0, "bot": 0,
                                "ip": 0, "temporary?": 0, "named": 0})
    per_editor = Counter()
    for rc in rows:
        day = rc["timestamp"][:10]
        d = days[day]
        d["edits"] += 1
        d["editors"].add(rc.get("user", "?"))
        per_editor[rc.get("user", "?")] += 1
        d["reverted"] += int("mw-reverted" in rc.get("tags", []))
        d["bot"] += int(bool(rc.get("bot")))
        d[editor_category(rc)] += 1
    n_days = max(len(days), 1)
    edits = sum(d["edits"] for d in days.values())
    editor_days = sum(len(d["editors"]) for d in days.values())
    top_k = max(1, math.ceil(len(per_editor) * 0.01))
    top_edits = sum(c for _, c in per_editor.most_common(top_k))
    cat = {k: sum(d[k] for d in days.values()) for k in ("ip", "temporary?", "named")}
    return {
        "days_covered": len(days),
        "edits_total": edits,
        "edits_per_day": round(edits / n_days),
        "editors_total": len(per_editor),
        "top1pct_editor_edit_share": round(top_edits / edits, 4) if edits else None,
        "editor_days_total": editor_days,
        "editor_days_per_day": round(editor_days / n_days),
        "reverted_tag_share": round(sum(d["reverted"] for d in days.values()) / edits, 4) if edits else None,
        "bot_share": round(sum(d["bot"] for d in days.values()) / edits, 4) if edits else None,
        "edit_share_by_editor_category": {k: round(v / edits, 4) for k, v in cat.items()} if edits else {},
    }


def pull(api, ua, start, end):
    """Article-namespace edits and new pages between end (older) and start (newer)."""
    params = {
        "action": "query", "format": "json", "formatversion": "2", "maxlag": "5",
        "list": "recentchanges", "rcnamespace": "0", "rctype": "edit|new",
        "rcprop": "user|timestamp|flags|tags|ids", "rclimit": "500", "rcdir": "older",
        "rcstart": iso(start), "rcend": iso(end),
    }
    while True:
        data = fetch(api, params, ua)
        for rc in data.get("query", {}).get("recentchanges", []):
            yield rc
        if "continue" not in data:
            return
        params.update(data["continue"])
        print(f"  progress: continue={data['continue'].get('rccontinue', '')[:20]}", file=sys.stderr)
        time.sleep(DELAY_S)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("contact", help="contact string for the User-Agent header")
    ap.add_argument("--days", type=int, default=4, help="window length in days (default 4)")
    args = ap.parse_args()

    ua = f"WikiEditSizingPilot/0.1 (student coursework sizing; {args.contact})"
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=3)).replace(hour=0, minute=0, second=0, microsecond=0)  # skip 3 days so tags settle; whole UTC days
    end = start - timedelta(days=args.days)

    result = {}
    for wiki, api in WIKIS.items():
        print(f"{wiki}: pulling {args.days} days ({iso(end)} .. {iso(start)})", file=sys.stderr)
        result[wiki] = summarise(pull(api, ua, start, end))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
