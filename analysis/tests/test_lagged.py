import json
import sqlite3

import joblib
import numpy as np
import pandas as pd
import pytest

from analysis import __main__ as cli, build, clustering as cl, config, db, editor_days, features, lagged, split

DAY = 86400
START = split.TRAIN.start                       # 23 Oct 00:00
VAL = split.VALIDATION.start
T = START + 5 * DAY + 450.0                     # 28 Oct, t_r of the edit under test
REF = lagged.FIRST_DAY + 5
TARGET = 1000
WIKI = "enwiki"


class ByEdits:
    """Stand-in model: cluster = base + number of edits of the day (from log_edits), so it is readable."""

    def __init__(self, base=0):
        self.base = base

    def assign(self, x):
        return self.base + np.rint(np.exp(x[:, 0])).astype(int)


def models(ready=VAL + 8):
    """Other clusters on each wiki: Russian numbers are 20000 higher and its frozen model is ready 5 s earlier."""
    add = {"enwiki": 0, "ruwiki": 20000}
    days = range(lagged.FIRST_DAY + 1, lagged.FROZEN_FROM + 1)
    return lagged.Models({w: {d: ByEdits(a + 100 * (d - lagged.FIRST_DAY)) for d in days} for w, a in add.items()},
                         {w: ByEdits(a + 5000) for w, a in add.items()}, {"enwiki": ready, "ruwiki": ready - 5})


def both(conn, rev_id=TARGET, m=None, wiki=WIKI):
    m = m or models()
    ref = features.as_of(conn, wiki, rev_id, m)
    rep = [f for f in features.replay(conn, wiki, ("train", "validation", "test"), m) if f["rev_id"] == rev_id]
    assert len(rep) == 1 and {k: rep[0][k] for k in ref} == ref
    return ref["prev_cluster"], ref["prev_cluster_age"]


# --- definition -------------------------------------------------------------------------------

def test_latest_active_day_is_used_and_older_days_are_not(builder):
    builder.editor("a")
    builder.edit(1, T - 4 * DAY)
    for i in range(3):
        builder.edit(10 + i, T - 2 * DAY + i, page=i + 1)
    builder.edit(TARGET, T)
    assert both(builder.open()) == ("503", 2)          # refit of 28 Oct (+500), three edits on 26 Oct


def test_editor_without_a_completed_day(builder):
    builder.editor("a")
    builder.edit(1, T - 400)                           # same day
    builder.edit(TARGET, T)
    assert both(builder.open()) == (lagged.NO_HISTORY, None)


def test_own_day_is_never_used_even_if_received_after_midnight(builder):
    builder.editor("a")
    night = START + 5 * DAY
    builder.edit(1, night - 5000)                      # 27 Oct
    builder.edit(2, night - DAY - 5000)                # 26 Oct
    builder.edit(TARGET, night + 3000, event=night - 60)       # made on 27 Oct, received on 28 Oct
    assert both(builder.open()) == ("401", 1)          # 26 Oct, refit of 27 Oct


def test_clock_skew_across_midnight_does_not_open_the_receipt_day(builder):
    builder.editor("a")
    night = START + 5 * DAY
    builder.edit(1, night - 5000)
    builder.edit(2, night - DAY - 5000)
    builder.edit(TARGET, night - 1, event=night + 1)   # edit time after the receipt time
    assert both(builder.open()) == ("401", 1)


def test_rows_received_later_or_at_the_same_time_are_not_in_the_summary(builder):
    builder.editor("a")
    builder.edit(1, T - DAY)
    builder.edit(2, T, event=T - DAY)                  # same t_r
    builder.edit(3, T + 1, event=T - DAY)
    builder.edit(TARGET, T)
    assert both(builder.open()) == ("501", 1)


def test_late_row_already_received_is_in_the_summary(builder):
    builder.editor("a")
    builder.edit(1, T - DAY)
    builder.edit(2, T - 1, event=T - DAY)
    builder.edit(TARGET, T)
    assert both(builder.open()) == ("502", 1)


def test_summary_is_refreshed_when_a_late_row_arrives_between_two_edits(builder):
    builder.editor("a")
    builder.edit(1, T - DAY)
    builder.edit(TARGET, T)
    builder.edit(2, T + 10, event=T - DAY + 1)
    builder.edit(TARGET + 1, T + 20)
    conn = builder.open()
    assert both(conn) == ("501", 1) and both(conn, TARGET + 1) == ("502", 1)


def test_summary_is_named_again_by_the_next_model(builder):
    builder.editor("a")
    builder.edit(1, T - DAY)
    builder.edit(TARGET, T)
    builder.edit(TARGET + 1, T + 1)
    builder.edit(TARGET + 2, T + 2 * DAY, event=T + 2 * DAY)
    conn = builder.open()
    assert both(conn) == ("501", 1) and both(conn, TARGET + 2) == ("702", 2)


def test_one_summary_named_by_two_models(builder):
    builder.editor("a")
    night = START + 5 * DAY                            # 28 Oct 00:00
    builder.edit(1, night - DAY - 5000)                # 26 Oct
    builder.edit(TARGET, night + 60)                   # refit of 28 Oct
    builder.edit(TARGET + 1, night + 90, event=night - 60)     # received after it, but made on 27 Oct
    builder.editor("b")
    builder.edit(2, VAL - 5000, editor_id="b", page=9)
    builder.edit(TARGET + 2, VAL + 5, editor_id="b", page=9)   # frozen model not ready
    builder.edit(TARGET + 3, VAL + 50, editor_id="b", page=9)
    conn = builder.open()
    assert [both(conn, TARGET + i) for i in range(4)] == [("501", 2), ("401", 1), ("1001", 1), ("5001", 1)]


def test_bot_flagged_edits_make_no_day(builder):
    builder.editor("a")
    builder.edit(1, T - 2 * DAY)
    builder.edit(2, T - DAY, bot_flag=1)
    builder.edit(TARGET, T)
    assert both(builder.open()) == ("501", 2)


def test_partial_first_collection_day_is_not_used(builder):
    builder.editor("a")
    builder.edit(1, START - 100)                       # 22 Oct
    builder.edit(TARGET, START + DAY + 5)              # 24 Oct
    builder.edit(2, START, event=START)                # first second of 23 Oct
    builder.edit(TARGET + 1, START + 100)              # 23 Oct: no model and no completed day
    conn = builder.open()
    assert both(conn) == ("102", 1)
    assert both(conn, TARGET + 1) == (lagged.NO_HISTORY, None)


def test_editors_and_wikis_are_separate(builder):
    for wiki in config.WIKIS:
        builder.editor("a", wiki=wiki)
    builder.editor("b")
    builder.edit(1, T - DAY, editor_id="b")
    builder.edit(2, T - DAY, wiki="ruwiki", page=70)
    builder.edit(TARGET, T)
    assert both(builder.open()) == (lagged.NO_HISTORY, None)


def test_each_wiki_uses_its_own_models_and_ready_time(builder):
    builder.editor("a", wiki="ruwiki")
    builder.edit(1, T - DAY, wiki="ruwiki")
    builder.edit(TARGET, T, wiki="ruwiki")
    builder.editor("b", wiki="ruwiki")
    builder.edit(2, VAL - 5000, editor_id="b", wiki="ruwiki")
    for i, after in ((1, 2), (2, 5)):                   # Russian model ready after 3 s, the English one after 8 s
        builder.edit(TARGET + i, VAL + after, editor_id="b", wiki="ruwiki", event=VAL + after)
    conn = builder.open()
    assert [both(conn, TARGET + i, wiki="ruwiki")[0] for i in range(3)] == ["20501", "21001", "25001"]


def test_the_age_of_the_lagged_day_has_no_limit(builder):
    builder.editor("a")
    builder.edit(1, START + 5000)                       # 23 Oct
    builder.edit(TARGET, split.TEST.start + DAY + 5000)  # 16 Nov
    assert both(builder.open()) == ("5001", 24)


def test_days_of_the_gap_count_as_completed_days(builder):
    builder.editor("a")
    builder.edit(1, START + 5000)
    builder.edit(2, split.GAP.end - 5000), builder.edit(3, split.GAP.end - 4000)
    builder.edit(TARGET, split.TEST.start + 5000)
    assert both(builder.open()) == ("5002", 1)


def test_without_models_the_feature_is_missing_not_no_history(builder):
    builder.editor("a")
    builder.edit(TARGET, T)
    conn = builder.open()
    assert features.as_of(conn, WIKI, TARGET)["prev_cluster"] is None
    assert [f["prev_cluster"] for f in features.replay(conn, WIKI, ("train",))] == [None]


def test_feature_is_a_model_input_and_the_age_is_not():
    assert "prev_cluster" in features.FEATURES and "prev_cluster_age" in features.META


# --- no future information --------------------------------------------------------------------

def history(b):
    b.editor("a")
    b.editor("late", "pending", None, None)
    b.edit(1, T - 3 * DAY, page=2)
    b.edit(2, T - DAY, page=3, len_new=90)
    b.edit(3, T - DAY + 60, page=3)
    b.edit(4, T - 60, page=5)
    b.edit(TARGET, T)


def test_future_rows_change_nothing(make_builder):
    before, after = make_builder("before"), make_builder("after")
    history(before), history(after)
    after.edit(2000, T + 1, event=T - DAY + 5)                  # old edit, received later
    after.edit(2001, T + 2, event=T - 2 * DAY)
    after.edit(2002, T + DAY)
    after.edit(2003, T + 9 * DAY)
    after.label(2, T + 1), after.label(3, T + 1, "unknown", "page_deleted")
    after.conn.execute("UPDATE edits SET page_id = 9 WHERE rev_id < 10")
    after.conn.execute("UPDATE editors SET groups_bot = 1, resolved_at = ? WHERE editor_id = 'late'", (T + 5,))
    assert both(before.open()) == both(after.open()) == ("502", 1)


def test_past_rows_do_change_it(builder):
    history(builder)
    builder.edit(5, T - 1, event=T - DAY + 90)
    assert both(builder.open()) == ("503", 1)


@pytest.mark.parametrize("ref, t_r, expected", [
    (lagged.FIRST_DAY, START + 5, None),
    (lagged.FIRST_DAY + 1, START + DAY, 100),
    (lagged.FROZEN_FROM - 1, VAL - 1, 900),
    (lagged.FROZEN_FROM - 1, VAL + 3 * DAY, 900),       # training edit received late: never the frozen model
    (lagged.FROZEN_FROM, VAL + 1, 1000),                # the frozen model is not ready yet
    (lagged.FROZEN_FROM, VAL + 8, 1000),                # only strictly after its last input
    (lagged.FROZEN_FROM, VAL + 8.01, 5000),
    (lagged.FROZEN_FROM + 13, VAL + 13 * DAY, 5000),
])
def test_model_available_at_t_r(ref, t_r, expected):
    m = models().pick(WIKI, ref, t_r)
    assert (m and m.base) == expected


def test_last_refit_serves_until_the_frozen_model_is_ready():
    assert models(ready=VAL + 2 * DAY).pick(WIKI, lagged.FROZEN_FROM + 1, VAL + DAY + 5).base == 1000


def test_refit_inputs_are_what_was_known_when_the_day_began(builder):
    begins = REF * DAY
    for i, (name, bot, resolved) in enumerate((("a", 0, 1.0), ("known_bot", 1, begins - 1), ("bot_at", 1, begins),
                                               ("later_bot", 1, begins + 1), ("open", None, None))):
        builder.editor(name, "permanent", bot, resolved)
        builder.edit(100 + i, begins - 500, editor_id=name)
    builder.edit(1, begins - 0.5)                       # in
    builder.edit(2, begins, event=begins - 5)           # received exactly when the day begins: out
    builder.edit(3, begins + 60, event=begins - 5)      # received later: out
    builder.edit(4, begins + 1, event=begins)           # the day itself: out
    builder.edit(5, begins - 1, bot_flag=1)             # out
    builder.editor("early")
    builder.edit(6, START - 1, editor_id="early")       # 22 Oct: out
    builder.edit(7, begins - 1, event=begins + 1)       # edit time in the day itself: out
    days = lagged.inputs(lagged.training_rows(builder.open(), WIKI), REF)
    assert dict(zip(days["editor_id"], days["edits"])) == {"a": 2, "bot_at": 1, "later_bot": 1, "open": 1}


def test_refit_uses_every_earlier_complete_day(builder):
    builder.editor("a")
    for d in range(-1, 10):                             # 22 Oct to 1 Nov
        builder.edit(100 + d, START + d * DAY + 5000)
    rows = lagged.training_rows(builder.open(), WIKI)
    for day in range(lagged.FIRST_DAY + 1, lagged.FROZEN_FROM + 1):
        assert lagged.inputs(rows, day)["day"].tolist() == list(range(lagged.FIRST_DAY, day))


def test_refit_inputs_are_the_q1_editor_days(builder):
    rng = np.random.default_rng(3)
    for wiki, bot in (("enwiki", 0), ("ruwiki", 1)):    # the same editor id is a bot on the other wiki only
        builder.editor("a", wiki=wiki), builder.editor("b", "temporary", bot, wiki=wiki)
    for rev in range(1, 200):
        new = rng.random() < .2
        builder.edit(rev, START + float(rng.random()) * 9.9 * DAY, editor_id="ab"[int(rng.integers(2))],
                     wiki=config.WIKIS[int(rng.integers(2))], page=1 + rev % 7 if rev < 100 else rev,
                     edit_type="new" if new else "edit", len_old=None if new else int(rng.integers(900)),
                     len_new=int(rng.integers(900)), minor=int(rng.random() < .3),
                     comment_empty=int(rng.random() < .6))
    conn = builder.open()
    for wiki in config.WIKIS:
        mine = lagged.inputs(lagged.training_rows(conn, wiki), lagged.FROZEN_FROM)
        theirs = editor_days.editor_days(editor_days.load_edits(conn, wiki, "train"))
        assert len(mine) > 9
        pd.testing.assert_frame_equal(mine.drop(columns="category"), theirs.drop(columns="category"))


def test_frozen_model_is_ready_after_its_last_receipt_or_bot_group(builder):
    builder.editor("a"), builder.editor("bot", "permanent", 1, VAL + 30)
    builder.edit(1, VAL + 8, event=VAL - 1)
    builder.edit(2, VAL + 50, event=VAL + 40)           # validation edit
    conn = builder.open()
    assert lagged.frozen_ready(lagged.training_rows(conn, WIKI)) == VAL + 8
    builder.edit(3, VAL - 9, editor_id="bot")
    builder.conn.commit()
    assert lagged.frozen_ready(lagged.training_rows(db.open_readonly(builder.path), WIKI)) == VAL + 30


def populate(b, wiki=WIKI, days=10, seed=0, first=1, kinds=2):
    """Behaviour types: many small edits on one page, one new page, and (third) one large removal."""
    rng, rev = np.random.default_rng(seed), first
    for e in range(12):
        b.editor(f"e{e}", wiki=wiki)
    for d in range(days):
        for e in range(12):
            kind = e % kinds
            for i in range(1 if kind else int(rng.integers(8, 14))):
                at, noise = START + d * DAY + 1000 + 50 * e + i, int(rng.integers(9))
                b.edit(rev, at, editor_id=f"e{e}", wiki=wiki, page=(100 + rev if kind else e) + first * 1000,
                       edit_type="new" if kind == 1 else "edit", minor=int(not kind), comment_empty=int(kind == 2),
                       len_old=100 if kind < 2 else 9000, len_new=(101, 5000, 60)[kind] + noise)
                rev += 1
    return rev


def test_later_rows_change_no_earlier_refit(make_builder):
    few, many = make_builder("few"), make_builder("many")
    rev = populate(few, days=4)
    populate(many, days=4)
    for i in range(40):                                 # late arrivals and a different fifth day
        many.edit(rev + i, START + 4 * DAY + i, editor_id="e1", event=START + (i % 4) * DAY + 5, len_new=10 ** 6)
    many.conn.execute("UPDATE editors SET groups_bot = 1, resolved_at = ? WHERE editor_id = 'e2'",
                      (START + 4 * DAY + 1,))
    days = range(lagged.FIRST_DAY + 1, lagged.FIRST_DAY + 5)
    a, b = (lagged.fit_daily(lagged.training_rows(x.open(), WIKI), 2, days)[0] for x in (few, many))
    for d in days:
        assert np.array_equal(a[d].model.model.centers, b[d].model.model.centers)
        assert np.array_equal(a[d].names, b[d].names)


def test_no_label_is_read(builder):
    populate(builder)
    for rev in range(1, 30):
        builder.label(rev, START + 3 * DAY)
    conn = builder.open()

    def deny(action, table, *_):
        return sqlite3.SQLITE_DENY if table == "edit_labels" else sqlite3.SQLITE_OK
    conn.set_authorizer(deny)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("SELECT state FROM edit_labels").fetchone()
    rows = lagged.training_rows(conn, WIKI)
    daily, _ = lagged.fit_daily(rows, 2, range(lagged.FIRST_DAY + 1, lagged.FROZEN_FROM + 1))
    m = lagged.Models({WIKI: daily}, {WIKI: daily[lagged.FROZEN_FROM]}, {WIKI: lagged.frozen_ready(rows)})
    got = lagged.lagged_cluster_sql(conn, m, WIKI, "e1", START + 3 * DAY, START + 3 * DAY)
    assert got[0] in ("0", "1") and got[1] == 1


# --- names of the clusters --------------------------------------------------------------------

def test_match_finds_the_permutation():
    old = np.array([0, 0, 1, 1, 2, 2, 2])
    new = np.array([2, 2, 0, 0, 1, 1, 0])               # old 0 = new 2, 1 = 0, 2 = 1 except one row
    names, overlap = lagged.match(new, old, 3)
    assert names.tolist() == [1, 2, 0] and overlap == pytest.approx(6 / 7)


class Shuffled:
    def __init__(self, names):
        self.names = np.array(names)

    def assign(self, x):
        return self.names[x[:, 0].astype(int)]


def test_refits_are_chained_to_the_one_before(monkeypatch):
    raw = iter([[0, 1, 2], [2, 0, 1], [1, 2, 0]])       # the same types under new numbers each day
    x = np.repeat(np.arange(3.0), 4)[:, None]
    monkeypatch.setattr(lagged, "inputs", lambda rows, day: None)
    monkeypatch.setattr(lagged, "matrix", lambda days: x)
    monkeypatch.setattr(cl, "fit_many", lambda x, wanted, seed: {wanted[0]: Shuffled(next(raw))})
    daily, _ = lagged.fit_daily(None, 3, [1, 2, 3])
    for m in daily.values():
        assert np.array_equal(m.assign(x), x[:, 0])


def test_chain_links_to_the_previous_refit_not_to_the_first(monkeypatch):
    class Split:
        def __init__(self, at):
            self.at = at

        def assign(self, x):
            return (x[:, 0] >= self.at).astype(int)
    made, x = iter([Split(10), Split(20), Split(20)]), {
        1: np.array([[5.0], [15.0]]), 2: np.array([[5.0], [25.0]]), 3: np.array([[12.0]] * 5 + [[25.0]] * 4)}
    monkeypatch.setattr(lagged, "inputs", lambda rows, day: day)
    monkeypatch.setattr(lagged, "matrix", lambda day: x[day])
    monkeypatch.setattr(cl, "fit_many", lambda x, wanted, seed: {wanted[0]: next(made)})
    assert lagged.fit_daily(None, 2, [1, 2, 3])[0][3].names.tolist() == [0, 1]      # first refit: [1, 0]


def test_frozen_model_takes_the_numbers_of_the_last_refit():
    x = np.arange(3.0)[:, None]
    last = lagged.Named(Shuffled([0, 2, 1]), np.array([1, 2, 0]))
    frozen = Shuffled([2, 0, 1])
    named = lagged.name_frozen(last, frozen, x, 3)
    assert np.array_equal(named.assign(x), last.assign(x)) and named.model is frozen
    cycle = lagged.Named(Shuffled([0, 1, 2]), np.array([1, 2, 0]))          # not its own inverse
    named = lagged.name_frozen(cycle, Shuffled([0, 1, 2]), x, 3)
    assert named.assign(x).tolist() == [1, 2, 0]
    assert [lagged.q1_numbers(named)[c] for c in named.assign(x)] == [0, 1, 2]


def test_streaming_summary_matches_the_q1_definition():
    rng = np.random.default_rng(1)
    for n in (1, 2, 5, 40):
        rows = [dict(page_key=int(rng.integers(4)), len_old=None if rng.random() < .3 else int(rng.integers(500)),
                     len_new=int(rng.integers(500)), edit_type="new" if rng.random() < .3 else "edit",
                     minor=int(rng.integers(2)), comment_empty=int(rng.integers(2))) for _ in range(n)]
        rows.append(dict(rows[0], len_old=7, len_new=7))        # unchanged size is no removal
        s = lagged.DaySummary()
        for r in rows:
            s.add(r)
        frame = pd.DataFrame([{"rev_id": i, "editor_id": "a", "page_key": r["page_key"], "day": 1, "category": "",
                               "new": int(r["edit_type"] == "new"), "minor": r["minor"], "empty": r["comment_empty"],
                               "delta": r["len_new"] - (r["len_old"] or 0)} for i, r in enumerate(rows)])
        assert np.allclose(s.vector(), lagged.matrix(editor_days.editor_days(frame)))


# --- files ------------------------------------------------------------------------------------

KS = {"enwiki": 2, "ruwiki": 3}
LATE = {"enwiki": 8.25, "ruwiki": 1.5}                  # last training receipt after 2 Nov 00:00


def freeze_q1(b, out):
    rev = populate(b)
    populate(b, "ruwiki", seed=1, first=rev, kinds=3)
    for wiki, offset in (("enwiki", 90000), ("ruwiki", 95000)):
        for e in range(8):                              # fewer validation than training editor-days
            b.edit(offset + e, VAL + 1000 + e, editor_id=f"e{e}", wiki=wiki, page=offset + e)
        b.edit(offset + 50, VAL + LATE[wiki], event=VAL - 5, editor_id="e1", wiki=wiki, page=offset + 50,
               edit_type="new", len_new=5000)
    b.conn.commit()
    b.conn.execute("PRAGMA journal_mode = DELETE")
    conn = db.open_readonly(b.path)
    x = {w: lagged.matrix(editor_days.editor_days(editor_days.load_edits(conn, w, "train"))) for w in config.WIKIS}
    joblib.dump({w: {"kmeans": cl.fit_many(x[w], [("kmeans", KS[w], None)], 5)["kmeans", KS[w], None]}
                 for w in config.WIKIS}, out / "q1_models.joblib")
    (out / "q1.json").write_text(json.dumps({
        "models_file_sha256": db.sha256(out / "q1_models.joblib"), "features": lagged.X, "dataset_sha256": "d",
        "wikis": {w: {"chosen": {"kmeans": {"k": KS[w]}}} for w in config.WIKIS}}), encoding="utf-8")
    return conn


def test_fit_load_build_and_compare(builder, tmp_path, monkeypatch):
    conn = freeze_q1(builder, tmp_path)
    seen, real = [], lagged.name_frozen
    monkeypatch.setattr(lagged, "name_frozen", lambda last, frozen, x, k: seen.append((last, len(x), k)) or real(
        last, frozen, x, k))
    chains, fit_daily = [], lagged.fit_daily
    monkeypatch.setattr(lagged, "fit_daily", lambda *a: chains.append(fit_daily(*a)) or chains[-1])
    record = lagged.fit(conn, tmp_path, report=lambda _: None)
    assert [s[1:] for s in seen] == [(120, 2), (120, 3)]        # named on the training editor-days only
    assert all(s[0] is daily[lagged.FROZEN_FROM] for s, (daily, _) in zip(seen, chains, strict=True))
    m, digest = lagged.load(tmp_path)
    assert digest == record["models_file_sha256"] and record["dataset_sha256"] == "d"
    assert record["source_files_sha256"]["lagged.py"] and record["versions"]["sklearn"]
    frozen = joblib.load(tmp_path / "q1_models.joblib")
    for wiki in config.WIKIS:
        assert sorted(m.daily[wiki]) == list(range(lagged.FIRST_DAY + 1, lagged.FROZEN_FROM + 1))
        r = record["wikis"][wiki]
        assert (r["k"], len(m.frozen[wiki].names)) == (KS[wiki], KS[wiki])
        assert r["last_refit_same_as_frozen_on_validation"] == 1.0
        assert [d["same_as_frozen"] for d in r["refits"]] == [1.0] * 10      # clear types: same names every day
        assert r["refits"][0]["day"] == "2026-10-24" and r["refits"][0]["editor_days"] == 12
        assert r["ready"] == m.ready[wiki] == VAL + LATE[wiki]
        assert np.allclose(m.frozen[wiki].model.model.centers, frozen[wiki]["kmeans"].model.centers)
        x = lagged.matrix(editor_days.editor_days(editor_days.load_edits(conn, wiki, "validation")))
        to_q1 = np.array(r["q1_number_of_cluster"])
        assert np.array_equal(to_q1[m.frozen[wiki].assign(x)], frozen[wiki]["kmeans"].assign(x))
    path = build.build(conn, tmp_path / "f.sqlite", ("train", "validation"), m, report=lambda _: None,
                       models_sha256=digest)
    checked, differences = build.compare(conn, path, 5000, m)
    assert checked > 1000 and differences == []
    table = sqlite3.connect(path)
    got = {(w, d): n for w, d, n in table.execute(
        "SELECT wiki, date(event_ts, 'unixepoch'), COUNT(DISTINCT prev_cluster) FROM features GROUP BY 1, 2")}
    table.close()
    for wiki, k in KS.items():
        assert got[wiki, "2026-10-23"] == 1 and got[wiki, "2026-10-24"] == k
    assert build.info(path)["lagged_models_sha256"] == digest
    assert build.compare(conn, path, 50, models())[1]                        # another model is noticed


def test_stored_numbers_do_not_depend_on_later_rows(make_builder, tmp_path):
    """The whole path: Q1 freeze, refits, naming, features of the edits until T, with and without later rows."""
    got = []
    for name in ("without", "with"):
        b, out = make_builder(name), tmp_path / f"out_{name}"
        out.mkdir()
        if name == "with":
            rng = np.random.default_rng(9)
            for e in range(5):
                b.editor(f"x{e}")
            for i in range(400):                        # 28 Oct 12:00 on, another behaviour, some edits look old
                at = START + (5.5 + 4.4 * rng.random()) * DAY
                b.edit(500000 + i, at, editor_id=f"x{i % 5}", page=800000 + i % 3, len_old=90000, len_new=10,
                       comment_empty=1, event=at - 2 if i % 4 else START + (i % 5) * DAY + 77)
        conn = freeze_q1(b, out)
        lagged.fit(conn, out, report=lambda _: None)
        m = lagged.load(out)[0]
        got.append({f["rev_id"]: (f["prev_cluster"], f["prev_cluster_age"])
                    for f in features.replay(conn, WIKI, ("train",), m) if f["t_r"] < START + 5.5 * DAY})
    assert got[0] == got[1] and len(set(got[0].values())) > 2


def run_cli(*args):
    return cli.main([*args])


def test_command_line(builder, tmp_path, monkeypatch, capsys):
    freeze_q1(builder, tmp_path)
    common = ["--db", str(builder.path), "--out", str(tmp_path)]
    with pytest.raises(SystemExit, match="verified dataset only"):
        run_cli("lagged", "--skip-hash", *common)
    monkeypatch.setattr(db, "verify", lambda path: "dataset")
    with pytest.raises(SystemExit, match="is missing"):
        run_cli("features", *common)
    assert run_cli("lagged", *common) == 0
    assert run_cli("features", *common) == 0
    table = tmp_path / "features.sqlite"
    assert build.info(table)["lagged_models_sha256"] == db.sha256(tmp_path / lagged.MODELS_FILE)
    conn = sqlite3.connect(table)
    assert conn.execute("SELECT COUNT(*) FROM features WHERE prev_cluster IS NULL").fetchone()[0] == 0
    conn.close()
    assert run_cli("check-features", "--sample", "300", *common) == 0
    assert "300 edits checked, 0 differences" in capsys.readouterr().out
    for command in ("features", "check-features"):      # the test table contains outcomes of test edits
        with pytest.raises(SystemExit, match="q2.json is missing"):
            run_cli(command, "--through", "test", *common)
    assert build.info(table)["parts"] == "train,validation"
    (tmp_path / "q2.json").write_text("{}")             # any file of that name is not enough
    with pytest.raises(SystemExit, match="does not belong"):
        run_cli("features", "--through", "test", *common)
    checked = []
    monkeypatch.setattr(cli.q2, "check_record", lambda out, record: checked.append(record))
    before = table.read_bytes()
    assert run_cli("features", "--through", "test", *common) == 0
    assert table.read_bytes() == before
    assert build.info(tmp_path / "features_through_test.sqlite")["parts"] == "train,validation,test"
    assert checked == [{}]
    conn = sqlite3.connect(table)
    conn.execute("UPDATE build_info SET value = 'old' WHERE key = 'lagged_models_sha256'")
    conn.commit(), conn.close()
    with pytest.raises(SystemExit, match="other lagged-cluster models"):
        run_cli("check-features", *common)


def test_fit_refuses_a_changed_or_missing_q1_and_stops_once_q2_is_frozen(builder, tmp_path):
    with pytest.raises(SystemExit, match="freeze Q1 first"):
        lagged.fit(None, tmp_path)
    conn = freeze_q1(builder, tmp_path)
    record = json.loads((tmp_path / "q1.json").read_text())
    for change, message in (({"features": ["x"]}, "other editor-day features"),
                            ({"models_file_sha256": "0"}, "not the frozen file")):
        (tmp_path / "q1.json").write_text(json.dumps(record | change))
        with pytest.raises(SystemExit, match=message):
            lagged.fit(conn, tmp_path)
    (tmp_path / "q1.json").write_text(json.dumps(record))
    for name in ("q2.json", "q1_test.json"):
        (tmp_path / name).write_text("{}")
        with pytest.raises(SystemExit, match="are frozen"):
            lagged.fit(conn, tmp_path)
        (tmp_path / name).unlink()


def test_load_refuses_missing_changed_or_outdated_models(builder, tmp_path):
    with pytest.raises(SystemExit, match="is missing"):
        lagged.load(tmp_path)
    conn = freeze_q1(builder, tmp_path)
    lagged.fit(conn, tmp_path, report=lambda _: None)
    good = (tmp_path / lagged.MODELS_FILE).read_bytes()
    (tmp_path / lagged.MODELS_FILE).write_bytes(good + b"x")
    with pytest.raises(SystemExit, match="does not match"):
        lagged.load(tmp_path)
    (tmp_path / lagged.MODELS_FILE).write_bytes(good)
    record = json.loads((tmp_path / lagged.RECORD_FILE).read_text())
    (tmp_path / lagged.RECORD_FILE).write_text(json.dumps(record | {"q1_models_file_sha256": "old"}))
    with pytest.raises(SystemExit, match="refrozen"):
        lagged.load(tmp_path)
