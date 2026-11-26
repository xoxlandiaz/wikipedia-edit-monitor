"""Figures of the report, drawn from the stored results only: python -m analysis.figures"""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from . import config

BLUE, ORANGE, INK, MUTED, GRID, SURFACE = "#2a78d6", "#eb6834", "#0b0b0b", "#52514e", "#e1e0d9", "#fcfcfb"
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


FIGURES = {"q3_odds.png": odds_figure, "q3_hour.png": hour_figure}


def draw(record, folder):
    folder.mkdir(parents=True, exist_ok=True)
    with plt.rc_context(STYLE):
        for name, make in FIGURES.items():
            fig = make(record)
            fig.savefig(folder / name, dpi=160, bbox_inches="tight", metadata={"Software": None})
            plt.close(fig)
    return [folder / n for n in FIGURES]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.figures")
    parser.add_argument("--out", default=config.OUTPUT_DIR, help="folder with q3.json")
    parser.add_argument("--target", default="docs/figures")
    args = parser.parse_args(argv)
    source = Path(args.out) / "q3.json"
    if not source.is_file():
        raise SystemExit(f"{source} not found; run `python -m analysis.q3` first")
    for path in draw(json.loads(source.read_text(encoding="utf-8")), Path(args.target)):
        print(path)


if __name__ == "__main__":
    main()
