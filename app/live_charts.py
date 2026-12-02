"""Live charts of the collection monitor, recomputed from the live database on every request.

Only the live database is read. The frozen results (Q1-Q3, the model check page) are never recomputed here. Every chart
is drawn per wiki; the template turns the geometry below into SVG.
"""
import math
from datetime import datetime, timezone

from analysis import config as analysis_config

from . import charts, config, queries

W, H, LEFT, RIGHT, TOP, BOTTOM = 520, 190, 40, 10, 12, 26
WINDOWS = 96                    # closed 15-minute windows shown: the last 24 hours
HOURS = 24
DAYS = 14
BOT = queries.BOT                # one definition of a bot edit for all live pages

FLOW = f"""
SELECT CAST(e.received_ts / ? AS INTEGER) AS w, SUM(NOT {BOT}) AS human, SUM({BOT}) AS bot
FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE e.wiki = ? AND e.received_ts >= ? AND e.received_ts < ? GROUP BY 1
"""

SCORED = """
SELECT CAST(e.received_ts / 3600 AS INTEGER) AS h, COUNT(*) AS scored, AVG(s.scored_at - e.received_ts) AS mean_lag,
       MAX(s.scored_at - e.received_ts) AS max_lag
FROM edit_scores s JOIN edits e ON e.wiki = s.wiki AND e.rev_id = s.rev_id
WHERE s.model_version = ? AND s.wiki = ? AND e.received_ts >= ? AND e.received_ts < ? GROUP BY 1
"""

ACCOUNTS = f"""
SELECT CASE WHEN d.category IN ('permanent', 'temporary', 'pending') THEN d.category ELSE 'other' END AS category,
       COUNT(*) AS edits
FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE e.wiki = ? AND e.received_ts >= ? AND e.received_ts < ? AND NOT {BOT} GROUP BY 1
"""

LABEL_DAYS = """
SELECT CAST(e.received_ts / 86400 AS INTEGER) AS day, COALESCE(SUM(l.state = 'tag_observed'), 0) AS tag_observed,
       COALESCE(SUM(l.state = 'tag_not_observed'), 0) AS tag_not_observed, COALESCE(SUM(l.state = 'unknown'), 0) AS unknown,
       SUM(l.state IS NULL) AS waiting
FROM edits e LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
WHERE e.wiki = ? AND e.received_ts >= ? AND e.received_ts < ? GROUP BY 1
"""

CATEGORIES = ("permanent", "temporary", "pending", "other")
STATES = ("tag_observed", "tag_not_observed", "unknown", "waiting")
STATE_NAMES = {"tag_observed": "tag observed", "tag_not_observed": "tag not observed", "unknown": "unknown",
               "waiting": "not checked yet"}


def utc(ts, fmt):
    return datetime.fromtimestamp(ts, timezone.utc).strftime(fmt)


def nice_top(value):
    """Top of the y axis (1, 2 or 5 times a power of ten, at least 1) and the step between its ticks."""
    value = max(value, 1)
    power = 10 ** math.floor(math.log10(value))
    m = next(m for m in (1, 2, 5, 10) if m * power >= value)
    top = m * power
    return top, (1 if top <= 5 else {1: 0.2, 2: 0.5, 5: 1, 10: 2}[m] * power)


def chart(names, stacks=(), lines=(), marks=None):
    """Geometry of one chart: stacked bars and/or lines over equal bands, a shared y axis from 0, a tooltip per band.

    names: one (short label or None, tooltip title) per band. stacks: (class, legend name, values) bottom up.
    lines: (class, legend name, values, dashed); a None value breaks the line. marks: band indexes to point at."""
    n = len(names)
    band = (W - LEFT - RIGHT) / n
    totals = [sum(s[2][i] for s in stacks) for i in range(n)] if stacks else [0] * n
    peak = max(totals + [v for line in lines for v in line[2] if v is not None] + [0])
    top, step = nice_top(peak)

    def y(v):
        return round(TOP + (H - TOP - BOTTOM) * (1 - v / top), 1)
    bars = []
    for i in range(n):
        base = 0
        for cls, _, values in stacks:
            v = values[i]
            if v:
                bars.append({"cls": cls, "x": round(LEFT + band * i + band * 0.1, 1), "w": round(band * 0.8, 1),
                             "y": y(base + v), "h": round(y(base) - y(base + v), 1)})
            base += v
    paths = []
    for cls, _, values, dashed in lines:
        d, pen = [], "M"
        for i, v in enumerate(values):
            if v is None:
                pen = "M"
                continue
            d.append(f"{pen}{round(LEFT + band * (i + 0.5), 1)},{y(v)}")
            pen = "L"
        paths.append({"cls": cls, "d": " ".join(d), "dashed": dashed})
    series = [(cls, name, values) for cls, name, values in stacks] + [(cls, name, values) for cls, name, values, _ in lines]
    tips, table = [], []
    for i, (_, title) in enumerate(names):
        cells = ["-" if values[i] is None else format_value(values[i]) for _, _, values in series]
        tips.append({"x": round(LEFT + band * i, 1), "w": round(band, 1),
                     "tip": "\n".join([title] + [f"{cls}\t{v}\t{name}" for (cls, name, _), v in zip(series, cells)])})
        table.append([title] + cells)
    ticks = [(tick_text(step * k), y(step * k)) for k in range(round(top / step) + 1)]
    return {"w": W, "h": H, "left": LEFT, "right": W - RIGHT, "top": TOP, "bottom": H - BOTTOM, "bars": bars, "paths": paths,
            "tips": tips, "ticks": ticks, "empty": peak == 0, "headers": [name for _, name, _ in series], "table": table,
            "labels": [{"x": round(LEFT + band * (i + 0.5), 1), "text": short} for i, (short, _) in enumerate(names) if short],
            "marks": [{"x": round(LEFT + band * (i + 0.5), 1), "y": max(TOP, y(totals[i]) - 6)} for i in (marks or [])],
            "legend": [(cls, name) for cls, name, _ in stacks] + [(cls, name) for cls, name, _, _ in lines]}


def tick_text(v):
    """Axis numbers short enough for the left margin: 10k rather than 10,000."""
    return f"{v / 1000:g}k" if v >= 1000 else format_value(v)


def format_value(v):
    return f"{v:,.0f}" if float(v).is_integer() or abs(v) >= 10 else f"{v:.1f}"


def flow(conn, wiki, now):
    """Human and bot edits per closed 15-minute window of receipt, last 24 hours; windows of a burst marked."""
    w = analysis_config.WINDOW_S
    current = int(now // w)
    first = current - WINDOWS
    counts = {r["w"]: r for r in conn.execute(FLOW, (w, wiki, first * w, current * w))}
    windows = range(first, current)
    human = [counts[i]["human"] if i in counts else 0 for i in windows]
    bot = [counts[i]["bot"] if i in counts else 0 for i in windows]
    names = [(utc(i * w, "%H:%M") if (i * w) % (6 * 3600) == 0 else None, f"{utc(i * w, '%d %b %H:%M')}-{utc((i + 1) * w, '%H:%M')} UTC")
             for i in windows]
    b = queries.burst(conn, wiki, now)
    marks = list(range(WINDOWS - analysis_config.CLOSED_WINDOWS, WINDOWS)) if b and b["burst"] else []
    c = chart(names, stacks=(("human", "human edits", human), ("bot", "bot edits", bot)), marks=marks)
    c.update(total=sum(human) + sum(bot), human=sum(human), burst=b)
    return c


def scored(conn, bundle, wiki, now):
    """Baseline scores per hour of receipt, last 24 hours: count, mean and longest delay from receipt to score."""
    return {r["h"]: r for r in conn.execute(SCORED, (bundle.version(wiki, "baseline"), wiki, now - HOURS * 3600, now))}


def hours(now):
    first = int((now - HOURS * 3600) // 3600)
    return list(range(first, int(now // 3600) + 1))


def queue(conn, bundle, wiki, now, rows=None):
    """Edits of the current review queue (the top 100 of the last 24 hours) per hour of receipt, for each method,
    against the number expected if the queue were spread like all scored edits."""
    span = hours(now)
    per_hour = {h: r["scored"] for h, r in (scored(conn, bundle, wiki, now) if rows is None else rows).items()}
    total = sum(per_hour.values())
    lines = []
    for m in bundle.methods:
        per = {}
        for r in queries.queue(conn, bundle, wiki, m, HOURS, now=now):
            h = int(r["received_ts"] // 3600)
            per[h] = per.get(h, 0) + 1
        lines.append((m, charts.NAMES[m], [per.get(h, 0) for h in span], False))
    k = min(config.QUEUE_SIZE, total)
    lines.append(("expected", "expected if spread like all scored edits",
                  [round(k * per_hour.get(h, 0) / total, 1) if total else 0 for h in span], True))
    names = [(utc(h * 3600, "%H") if h % 6 == 0 else None, f"{utc(h * 3600, '%d %b %H:00')} UTC") for h in span]
    c = chart(names, lines=lines)
    c.update(scored=total, k=k)
    return c


def lag(conn, bundle, wiki, now, rows=None):
    """Mean and longest delay from receipt to score per hour of receipt; the caption's mean is over all scored edits."""
    span = hours(now)
    rows = scored(conn, bundle, wiki, now) if rows is None else rows
    mean = [round(rows[h]["mean_lag"], 1) if h in rows else None for h in span]
    peak = [round(rows[h]["max_lag"], 1) if h in rows else None for h in span]
    names = [(utc(h * 3600, "%H") if h % 6 == 0 else None, f"{utc(h * 3600, '%d %b %H:00')} UTC") for h in span]
    c = chart(names, lines=(("lag", "mean delay, s", mean, False), ("lagmax", "longest delay, s", peak, True)))
    n = sum(r["scored"] for r in rows.values())
    c.update(mean=sum(r["mean_lag"] * r["scored"] for r in rows.values()) / n if n else None)
    return c


def accounts(conn, wiki, now):
    """Human edits of the last 24 hours by account category, as shares of one bar."""
    found = {r["category"]: r["edits"] for r in conn.execute(ACCOUNTS, (wiki, now - HOURS * 3600, now))}
    total = sum(found.values())
    return {"total": total, "parts": [{"cls": c, "name": c, "edits": found.get(c, 0),
                                       "share": 100 * found.get(c, 0) / total if total else 0} for c in CATEGORIES]}


def label_days(conn, wiki, now):
    """Label states by UTC day of receipt, last 14 days. Labels are checked 48-54 hours after the edit."""
    last = int(now // 86400)
    span = range(last - DAYS + 1, last + 1)
    rows = {r["day"]: r for r in conn.execute(LABEL_DAYS, (wiki, span[0] * 86400, now))}
    stacks = [({"unknown": "unk"}.get(s, s), STATE_NAMES[s], [rows[d][s] if d in rows else 0 for d in span]) for s in STATES]
    names = [(utc(d * 86400, "%d") if (d - span[0]) % 2 == 0 else None, f"{utc(d * 86400, '%d %b')} (UTC day of receipt)")
             for d in span]
    return chart(names, stacks=stacks)


def build(conn, bundle, now):
    """Everything the live part of the monitor draws, per wiki."""
    out = {}
    for w in config.WIKIS:
        rows = scored(conn, bundle, w, now)
        out[w] = {"flow": flow(conn, w, now), "queue": queue(conn, bundle, w, now, rows), "lag": lag(conn, bundle, w, now, rows),
                  "accounts": accounts(conn, w, now), "labels": label_days(conn, w, now)}
    return {"updated_at": now, "wikis": out}
