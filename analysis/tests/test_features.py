import math

import pytest

from analysis import build, features, split

T = split.TRAIN.start + 5 * 86400 + 450.0     # t_r of the edit under test, inside a 15-minute window
DAY = 86400
TARGET = 1000


def base(b):
    """History of editor a, another editor, window traffic and the target edit."""
    b.editor("a", "permanent", 0)
    b.editor("other", "temporary", 0)
    b.editor("late", "pending", None, None)
    b.editor("bot", "permanent", 1)
    b.edit(1, T - 8 * DAY, page=1)
    b.edit(2, T - 3 * DAY, page=2)
    b.edit(3, T - 2.5 * DAY, page=2)
    b.edit(4, T - 3600, page=3)
    b.label(1, T - 6 * DAY, "tag_observed")
    b.label(2, T - 0.9 * DAY, "tag_not_observed")
    b.label(3, T - 0.4 * DAY, "unknown", "revision_not_found")
    for i in range(100):                        # one edit in each of the 100 windows before
        b.edit(100 + i, T - 450 - 900 * (i + 1) + 10, editor_id="other", page=50 + i)
    b.edit(99, T - 460, editor_id="bot", page=49, bot_flag=1)      # bots do not count in the windows
    b.edit(TARGET, T, page=4, len_old=200, len_new=50, minor=1)
    b.edit(TARGET + 1, T + 5, editor_id="late", page=5)


def both(conn, rev_ids=(TARGET, TARGET + 1)):
    replayed = {f["rev_id"]: f for f in features.replay(conn, "enwiki", ("train", "validation", "test"))}
    return {r: (features.as_of(conn, "enwiki", r), replayed[r]) for r in rev_ids}


def test_feature_values(builder):
    base(builder)
    ref, rep = both(builder.open())[TARGET]
    assert ref == rep
    assert (ref["size_delta"], ref["size_rel"], ref["is_minor"]) == (-150, -0.75, 1)
    assert (ref["edits_24h"], ref["edits_7d"], ref["pages_7d"]) == (1, 3, 2)
    assert (ref["prior_labelled"], ref["prior_tag_share"]) == (2, 0.5)    # the unknown label is left out
    # revision 4 was received exactly 1 h before T, so it adds one edit to the fourth closed window
    assert [ref[f"win_{k}"] for k in (1, 2, 3, 4)] == [1, 1, 1, 2]
    assert ref["win_dev"] == pytest.approx(math.log((1 + 5 / 4) / (1 + 1)))
    assert ref["hour_utc"] == pytest.approx(448 / 3600)
    assert ref["editor_category"] == "permanent"


def add_future(b):
    """Everything that can appear after T, including rows that look old."""
    b.edit(2000, T + 1, page=9)
    b.edit(2001, T + 60, page=2, event=T - 5 * DAY)                      # late arrival with an old edit time
    b.edit(2002, T + 2, editor_id="other", page=10)
    b.edit(2003, T + 3, page=11, bot_flag=1)
    b.label(4, T + 1, "tag_observed")                                    # label of an earlier edit, recorded later
    b.label(TARGET, T + 2 * DAY, "tag_observed")
    b.conn.execute("UPDATE edits SET page_id = 77 WHERE rev_id IN (1, 2, ?)", (TARGET,))
    b.conn.execute("UPDATE editors SET category = 'permanent', groups_bot = 1, resolved_at = ? "
                   "WHERE editor_id = 'late'", (T + 12,))


def test_future_rows_change_no_feature(make_builder):
    before, after = make_builder("before"), make_builder("after")
    base(before), base(after)
    add_future(after)
    a, b = both(before.open())[TARGET], both(after.open())[TARGET]
    assert a == b


def test_past_rows_do_change_features(make_builder):
    """Power of the test above: the same kinds of rows matter once they are in the past."""
    before, after = make_builder("before"), make_builder("after")
    base(before), base(after)
    after.edit(2000, T - 1, page=9)
    after.edit(2002, T - 900, editor_id="other", page=10)
    after.label(4, T - 1, "tag_observed")
    a, b = both(before.open())[TARGET], both(after.open())[TARGET]
    for old, new in zip(a, b):
        changed = {k for k in features.FEATURES if old[k] != new[k]}
        assert {"edits_24h", "edits_7d", "pages_7d", "prior_tag_share", "win_1", "win_dev"} <= changed


def test_rows_at_exactly_t_r_are_not_used(builder):
    base(builder)
    builder.edit(900, T, page=12)                # same receipt time, sorted before the target
    builder.edit(3000, T, page=12)               # same receipt time, sorted after it
    builder.label(4, T)                          # recorded exactly at t_r
    ref, rep = both(builder.open())[TARGET]
    assert ref == rep
    assert (ref["edits_24h"], ref["prior_labelled"]) == (1, 2)


def test_history_window_start_is_inclusive(builder):
    builder.editor("a")
    builder.edit(1, T - DAY)
    builder.edit(2, T - DAY - 0.5)
    builder.edit(3, T - 7 * DAY, page=2)
    builder.edit(4, T - 7 * DAY - 0.5, page=3)
    builder.edit(TARGET, T)
    ref, rep = both(builder.open(), (TARGET,))[TARGET]
    assert ref == rep
    assert (ref["edits_24h"], ref["edits_7d"], ref["pages_7d"]) == (1, 3, 2)


def test_category_and_bot_group_count_only_once_recorded(builder):
    builder.editor("slow", "permanent", 1, T + 10)      # bot group, found 10 s after the first edit
    builder.editor("temp", "temporary", 0, T)           # recognised from the name of this very event
    builder.edit(1, T, editor_id="slow")
    builder.edit(2, T, editor_id="temp")
    builder.edit(3, T + 11, editor_id="slow")
    builder.edit(4, T + 12, editor_id="temp", bot_flag=1)
    conn = builder.open()
    rows = {f["rev_id"]: f for f in features.replay(conn, "enwiki", ("train",))}
    assert set(rows) == {1, 2}                          # 3: known bot group, 4: bot flag
    assert rows[1]["editor_category"] == "pending"
    assert rows[2]["editor_category"] == "temporary"
    assert features.as_of(conn, "enwiki", 3)["editor_category"] == "permanent"


def test_windows_before_the_collection_start_are_missing(builder):
    builder.editor("a")
    start = builder.conn.execute("SELECT value FROM collection_meta WHERE key='collection_start'").fetchone()[0]
    builder.conn.execute("UPDATE collection_meta SET value = ? WHERE key = 'collection_start'",
                         (T - 3 * 900,))
    builder.edit(TARGET, T)
    ref, rep = both(builder.open(), (TARGET,))[TARGET]
    assert start and ref == rep
    assert ref["win_1"] is None and ref["win_dev"] is None and ref["history_7d_complete"] == 0


def test_wikis_are_separate(builder):
    base(builder)
    builder.editor("a", wiki="ruwiki")
    builder.edit(5000, T - 60, wiki="ruwiki", page=900)
    builder.edit(5001, T - 1000, wiki="ruwiki", page=901)
    ref, rep = both(builder.open())[TARGET]
    assert ref == rep
    assert (ref["edits_24h"], ref["win_2"]) == (1, 1)


def test_replay_stops_at_the_requested_part(builder):
    builder.editor("a")
    builder.edit(1, split.VALIDATION.start + 100)
    builder.edit(2, split.VALIDATION.end - 10)
    builder.edit(3, split.GAP.start + 10)
    builder.edit(4, split.TEST.start + 10)
    conn = builder.open()
    assert [f["rev_id"] for f in features.replay(conn, "enwiki", ("train", "validation"))] == [1, 2]
    assert [f["rev_id"] for f in features.replay(conn, "enwiki", ("test",))] == [4]


def test_edit_of_a_later_day_received_earlier_is_still_history(builder):
    builder.editor("a")
    # the collector clock ran up to 3 s behind, so an event time can even exceed later receipts
    builder.edit(1, split.VALIDATION.end + 59, event=split.VALIDATION.end + 61)
    builder.edit(2, split.VALIDATION.end + 60, event=split.VALIDATION.end - 30)
    conn = builder.open()
    rows = list(features.replay(conn, "enwiki", ("validation",)))
    assert [(f["rev_id"], f["edits_24h"]) for f in rows] == [(2, 1)]
    assert rows[0] == features.as_of(conn, "enwiki", 2)


def test_table_matches_the_reference(builder, tmp_path):
    base(builder)
    conn = builder.open()
    path = build.build(conn, tmp_path / "out" / "features.sqlite", ("train",), None, report=lambda _: None)
    checked, differences = build.compare(conn, path, 1000, None)
    # of the 107 base edits, revision 1 lies before the part and 99 is a bot edit
    assert (checked, differences) == (105, [])


def test_no_outcome_or_label_time_field_is_a_feature():
    assert not {"page_id", "state", "reason", "checked_at", "patrolled"} & set(build.COLUMNS)


def test_new_page_with_empty_comment(builder):
    builder.editor("a")
    builder.edit(TARGET, T, edit_type="new", old_rev_id=None, len_old=None, len_new=40, comment_empty=1)
    builder.edit(TARGET + 1, T + 1, len_old=40, len_new=160, page=2)
    builder.edit(TARGET + 2, T + 2, len_old=0, len_new=0, page=3)
    got = both(builder.open(), (TARGET, TARGET + 1, TARGET + 2))
    for rev, expected in ((TARGET, (1, 1, 0, 40, 1.0)), (TARGET + 1, (0, 0, 0, 120, 0.75)),
                          (TARGET + 2, (0, 0, 0, 0, 0.0))):
        for f in got[rev]:
            assert (f["is_new"], f["empty_comment"], f["is_minor"], f["size_delta"], f["size_rel"]) == expected


def test_window_norm_is_the_median_of_exactly_96_windows():
    current, start = 2000, 0
    values = {current - k: 10 for k in (1, 2, 3, 4)}
    values.update({current - 4 - k: (3 if k <= 48 else 7) for k in range(1, 97)})   # median 5
    values[current - 4 - 97] = 10 ** 6                                              # outside the norm
    values[current - 4 - 96] = 10 ** 6                                              # inside: 95 windows give 3
    f = features.window_features(lambda i: values.get(i, 0), lambda i: 0, current * 900 + 5.0, start)
    assert f["win_dev"] == pytest.approx(math.log(11 / 6))


@pytest.mark.parametrize("start,has_windows,has_norm", [
    (1996 * 900, True, False), (1996 * 900 + 1, False, False),       # the oldest of the four windows
    (1900 * 900, True, True), (1900 * 900 + 1, True, False)])        # the oldest norm window
def test_window_start_boundaries(start, has_windows, has_norm):
    f = features.window_features(lambda i: 1, lambda i: 0, 2000 * 900 + 5.0, start)
    assert (f["win_4"] is not None, f["win_dev"] is not None) == (has_windows, has_norm)


def test_late_receipts_in_the_windows_are_counted(builder):
    base(builder)
    builder.edit(4000, T - 500, editor_id="other", page=60, event=T - 500 - 601)      # late, window 1
    builder.edit(4001, T - 501, editor_id="other", page=61, event=T - 501 - 600)      # exactly 10 min: not late
    builder.edit(4002, T - 10, editor_id="other", page=62, event=T - 5000)            # open window
    ref, rep = both(builder.open())[TARGET]
    assert ref == rep and ref["win_late"] == 1
    assert "win_late" not in features.FEATURES


def test_category_recorded_exactly_at_t_r_is_not_known():
    assert features.known_category("permanent", T, T) == "pending"
    assert features.known_category("permanent", T - 0.001, T) == "permanent"
    assert features.known_category("pending", None, T) == "pending"
    assert features.known_bot(0, 1, T, T) is False and features.known_bot(0, 1, T - 1, T) is True


def test_label_recorded_before_its_edit_was_received_waits_for_the_receipt(builder):
    builder.editor("a")
    builder.edit(1, T + 50, event=T - 4 * DAY)
    builder.label(1, T - DAY)
    builder.edit(2, T, page=2)
    builder.edit(3, T + 60, page=3)
    got = both(builder.open(), (2, 3))
    assert [[f["prior_labelled"] for f in got[r]] for r in (2, 3)] == [[0, 0], [1, 1]]


def test_comparison_reports_a_wrong_row_set(builder, tmp_path):
    import sqlite3
    base(builder)
    conn = builder.open()
    path = build.build(conn, tmp_path / "f.sqlite", ("train",), None, report=lambda _: None)
    table = sqlite3.connect(path)
    table.execute("DELETE FROM features WHERE rev_id = ?", (TARGET,))
    table.commit()
    table.close()
    assert ("enwiki", TARGET, "row set", False, True) in build.compare(conn, path, 5, None)[1]


def test_ip_category_is_known_from_the_event():
    assert features.known_category("ip", None, T) == "ip"
