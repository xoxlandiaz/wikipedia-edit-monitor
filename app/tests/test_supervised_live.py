"""The frozen supervised models (issue #25) in the live application: loaded next to the Q2 bundle, scored only from
their availability, offered in the queue only when loaded."""
import dataclasses
import json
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
