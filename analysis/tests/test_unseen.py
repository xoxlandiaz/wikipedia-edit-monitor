"""Additional evaluation on 9-14 November: frozen models, outcomes after the rankings, once."""
import json

import joblib
import numpy as np
import pytest

from analysis import build, config, db, labels, q2, q2_design, ranking, split, unseen
from analysis.tests import test_q2_pipeline as pipeline
from analysis.tests.test_lagged import START
from analysis.tests.test_q2_pipeline import DAY, freeze_all, world  # noqa: F401 (fixture)


@pytest.fixture
def gap_days(monkeypatch):
    """The database of the Q2 tests, with 40 edits on every gap day too."""
    real = pipeline.add_days

    def both(b, wiki, first):
        real(b, wiki, first)
        rng, rev = np.random.default_rng(first), first + 50000
        for d in range(14, 23):
            for i in range(40):
                bad, at = i % 8 == 0, START + d * DAY + 30000 + 60 * i
                b.edit(rev, at, editor_id=f"v{0 if bad else i % 10}", wiki=wiki, page=rev, comment_empty=int(bad),
                       len_old=5000, len_new=40 + int(rng.integers(50)) if bad else 5000 + int(rng.integers(200)))
                state = "unknown" if i == 8 else "tag_observed" if bad else "tag_not_observed"
                b.label(rev, at + 173000, state, "revision_not_found" if i == 8 else None, wiki=wiki)
                rev += 1
    monkeypatch.setattr(pipeline, "add_days", both)


@pytest.fixture
def ready(gap_days, world):                                                     # noqa: F811
    conn, out = freeze_all(world)
    q2.final_test(conn, out)
    unseen.features(conn, out, config.DB_SHA256)
    return conn, out


def test_fixed_days_begin_after_the_settings_were_final():
    assert [d for d in unseen.DAYS] == list(range(20766, 20772)) and len(unseen.DAYS) == 6
    assert (unseen.FIRST, unseen.LAST) == (split.VALIDATION.end + 3 * DAY, split.TEST.start)
    assert unseen.FIRST - split.VALIDATION.end > config.LABEL_CLOSE_S


def test_frozen_models_score_exactly_these_days(ready):
    conn, out = ready
    before = {f: db.sha256(out / f) for f in (q2.MODELS, q2.RECORD, q2.RESULT, q2.SCORES)}
    result = unseen.run(conn, out)
    assert before == {f: db.sha256(out / f) for f in before}
    models = joblib.load(out / q2.MODELS)
    for wiki in config.WIKIS:
        frame = q2_design.load(out / unseen.TABLE, wiki, "gap")
        frame = frame[[int(t // DAY) in unseen.DAYS for t in frame["event_ts"]]]
        r = result["wikis"][wiki]
        assert r["edits"] == len(frame) == 240 and r["labels"]["states"]["unknown"] == 6
        state = q2.outcomes(conn, wiki, "gap")[0]
        assert set(r["unseen"]) == set(models[wiki])
        for m in q2.METHODS:
            ranked = ranking.rank(wiki, frame["rev_id"], frame["event_ts"], models[wiki][m].score(frame))
            days = ranking.daily(ranked, state)
            assert [d["day"] for d in r["unseen"][m]["days"]] == list(unseen.DAYS)
            assert r["unseen"][m]["precision"]["mean"] == pytest.approx(days["precision"].mean())
            assert r["unseen"][m]["pr_auc"] == ranking.pr_auc(ranked, state)
    assert json.loads((out / unseen.RESULT).read_text())["models_file_sha256"] == before[q2.MODELS]


def test_outcomes_are_read_after_all_rankings_are_written(ready, monkeypatch):
    conn, out = ready
    real, seen = labels.read_labels, []

    def watched(c, wiki, part, **k):
        seen.append((wiki, part, (out / unseen.RANKING).exists(), (out / unseen.STARTED).exists()))
        return real(c, wiki, part, **k)
    monkeypatch.setattr(labels, "read_labels", watched)
    unseen.run(conn, out)
    assert seen == [(w, "gap", True, True) for w in config.WIKIS]


def test_runs_once_and_the_table_cannot_be_rebuilt_after_it(ready):
    conn, out = ready
    unseen.run(conn, out)
    with pytest.raises(SystemExit, match="already evaluated once"):
        unseen.run(conn, out)
    with pytest.raises(SystemExit, match="already read"):
        unseen.features(conn, out, config.DB_SHA256)


def test_an_interrupted_run_can_only_continue_with_the_same_rankings(ready):
    conn, out = ready
    unseen.run(conn, out)
    (out / unseen.RESULT).unlink()
    saved = json.loads((out / unseen.RANKING).read_text())
    saved["top_sha256"]["enwiki"]["lof"] = "other"
    (out / unseen.RANKING).write_text(json.dumps(saved))
    with pytest.raises(SystemExit, match="differs from the rankings"):
        unseen.run(conn, out)


def test_refuses_without_the_test_other_code_or_an_incomplete_table(ready, monkeypatch):
    conn, out = ready
    with monkeypatch.context() as m:
        m.setattr(unseen.q1, "changed_files", lambda then: ["q2_design.py"])
        with pytest.raises(SystemExit, match="q2_design.py"):
            unseen.run(conn, out)
    with monkeypatch.context() as m:
        m.setattr(build, "compare", lambda *a, **k: (5, [("enwiki", 1, "size_delta", 0, 1)]))
        with pytest.raises(SystemExit, match="differs from the database"):
            unseen.run(conn, out)
    with monkeypatch.context() as m:
        m.setattr(unseen, "DAYS", range(20765, 20772))
        with pytest.raises(SystemExit, match="days are incomplete"):
            unseen.run(conn, out)
    (out / q2.RESULT).rename(out / "moved")
    with pytest.raises(SystemExit, match="test days come first"):
        unseen.run(conn, out)
    assert not (out / unseen.STARTED).exists()


@pytest.mark.parametrize("what, message", [("models", "does not belong"), ("versions", "versions differ"), ("table", "other code")])
def test_refuses_other_models_libraries_or_a_table_of_other_code(ready, monkeypatch, what, message):
    conn, out = ready
    if what == "models":
        (out / q2.MODELS).write_bytes((out / q2.MODELS).read_bytes() + b"x")
    elif what == "versions":
        monkeypatch.setattr(unseen.q1, "versions", lambda: {"numpy": "0"})
    else:
        pipeline.alter(out / unseen.TABLE, "UPDATE build_info SET value = json_set(value, '$.\"features.py\"', 'x') "
                                           "WHERE key = 'source_files_sha256'")
    with pytest.raises(SystemExit, match=message):
        unseen.run(conn, out)
    assert not (out / unseen.STARTED).exists() and not (out / unseen.RANKING).exists()


def test_features_refuse_other_cluster_models(ready, monkeypatch):
    conn, out = ready
    monkeypatch.setattr(unseen, "frozen_record", lambda o: json.loads((o / q2.RECORD).read_text()))
    real = unseen.lagged.load
    monkeypatch.setattr(unseen.lagged, "load", lambda o: (real(o)[0], "other"))
    with pytest.raises(SystemExit, match="other lagged-cluster models"):
        unseen.features(conn, out, config.DB_SHA256)
