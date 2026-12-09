"""Figure of the supervised models (issue #25): daily precision of the top k, per wiki, from the results file of the
application (`python -m app build-supervised-results`). python -m analysis.supervised_figure

The 15-18 November days (second use) and the live days 3-6 December (main test, once read) are drawn as separate
segments and never joined. Not part of `make reproduce`: these tests ran once, after the reproduced results.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from . import figures

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "app" / "history_files" / "supervised.json"
TARGET = ROOT / "docs" / "figures" / "supervised_daily.png"
METHODS = {"baseline": ("threshold baseline", figures.BLUE, "-", "o"),
           "logistic": ("logistic regression", "#8a5bd6", "--", "s"),
           "boosting": ("gradient boosting", "#d6407f", "-.", "D")}
PERIODS = {"past": "15-18 Nov:\nsecond use of Q2 test days", "live": "3-6 Dec:\nlive test after the freeze"}


def percent(share):
    """A share as a percentage; a day without any known outcome (None) is left as a gap."""
    return float("nan") if share is None else 100 * share


def figure(raw):
    periods = [p for p in PERIODS if p in raw["periods"]]
    with plt.rc_context(figures.STYLE):
        fig, axes = plt.subplots(1, 2, figsize=(10, 3.9), sharey=True)
        for ax, wiki in zip(axes, ("enwiki", "ruwiki")):
            x0, ticks, names = 0, [], []
            for p in periods:
                days = raw["periods"][p]["wikis"][wiki]["days"]
                x = list(range(x0, x0 + len(days)))
                for m, (label, colour, style, marker) in METHODS.items():
                    ax.plot(x, [percent(d["methods"][m]["precision"]) for d in days], color=colour, ls=style, lw=2,
                            marker=marker, ms=5, mec=figures.SURFACE, label=label if p == periods[0] else None)
                ax.plot(x, [percent(d["base_rate"]) for d in days], color=figures.NEUTRAL, lw=1.2, ls=":",
                        label="random choice" if p == periods[0] else None)
                ax.text((x[0] + x[-1]) / 2, -0.16, PERIODS[p], transform=ax.get_xaxis_transform(), fontsize=8,
                        color=figures.MUTED, ha="center", va="top")
                ticks += x
                names += [str(datetime.fromtimestamp(d["day"] * 86400, timezone.utc).day) for d in days]
                if p != periods[-1]:
                    ax.axvline(x[-1] + 1, color=figures.GRID, lw=1)
                x0 += len(days) + 1
            ax.set_xticks(ticks, names)
            ax.set_xlim(-0.5, ticks[-1] + 0.5)    # a last day without a point keeps its room
            ax.set_title(figures.NAMES[wiki])
            ax.set_ylim(0, None)
            figures.grid(ax)
        axes[0].set_ylabel("tagged among the daily top k (%)")
        axes[1].legend(frameon=False, fontsize=8.5, loc="upper right")
        missing = ("\nNetwork outage of the server: on 5 December about half of each top k is unknown; on 6 December no outcome"
                   " is known, so there is no point." if "live" in periods else " The live test of 3-6 December is not read yet.")
        fig.text(0.0, -0.1, "Share of the day's top k = min(100, 5 % of eligible edits) with the revert tag observed at "
                 "48-54 h; unknown outcomes left out of the share." + missing, fontsize=8, color=figures.MUTED)
        fig.tight_layout()
    return fig


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m analysis.supervised_figure")
    p.add_argument("--source", type=Path, default=SOURCE)
    p.add_argument("--target", type=Path, default=TARGET)
    args = p.parse_args(argv)
    fig = figure(json.loads(args.source.read_text(encoding="utf-8")))
    args.target.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.target, dpi=160, bbox_inches="tight", metadata={"Software": None})
    plt.close(fig)
    print(args.target)


if __name__ == "__main__":
    main()
