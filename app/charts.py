"""Geometry of the line chart on the results page; the template draws it as SVG."""
from datetime import datetime, timezone

W, H, LEFT, RIGHT, TOP, BOTTOM = 720, 300, 44, 118, 14, 38
GAP = 26                    # between the unseen days and the test days: the lines are not joined there
NAMES = {"baseline": "Simple rule (baseline)", "iforest": "Isolation Forest", "lof": "LOF",
         "logistic": "Logistic regression", "boosting": "Gradient boosting", "random": "Random choice"}


def day_name(day, year=False):
    d = datetime.fromtimestamp(day * 86400, timezone.utc)
    return f"{d.day} {d:%b %Y}" if year else f"{d.day} {d:%b}"


def iso(day):
    return datetime.fromtimestamp(day * 86400, timezone.utc).strftime("%Y-%m-%d")


def timeline(history):
    """(class, width in days, name, text) of the parts of the collection."""
    split = {n: [int(t // 86400) for t in v] for n, v in history.raw["split"].items()}
    first = min(d for d in history.days if history.period[d] == "unseen")

    def span(a, b):
        return f"{day_name(a)} - {day_name(b - 1)}"
    return [("train", split["train"][1] - split["train"][0], "Training", span(*split["train"])),
            ("validation", split["validation"][1] - split["validation"][0], "Settings chosen", span(*split["validation"])),
            ("gap", first - split["gap"][0], "Waiting for labels", span(split["gap"][0], first)),
            ("unseen", split["gap"][1] - first, "Additional check", span(first, split["gap"][1])),
            ("test", split["test"][1] - split["test"][0], "Test", span(*split["test"]))]


def spread(labels, distance=15):
    """Moves labels apart that would overlap; keeps their order."""
    placed = []
    for y, name in sorted(labels):
        placed.append((max(y, placed[-1][0] + distance) if placed else y, name))
    return placed


def lines(history, wiki, methods):
    """Daily precision of every method and the base rate, as points and paths.

    A day without any known outcome in the top k has no value (None): it gets no point, and the line breaks there.
    """
    days = history.days
    values = {m: [history.by[wiki, d]["methods"][m]["precision"] for d in days] for m in methods}
    values["random"] = [history.by[wiki, d]["base_rate"] for d in days]
    highest = max((v for vs in values.values() for v in vs if v is not None), default=0)
    step = 0.1 if highest <= 0.5 else 0.2
    top = step
    while top < highest:
        top = round(top + step, 10)
    breaks = [i for i in range(1, len(days)) if history.period[days[i]] != history.period[days[i - 1]]]
    inner = W - LEFT - RIGHT - GAP * len(breaks)
    band = inner / len(days)

    def x(i):
        return LEFT + band * (i + 0.5) + GAP * sum(b <= i for b in breaks)

    def y(v):
        return TOP + (H - TOP - BOTTOM) * (1 - v / top)
    paths, points = {}, {}
    for m, v in values.items():
        drawn = [(i, round(x(i), 1), round(y(p), 1)) for i, p in enumerate(v) if p is not None]
        points[m] = [(px, py) for _, px, py in drawn]
        paths[m] = " ".join(f"{'M' if n == 0 or i in breaks or drawn[n - 1][0] != i - 1 else 'L'}{px},{py}"
                            for n, (i, px, py) in enumerate(drawn))
    ticks = [(round(step * i, 10), round(y(step * i), 1)) for i in range(round(top / step) + 1)]
    return {"w": W, "h": H, "left": LEFT, "right": W - RIGHT, "bottom": H - BOTTOM, "top": TOP, "band": round(band, 1), "paths": paths,
            "points": points, "ticks": ticks, "daily": values, "end": W - RIGHT + 8,
            "labels": spread([(points[m][-1][1], m) for m in values if points[m]]),
            "days": [{"day": d, "x": round(x(i) - band / 2, 1), "mid": round(x(i), 1), "name": day_name(d),
                      "period": history.period[d]} for i, d in enumerate(days)],
            "breaks": [round((x(b - 1) + x(b)) / 2, 1) for b in breaks]}
