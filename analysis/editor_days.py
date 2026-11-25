"""Completed human editor-days: the unit of the retrospective Q1 clustering.

One row per editor and complete UTC day of `event_ts`. Bots are left out with everything known about
them (event flag or `bot` group), because Q1 is retrospective. No label is read here, and neither the
editor category nor the bot flag is a clustering feature: they form the baseline.
"""
import numpy as np
import pandas as pd

from . import split

FEATURES = (
    "log_edits",        # ln(number of edits)
    "page_spread",      # distinct pages / edits
    "log_size",         # ln(1 + median absolute size change in bytes)
    "removal_share",    # share of edits that shorten the page
    "new_share", "minor_share", "empty_share",
)
# Left out before any model was fitted: the time span of the day (training r = 0.84-0.86 with log_edits
# on both wikis), which would count activity twice.


def load_edits(conn, wiki, part):
    p = split.PARTS[part]
    frame = pd.DataFrame(
        map(tuple, conn.execute(
            "SELECT e.rev_id, e.editor_id, e.page_key, e.event_ts, e.edit_type = 'new', e.minor, "
            "e.comment_empty, e.len_new - COALESCE(e.len_old, 0), d.category "
            "FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id "
            "WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? "
            "AND e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0 ORDER BY e.rev_id",
            (wiki, p.start, p.end))),
        columns=["rev_id", "editor_id", "page_key", "event_ts", "new", "minor", "empty", "delta",
                 "category"])
    frame["day"] = (frame["event_ts"] // 86400).astype("int64")
    return frame


def editor_days(edits):
    frame = edits.assign(size=edits["delta"].abs(), removal=edits["delta"] < 0)
    g = frame.groupby(["editor_id", "day"], sort=True)
    n = g.size()
    out = pd.DataFrame({
        "category": g["category"].first(),
        "edits": n,
        "log_edits": np.log(n),
        "page_spread": g["page_key"].nunique() / n,
        "log_size": np.log1p(g["size"].median()),
        "removal_share": g["removal"].mean(),
        "new_share": g["new"].mean(),
        "minor_share": g["minor"].mean(),
        "empty_share": g["empty"].mean(),
    })
    return out.reset_index()
