"""Figures of the report, drawn from the stored results only: python -m analysis.figures

Sources: `q3.json` (Q3), `q2_test.json` (Q2 test curves) and `explore.json` (`python -m analysis.explore`: collection,
exploration, Q1 profiles and shares, anomaly timeline). Every figure shows each wiki on its own axes.
"""
import argparse
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm

from . import config

BLUE, ORANGE, INK, MUTED, GRID, SURFACE = "#2a78d6", "#eb6834", "#0b0b0b", "#52514e", "#e1e0d9", "#fcfcfb"
GREEN, NEUTRAL = "#1baf7a", "#8f8d86"
METHODS = {"baseline": ("threshold baseline", BLUE, "-"), "iforest": ("Isolation Forest", ORANGE, "--"), "lof": ("LOF", GREEN, "-.")}
SEQUENTIAL = LinearSegmentedColormap.from_list("blue", ["#f0efec", "#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"])
DIVERGING = LinearSegmentedColormap.from_list("blue_red", ["#184f95", "#6da7ec", "#f0efec", "#ef8f8e", "#b52f2f"])
NAMES = {"enwiki": "English Wikipedia", "ruwiki": "Russian Wikipedia"}
ROWS = (("temporary", "temporary account (against permanent)"), ("empty", "no edit summary"), ("minor", "marked as minor"),
        ("log_removed", "bytes removed (per unit of ln)"), ("log_added", "bytes added (per unit of ln)"))
STYLE = {"font.family": "sans-serif", "font.size": 9.5, "axes.edgecolor": "#c3c2b7", "axes.labelcolor": MUTED, "text.color": INK,
         "xtick.color": MUTED, "ytick.color": INK, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "axes.spines.top": False,
         "axes.spines.right": False, "axes.titlelocation": "left", "axes.titleweight": "bold", "axes.titlesize": 10.5}


def odds_of(edit_level):
    return {c: o for t in edit_level["tests"] for c, o in t["odds"].items()}


def odds_figure(record):
    """Odds ratios of the joint model, beside those with one edit per editor."""
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.1), sharey=True, sharex=True)
    for ax, (wiki, r) in zip(axes, record["wikis"].items(), strict=True):
        main = odds_of(r["main"]["edit_level"])
        one = odds_of(r["sensitivity"]["first_edit_per_editor"]["edit_level"])
        for i, (c, _) in enumerate(ROWS):
            for values, dy, colour, marker, label in ((main, -0.15, BLUE, "o", "all edits, clustered by editor"),
                                                      (one, 0.15, ORANGE, "s", "one edit per editor")):
                if c in values:
                    o = values[c]
                    ax.plot(o["ci"], [i + dy] * 2, color=colour, lw=2, solid_capstyle="round")
                    ax.plot(o["or"], i + dy, marker, color=colour, ms=6.5, mew=0, label=label if i == 0 else None)
        ax.axvline(1, color="#8f8d86", lw=1)
        ax.set_xscale("log")
        ax.set_xticks([0.5, 1, 2, 5, 10, 20], ["0.5", "1", "2", "5", "10", "20"])
        ax.minorticks_off()
        ax.grid(axis="x", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.set_title(NAMES[wiki])
        ax.set_xlabel("odds ratio of the revert tag, 95 % interval (log scale)")
    axes[0].set_yticks(range(len(ROWS)), [t for _, t in ROWS])
    axes[0].invert_yaxis()
    for ax in axes:
        ax.tick_params(axis="y", length=0)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncols=2, frameon=False, bbox_to_anchor=(0.6, -0.06))
    fig.tight_layout()
    return fig


def hour_figure(record):
    """Share of tagged edits by UTC hour, with editor-clustered bootstrap intervals; one axis per wiki."""
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.6))
    for ax, (wiki, r) in zip(axes, record["wikis"].items(), strict=True):
        x = [h["hour"] for h in r["hourly"]]
        ax.fill_between(x, [100 * h["ci"][0] for h in r["hourly"]], [100 * h["ci"][1] for h in r["hourly"]], color=BLUE, alpha=0.15, lw=0)
        ax.plot(x, [100 * h["share"] for h in r["hourly"]], color=BLUE, lw=2, marker="o", ms=5, mec=SURFACE)
        e = r["main"]["edit_level"]
        ax.plot([-0.5, 23.2], [100 * e["tagged"] / e["edits"]] * 2, color="#8f8d86", lw=1)
        ax.text(23.4, 100 * e["tagged"] / e["edits"], "mean", va="center", color=MUTED, fontsize=8.5)
        ax.set_ylim(0)
        ax.set_xlim(-0.5, 25)
        ax.set_xticks(range(0, 24, 3), [f"{h:02d}" for h in range(0, 24, 3)])
        ax.set_xlabel("hour of the edit (UTC)")
        ax.set_ylabel("tagged edits, %")
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.set_title(NAMES[wiki])
    fig.tight_layout()
    return fig


def grid(ax, axis="y"):
    ax.grid(axis=axis, color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def day_axis(ax):
    ax.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))


# collection and exploration (explore.json)

def collection_figure(ex):
    """Plan figure 6: edits per day, collector restarts and label states over time."""
    c = ex["collection"]
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 5.8), sharex=True, gridspec_kw={"height_ratios": [1.4, 1]})
    restarts = sorted({pd.Timestamp(g["gap_start_ts"], unit="s").normalize() for g in c["downtime"]})
    for col, wiki in enumerate(ex["wikis"]):
        d = pd.DataFrame(c["daily"][wiki])
        x = pd.to_datetime(d["day"])
        partial = np.where((d["day"] < "2026-10-23") | (d["day"] > "2026-11-18"), 0.45, 1.0)
        top, low = axes[0, col], axes[1, col]
        for i in range(len(d)):
            top.bar(x[i], d["human"][i] / 1000, width=0.8, color=BLUE, alpha=partial[i], edgecolor=SURFACE, lw=0.6,
                    label="human edits" if i == 1 else None)
            top.bar(x[i], d["bot"][i] / 1000, bottom=d["human"][i] / 1000, width=0.8, color=ORANGE, alpha=partial[i],
                    edgecolor=SURFACE, lw=0.6, label="bot edits" if i == 1 else None)
        peak = ((d["human"] + d["bot"]) / 1000).max()
        top.plot(restarts, [peak * 1.08] * len(restarts), "v", color=INK, ms=6,
                 label=f"day with a collector restart ({len(c['downtime'])} restarts, "
                       f"{sum(g['seconds'] for g in c['downtime']) / 60:.0f} min in all)")
        top.set_ylim(0, peak * 1.18)
        top.set_ylabel("edits per day, thousands")
        top.set_title(NAMES[wiki])
        grid(top)
        tagged, unknown = 100 * d["tag_observed"] / d["human"], 100 * d["unknown"] / d["human"]
        low.plot(x, tagged, color=BLUE, lw=2, marker="o", ms=4, mec=SURFACE, label="tag observed")
        low.plot(x, unknown, color=ORANGE, lw=2, marker="s", ms=4, mec=SURFACE, label="unknown")
        worst = int(unknown.idxmax())
        low.annotate("4 Nov: label checks fell\ninto the server's DNS outage", (x[worst], unknown[worst]), xytext=(12, -4),
                     textcoords="offset points", fontsize=8, color=MUTED, va="top")
        low.set_ylim(0, max(tagged.max(), unknown.max()) * 1.15)
        low.set_ylabel("% of human edits")
        grid(low)
        day_axis(low)
    handles = axes[0, 0].get_legend_handles_labels()
    fig.legend(*handles, loc="upper center", ncols=3, frameon=False, bbox_to_anchor=(0.5, 1.03))
    axes[1, 0].legend(frameon=False, loc="upper left", fontsize=8.5)
    fig.text(0.01, -0.01, "Pale bars: the partial first and last days (22 Oct, 19 Nov). Label states of human edits; "
             "day of the edit (UTC).", fontsize=8, color=MUTED)
    fig.tight_layout()
    return fig


CATEGORY_COLOURS = {"permanent": BLUE, "temporary": ORANGE, "other": GREEN}


def categories_figure(ex):
    """Plan figure 7: composition of the editor categories, by edits and by editors."""
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.4))
    for ax, (wiki, r) in zip(axes, ex["wikis"].items(), strict=True):
        rows = {x["category"]: x for x in r["categories"]}
        for y, what in enumerate(("edits", "editors")):
            total, left = sum(x[what] for x in rows.values()), 0.0
            for cat in CATEGORY_COLOURS:
                if cat not in rows:
                    continue
                w = 100 * rows[cat][what] / total
                ax.barh(y, w, left=left, color=CATEGORY_COLOURS[cat], height=0.6, edgecolor=SURFACE, lw=1.5,
                        label=cat if y == 0 else None)
                if w > 6:
                    ax.text(left + w / 2, y, f"{w:.1f} %", ha="center", va="center", color="white", fontsize=9, weight="bold")
                left += w
        ax.set_yticks([0, 1], ["edits", "editors"])
        ax.invert_yaxis()
        ax.set_xlim(0, 100)
        ax.set_xlabel("% of human edits or editors, 23 Oct - 18 Nov")
        ax.tick_params(axis="y", length=0)
        shares = ", ".join(f"{c} {100 * rows[c]['tagged'] / rows[c]['definite']:.1f} %" for c in ("permanent", "temporary"))
        ax.set_title(f"{NAMES[wiki]}\ntagged share of definite edits: {shares}", fontsize=9.5)
    fig.legend(*axes[0].get_legend_handles_labels(), frameon=False, ncols=3, loc="lower left", bbox_to_anchor=(0.04, 0.02))
    other = "; ".join(f"{NAMES[w]}: {x['edits']:,} edits by {x['editors']:,} editors" for w, r in ex["wikis"].items()
                      for x in r["categories"] if x["category"] == "other")
    fig.text(0.5, 0.03, f"other (unknown, IP or unresolved accounts) is too small to see.\n{other}", fontsize=8, color=MUTED)
    fig.tight_layout(rect=(0, 0.14, 1, 1))
    return fig


def weekday_counts(period):
    days = pd.date_range(pd.Timestamp(period[0], unit="s"), pd.Timestamp(period[1], unit="s"), freq="D", inclusive="left")
    return np.bincount((days.day_of_week + 1) % 7, minlength=7)         # 0 = Sunday, as in strftime('%w')


def hour_weekday_figure(ex):
    """Exploration: when people edit, as a multiple of the wiki's average hour (each weekday per its number of days)."""
    order, per_day = [1, 2, 3, 4, 5, 6, 0], weekday_counts(ex["period"])
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.0))
    for ax, (wiki, r) in zip(axes, ex["wikis"].items(), strict=True):
        g = np.asarray(r["hour_weekday"], float) / per_day[:, None]
        g = (g / g.mean())[order]
        image = ax.imshow(g, cmap=SEQUENTIAL, aspect="auto", vmin=0, vmax=max(2.0, g.max()))
        ax.set_yticks(range(7), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
        ax.set_xticks(range(0, 24, 3), [f"{h:02d}" for h in range(0, 24, 3)])
        ax.set_xlabel("hour of the edit (UTC)")
        ax.tick_params(length=0)
        for side in ax.spines.values():
            side.set_visible(False)
        ax.set_title(NAMES[wiki])
        fig.colorbar(image, ax=ax, fraction=0.04, pad=0.02, label="edits / average hour")
    fig.tight_layout()
    return fig


def size_ticks():
    at, names = [0], ["0"]
    for j, text in ((1, "10"), (2, "100"), (3, "1k"), (4, "10k")):
        at += [4 * j + 1, -(4 * j + 1)]
        names += [text, "-" + text]
    return at, names


def sizes_figure(ex):
    """Exploration: distribution of the size change, tagged against not observed (signed quarter-decade bins)."""
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.4), sharey=True)
    for ax, (wiki, r) in zip(axes, ex["wikis"].items(), strict=True):
        b = pd.DataFrame(r["sizes"]["bins"]).set_index("bin").sort_index()
        b = b.reindex(range(b.index.min(), b.index.max() + 1), fill_value=0)
        for state, colour, label in (("tag_not_observed", BLUE, "tag not observed"), ("tag_observed", ORANGE, "tag observed")):
            ax.step(b.index, 100 * b[state] / b[state].sum(), where="mid", color=colour, lw=2, label=label)
        ax.axvline(0, color=NEUTRAL, lw=1)
        at, names = size_ticks()
        ax.set_xticks(at, names)
        ax.set_xlim(-21, 21)
        ax.set_xlabel("size change in bytes (removed <- 0 -> added), log scale")
        ax.set_ylabel("% of the edits of that label")
        grid(ax)
        big = {state: 100 * b.loc[b.index <= -13, state].sum() / b[state].sum() for state in ("tag_observed", "tag_not_observed")}
        ax.set_title(f"{NAMES[wiki]}\nremove 1,000 bytes or more: {big['tag_observed']:.1f} % of tagged, "
                     f"{big['tag_not_observed']:.1f} % of not tagged", fontsize=9.5)
    axes[0].legend(frameon=False, loc="upper left")
    fig.tight_layout()
    return fig


def concentration_figure(ex):
    """Exploration: few editors make most edits; tagged share falls with the editor's activity."""
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 6.2))
    for col, (wiki, r) in enumerate(ex["wikis"].items()):
        ax = axes[0, col]
        ax.plot([0, 100], [0, 100], color=NEUTRAL, lw=1)
        for unit, colour in (("editors", BLUE), ("pages", ORANGE)):
            curve = r[unit]["lorenz"]
            ax.plot(100 * np.asarray(curve["units"]), 100 * np.asarray(curve["edits"]), color=colour, lw=2,
                    label=f"{unit}: Gini {curve['gini']:.2f}, top 1 % make {100 * r[unit]['top1_share']:.0f} % of edits")
        ax.set_xlabel("% of editors or pages, least active first")
        ax.set_ylabel("% of human edits")
        ax.set_title(NAMES[wiki])
        ax.legend(frameon=False, loc="upper left", fontsize=8.5)
        grid(ax, "both")
        ax = axes[1, col]
        groups = r["editors"]["by_activity"]
        names = [f"{g['low']}" if g["low"] == g["high"] else f"{g['low']}-{g['high']}" if g["high"] else f"{g['low']}+"
                 for g in groups]
        share = [100 * g["tagged"] / g["definite"] if g["definite"] else 0.0 for g in groups]
        bars = ax.bar(names, share, color=BLUE, width=0.6)
        for bar, g, v in zip(bars, groups, share, strict=True):
            ax.text(bar.get_x() + bar.get_width() / 2, v, f"{v:.1f} %\n{g['units']:,} editors", ha="center", va="bottom",
                    fontsize=8, color=INK)
        ax.set_ylim(0, max(share) * 1.3)
        ax.set_xlabel("human edits of the editor in the period")
        ax.set_ylabel("tagged share of definite edits, %")
        grid(ax)
    fig.tight_layout()
    return fig


FEATURE_NAMES = ("edits\nper day", "pages\nper edit", "typical size\n(bytes)", "removals", "new\npages", "minor", "no\nsummary")


def profile_cell(feature, value, edits):
    if feature == "log_edits":
        return f"{edits:.1f}"
    if feature == "page_spread":
        return f"{value:.2f}"
    if feature == "log_size":
        return f"{math.expm1(value):.0f}"
    return f"{100 * value:.0f} %"


def q1_profiles_figure(ex):
    """Plan figure 1: feature means of the K-means clusters (training editor-days), coloured by distance from the mean."""
    fig, axes = plt.subplots(2, 1, figsize=(8.4, 7.6), layout="constrained")
    norm = TwoSlopeNorm(vcenter=0, vmin=-3, vmax=3)
    for ax, (wiki, r) in zip(axes, ex["wikis"].items(), strict=True):
        p = r["q1_profiles"]["kmeans"]
        z = np.clip(np.asarray(p["z"]), -3, 3)
        image = ax.imshow(z, cmap=DIVERGING, norm=norm, aspect="auto")
        for i, row in enumerate(p["values"]):
            for j, (feature, value) in enumerate(zip(p["features"], row, strict=True)):
                ax.text(j, i, profile_cell(feature, value, p["edits"][i]), ha="center", va="center", fontsize=8.5,
                        color="white" if abs(z[i, j]) > 1.8 else INK)
        ax.set_yticks(range(len(p["clusters"])), [f"{c}: {n} ({100 * s:.0f} %)" for c, n, s in
                                                  zip(p["clusters"], p["names"], p["share_of_days"], strict=True)])
        ax.set_xticks(range(len(FEATURE_NAMES)), FEATURE_NAMES, fontsize=8.5)
        ax.xaxis.tick_top()
        ax.tick_params(length=0)
        for side in ax.spines.values():
            side.set_visible(False)
        ax.set_title(NAMES[wiki])
    fig.colorbar(image, ax=axes, fraction=0.04, pad=0.02, label="training SD from the mean (clipped at 3)")
    fig.text(0, -0.04, "K-means editor-day clusters of the frozen Q1 model, training days. Cells: cluster mean; typical size is\n"
             "exp(m) - 1, m the cluster mean of ln(1 + median |bytes| of the editor-day). Share of training editor-days in brackets.",
             fontsize=8, color=MUTED)
    return fig


def q1_shares_figure(ex):
    """Plan figure 2: tagged share on the test days, editor category (baseline) against K-means clusters."""
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.0))
    for ax, (wiki, r) in zip(axes, ex["wikis"].items(), strict=True):
        rows = [("baseline", x) for x in r["q1_shares"]["baseline"]] + [("kmeans", x) for x in r["q1_shares"]["kmeans"]]
        base = r["q1_shares"]["baseline"]
        overall = 100 * sum(x["share"] * x["edits"] for x in base) / sum(x["edits"] for x in base)
        ax.axvline(overall, color=NEUTRAL, lw=1)
        ax.text(overall, -0.9, " all", color=MUTED, fontsize=8, va="center")
        for i, (g, x) in enumerate(rows):
            colour = BLUE if g == "baseline" else ORANGE
            ax.plot([100 * x["ci"][0], 100 * x["ci"][1]], [i, i], color=colour, lw=2, solid_capstyle="round")
            ax.plot(100 * x["share"], i, "o" if g == "baseline" else "s", color=colour, ms=6.5, mew=0,
                    label={"baseline": "editor category (baseline)", "kmeans": "K-means cluster"}[g]
                    if x is (base[0] if g == "baseline" else r["q1_shares"]["kmeans"][0]) else None)
        ax.set_yticks(range(len(rows)), [f"{x['name']}  ({x['edits']:,})" for _, x in rows], fontsize=8.5)
        ax.set_ylim(len(rows) - 0.5, -1.4)
        ax.tick_params(axis="y", length=0)
        ax.set_xlim(0)
        ax.set_xlabel("tagged share of definite edits, test days 15-18 Nov, % (95 % CI)")
        ax.set_title(NAMES[wiki])
        grid(ax, "x")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncols=2, frameon=False, bbox_to_anchor=(0.5, -0.07))
    fig.text(0.01, -0.12, "Intervals: 1,000 resamples of whole editors. Edits per group in brackets. Baseline groups are the Q1 editor "
             "categories (\"unknown\": accounts not resolved).", fontsize=8, color=MUTED)
    fig.tight_layout()
    return fig


def timeline_figure(ex):
    """Plan figure 4: edits in Isolation Forest's daily top 100 per hour of the test days, with the flagged bursts."""
    fig, axes = plt.subplots(2, 1, figsize=(10.5, 5.6), sharex=True)
    for ax, (wiki, r) in zip(axes, ex["wikis"].items(), strict=True):
        h = pd.DataFrame(r["timeline"]["hours"])
        x = pd.to_datetime(h["hour_ts"], unit="s") + pd.Timedelta(minutes=30)
        width = 1 / 24 * 0.85
        ax.bar(x, h["tagged"], width=width, color=ORANGE, label="in the top 100, tag observed")
        ax.bar(x, h["flagged"] - h["tagged"] - h["unknown"], bottom=h["tagged"], width=width, color=BLUE,
               label="in the top 100, tag not observed")
        ax.bar(x, h["unknown"], bottom=h["flagged"] - h["unknown"], width=width, color=NEUTRAL, hatch="////",
               edgecolor=SURFACE, lw=0, label="in the top 100, outcome unknown")
        ax.step(pd.to_datetime(h["hour_ts"], unit="s"), h["expected"], where="post", color=INK, lw=1, ls="--",
                label="expected if spread like all eligible edits")
        b = h[h["burst"]]
        ax.plot(x[b.index], b["flagged"] + h["flagged"].max() * 0.06, "v", color=INK, ms=6, label="burst")
        ax.set_ylim(0, h["flagged"].max() * 1.15)
        ax.set_ylabel("edits per hour")
        ax.yaxis.get_major_locator().set_params(integer=True)
        ax.set_title(f"{NAMES[wiki]}: {len(b)} bursts in {len(h)} hours")
        grid(ax)
    axes[-1].xaxis.set_major_locator(mdates.DayLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    axes[-1].set_xlabel("hour of the edit (UTC), test days")
    handles = dict(zip(*reversed(axes[1].get_legend_handles_labels())))
    handles.update(dict(zip(*reversed(axes[0].get_legend_handles_labels()))))
    fig.legend(handles.values(), handles.keys(), loc="lower center", ncols=2, frameon=False, bbox_to_anchor=(0.5, -0.1))
    fig.text(0.01, -0.13, "Burst: Poisson upper tail below 0.05 / 96 hours, against the day's 100 spread by the hour's share of "
             "eligible edits. Descriptive.", fontsize=8, color=MUTED)
    fig.tight_layout()
    return fig


# Q2 test curves (q2_test.json)

def q2_curves_figure(q2t):
    """Plan figure 3: precision@k (mean of the four test days) and precision-recall curves, per wiki."""
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 6.6))
    for col, (wiki, r) in enumerate(q2t["wikis"].items()):
        top, pr = axes[0, col], axes[1, col]
        for m, (label, colour, style) in METHODS.items():
            t = r["test"][m]
            k = np.arange(1, len(t["curve_precision"]) + 1)
            top.plot(k, t["curve_precision"], color=colour, lw=2, ls=style, label=label)
            top.text(k[-1] + 2, t["curve_precision"][-1], f"{t['curve_precision'][-1]:.2f}", color=INK, fontsize=8, va="center")
            c = pd.DataFrame(t["curve_pr"])
            c = c[c["recall"] > 0]                               # (0, 1) is the end point added by convention, not data
            pr.plot(c["recall"], c["precision"], color=colour, lw=1 if m == "baseline" else 2, ls=":" if m == "baseline" else style,
                    marker="o" if m == "baseline" else None, ms=5, label=f"{label}: PR-AUC {t['pr_auc']:.3f}")
        base = r["test"]["baseline"]["curve_pr"]["precision"][0]
        pr.axhline(base, color=NEUTRAL, lw=1, ls=(0, (1, 3)), label=f"random order: {base:.3f}")
        top.set_xlim(0, 108)
        top.set_ylim(0, 1)
        top.set_xlabel("k (edits reviewed per day)")
        top.set_ylabel("precision@k")
        top.set_title(NAMES[wiki])
        pr.set_xlim(0, 1)
        pr.set_ylim(0, 1)
        pr.set_xlabel("recall")
        pr.set_ylabel("precision")
        pr.legend(frameon=False, loc="upper right", fontsize=8.5)
        grid(top)
        grid(pr, "both")
    for ax in axes[0]:
        ax.legend(frameon=False, loc="upper right")
    fig.text(0.01, -0.01, "Test days 15-18 Nov, definite outcomes. The baseline has only six or seven distinct scores: its precision-recall "
             "curve is a few points (dotted line only joins them).", fontsize=8, color=MUTED)
    fig.tight_layout()
    return fig


def bots_figure(bots):
    """Bot profile: when bots and humans edit (share per UTC hour on the median day; the summed bot line shows how a few
    one-off runs dominate single hours), and how few bot accounts do the work."""
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 6.0))
    for col, (wiki, r) in enumerate(bots["wikis"].items()):
        ax = axes[0, col]
        lines = (("human_median_day", "human edits, median day", BLUE, "-", 2),
                 ("bot_median_day", "bot edits, median day", ORANGE, "--", 2),
                 ("bot", "bot edits, all days summed", ORANGE, ":", 1.2))
        for key, name, colour, style, width in lines:
            c = np.asarray(r["hours"][key], float)
            if not c.sum():
                continue
            ax.plot(range(24), 100 * c / c.sum(), color=colour, linestyle=style, linewidth=width, label=name)
        ax.axhline(100 / 24, color=MUTED, linewidth=1, linestyle=(0, (1, 3)))
        ax.set_xticks(range(0, 24, 3), [f"{h:02d}" for h in range(0, 24, 3)])
        ax.set_xlim(0, 23)
        ax.set_ylim(0, None)
        ax.set_xlabel("hour of the edit (UTC)")
        ax.set_ylabel("share of the group's edits per hour, %")
        ax.set_title(NAMES[wiki])
        grid(ax)
        ax = axes[1, col]
        counts = np.asarray(r["accounts"].get("counts", []), float)
        if not counts.sum():
            ax.text(0.5, 0.5, "no bot edit", transform=ax.transAxes, ha="center", color=MUTED)
            continue
        shown = min(10, len(counts))
        ax.bar(range(1, shown + 1), 100 * counts[:shown] / counts.sum(), color=ORANGE, width=0.7)
        rest = 100 * counts[shown:].sum() / counts.sum()
        ax.bar(shown + 1.5, rest, color=NEUTRAL, width=0.7)
        ax.set_xticks(list(range(1, shown + 1)) + [shown + 1.5], [str(i) for i in range(1, shown + 1)] + [f"other {len(counts) - shown}\ntogether"])
        ax.set_xlabel("bot accounts, most active first")
        ax.set_ylabel("share of all bot edits, %")
        grid(ax)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles + [plt.Line2D([], [], color=MUTED, linewidth=1, linestyle=(0, (1, 3)))], labels + ["even spread (1/24)"],
               loc="upper center", ncol=4, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return fig


FIGURES = {"q3_odds.png": ("q3", odds_figure), "q3_hour.png": ("q3", hour_figure),
           "collection.png": ("explore", collection_figure), "categories.png": ("explore", categories_figure),
           "hour_weekday.png": ("explore", hour_weekday_figure), "sizes.png": ("explore", sizes_figure),
           "concentration.png": ("explore", concentration_figure), "q1_profiles.png": ("explore", q1_profiles_figure),
           "q1_shares.png": ("explore", q1_shares_figure), "q2_curves.png": ("q2_test", q2_curves_figure),
           "q2_timeline.png": ("explore", timeline_figure), "bots.png": ("bots", bots_figure)}
SOURCES = {"q3": "q3.json", "q2_test": "q2_test.json", "explore": "explore.json", "bots": "bots.json"}


def draw(records, folder):
    """Draw every figure whose source record is given; returns the paths in the order of FIGURES."""
    folder.mkdir(parents=True, exist_ok=True)
    made = []
    with plt.rc_context(STYLE):
        for name, (source, make) in FIGURES.items():
            if source not in records:
                continue
            fig = make(records[source])
            fig.savefig(folder / name, dpi=160, bbox_inches="tight", metadata={"Software": None})
            plt.close(fig)
            made.append(folder / name)
    return made


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.figures")
    parser.add_argument("--out", default=config.OUTPUT_DIR, help="folder with q3.json, q2_test.json, explore.json and bots.json")
    parser.add_argument("--target", default="docs/figures")
    args = parser.parse_args(argv)
    missing = [f for f in SOURCES.values() if not (Path(args.out) / f).is_file()]
    if missing:
        raise SystemExit(f"not found in {args.out}: {', '.join(missing)}; run `python -m analysis.q3`, `python -m analysis.explore` and `python -m analysis.bots`")
    records = {k: json.loads((Path(args.out) / f).read_text(encoding="utf-8")) for k, f in SOURCES.items()}
    for path in draw(records, Path(args.target)):
        print(path)


if __name__ == "__main__":
    main()
