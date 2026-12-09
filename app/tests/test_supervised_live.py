"""The frozen supervised models (issue #25) in the live application: loaded next to the Q2 bundle, scored only from
their availability, offered in the queue only when loaded."""
import dataclasses
import json
import re
import shutil

import numpy as np
import pytest

from app import bundle, config, web
from app.tests.test_app import ev
from wikimon.tests.conftest import START


class Fixed:
    """A stand-in classifier: the rev_id as the score, so the order is known."""

    def score(self, frame):
        return frame["rev_id"].to_numpy(dtype=float)


def with_supervised(models, available_at):
    """The test bundle plus two supervised methods, without changing the shared fixture."""
    wikis = {w: {**m, "logistic": Fixed(), "boosting": Fixed()} for w, m in models.models.items()}
    extra = {"status": "frozen", "fitted_at": START - 20, "available_at": available_at}
    return dataclasses.replace(models, models=wikis, supervised=extra, supervised_digest="sup")


def methods_of(live):
    return sorted(r[0].split("-")[2] for r in live.conn.execute(
        "SELECT model_version FROM edit_scores WHERE rev_id = ?", (live.conn.execute(
            "SELECT MAX(rev_id) FROM edits").fetchone()[0],)))


def test_supervised_methods_score_only_edits_received_after_they_were_available(live, models):
    live.stream(ev(10))
    assert live.score(with_supervised(models, available_at=START + 10 ** 9)) == (1, [])
    assert methods_of(live) == ["baseline", "iforest", "lof"]
    # the edit is not picked again for the missing methods
    assert live.score(with_supervised(models, available_at=START - 10)) == (0, [])
    live.stream(ev(11))
    assert live.score(with_supervised(models, available_at=START - 10)) == (1, [])
    assert methods_of(live) == ["baseline", "boosting", "iforest", "lof", "logistic"]
    versions = {r[0] for r in live.conn.execute("SELECT model_version FROM models")}
    assert {"live-enwiki-boosting-sup", "live-ruwiki-logistic-sup", "live-enwiki-lof-test"} <= versions


def test_queue_offers_the_supervised_methods_only_when_they_are_loaded(live, models):
    live.stream(ev(10), ev(12), ev(11))
    full = with_supervised(models, available_at=START - 10)
    live.score(full)
    plain = web.create_app(models, live.path, clock=lambda: START + 300).test_client()
    assert plain.get("/api/queue", query_string={"method": "boosting"}).status_code == 400
    assert b"Gradient boosting" not in plain.get("/queue").data
    pages = web.create_app(full, live.path, clock=lambda: START + 300).test_client()
    ranked = pages.get("/api/queue", query_string={"method": "boosting", "hours": 168}).json["edits"]
    assert [e["rev_id"] for e in ranked] == [12, 11, 10]
    assert b"Gradient boosting" in pages.get("/queue").data
    assert b"Logistic regression" in pages.get("/edit/enwiki/12").data


def test_shipped_supervised_file_loads_with_the_shipped_bundle():
    both = bundle.load()
    assert both.methods == config.METHODS + config.SUPERVISED
    assert both.supervised["status"] == "frozen" and both.supervised_digest != both.digest
    assert both.version("enwiki", "boosting").endswith(both.supervised_digest)
    assert both.version("enwiki", "lof").endswith(both.digest)
    assert bundle.load(config.BUNDLE).methods == config.METHODS      # an explicit bundle alone: Q2 only


def test_a_damaged_or_foreign_supervised_file_is_refused(tmp_path):
    target = tmp_path / "supervised_models.joblib"
    shutil.copy(config.SUPERVISED_BUNDLE, target)
    record = json.loads(bundle.record_path(config.SUPERVISED_BUNDLE).read_text())
    bundle.record_path(target).write_text(json.dumps({**record, "q2_models_file_sha256": "0" * 64}))
    with pytest.raises(bundle.BundleError, match="other Q2 models"):
        bundle.load(config.BUNDLE, supervised=target)
    bundle.record_path(target).write_text(json.dumps(record))
    target.write_bytes(target.read_bytes()[:-1])
    with pytest.raises(bundle.BundleError, match="does not match"):
        bundle.load(config.BUNDLE, supervised=target)
    assert bundle.load(config.BUNDLE, supervised=tmp_path / "none.joblib").supervised is None


def test_build_supervised_refuses_a_models_file_of_another_freeze(tmp_path):
    from analysis import supervised
    with pytest.raises(bundle.BundleError, match="freeze the supervised models first"):
        bundle.build_supervised(tmp_path, tmp_path / "out.joblib")
    (tmp_path / supervised.RECORD).write_text(json.dumps({"models_file_sha256": "0" * 64}))
    (tmp_path / supervised.MODELS).write_bytes(b"not the frozen file")
    with pytest.raises(bundle.BundleError, match="does not belong"):
        bundle.build_supervised(tmp_path, tmp_path / "out.joblib")
    assert not (tmp_path / "out.joblib").exists()


# The results file of the two supervised tests (results page and report figure)

def fake_result(first_day, sha="abc"):
    def method(p):
        days = [{"day": first_day + i, "k": 100, "eligible": 4000, "tagged": int(100 * p) + i, "unknown": i % 2,
                 "precision": p + i / 100, "base_rate": 0.03, "low": 0, "high": 1} for i in range(4)]
        precision = {"mean": p, "ci": [p - 0.05, p + 0.05], "diff": p - 0.3, "diff_ci": [p - 0.35, p - 0.25]}
        return {"days": days, "precision": precision, "pr_auc": p / 2, "verdict": "above" if p > 0.3 else "no difference shown",
                "robust_to_unknown": True}
    test = {"baseline": method(0.3), "iforest": method(0.2), "lof": method(0.2), "logistic": method(0.31), "boosting": method(0.5)}
    return {"evaluated_at": "2026-12-09T09:00:00+00:00", "models_file_sha256": sha,
            "wikis": {w: {"edits": 16000, "test": test} for w in config.WIKIS}}


@pytest.fixture
def analysis_out(tmp_path):
    from analysis import supervised
    out = tmp_path / "analysis"
    out.mkdir()
    (out / supervised.RECORD).write_text(json.dumps({"frozen_at": "2026-12-01T06:53:42+00:00", "models_file_sha256": "abc"}))
    (out / supervised.PAST["result"]).write_text(json.dumps(fake_result(20772)))
    return out


def test_results_file_holds_the_past_days_and_adds_the_live_days_once_they_are_read(analysis_out, tmp_path):
    from analysis import supervised
    from app import supervised_results as sr
    target = tmp_path / "supervised.json"
    first = sr.load(sr.build(analysis_out, target))
    assert first.periods == ["past"] and first.days == [20772, 20773, 20774, 20775]
    assert first.summary("past", "ruwiki")["boosting"]["verdict"] == "above"
    assert "edits" not in json.loads(target.read_text())["periods"]["past"]["wikis"]["enwiki"]["days"][0]
    (analysis_out / supervised.LIVE["result"]).write_text(json.dumps(fake_result(20790)))
    both = sr.load(sr.build(analysis_out, target))
    assert both.periods == ["past", "live"] and len(both.days) == 8 and both.period[20790] == "live"
    assert both.by["enwiki", 20791]["methods"]["boosting"]["precision"] == pytest.approx(0.51)


def test_results_file_refuses_results_of_other_models(analysis_out, tmp_path):
    from analysis import supervised
    from app import supervised_results as sr
    (analysis_out / supervised.LIVE["result"]).write_text(json.dumps(fake_result(20790, sha="other")))
    with pytest.raises(sr.ResultsError, match="other models"):
        sr.build(analysis_out, tmp_path / "s.json")
    (analysis_out / supervised.PAST["result"]).unlink()
    with pytest.raises(sr.ResultsError, match="missing"):
        sr.build(analysis_out, tmp_path / "s.json")


def test_results_page_shows_the_supervised_part_and_says_whether_the_live_test_is_read(analysis_out, tmp_path, live,
                                                                                         models):
    from analysis import supervised
    from app import history
    from app import supervised_results as sr
    past = history.load()
    target = tmp_path / "s.json"
    page = web.create_app(models, live.path, past=past, supervised=sr.load(sr.build(analysis_out, target))).test_client()
    text = page.get("/results?wiki=ruwiki").get_data(as_text=True)
    assert "Models trained on the outcome" in text and "has not been read yet" in text and "Live test, 3-6 Dec" not in text
    (analysis_out / supervised.LIVE["result"]).write_text(json.dumps(fake_result(20790)))
    page = web.create_app(models, live.path, past=past, supervised=sr.load(sr.build(analysis_out, target))).test_client()
    text = page.get("/results").get_data(as_text=True)
    assert "has not been read yet" not in text and "Live test, 3-6 Dec" in text and text.count('class="f-boosting"') == 8
    without = web.create_app(models, live.path, past=past).test_client().get("/results").get_data(as_text=True)
    assert "Models trained on the outcome" not in without
    for m in ("iforest", "lof"):                       # shown for comparison on the same eight days
        assert text.count(f'class="f-{m}"') == without.count(f'class="f-{m}"') + 8


def test_a_damaged_results_file_switches_the_part_off(tmp_path):
    from app import supervised_results as sr
    bad = tmp_path / "s.json"
    bad.write_text('{"periods": {"live": {}}}')
    assert sr.load(bad) is None and sr.load(tmp_path / "none.json") is None


def test_shipped_results_file_loads_and_the_figure_draws_both_parts(analysis_out, tmp_path):
    from analysis import supervised, supervised_figure
    from app import supervised_results as sr
    shipped = sr.load()
    assert shipped is not None and "past" in shipped.periods
    (analysis_out / supervised.LIVE["result"]).write_text(json.dumps(fake_result(20790)))
    raw = json.loads(sr.build(analysis_out, tmp_path / "s.json").read_text())
    fig = supervised_figure.figure(raw)
    assert [len(ax.get_xticks()) for ax in fig.axes] == [8, 8]


def test_a_live_day_without_any_known_outcome_is_shown_as_a_gap_not_as_nan(analysis_out, tmp_path, live, models):
    """6 December 2026: every edit of every top list had an unknown outcome, so the shares of that day are NaN."""
    from analysis import supervised, supervised_figure
    from app import history
    from app import supervised_results as sr
    result = fake_result(20790)
    for m, values in result["wikis"]["enwiki"]["test"].items():
        values["days"][3] |= {"precision": float("nan"), "base_rate": float("nan"), "tagged": 0, "unknown": 100}
        values["precision"] |= {"mean": float("nan"), "ci": [float("nan")] * 2}
        values["low"], values["high"] = {"mean": 0.25}, {"mean": 0.75}
    (analysis_out / supervised.LIVE["result"]).write_text(json.dumps(result))
    target = sr.build(analysis_out, tmp_path / "s.json")
    raw = json.loads(target.read_text())                 # strict JSON: no NaN token in the file
    day = raw["periods"]["live"]["wikis"]["enwiki"]["days"][3]
    assert day["base_rate"] is None and day["methods"]["boosting"]["precision"] is None
    summary = raw["periods"]["live"]["wikis"]["enwiki"]["summary"]["boosting"]
    assert summary["mean"] is None and (summary["low"], summary["high"]) == (0.25, 0.75)
    page = web.create_app(models, live.path, past=history.load(), supervised=sr.load(target)).test_client()
    text = page.get("/results?wiki=enwiki").get_data(as_text=True)
    assert not re.search(r"\bnan\b", text, re.I) and "no known outcome" in text and "not defined" in text
    assert "no verdict possible" in text
    assert text.count('class="f-boosting"') == 7          # 4 + 3 points: the empty day has none
    fig = supervised_figure.figure(raw)
    assert [len(ax.get_xticks()) for ax in fig.axes] == [8, 8]


def test_chart_lines_break_at_days_without_a_value():
    """None at the start and in the middle: no point there, and the next point starts a new segment."""
    from types import SimpleNamespace
    from app import charts
    days = [1, 2, 3, 4, 5]
    shares = {1: None, 2: 0.4, 3: 0.5, 4: None, 5: 0.6}
    by = {("enwiki", d): {"methods": {"baseline": {"precision": shares[d]}}, "base_rate": 0.05} for d in days}
    c = charts.lines(SimpleNamespace(days=days, by=by, period={d: "live" for d in days}), "enwiki", ("baseline",))
    assert len(c["points"]["baseline"]) == 3 and len(c["points"]["random"]) == 5
    assert [part[0] for part in c["paths"]["baseline"].split()] == ["M", "L", "M"]
