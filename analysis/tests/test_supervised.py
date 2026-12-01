"""Supervised models: training outcomes only, choice on validation, freeze, and two tests that rank before reading."""
import json

import joblib
import numpy as np
import pandas as pd
import pytest

from analysis import config, db, labels, q2, q2_design, split, supervised
from analysis.tests import test_q2_pipeline as pipeline
from analysis.tests.test_lagged import START
from analysis.tests.test_q2_pipeline import DAY, freeze_all, world  # noqa: F401 (fixture)

GRID = {"logistic": [dict(C=0.1, class_weight=None), dict(C=1.0, class_weight="balanced")],
        "boosting": [dict(learning_rate=0.1, max_leaf_nodes=7, l2_regularization=0.0)]}
TEST_DAYS = list(range(int(split.TEST.start // DAY), int(split.TEST.end // DAY)))


@pytest.fixture
def train_days(monkeypatch):
    """The database of the Q2 tests, with 40 labelled edits on every training day too."""
    real = pipeline.add_days

    def both(b, wiki, first):
        real(b, wiki, first)
        rng, rev = np.random.default_rng(first + 1), first + 60000
        for e in range(10):
            b.editor(f"t{e}", "temporary" if e < 3 else "permanent", wiki=wiki)
        for d in range(10):
            for i in range(40):
                bad, at = i % 6 == 0, START + d * DAY + 30000 + 60 * i
                b.edit(rev, at, editor_id=f"t{0 if bad else i % 10}", wiki=wiki, page=rev, comment_empty=int(bad),
                       len_old=5000, len_new=40 + int(rng.integers(50)) if bad else 5000 + int(rng.integers(200)))
                state = "unknown" if i == 7 else "tag_observed" if bad else "tag_not_observed"
                b.label(rev, at + 173000, state, "revision_not_found" if i == 7 else None, wiki=wiki)
                rev += 1
    monkeypatch.setattr(pipeline, "add_days", both)
    monkeypatch.setattr(supervised, "GRID", GRID)
    monkeypatch.setattr(supervised, "BOOSTING_ITER", 20)


@pytest.fixture
def frozen_q2(train_days, world, builder):                                     # noqa: F811
    conn, out = freeze_all(world)
    return conn, out, builder


def quiet(conn, out):
    return supervised.draft(conn, out, report=lambda _: None)


def test_settings_are_those_of_the_protocol():
    assert len(supervised.GRID["logistic"]) == 6 and len(supervised.GRID["boosting"]) == 8
    assert {p["C"] for p in supervised.GRID["logistic"]} == {0.01, 0.1, 1.0}
    assert {p["max_leaf_nodes"] for p in supervised.GRID["boosting"]} == {15, 63}
    assert (supervised.SEED, supervised.LOGISTIC_ITER, supervised.BOOSTING_ITER) == (20261201, 2000, 300)


def test_live_days_are_3_to_6_december_unless_the_freeze_is_later():
    first = int(supervised.LIVE_FIRST // DAY)
    assert supervised.live_days(supervised.LIVE_FIRST - 3600) == list(range(first, first + 4))
    assert q2.iso(first * DAY)[:10] == "2026-12-03"
    late = supervised.LIVE_FIRST + 1.5 * DAY                    # frozen on 4 Dec at noon: 5-8 Dec
    assert supervised.live_days(late) == list(range(first + 2, first + 6))
    assert supervised.live_days(supervised.LIVE_FIRST) == list(range(first + 1, first + 5))   # never the freeze day


def test_only_definite_outcomes_are_training_targets():
    train = pd.DataFrame({"rev_id": [1, 2, 3, 4, 5]})
    state = pd.Series({1: "tag_observed", 2: "tag_not_observed", 3: "unknown", 4: "tag_observed"})
    use, y = supervised.training_rows(train, state)
    assert use.tolist() == [True, True, False, True, False] and y.tolist() == [1, 0, 1]


def test_draft_fits_on_training_outcomes_and_never_reads_the_test(frozen_q2, monkeypatch):
    conn, out, _ = frozen_q2
    expected = {}
    for wiki in config.WIKIS:                   # definite outcomes of the eligible training edits, counted directly
        s = q2_design.load(out / "features.sqlite", wiki, "train")["rev_id"].map(q2.outcomes(conn, wiki, "train")[0])
        expected[wiki] = (int(s.isin(supervised.DEFINITE).sum()), int((s == "tag_observed").sum()))
    real, seen = labels.read_labels, []

    def watched(c, wiki, part, **k):
        seen.append((wiki, part))
        return real(c, wiki, part, **k)
    monkeypatch.setattr(labels, "read_labels", watched)
    record = quiet(conn, out)
    assert seen == [(w, p) for w in config.WIKIS for p in ("train", "validation")]
    for wiki, r in record["wikis"].items():
        assert (r["train_definite"], r["train_tagged"]) == expected[wiki] and expected[wiki][0] >= 390
        for m in supervised.METHODS:
            best = max(s["pr_auc"] for s in r["settings"] if s["method"] == m)
            assert r["chosen"][m]["pr_auc"] == best
        assert set(r["validation"]) == {"baseline", *supervised.METHODS}
        assert set(r["logistic_coefficients"]) >= {"size_log", "empty_comment", "intercept"}
    assert q2.iso(split.TEST.start) > record["labels_final_at"]
    assert record["models_file_sha256"] == db.sha256(out / supervised.MODELS)


def test_validation_outcomes_are_read_after_every_setting_is_ranked(frozen_q2, monkeypatch):
    conn, out, _ = frozen_q2
    events, real_rank, real_read = [], q2.rank_all, labels.read_labels
    monkeypatch.setattr(q2, "rank_all", lambda w, f, m: events.append(("rank", w)) or real_rank(w, f, m))
    monkeypatch.setattr(labels, "read_labels",
                        lambda c, w, p, **k: events.append((p, w)) or real_read(c, w, p, **k))
    quiet(conn, out)
    for wiki in config.WIKIS:
        assert events.index(("rank", wiki)) < events.index(("validation", wiki))
        assert events.index(("train", wiki)) < events.index(("rank", wiki))


def test_supervised_fit_needs_a_frozen_q2(train_days, world):                  # noqa: F811
    conn, out, _ = world
    with pytest.raises(SystemExit, match="after Q2 is frozen"):
        quiet(conn, out)


def test_freeze_refuses_other_models_and_a_second_freeze(frozen_q2):
    conn, out, _ = frozen_q2
    quiet(conn, out)
    models = joblib.load(out / supervised.MODELS)
    joblib.dump({}, out / supervised.MODELS)
    with pytest.raises(SystemExit, match="does not belong"):
        supervised.freeze(out)
    joblib.dump(models, out / supervised.MODELS)
    quiet(conn, out)
    record = supervised.freeze(out, now=supervised.LIVE_FIRST - 7200)
    assert record["live_days"] == supervised.live_days(supervised.LIVE_FIRST - 7200)
    assert record["available_at"] == record["frozen_at"]          # later than the last label used
    with pytest.raises(SystemExit, match="already frozen"):
        supervised.freeze(out)
    with pytest.raises(SystemExit, match="are frozen"):
        quiet(conn, out)


def test_past_test_ranks_first_agrees_with_q2_and_runs_once(frozen_q2, monkeypatch):
    conn, out, _ = frozen_q2
    q2.final_test(conn, out)
    quiet(conn, out)
    supervised.freeze(out)
    real, seen = labels.read_labels, []

    def watched(c, wiki, part, **k):
        seen.append((part, (out / supervised.PAST["ranking"]).exists(), (out / supervised.PAST["started"]).exists()))
        return real(c, wiki, part, **k)
    monkeypatch.setattr(labels, "read_labels", watched)
    result = supervised.past_test(conn, out)
    assert seen == [("test", True, True)] * 2
    for wiki, r in result["wikis"].items():
        assert r["q2_methods_agree"] and r["edits"] == 160
        assert set(r["test"]) == {*q2.METHODS, *supervised.METHODS}
    assert result["second_use"]
    with pytest.raises(SystemExit, match="already evaluated once"):
        supervised.past_test(conn, out)


def test_live_test_waits_for_final_outcomes_ranks_first_and_runs_once(frozen_q2, monkeypatch):
    conn, out, b = frozen_q2
    quiet(conn, out)
    monkeypatch.setattr(supervised, "LIVE_FIRST", split.TEST.start)    # the fixture's test days play the live days
    record = supervised.freeze(out, now=split.TEST.start - 3600)
    assert record["live_days"] == TEST_DAYS
    lagged_models = __import__("analysis.lagged", fromlist=["load"]).load(out)[0]
    with pytest.raises(SystemExit, match="take it after"):
        supervised.live_test(conn, out, lagged_models)
    assert not (out / supervised.LIVE["started"]).exists()
    b.edit(999999, split.TEST.end + config.LABEL_CLOSE_S + 10, editor_id="v1")          # the copy is taken after the outcomes are final
    live = b.open()
    real, seen = supervised.live_outcomes, []

    def watched(c, wiki, days):
        seen.append((wiki, (out / supervised.LIVE["ranking"]).exists(), (out / supervised.LIVE["started"]).exists()))
        return real(c, wiki, days)
    monkeypatch.setattr(supervised, "live_outcomes", watched)
    result = supervised.live_test(live, out, lagged_models, report=lambda _: None)
    assert seen == [(w, True, True) for w in config.WIKIS]
    assert result["days"] == TEST_DAYS and set(result["downtime_s"]) == set(TEST_DAYS)
    for wiki, r in result["wikis"].items():
        assert r["edits"] == 160 and r["labels"]["states"]["unknown"] == 4
        assert r["stored_scores"]["baseline"] == {"stored": 0, "of": 160, "equal": 0}
        assert [d["day"] for d in r["test"]["logistic"]["days"]] == TEST_DAYS
    ranking_file = json.loads((out / supervised.LIVE["ranking"]).read_text())
    assert set(ranking_file["top_sha256"]["enwiki"]) == {*q2.METHODS, *supervised.METHODS}
    with pytest.raises(SystemExit, match="already evaluated once"):
        supervised.live_test(live, out, lagged_models)


def test_live_eligibility_is_the_live_scorers_rule(builder):
    t = split.TEST.start + 1000
    builder.editor("human")
    builder.editor("bot_known", groups_bot=1, resolved_at=t - 10)
    builder.editor("bot_later", groups_bot=1, resolved_at=t + 10)
    builder.edit(1, t, editor_id="human")
    builder.edit(2, t, editor_id="bot_known")
    builder.edit(3, t, editor_id="bot_later")               # not known as a bot at receipt: eligible
    builder.edit(4, t, editor_id="human", bot_flag=1)
    builder.edit(5, t - 7200, editor_id="human", event=t - 7200)          # received before the models existed
    conn = builder.open()
    day = int(t // DAY)
    assert supervised.eligible(conn, "enwiki", [day], t - 3600) == [1, 3]
