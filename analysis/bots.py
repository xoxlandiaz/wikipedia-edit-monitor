"""Profile of the bot edits, reported apart from the human edits (descriptive only).

Bots are stored but left out of the live ranking, Q2 and Q3; Q1 uses human editor-days. This module describes them
separately, as the approved plan says: how they are marked, how much of the work they do, how few accounts do it, how
their edits differ from human ones and when they edit. A bot is an edit with the event's bot flag or by an account in
the bot group. Nothing is fitted and no test is made; the 27 complete days, each wiki apart. Written on 2026-11-26,
after Q1-Q3; it informed no choice.

    python -m analysis.bots            # writes data/analysis/bots.json and bots.md (reads the assessed DB read-only)
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import config, db, explore, q2

MARKINGS = ("flag and group", "flag only", "group only", "human")
QUERIES = ("bot_marking", "bot_accounts", "bot_hours")
COUNTS = ("minor", "empty", "new_pages", "late")          # shares of all edits
SIZES = ("removals", "no_change")                           # shares of edits of existing pages


def marking(conn, wiki):
    """Edits by marking (flag and group, flag only, group only, human) with their label states and characteristics."""
    frame = explore.query(conn, "bot_marking", wiki=wiki, start=explore.START, end=explore.END,
                          late_s=config.LATE_RECEIPT_S).set_index("marking")
    total = int(frame["edits"].sum())
    rows = []
    for m in MARKINGS:
        if m not in frame.index:
            rows.append({"marking": m, "edits": 0, "accounts": 0})
            continue
        r = frame.loc[m]
        edits = int(r["edits"])
        row = {"marking": m, "edits": edits, "share": edits / total, "accounts": int(r["accounts"]),
               "tagged": int(r["tagged"]), "definite": int(r["definite"]), "unknown": int(r["unknown"]),
               "tagged_share": r["tagged"] / r["definite"] if r["definite"] else None,
               "unknown_share": r["unknown"] / edits}
        row.update({f"{c}_share": float(r[c]) / edits for c in COUNTS})
        row["existing"] = int(r["existing"])
        row.update({f"{c}_share": float(r[c]) / r["existing"] if r["existing"] else None for c in SIZES})
        rows.append(row)
    return {"edits": total, "rows": rows}


def together(rows, markings):
    """The same measures for several markings together (all bot edits)."""
    parts = [r for r in rows if r["marking"] in markings and r["edits"]]
    edits = sum(r["edits"] for r in parts)
    definite = sum(r["definite"] for r in parts)
    out = {"marking": "all bots", "edits": edits, "share": sum(r["share"] for r in parts),
           "accounts": None, "tagged": sum(r["tagged"] for r in parts), "definite": definite,
           "unknown": sum(r["unknown"] for r in parts),
           "tagged_share": sum(r["tagged"] for r in parts) / definite if definite else None,
           "unknown_share": sum(r["unknown"] for r in parts) / edits if edits else None}
    out.update({f"{c}_share": sum(r[f"{c}_share"] * r["edits"] for r in parts) / edits if edits else None for c in COUNTS})
    existing = sum(r["existing"] for r in parts)
    out["existing"] = existing
    out.update({f"{c}_share": sum((r[f"{c}_share"] or 0) * r["existing"] for r in parts) / existing if existing else None
                for c in SIZES})
    return out


def accounts(conn, wiki):
    """How the bot edits are spread over the bot accounts (no identifier is read)."""
    frame = explore.query(conn, "bot_accounts", wiki=wiki, start=explore.START, end=explore.END)
    counts = frame["edits"].to_numpy()
    if not len(counts):
        return {"accounts": 0}
    total = counts.sum()
    cumulative = np.cumsum(counts) / total                       # most active first
    return {"accounts": int(len(counts)), "edits": int(total), "median": float(np.median(counts)),
            "top1_share": float(cumulative[0]), "top5_share": float(cumulative[min(4, len(counts) - 1)]),
            "half": int(np.searchsorted(cumulative, 0.5) + 1), "flagged_share": float(frame["flagged"].sum() / total),
            "unflagged_accounts": int((frame["unflagged"] > 0).sum()),
            "unflagged_also_flagged": int(((frame["unflagged"] > 0) & (frame["flagged"] > 0)).sum()),
            "unflagged_edits": int(frame["unflagged"].sum()), "unflagged_tagged": int(frame["unflagged_tagged"].sum()),
            "unflagged_top": {k: int(v) for k, v in frame.sort_values("unflagged", ascending=False).iloc[0][
                ["unflagged", "unflagged_tagged"]].items()},
            "counts": [int(c) for c in counts], "gini": explore.lorenz(counts)["gini"]}


def hours(conn, wiki):
    """Bot and human edits per UTC hour of the edit: summed over the period, on the median day (median over the days of
    each hour, as a share of the sum of those medians), and the share of each hour's sum that comes from its largest day.
    A few one-off mass runs can dominate the summed profile; the median day shows a typical day."""
    frame = explore.query(conn, "bot_hours", wiki=wiki, start=explore.START, end=explore.END)
    days = range(int(explore.START // 86400), int(explore.END // 86400))
    out = {}
    for key in ("bot", "human"):
        grid = np.zeros((len(days), 24))
        for r in frame.itertuples():
            assert 0 <= r.day - days[0] < len(days), "an edit outside the complete days"
            grid[r.day - days[0], r.hour] = getattr(r, key)
        summed = grid.sum(axis=0)
        median = np.median(grid, axis=0)
        out[key] = [int(v) for v in summed]
        out[f"{key}_median_day"] = [float(v) for v in median]
        out[f"{key}_largest_day_share"] = [float(m / t) if t else 0.0 for m, t in zip(grid.max(axis=0), summed)]
    return out


def profile(conn, wiki):
    m = marking(conn, wiki)
    a = accounts(conn, wiki)
    m["bots"] = together(m["rows"], MARKINGS[:3])
    m["bots"]["accounts"] = a["accounts"]          # an account can edit with and without the flag: not a sum
    return {"marking": m, "accounts": a, "hours": hours(conn, wiki)}


# --- report -----------------------------------------------------------------------------------------------------------

def pct(x, digits=1):
    return "-" if x is None else f"{100 * x:.{digits}f} %"


def peak(counts):
    """Busiest and quietest UTC hour and their shares of the day's edits (None without edits)."""
    c = np.asarray(counts, float)
    if not c.sum():
        return None
    share = c / c.sum()
    return int(share.argmax()), float(share.max()), int(share.argmin()), float(share.min())


def day_text(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d %b %Y").lstrip("0")


def markdown(record):
    start, end = record["period"]
    days = round((end - start) / 86400)
    late_min = record["late_s"] / 60
    lines = ["# Bot edits", "",
             f"Generated by `python -m analysis.bots`. All edits of the {days} complete days ({day_text(start)} - "
             f"{day_text(end - 1)}); each wiki apart.",
             "A bot edit has the event's bot flag or comes from an account in the bot group. Descriptive only. "
             "SQL in `analysis/queries/` (Q-E10 to Q-E12).", ""]
    for wiki, r in record["wikis"].items():
        m, a, h = r["marking"], r["accounts"], r["hours"]
        lines += [f"## {wiki}", "", "### Marking and characteristics (Q-E10)", "",
                  "Tagged: tag observed at the first successful check between 48 and 54 hours, among edits with a "
                  f"definite outcome. Removals: among edits of existing pages. Late: received more than {late_min:g} "
                  "minutes after the edit.", "",
                  "| marking | edits | share of all edits | accounts | tagged | unknown | minor | no summary | new pages | "
                  "removals | late |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for row in m["rows"] + [m["bots"]]:
            if not row["edits"]:
                lines.append(f"| {row['marking']} | 0 | - | - | - | - | - | - | - | - | - |")
                continue
            accounts_text = "-" if row["accounts"] is None else f"{row['accounts']:,}"
            lines.append(f"| {row['marking']} | {row['edits']:,} | {pct(row['share'])} | {accounts_text} | "
                         f"{pct(row['tagged_share'], 2)} | {pct(row['unknown_share'], 2)} | {pct(row['minor_share'])} | "
                         f"{pct(row['empty_share'])} | {pct(row['new_pages_share'], 2)} | {pct(row['removals_share'])} | "
                         f"{pct(row['late_share'], 2)} |")
        lines += ["", "### Accounts (Q-E11)", ""]
        if a["accounts"]:
            top = a["unflagged_top"]
            lines += ["| bot accounts | median edits | most active account | five most active | accounts making half "
                      "| edits with the bot flag | Gini |", "|---|---|---|---|---|---|---|",
                      f"| {a['accounts']} | {a['median']:,g} | {pct(a['top1_share'])} | {pct(a['top5_share'])} | {a['half']} | "
                      f"{pct(a['flagged_share'])} | {a['gini']:.2f} |", "",
                      "| accounts with edits without the flag | of them also with flagged edits | edits without the flag "
                      "| of them tagged | the account with most such edits: edits, tagged |", "|---|---|---|---|---|",
                      f"| {a['unflagged_accounts']} | {a['unflagged_also_flagged']} | {a['unflagged_edits']:,} | "
                      f"{a['unflagged_tagged']:,} | {top['unflagged']:,}, {top['unflagged_tagged']:,} |"]
        else:
            lines.append("No bot edit in the period.")
        lines += ["", "### Hours (Q-E12)", "",
                  "Median day: the median over the days of each UTC hour, as a share of the sum of those medians. "
                  "Summed: all days together, where a single large run can dominate an hour.", "",
                  "| | busiest hour, median day | quietest hour, median day | busiest hour, summed | its share from "
                  "its largest day |", "|---|---|---|---|---|"]
        for key, name in (("bot", "bots"), ("human", "humans")):
            med, summed = peak(h[f"{key}_median_day"]), peak(h[key])
            if med is None or summed is None:
                lines.append(f"| {name} | - | - | - | - |")
                continue
            lines.append(f"| {name} | {med[0]:02d} h, {pct(med[1])} | {med[2]:02d} h, {pct(med[3])} | "
                         f"{summed[0]:02d} h, {pct(summed[1])} | {pct(h[f'{key}_largest_day_share'][summed[0]])} |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.bots")
    parser.add_argument("--db", help=f"assessed database (default: ${config.DB_ENV})")
    parser.add_argument("--out", default=config.OUTPUT_DIR)
    args = parser.parse_args(argv)
    path = db.resolve_path(args.db)
    dataset = db.verify(path)
    conn, out = db.open_readonly(path), Path(args.out)
    record = {"made_at": q2.now(), "dataset_sha256": dataset, "period": [explore.START, explore.END],
              "late_s": config.LATE_RECEIPT_S,
              "source_sha256": db.sha256(__file__),
              "queries_sha256": {f"{n}.sql": db.sha256(explore.QUERIES / f"{n}.sql") for n in QUERIES},
              "wikis": {w: profile(conn, w) for w in config.WIKIS}}
    out.mkdir(parents=True, exist_ok=True)
    (out / "bots.json").write_text(json.dumps(record, indent=1, default=float), encoding="utf-8")
    (out / "bots.md").write_text(markdown(record), encoding="utf-8")
    print(out / "bots.md")


if __name__ == "__main__":
    main()
