"""Window features of the live models are unknown when collection, not editing, made the window counts."""
import numpy as np
import pytest

from analysis import config as analysis_config
from analysis import features, split
from analysis.tests.conftest import Builder
from app import config, scoring
from wikimon.tests.conftest import START, make_event

W = analysis_config.WINDOW_S
NOW = split.TRAIN.start + 3 * 86400            # window-aligned, more than 25 h after the schema start
CURRENT = NOW // W
WINDOWS = ("win_1", "win_2", "win_3", "win_4", "win_late", "win_dev")


@pytest.fixture
def db(tmp_path):
    """One human edit received in each of the 100 windows before NOW, and the edit to score at NOW + 60."""
    b = Builder(tmp_path / "live.sqlite")
    b.editor("a")
    for k in range(1, 101):
        t = (CURRENT - k) * W + 100
        b.edit(k, t, "a", event=t - 2)
    b.edit(1000, NOW + 60, "a", event=NOW + 58)
    b.rev = 2000
    yield b
    b.conn.close()


def late(b, window, n, lag=analysis_config.LATE_RECEIPT_S + 1, bot=0):
    """`n` more edits received in `window` (index before CURRENT) after a delay of `lag` seconds."""
    for i in range(n):
        b.rev += 1
        t = (CURRENT - window) * W + 200 + i
        b.edit(b.rev, t, "a", event=t - lag, bot_flag=bot)


def gap(b, start, end, detected, kind="collector_downtime"):
    b.conn.execute("INSERT INTO collection_gaps (session_id, kind, gap_start_ts, gap_end_ts, seconds, detected_at) "
                   "VALUES (1, ?, ?, ?, ?, ?)", (kind, start, end, end - start, detected))


def empty(b, *windows):
    """Remove the one edit of each of these windows (index before CURRENT)."""
    b.conn.executemany("DELETE FROM edits WHERE rev_id = ?", [(k,) for k in windows])


def live(b):
    conn = b.open()
    try:
        return features.as_of(conn, "enwiki", 1000), scoring.live_features(conn, "enwiki", 1000, None)
    finally:
        conn.close()


def blank(f):
    return {k for k in WINDOWS if f[k] is None}


def test_undisturbed_windows_are_left_as_they_are(db):
    plain, steady = live(db)
    assert steady == plain and plain["win_1"] == 1 and plain["win_dev"] is not None


def test_a_downtime_in_the_closed_windows_blanks_all_window_features(db):
    gap(db, (CURRENT - 2) * W + 100, (CURRENT - 2) * W + 100 + config.DOWNTIME_TOLERANCE_S + 1, NOW)
    plain, steady = live(db)
    assert blank(plain) == set() and blank(steady) == set(WINDOWS)
    assert {k: steady[k] for k in plain if k not in WINDOWS} == {k: plain[k] for k in plain if k not in WINDOWS}


def test_a_short_restart_within_the_tolerance_changes_nothing(db):
    gap(db, (CURRENT - 2) * W + 100, (CURRENT - 2) * W + 100 + config.DOWNTIME_TOLERANCE_S, NOW)
    assert blank(live(db)[1]) == set()


def test_a_downtime_split_over_two_windows_counts_per_window(db):
    edge = (CURRENT - 2) * W                        # 80 s in each of two closed windows: neither is disturbed
    gap(db, edge - 80, edge + 80, NOW)
    assert blank(live(db)[1]) == set()


def test_a_long_downtime_in_the_norm_blanks_only_the_deviation(db):
    gap(db, (CURRENT - 50) * W, (CURRENT - 40) * W, NOW)        # 10 of 96 windows: more than 10 %
    assert blank(live(db)[1]) == {"win_dev"}


def test_a_few_disturbed_norm_windows_leave_the_deviation(db):
    gap(db, (CURRENT - 50) * W, (CURRENT - 41) * W, NOW)        # 9 of 96 windows: the median hardly moves
    assert blank(live(db)[1]) == set()


def test_short_downtimes_in_one_window_are_added_up(db):
    base = (CURRENT - 2) * W
    gap(db, base + 10, base + 70, NOW)
    gap(db, base + 300, base + 360, NOW)                        # 60 + 60 s > 90 s
    assert blank(live(db)[1]) == set(WINDOWS)


def test_a_stream_data_gap_is_not_a_downtime(db):
    gap(db, (CURRENT - 2) * W, (CURRENT - 1) * W, NOW, kind="stream_data_gap")
    assert blank(live(db)[1]) == set()


def test_a_downtime_running_past_the_receipt_window_counts_only_closed_windows(db):
    gap(db, (CURRENT - 1) * W + 100, NOW + 50, NOW + 55)        # detected just before receipt at NOW + 60
    assert blank(live(db)[1]) == set(WINDOWS)


def test_a_downtime_recorded_at_the_receipt_time_is_not_seen(db):
    gap(db, (CURRENT - 2) * W, (CURRENT - 1) * W, NOW + 60)
    assert blank(live(db)[1]) == set()


def test_a_window_without_any_edit_is_an_outage(db):
    empty(db, 2)                                                # sleep within a session leaves no record
    plain, steady = live(db)
    assert plain["win_2"] == 0 and blank(steady) == set(WINDOWS)


def test_edits_of_the_other_wiki_keep_a_window_from_looking_empty(db):
    empty(db, 2)
    db.editor("r", wiki="ruwiki")
    db.edit(1, (CURRENT - 2) * W + 5, "r", wiki="ruwiki", event=(CURRENT - 2) * W + 3)
    assert blank(live(db)[1]) == set()


def test_empty_windows_in_the_norm_count_like_downtime(db):
    empty(db, *range(30, 40))
    assert blank(live(db)[1]) == {"win_dev"}


def test_a_downtime_recorded_after_receipt_is_not_seen(db):
    gap(db, (CURRENT - 2) * W, (CURRENT - 1) * W, NOW + 61)          # the edit was received at NOW + 60
    assert blank(live(db)[1]) == set()


def test_a_downtime_before_the_windows_in_use_is_ignored(db):
    first = CURRENT - analysis_config.CLOSED_WINDOWS - analysis_config.NORM_WINDOWS
    gap(db, (first - 5) * W, first * W, NOW)
    assert blank(live(db)[1]) == set()


def test_a_replay_window_with_mostly_late_edits_is_disturbed(db):
    late(db, 3, 2)                                  # window 3 before: 1 on time, 2 late
    assert blank(live(db)[1]) == set(WINDOWS)


def test_half_late_is_not_yet_a_replay(db):
    late(db, 3, 1)                                  # 1 on time, 1 late: not more than half
    assert blank(live(db)[1]) == set()


def test_late_means_more_than_ten_minutes_and_bots_do_not_count(db):
    late(db, 3, 2, lag=analysis_config.LATE_RECEIPT_S)    # exactly ten minutes is not late
    late(db, 2, 5, bot=1)                           # late bot edits are not in the window counts
    assert blank(live(db)[1]) == set()


def test_replay_windows_in_the_norm_blank_only_the_deviation(db):
    for k in range(30, 40):
        late(db, k, 3)
    assert blank(live(db)[1]) == {"win_dev"}


def test_late_edits_of_the_other_wiki_or_after_receipt_change_nothing(db):
    db.editor("r", wiki="ruwiki")
    for i in range(3):                                          # a ruwiki replay in a closed window
        t = (CURRENT - 2) * W + 300 + i
        db.edit(10 + i, t, "r", wiki="ruwiki", event=t - 3600)
    for i in range(5):                                          # an enwiki replay after the edit was received
        t = NOW + 61 + i
        db.edit(3000 + i, t, "a", event=t - 3600)
    assert blank(live(db)[1]) == set()


def test_a_batch_cache_gives_the_same_features(db):
    late(db, 3, 2)
    conn = db.open()
    try:
        cache = {}
        first = scoring.live_features(conn, "enwiki", 1000, None, cache)
        again = scoring.live_features(conn, "enwiki", 1000, None, cache)
        assert first == again == scoring.live_features(conn, "enwiki", 1000, None) and len(cache) == 1
    finally:
        conn.close()


def test_after_a_restart_the_stored_scores_and_the_edit_page_use_the_rule(live, models, client):
    """A real collector restart writes the downtime; the edit received after it is scored without the empty windows."""
    live.stream(make_event(10, ts=int(START + 50), user="~2026-1"))
    live.clock.t = START + 2 * 3600                             # off for two hours, then restarted
    live.stream(make_event(11, ts=int(START + 2 * 3600 - 10), user="~2026-1"))
    assert live.score(models) == (2, [])
    raw = features.as_of(live.conn, "enwiki", 11, models.lagged)
    used = scoring.live_features(live.conn, "enwiki", 11, models.lagged)
    assert raw["win_1"] == 0 and used["win_1"] is None
    stored = live.scores()
    for m in config.METHODS:
        expected = models.models["enwiki"][m].score(scoring.to_frame([dict(used)]))[0]
        assert stored[("enwiki", 11, models.version("enwiki", m))] == pytest.approx(expected)
    differs = [m for m in ("iforest", "lof")
               if not np.isclose(models.models["enwiki"][m].score(scoring.to_frame([raw]))[0],
                                 stored[("enwiki", 11, models.version("enwiki", m))])]
    assert differs                                              # the rule changed what the detectors saw
    assert "Scored before the disturbed-window rule" not in client.get("/edit/enwiki/11").text
    since = scoring.rule_since(live.conn)
    live.conn.execute("UPDATE collection_meta SET value = ? WHERE key = ?", (repr(since + 3600), scoring.RULE_KEY))
    live.conn.commit()
    assert "Scored before the disturbed-window rule" in client.get("/edit/enwiki/11").text
