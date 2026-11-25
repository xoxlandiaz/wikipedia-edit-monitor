"""Access to label outcomes, by split part. Test outcomes are locked until the final evaluation.

Code that fits, tunes or describes models reads outcomes only through `read_labels`.
"""
from . import split


class TestLabelsLocked(RuntimeError):
    __test__ = False      # not a pytest class


def read_labels(conn, wiki, part, final_evaluation=False):
    """Rows (rev_id, event_ts, state, reason, checked_at, observation_age_s) of one split part.

    Every edit of the part is returned, `unknown` and unlabelled ones too: ranking must not depend on
    label availability. The lock is a guard against accidents, not access control: it covers this
    function only. Gap labels are not locked (they may inform later features once recorded).
    """
    if part not in split.PARTS:
        raise ValueError(f"unknown split part: {part}")
    if part == "test" and not final_evaluation:
        raise TestLabelsLocked("test labels are read once, after the models are frozen")
    p = split.PARTS[part]
    return conn.execute(
        "SELECT e.rev_id, e.event_ts, l.state, l.reason, l.checked_at, l.observation_age_s "
        "FROM edits e LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id "
        "WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? ORDER BY e.event_ts, e.rev_id",
        (wiki, p.start, p.end)).fetchall()
