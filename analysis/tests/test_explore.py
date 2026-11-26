import json
import re
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

from scipy import stats

from analysis import explore, figures, q2, split
from analysis.tests.conftest import Builder

T0 = split.TRAIN.start + 3600


@pytest.fixture(autouse=True)
def close_connections(monkeypatch):
    """Close every read-only connection a test opens through Builder.open."""
    opened, real = [], Builder.open
    monkeypatch.setattr(Builder, "open", lambda self: opened.append(real(self)) or opened[-1])
    yield
    for conn in opened:
        conn.close()


def small(builder):
    """Two human editors (one temporary), one bot by flag and one by group; three label states."""
    builder.editor("p", "permanent")
    builder.editor("t", "temporary")
    builder.editor("u", "unknown")
    builder.editor("g", "permanent", groups_bot=1)
    rows = [  # rev, editor, page, len_old, len_new, state, bot_flag
        (1, "p", 1, 100, 150, "tag_not_observed", 0),
        (2, "p", 2, 150, 50, "tag_observed", 0),
        (3, "t", 1, 50, 50, "tag_observed", 0),
        (4, "t", 3, 10, 2010, "unknown", 0),
        (5, "u", 1, 0, 1, "tag_not_observed", 0),
        (6, "p", 1, 10, 20, "tag_not_observed", 1),
        (7, "g", 2, 10, 20, "tag_observed", 0),
    ]
    for i, (rev, who, page, old, new, state, bot) in enumerate(rows):
        builder.edit(rev, T0 + 60 * i, who, page=page, len_old=old, len_new=new, bot_flag=bot)
        builder.label(rev, T0 + 60 * i + 172900, state, reason="revision_not_found" if state == "unknown" else None)
    return builder.open()


def test_every_query_file_is_documented_and_used():
    source = "".join((explore.QUERIES.parent / f).read_text(encoding="utf-8") for f in ("explore.py", "bots.py"))
    files = sorted(explore.QUERIES.glob("*.sql"))
    assert len(files) >= 5
    for f in files:
        assert re.match(r"-- Q-E\d+\. ", f.read_text(encoding="utf-8")) and f'"{f.stem}"' in source


def test_daily_counts_split_humans_bots_and_label_states(builder):
    conn = small(builder)
    day = explore.query(conn, "daily_collection", late_s=600).iloc[0]
    assert (day["human"], day["bot"]) == (5, 2)
    assert (day["tag_observed"], day["tag_not_observed"], day["unknown"]) == (2, 2, 1)


def test_categories_leave_bots_out_and_group_other(builder):
    conn = small(builder)
    c = explore.query(conn, "categories", wiki="enwiki", start=explore.START, end=explore.END).set_index("category")
    assert c.loc["permanent", ["edits", "editors", "tagged", "definite"]].tolist() == [2, 1, 1, 2]
    assert c.loc["temporary", ["edits", "tagged", "definite"]].tolist() == [2, 1, 1]
    assert c.loc["other", "edits"] == 1 and c["edits"].sum() == 5


def test_size_change_counts_each_byte_change(builder):
    conn = small(builder)
    s = explore.sizes(conn, "enwiki")
    assert sum(sum(v for k, v in b.items() if k != "bin") for b in s["bins"]) == 5
    assert s["summary"]["tag_observed"]["removal_share"] == 0.5 and s["summary"]["tag_observed"]["zero_share"] == 0.5
    assert s["summary"]["unknown"]["median"] == 2000


def test_activity_queries_return_no_identifier(builder):
    conn = small(builder)
    for name in ("editor_activity", "page_activity"):
        assert list(explore.query(conn, name, wiki="enwiki", start=explore.START, end=explore.END)) == [
            "edits", "tagged", "definite"]


@pytest.mark.parametrize("size, expected", [(0, 0), (1, 1), (-1, -1), (9, 4), (10, 5), (999, 12), (1000, 13), (-1000, -13)])
def test_size_bins_are_signed_quarter_decades(size, expected):
    assert explore.size_bins(np.array([size]))[0] == expected


def test_weighted_summaries_equal_repeated_values():
    values, weights = np.array([-5.0, 0.0, 3.0, 40.0]), np.array([2.0, 1.0, 4.0, 1.0])
    repeated = np.repeat(values, weights.astype(int))
    mean, skew = explore.weighted_moments(values, weights)
    assert mean == pytest.approx(repeated.mean())
    assert skew == pytest.approx(((repeated - repeated.mean()) ** 3).mean() / repeated.std() ** 3)
    assert explore.weighted_quantile(values, weights, 0.5) == np.quantile(repeated, 0.5, method="inverted_cdf")


def test_lorenz_curve_of_equal_and_of_concentrated_work():
    equal = explore.lorenz([5] * 10)
    assert equal["gini"] == pytest.approx(0) and np.allclose(equal["edits"], equal["units"])
    one = explore.lorenz([0] * 9 + [10])
    assert one["gini"] == pytest.approx(0.9) and np.interp(0.9, one["units"], one["edits"]) == 0 and one["edits"][-1] == 1


def test_concentration_groups_cover_every_editor(builder):
    conn = small(builder)
    c = explore.concentration(conn, "enwiki", "editor_activity")
    assert c["units"] == 3 and c["edits"] == 5
    assert sum(g["units"] for g in c["by_activity"]) == 3 and sum(g["edits"] for g in c["by_activity"]) == 5


def test_cluster_names_follow_the_profile():
    features = explore.editor_days.FEATURES
    z = np.zeros(len(features))
    assert explore.describe(z - 0.5) == "few edits" and explore.describe(z + 0.1) == "mixed"
    z[features.index("minor_share")] = 2.4
    assert explore.describe(z) == "minor edits"


def test_editor_bootstrap_resamples_whole_editors():
    editor = np.repeat(np.arange(40), 5)
    group = np.repeat(np.arange(40) % 2, 5)
    tagged = (editor % 4 == 0).astype(int)                    # tagged editors only in group 0
    point, ci = explore.editor_bootstrap(editor, group, tagged, 2, draws=300)
    assert point.tolist() == [0.5, 0.0] and ci[1].tolist() == [0.0, 0.0]
    assert ci[0][0] < 0.5 < ci[0][1]
    again = explore.editor_bootstrap(editor, group, tagged, 2, draws=300)[1]
    assert np.array_equal(ci, again)


def scores_file(out, wiki, ranks):
    """A stored score file as the Q2 test writes it, for one method."""
    path = out / q2.SCORES
    with closing(sqlite3.connect(path)) as s, s:
        s.execute("CREATE TABLE models (model_version TEXT PRIMARY KEY, wiki TEXT, fitted_at REAL, available_at REAL, "
                  "train_end_ts REAL, notes TEXT)")
        s.execute("CREATE TABLE edit_scores (wiki TEXT, rev_id INTEGER, model_version TEXT, score REAL, scored_at REAL, "
                  "day INTEGER, rank INTEGER, k INTEGER, PRIMARY KEY (wiki, rev_id, model_version))")
        version = f"q2-{wiki}-iforest-abc"
        s.execute("INSERT INTO models VALUES (?, ?, 0, 0, 0, '')", (version, wiki))
        s.executemany("INSERT INTO edit_scores VALUES (?, ?, ?, 0, 0, ?, ?, ?)",
                      [(wiki, rev, version, day, rank, k) for rev, day, rank, k in ranks])
    return path


def test_timeline_marks_an_hour_that_holds_the_whole_top_k(builder, tmp_path):
    builder.editor("a")
    day = int(split.TEST.start // 86400)
    ranks = []
    for i in range(48):                                      # two edits per hour, four in hour 5: the whole top 4
        rev, top = 100 + i, i in (10, 11, 12, 13)
        hour = 5 if top else i // 2
        builder.edit(rev, split.TEST.start + hour * 3600 + 60 * (i % 4) + 10, "a")
        builder.label(rev, split.TEST.start + 200000, "tag_observed" if i in (10, 11) else "tag_not_observed")
        ranks.append((rev, day, (i - 9) if top else 10 + i, 4))
    conn = builder.open()
    path = scores_file(tmp_path, "enwiki", ranks)
    from analysis import db
    ranking = {"scores_file_sha256": db.sha256(path)}
    stored = {"days": [{"day": day, "eligible": 48, "tagged": 2, "unknown": 0, "precision": 0.5}]}
    t = explore.timeline(conn, tmp_path, "enwiki", ranking, stored, alpha=0.05)
    hours = {h["hour_ts"] // 3600 - int(split.TEST.start // 3600): h for h in t["hours"]}
    assert len(hours) == 23 and 6 not in hours
    assert hours[5]["flagged"] == 4 and hours[5]["tagged"] == 2 and hours[4]["flagged"] == 0
    assert hours[5]["expected"] == pytest.approx(4 * 4 / 48) and hours[5]["editors"] == 1
    assert hours[5]["p"] == pytest.approx(stats.poisson.sf(3, 1 / 3))           # P(X >= 4), not P(X > 4)
    assert hours[5]["burst"] and not hours[0]["burst"]
    # p = 3.9e-4 lies between alpha / 23 hours and alpha: no burst, because alpha is divided by the number of hours
    assert not {h["hour_ts"]: h for h in explore.timeline(conn, tmp_path, "enwiki", ranking, stored, alpha=0.005)["hours"]}[
        hours[5]["hour_ts"]]["burst"]
    for wrong in ({"tagged": 3, "precision": 0.75}, {"eligible": 47}, {"unknown": 1}, {"day": day + 1}):
        with pytest.raises(AssertionError, match="differ"):
            explore.timeline(conn, tmp_path, "enwiki", ranking, {"days": [{**stored["days"][0], **wrong}]})
    with pytest.raises(SystemExit, match="not the file"):
        explore.timeline(conn, tmp_path, "enwiki", {"scores_file_sha256": "0"}, stored)


def fake_record(conn):
    """explore.json with real query results for one wiki and invented model parts, to draw and report."""
    r = explore.explore(conn, "enwiki")
    features = list(explore.editor_days.FEATURES)
    z = np.eye(2, len(features)) * 2
    r["q1_profiles"] = {"kmeans": {"clusters": [0, 1], "features": features, "share_of_days": [0.6, 0.4], "edits": [1.5, 9.0],
                                   "temporary": [0.5, 0.1], "values": np.full((2, len(features)), 0.3).tolist(),
                                   "z": z.tolist(), "names": ["many edits", "many pages"]}}
    r["q1_shares"] = {g: [{"group": i, "name": f"{g} {i}", "edits": 10, "share": 0.1 * (i + 1), "ci": [0.05, 0.3]}
                          for i in range(2)] for g in ("baseline", "kmeans")}
    r["timeline"] = {"method": "iforest", "alpha": 0.05, "hours": [
        {"hour_ts": int(split.TEST.start) + 3600 * h, "edits": 50, "flagged": 4 + 6 * (h == 3), "tagged": 2, "unknown": 0,
         "editors": 3, "expected": 4.0, "p": 0.5, "burst": h == 3} for h in range(24)]}
    record = {"period": [explore.START, explore.END], "collection": explore.collection(conn), "wikis": {"enwiki": r, "ruwiki": r}}
    record["collection"]["daily"]["ruwiki"] = record["collection"]["daily"]["enwiki"]
    return json.loads(json.dumps(record, default=float))


def fake_q2_test():
    curve = {"curve_precision": list(np.linspace(0.6, 0.4, 100)), "curve_pr": {"recall": [1, 0.5, 0], "precision": [0.05, 0.2, 1]},
             "pr_auc": 0.2}
    return {"wikis": {w: {"test": {m: curve for m in figures.METHODS}} for w in ("enwiki", "ruwiki")}}


def test_figures_and_report_are_drawn_from_the_records(builder, tmp_path):
    conn = small(builder)
    builder.conn.execute("INSERT INTO collection_gaps (session_id, kind, gap_start_ts, gap_end_ts, seconds, detected_at) "
                         "VALUES (1, 'collector_downtime', ?, ?, 600, ?)", (T0, T0 + 600, T0 + 700))
    conn = builder.open()
    record = fake_record(conn)
    assert record["collection"]["uptime"][pd.Timestamp(explore.START, unit="s").strftime("%Y-%m-%d")] == pytest.approx(1 - 600 / 86400)
    made = figures.draw({"explore": record, "q2_test": fake_q2_test()}, tmp_path / "f")
    expected = [n for n, (source, _) in figures.FIGURES.items() if source not in ("q3", "bots")]
    assert [p.name for p in made] == expected and all(p.stat().st_size > 10000 for p in made)
    text = explore.markdown(record)
    assert "| permanent | 2 |" in text and "1 of 24 hours are bursts" in text and "| kmeans | kmeans 1 | 10 |" in text


def test_weekday_counts_follow_the_calendar():
    counts = figures.weekday_counts([explore.START, explore.END])
    assert counts.sum() == 27 and counts[4] == 3 and counts[5] == 4      # 23 Oct 2026 is a Friday; Thursdays: 3


def test_hour_weekday_counts_human_edits_by_utc_weekday(builder):
    builder.editor("p")
    builder.editor("g", groups_bot=1)
    friday = split.TRAIN.start                                        # 23 Oct 2026, 00:00 UTC
    builder.edit(1, friday + 5 * 3600 + 10, "p")
    builder.edit(2, friday + 2 * 86400 + 13 * 3600 + 10, "p")       # Sunday 13:00
    builder.edit(3, friday + 5 * 3600 + 20, "p", bot_flag=1)
    builder.edit(4, friday + 5 * 3600 + 30, "g")
    grid = np.asarray(explore.hour_weekday(builder.open(), "enwiki"))
    assert grid.sum() == 2 and grid[5, 5] == 1 and grid[0, 13] == 1


def test_q1_shares_stop_when_they_differ_from_the_stored_test(monkeypatch):
    days = pd.DataFrame({"category": ["permanent", "temporary"]})
    frame = pd.DataFrame({"editor_id": list("aabbc"), "state": ["tag_observed", "tag_not_observed", "tag_observed",
                                                                 "tag_observed", "unknown"],
                          "g_baseline": [0, 0, 1, 1, 1], "g_kmeans": [0, 1, 1, 1, 0]})
    monkeypatch.setattr(explore.editor_days, "load_edits", lambda *a: None)
    monkeypatch.setattr(explore.editor_days, "editor_days", lambda *a: days)
    monkeypatch.setattr(explore.q1, "outcome_frame", lambda *a, **k: (frame, None))
    profile = {"kmeans": {"clusters": [0, 1], "names": ["few edits", "minor edits"]}}
    stored = {"baseline": {"shares": [{"group": 0, "edits": 2, "tag_pct": 50.0}, {"group": 1, "edits": 2, "tag_pct": 100.0}]},
              "kmeans": {"shares": [{"group": 0, "edits": 1, "tag_pct": 100.0}, {"group": 1, "edits": 3, "tag_pct": 66.67}]}}
    out = explore.q1_shares(None, "enwiki", None, stored, profile)
    assert [r["name"] for r in out["baseline"]] == ["permanent", "temporary"] and out["kmeans"][1]["name"] == "1: minor edits"
    stored["kmeans"]["shares"][1]["edits"] = 4                       # same share, different edits
    with pytest.raises(AssertionError, match="differ from q1_test.json"):
        explore.q1_shares(None, "enwiki", None, stored, profile)
