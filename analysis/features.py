"""Live features of one edit, as known at its receipt time t_r (approved scope, section 3).

Only rows with `received_ts < t_r` and labels with `checked_at < t_r` are read. History,
label and window counts are computed in two independent ways that must agree:

* `as_of` is the definition: plain SQL for one edit;
* `replay` streams all edits of a wiki in receipt order and is used to build the feature table.

The lagged editor cluster (`lagged.py`) is looked up in both ways too, with the same fitted models;
without models both leave it missing (None). The event's own fields, the category rule and the window
formula are shared code, covered by tests.
"""
import math
import statistics
from collections import Counter, deque

from . import config, db, lagged, split

FEATURES = (
    "size_delta",        # len_new - len_old (0 for a missing old length)
    "size_rel",          # size_delta / max(len_old, len_new, 1), in [-1, 1]
    "is_new", "is_minor", "empty_comment",
    "hour_utc",          # fractional hour of event_ts, to be encoded as sine and cosine
    "editor_category",   # as known at t_r; 'pending' until the account check is recorded
    "edits_24h", "edits_7d", "pages_7d",   # the editor's receipts in [t_r - window, t_r)
    "prev_cluster",      # cluster of the editor's latest completed day, or 'no_history'
    "prior_tag_share",   # tagged share of the editor's definite labels recorded before t_r, or None
    "win_1", "win_2", "win_3", "win_4",    # edits without bot flag; win_1 = last closed window
    "win_dev",           # ln((1 + mean of the four) / (1 + median of the 96 windows before them))
)
# Carried along for analysis, not model inputs.
META = ("wiki", "rev_id", "part", "t_r", "event_ts", "receipt_lag_s", "prior_labelled",
        "history_7d_complete",
        "prev_cluster_age",  # days between the reference day (lagged.py) and the day of prev_cluster
        "win_late")          # receipts later than 10 minutes in the four closed windows: backfill artefact

_EDIT_COLUMNS = (
    "e.wiki, e.rev_id, e.page_key, e.editor_id, e.edit_type, e.event_ts, e.received_ts, e.bot_flag, "
    "e.minor, e.len_old, e.len_new, e.comment_empty, d.category, d.groups_bot, d.resolved_at")
_EDIT_FROM = "FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id"


def known_category(category, resolved_at, t_r):
    """Temporary and IP names are recognised from the event itself; other names need the API check."""
    if category in ("temporary", "ip"):
        return category
    return category if resolved_at is not None and resolved_at < t_r else "pending"


def known_bot(bot_flag, groups_bot, resolved_at, t_r):
    return bool(bot_flag) or bool(groups_bot and resolved_at is not None and resolved_at < t_r)


def edit_features(row):
    """Features and metadata of the event itself."""
    t_r, old, new = row["received_ts"], row["len_old"] or 0, row["len_new"] or 0
    return {
        "wiki": row["wiki"], "rev_id": row["rev_id"], "part": split.part_of(row["event_ts"]),
        "t_r": t_r, "event_ts": row["event_ts"], "receipt_lag_s": t_r - row["event_ts"],
        "size_delta": new - old, "size_rel": (new - old) / max(old, new, 1),
        "is_new": int(row["edit_type"] == "new"), "is_minor": row["minor"],
        "empty_comment": row["comment_empty"],
        "hour_utc": row["event_ts"] % config.DAY_S / 3600,
        "editor_category": known_category(row["category"], row["resolved_at"], t_r),
    }


def window_features(count, late, t_r, start):
    """`count(i)` and `late(i)`: edits and late receipts of window i.

    Windows that begin before the collection start are unusable (None)."""
    current = int(t_r // config.WINDOW_S)
    first = math.ceil(start / config.WINDOW_S)
    out = dict.fromkeys(("win_1", "win_2", "win_3", "win_4", "win_dev", "win_late"))
    oldest = current - config.CLOSED_WINDOWS
    if oldest < first:
        return out
    closed = [count(current - k) for k in range(1, config.CLOSED_WINDOWS + 1)]
    out.update({f"win_{k}": n for k, n in enumerate(closed, 1)})
    out["win_late"] = sum(late(current - k) for k in range(1, config.CLOSED_WINDOWS + 1))
    if oldest - config.NORM_WINDOWS >= first:
        norm = statistics.median(count(oldest - k) for k in range(1, config.NORM_WINDOWS + 1))
        out["win_dev"] = math.log((1 + statistics.fmean(closed)) / (1 + norm))
    return out


def as_of(conn, wiki, rev_id, models=None):
    """Reference implementation: the features of one stored edit at its receipt time."""
    row = conn.execute(f"SELECT {_EDIT_COLUMNS} {_EDIT_FROM} WHERE e.wiki = ? AND e.rev_id = ?",
                       (wiki, rev_id)).fetchone()
    if row is None:
        raise KeyError((wiki, rev_id))
    t_r, start = row["received_ts"], db.collection_start(conn)
    out = edit_features(row)
    out["history_7d_complete"] = int(t_r - config.HISTORY_LONG_S >= start)
    history = ("SELECT COUNT(*), COUNT(DISTINCT page_key) FROM edits "
               "WHERE wiki = ? AND editor_id = ? AND received_ts >= ? AND received_ts < ?")
    who = (wiki, row["editor_id"])
    out["edits_24h"] = conn.execute(history, (*who, t_r - config.HISTORY_SHORT_S, t_r)).fetchone()[0]
    out["edits_7d"], out["pages_7d"] = conn.execute(
        history, (*who, t_r - config.HISTORY_LONG_S, t_r)).fetchone()
    n, tagged = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(l.state = 'tag_observed'), 0) "
        "FROM edits e JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id "
        "WHERE e.wiki = ? AND e.editor_id = ? AND e.received_ts < ? AND l.checked_at < ? "
        "AND l.state <> 'unknown'", (*who, t_r, t_r)).fetchone()
    out["prior_labelled"], out["prior_tag_share"] = n, tagged / n if n else None
    out["prev_cluster"], out["prev_cluster_age"] = (None, None) if models is None else (
        lagged.lagged_cluster_sql(conn, models, wiki, row["editor_id"], row["event_ts"], t_r))
    current = int(t_r // config.WINDOW_S)
    span = config.CLOSED_WINDOWS + config.NORM_WINDOWS
    counts = {i: (n, late) for i, n, late in conn.execute(
        "SELECT CAST(received_ts / ? AS INTEGER), COUNT(*), SUM(received_ts - event_ts > ?) FROM edits "
        "WHERE wiki = ? AND bot_flag = 0 AND received_ts >= ? AND received_ts < ? GROUP BY 1",
        (config.WINDOW_S, config.LATE_RECEIPT_S, wiki, (current - span) * config.WINDOW_S,
         current * config.WINDOW_S))}
    out.update(window_features(lambda i: counts.get(i, (0, 0))[0], lambda i: counts.get(i, (0, 0))[1],
                               t_r, start))
    return out


class _Editor:
    __slots__ = ("short", "long", "pages", "labelled", "tagged", "days")

    def __init__(self):
        self.short, self.long, self.pages = deque(), deque(), Counter()
        self.labelled = self.tagged = 0
        self.days = {}

    def add(self, row):
        t, page = row["received_ts"], row["page_key"]
        self.short.append(t)
        self.long.append((t, page))
        self.pages[page] += 1
        day = int(row["event_ts"] // config.DAY_S)
        if not row["bot_flag"] and day >= lagged.FIRST_DAY:
            self.days.setdefault(day, lagged.DaySummary()).add(row)

    def expire(self, t_r):
        while self.short and self.short[0] < t_r - config.HISTORY_SHORT_S:
            self.short.popleft()
        while self.long and self.long[0][0] < t_r - config.HISTORY_LONG_S:
            page = self.long.popleft()[1]
            self.pages[page] -= 1
            if not self.pages[page]:
                del self.pages[page]


def replay(conn, wiki, parts, models=None):
    """Yield the features of every eligible edit (not known as a bot at t_r) of the given parts."""
    end = max(split.PARTS[p].end for p in parts)
    last = conn.execute("SELECT MAX(received_ts) FROM edits WHERE wiki = ? AND event_ts < ?",
                        (wiki, end)).fetchone()[0]
    if last is None:
        return
    start = db.collection_start(conn)
    # nothing received, and no label recorded, after the last edit to be scored is read
    edits = conn.execute(f"SELECT {_EDIT_COLUMNS} {_EDIT_FROM} WHERE e.wiki = ? AND e.received_ts <= ? "
                         "ORDER BY e.received_ts, e.rev_id", (wiki, last))
    labels = iter(conn.execute(
        # known only once both the edit was received and its label was recorded
        "SELECT MAX(l.checked_at, e.received_ts) AS known, e.editor_id, l.state = 'tag_observed' "
        "FROM edit_labels l JOIN edits e ON e.wiki = l.wiki AND e.rev_id = l.rev_id "
        "WHERE l.wiki = ? AND l.checked_at < ? AND l.state <> 'unknown' ORDER BY known",
        (wiki, last)))
    editors, windows, late, waiting = {}, Counter(), Counter(), []
    label = next(labels, None)
    cached_window, cached = None, None

    def editor(editor_id):
        if editor_id not in editors:
            editors[editor_id] = _Editor()
        return editors[editor_id]

    for row in edits:
        t_r = row["received_ts"]
        if waiting and waiting[0]["received_ts"] < t_r:    # edits with equal t_r do not see each other
            for w in waiting:
                editor(w["editor_id"]).add(w)
                if not w["bot_flag"]:
                    i = int(w["received_ts"] // config.WINDOW_S)
                    windows[i] += 1
                    late[i] += w["received_ts"] - w["event_ts"] > config.LATE_RECEIPT_S
            waiting.clear()
        while label is not None and label[0] < t_r:
            state = editor(label[1])
            state.labelled += 1
            state.tagged += label[2]
            label = next(labels, None)
        waiting.append(row)
        if (split.part_of(row["event_ts"]) not in parts
                or known_bot(row["bot_flag"], row["groups_bot"], row["resolved_at"], t_r)):
            continue
        out = edit_features(row)
        out["history_7d_complete"] = int(t_r - config.HISTORY_LONG_S >= start)
        state = editor(row["editor_id"])
        state.expire(t_r)
        out["edits_24h"], out["edits_7d"] = len(state.short), len(state.long)
        out["pages_7d"] = len(state.pages)
        out["prev_cluster"], out["prev_cluster_age"] = (None, None) if models is None else (
            lagged.lagged_cluster(state.days, models, wiki, row["event_ts"], t_r))
        out["prior_labelled"] = state.labelled
        out["prior_tag_share"] = state.tagged / state.labelled if state.labelled else None
        if cached_window != int(t_r // config.WINDOW_S):
            cached_window = int(t_r // config.WINDOW_S)
            cached = window_features(lambda i: windows[i], lambda i: late[i], t_r, start)
        out.update(cached)
        yield out
