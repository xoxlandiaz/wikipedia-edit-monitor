"""Q1 end to end on a database with a known answer, and the rules around freezing."""
import json
import math
import shutil
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.cluster import AgglomerativeClustering
from sklearn.metrics import adjusted_rand_score

from analysis import clustering as cl
from analysis import editor_days, evaluation, labels, q1, split


class Column:
    """Stand-in model: group = column > 0.5."""

    def __init__(self, name):
        self.i = q1.X.index(name)

    def assign(self, x):
        return (x[:, self.i] > 0.5).astype(int)


class Constant:
    def assign(self, x):
        return np.zeros(len(x), int)


MODELS = {"winner": Column("removal_share"), "tie": Column("minor_share"), "loser": Constant()}


def known_answer(b, part=split.VALIDATION, first=1, flip=False, wiki="enwiki"):
    """40 editors, 2 edits each. Tag share 0.2 / 0.5 / 0.5 / 0.8 over category x minor.

    The removal share equals the tag, the minor flag is exactly as informative as the category.
    """
    rev, t = first, part.start + 1000
    for category, minor, tagged in (("permanent", 0, 2), ("permanent", 1, 5), ("temporary", 0, 5),
                                    ("temporary", 1, 8)):
        for i in range(10):
            editor = f"{category}{minor}{i}"
            if first == 1:
                b.editor(editor, category, wiki=wiki)
            tag = (i < tagged) != flip
            for k in range(2):
                b.edit(rev, t + rev, editor_id=editor, page=rev, minor=minor, len_old=100,
                       len_new=50 if i < tagged else 150, wiki=wiki)
                b.label(rev, t + rev + 172900, "tag_observed" if tag else "tag_not_observed",
                        wiki=wiki)
                rev += 1
    return rev


def frame_of(b, spy=None):
    rev = known_answer(b)
    known_answer(b, split.TRAIN, first=1001, flip=True)            # opposite outcomes elsewhere
    known_answer(b, split.TEST, first=2001, flip=True)
    b.edit(rev, split.VALIDATION.start + 5000, editor_id="permanent00", page=rev, len_old=100, len_new=50)
    b.label(rev, split.VALIDATION.start + 400000, "unknown", "revision_not_found")
    conn = b.open()
    edits = editor_days.load_edits(conn, "enwiki", "validation")
    return q1.outcome_frame(conn, "enwiki", "validation", edits, editor_days.editor_days(edits), MODELS)


def test_known_answer_end_to_end(builder, monkeypatch):
    calls, real = [], labels.read_labels
    monkeypatch.setattr(labels, "read_labels", lambda *a, **k: calls.append((a[1:], k)) or real(*a, **k))
    frame, names = frame_of(builder)
    assert [a for a, _ in calls] == [("enwiki", "validation")]
    assert not any(k.get("final_evaluation") for _, k in calls)
    assert names == ["baseline", "winner", "tie", "loser"]
    r = q1.evaluate(frame, names)
    assert (r["edits"], r["tagged"]) == (80, 40)
    assert r["unknown_share"] == pytest.approx(1 / 81)
    g = r["groups"]
    # half of the 80 edits are tagged; category shares 0.35 and 0.65: eta2 = 0.15^2 / 0.25
    assert [g[n]["eta2"] for n in names] == pytest.approx([0.09, 1, 0.09, 0])
    assert [g[n]["diff"] for n in names] == pytest.approx([0, 0.91, 0, -0.09])
    assert [g[n]["beats_baseline"] for n in names] == [False, True, False, False]
    lo, hi = g["tie"]["diff_ci"]
    assert lo < 0 < hi
    assert g["loser"]["diff_ci"][1] <= 0 < g["winner"]["diff_ci"][0]
    h = -sum(p * math.log(p) for p in (0.35, 0.65))
    assert g["baseline"]["nmi"] == pytest.approx((math.log(2) - h) / math.log(2))
    assert g["winner"]["nmi"] == pytest.approx(1) and g["loser"]["nmi"] == pytest.approx(0)
    assert g["baseline"]["nmi_with_baseline"] == pytest.approx(1)
    assert g["tie"]["nmi_with_baseline"] == pytest.approx(0, abs=1e-9)
    assert [s["tag_pct"] for s in g["baseline"]["shares"]] == [35, 65]


def test_bootstrap_gets_editors_and_the_definite_labels(builder, monkeypatch):
    seen, real = {}, evaluation.bootstrap_eta

    def spy(groups, y, codes, *a, **k):
        seen.update(y=y, codes=codes)
        return real(groups, y, codes, *a, **k)
    frame, names = frame_of(builder)
    monkeypatch.setattr(evaluation, "bootstrap_eta", spy)
    q1.evaluate(frame, names)
    editors = frame.loc[frame["state"] != "unknown", "editor_id"]
    assert len(set(seen["codes"])) == 40
    assert pd.Series(seen["codes"]).groupby(editors.to_numpy()).nunique().eq(1).all()
    assert set(seen["y"]) == {0.0, 1.0}


def test_interval_is_95_percent():
    assert evaluation.interval(np.arange(1001.0)) == pytest.approx((25, 975))


def test_editor_days_are_bound_to_part_and_wiki_and_use_natural_logs(builder):
    s = split.VALIDATION
    builder.editor("a")
    builder.editor("a", wiki="ruwiki")
    for rev, t in ((1, s.start - 1), (2, s.start), (3, s.start + 1), (4, s.start + 2), (5, s.end - 1),
                   (6, s.end)):
        builder.edit(rev, t + 1, event=t, page=rev)
    builder.edit(7, s.start + 9, wiki="ruwiki", page=70)
    days = editor_days.editor_days(editor_days.load_edits(builder.open(), "enwiki", "validation"))
    assert list(days["edits"]) == [3, 1]
    assert days["log_edits"].tolist() == pytest.approx([math.log(3), 0])


def days_frame(n, seed, offset=0.0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(rng.normal(offset, 1, (n, len(q1.X))), columns=q1.X).assign(
        editor_id=[f"e{i // 3}" for i in range(n)])


@pytest.mark.parametrize("wiki,sample", [("enwiki", 10_000), ("ruwiki", None)])
def test_select_passes_editors_reference_and_ward_sample(monkeypatch, wiki, sample):
    train, validation = days_frame(90, 1), days_frame(60, 2, offset=5)
    monkeypatch.setattr(cl, "settings", lambda: [("kmeans", 3, None), ("ward", 3, None), ("gmm", 3, "diag")])
    seen, real_fit = {}, cl.fit_many

    def ari(x, codes, reference, wanted, ward_sample, **k):
        seen.update(x=x, codes=codes, reference=reference, ari_sample=ward_sample)
        return {s: (0.9, 0.8, 1.0) for s in wanted}
    monkeypatch.setattr(cl, "bootstrap_ari", ari)
    monkeypatch.setattr(cl, "fit_many", lambda x, w, seed, s=None: seen.update(fit_sample=s, fit_x=x)
                        or real_fit(x, w, seed, s))
    table, chosen, _ = q1.select(wiki, train, validation, report=lambda _: None)
    assert np.array_equal(seen["x"], q1.matrix(train)) and np.array_equal(seen["fit_x"], q1.matrix(train))
    assert list(seen["codes"]) == [i // 3 for i in range(90)]                      # editors, not rows
    assert np.array_equal(seen["reference"], q1.matrix(validation))                # validation, not training
    assert seen["ari_sample"] == seen["fit_sample"] == sample
    assert [(r["ari"], r["ari_p5"], r["ari_p95"]) for r in table] == [(0.9, 0.8, 1.0)] * 3


def test_reference_rows_are_a_fixed_random_subset():
    rows = cl.reference_rows(500, 50)
    assert np.array_equal(rows, cl.reference_rows(500, 50))
    assert len(set(rows)) == 50 and rows.max() > 60
    assert list(cl.reference_rows(5, 50)) == [0, 1, 2, 3, 4]


def test_ward_matches_scikit_learn():
    z = np.random.default_rng(3).normal(size=(150, 3))
    expected = AgglomerativeClustering(4, linkage="ward").fit_predict(z)
    centers = np.stack([z[expected == c].mean(0) for c in range(4)])
    got = cl.fit_ward(z, [4])[4].centers
    assert sorted(map(tuple, got.round(9))) == sorted(map(tuple, centers.round(9)))


def test_fit_many_scales_samples_at_random_and_uses_the_covariance(monkeypatch):
    rng = np.random.default_rng(0)
    truth = np.repeat([0, 1, 2], 60)
    x = np.c_[truth * 4 + rng.normal(0, .3, 180), rng.normal(0, 1e6, 180)]       # noise on a huge scale
    scaled = cl.fit_many(x, [("kmeans", 3, None)], 0)["kmeans", 3, None]
    assert scaled.model.centers.max() < 10
    for cov in cl.COVARIANCES:
        m = cl.fit_many(x, [("gmm", 3, cov)], 0)["gmm", 3, cov]
        assert m.model.model.covariance_type == cov
    seen = []
    monkeypatch.setattr(cl, "fit_ward", lambda z, ks: seen.append(z) or {})
    cl.fit_many(x, [("ward", 3, None)], 0, 30)
    z = scaled.scaler.transform(x)
    assert len(seen[0]) == 30 and not np.array_equal(seen[0], z[:30])
    assert len({tuple(r) for r in seen[0]} & {tuple(r) for r in z}) == 30


def test_bootstrap_ari_reports_the_median_over_pairs(monkeypatch):
    a, b = np.array([0, 0, 1, 1, 2, 2]), np.array([0, 1, 0, 1, 0, 1])
    preset = {cl.SEED + 1: a, cl.SEED + 2: a, cl.SEED + 3: b}
    monkeypatch.setattr(cl, "_bootstrap_assignments", lambda x, c, r, w, seed, s: {"s": preset[seed]})
    median, _, _ = cl.bootstrap_ari(None, None, None, ["s"], n_models=3, jobs=1)["s"]
    assert median == pytest.approx(adjusted_rand_score(a, b)) and median < 0.5       # pairs: 1, x, x


# ---- freezing and the single test evaluation --------------------------------------------------------

def test_settings_cover_the_plan():
    s = cl.settings()
    assert len(s) == len(set(s)) == 36
    assert {k for _, k, _ in s} == {3, 4, 5, 6, 7, 8}
    assert {c for m, _, c in s if m == "gmm"} == {"full", "tied", "diag", "spherical"}


def test_frozen_record_is_not_replaced_silently(tmp_path):
    q1.check_not_frozen(tmp_path, False)
    (tmp_path / "q1.json").write_text("{}")
    with pytest.raises(SystemExit, match="frozen"):
        q1.check_not_frozen(tmp_path, False)
    q1.check_not_frozen(tmp_path, True)
    for name, message in (("q2.json", "Q2 is frozen"), ("q1_test_started.json", "already evaluated"),
                          ("q1_test.json", "already evaluated")):
        (tmp_path / name).write_text("{}")
        with pytest.raises(SystemExit, match=message):
            q1.check_not_frozen(tmp_path, True)
        (tmp_path / name).unlink()


def test_command_line_checks_the_freeze_before_it_touches_the_database(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(q1.db, "resolve_path", lambda p: called.append("db") or p)
    monkeypatch.setattr(q1.db, "verify", lambda p: None)
    monkeypatch.setattr(q1.db, "open_readonly", lambda p: None)
    monkeypatch.setattr(q1, "fit_and_freeze", lambda *a: called.append("fit"))
    monkeypatch.setattr(q1, "final_test", lambda *a: called.append("test"))
    (tmp_path / "q1.json").write_text("{}")
    with pytest.raises(SystemExit, match="frozen"):
        q1.main(["--out", str(tmp_path)])
    assert called == []
    q1.main(["--out", str(tmp_path), "--refreeze"])
    q1.main(["--out", str(tmp_path), "--final-test"])
    assert called == ["db", "fit", "db", "test"]


# same names as MODELS with other meanings, so that a mix-up of the wikis shows
RU_MODELS = {"winner": Column("minor_share"), "tie": Column("removal_share"), "loser": Constant()}


def freeze(conn, out, models):
    """Record of a Q1 freeze with the current sources, and a Q2 record built on it."""
    out.mkdir(exist_ok=True)
    joblib.dump(models, out / "q1_models.joblib")
    shutil.copytree(Path(q1.__file__).parent, out / q1.SOURCE_DIR, ignore=shutil.ignore_patterns("tests", "*.pyc"))
    days = {w: editor_days.editor_days(editor_days.load_edits(conn, w, "validation")) for w in models}
    record = {"models_file_sha256": q1.db.sha256(out / "q1_models.joblib"), "source_sha256": q1.source_sha256(),
              "dataset_sha256": q1.config.DB_SHA256,
              "reference_assignments_sha256": {w: q1.reference_assignments(m, days[w]) for w, m in models.items()}}
    (out / "q1.json").write_text(json.dumps(record))
    (out / "lagged_models.joblib").write_bytes(b"lagged")
    q2 = {"q1_models_file_sha256": record["models_file_sha256"],
          "lagged_models_file_sha256": q1.db.sha256(out / "lagged_models.joblib"),
          "source_files_sha256": q1.file_hashes()}
    (out / "q2.json").write_text(json.dumps(q2))
    return record, q2


def two_wikis(b):
    for wiki, unknown in (("enwiki", 0), ("ruwiki", 1)):
        known_answer(b, wiki=wiki, first=1)
        known_answer(b, split.TEST, first=2001, flip=True, wiki=wiki)
        for i in range(unknown):
            b.edit(5000 + i, split.TEST.start + 9000 + i, editor_id="permanent00", page=5000 + i, wiki=wiki,
                   len_old=100, len_new=50)
            b.label(5000 + i, split.TEST.start + 400000, "unknown", "revision_not_found", wiki=wiki)
    return b.open()


def test_test_days_are_evaluated_once_per_wiki_with_its_own_models(builder, tmp_path):
    conn, out = two_wikis(builder), tmp_path / "out"
    freeze(conn, out, {"enwiki": MODELS, "ruwiki": RU_MODELS})
    q1.final_test(conn, out)
    saved = json.loads((out / "q1_test.json").read_text())
    r = saved["wikis"]
    assert r["enwiki"]["test"]["groups"]["winner"]["shares"] == [
        {"group": 0, "edits": 40, "tag_pct": 100.0}, {"group": 1, "edits": 40, "tag_pct": 0.0}]
    assert [s["tag_pct"] for s in r["ruwiki"]["test"]["groups"]["tie"]["shares"]] == [100.0, 0.0]
    assert [r[w]["test"]["edits"] for w in r] == [80, 80]
    assert [r[w]["unknown_as_not"]["edits"] for w in r] == [80, 81]          # the sensitivity run keeps unknown
    assert saved["source_files_sha256"] == q1.file_hashes() and (out / "q1_test_started.json").exists()
    with pytest.raises(SystemExit, match="already evaluated"):
        q1.final_test(conn, out)
    (out / "q1_test.json").unlink()
    with pytest.raises(SystemExit, match="did not finish"):
        q1.final_test(conn, out)


def test_interrupted_test_evaluation_leaves_a_trace(builder, tmp_path, monkeypatch):
    conn, out = two_wikis(builder), tmp_path / "out"
    freeze(conn, out, {"enwiki": MODELS, "ruwiki": RU_MODELS})
    real = labels.read_labels
    monkeypatch.setattr(labels, "read_labels", lambda c, w, *a, **k: real(c, w, *a, **k) if w == "enwiki" else 1 / 0)
    with pytest.raises(ZeroDivisionError):
        q1.final_test(conn, out)
    monkeypatch.undo()
    with pytest.raises(SystemExit, match="did not finish"):
        q1.final_test(conn, out)


def test_nothing_of_the_test_days_is_read_unless_everything_is_frozen(builder, tmp_path, monkeypatch):
    conn, out = two_wikis(builder), tmp_path / "out"
    record, q2 = freeze(conn, out, {"enwiki": MODELS, "ruwiki": RU_MODELS})
    real = editor_days.load_edits

    def load(c, w, part):
        assert part == "validation"
        return real(c, w, part)
    monkeypatch.setattr(editor_days, "load_edits", load)
    monkeypatch.setattr(labels, "read_labels", lambda *a, **k: pytest.fail("labels read"))

    def refuses(message, name, content):
        path = out / name
        before = path.read_bytes()
        path.unlink() if content is None else path.write_bytes(content)
        with pytest.raises(SystemExit, match=message):
            q1.final_test(conn, out)
        path.write_bytes(before)
        assert not (out / "q1_test_started.json").exists()

    def changed(d, **over):
        return json.dumps(d | over).encode()
    refuses("q1.json is missing", "q1.json", None)
    refuses("q2.json is missing", "q2.json", None)
    refuses("not the frozen file", "q1_models.joblib", (out / "q1_models.joblib").read_bytes() + b"x")
    refuses("on these Q1 models", "q2.json", b"{}")
    refuses("on these Q1 models", "q2.json", changed(q2, q1_models_file_sha256="other"))
    refuses("on these lagged-cluster models", "q2.json", changed(q2, lagged_models_file_sha256="other"))
    refuses("on these lagged-cluster models", "lagged_models.joblib", None)
    refuses("changed since Q2 was frozen: config.py", "q2.json",
            changed(q2, source_files_sha256=q2["source_files_sha256"] | {"config.py": "x"}))
    refuses("changed since Q2 was frozen", "q2.json", json.dumps(
        {k: v for k, v in q2.items() if k != "source_files_sha256"}).encode())
    refuses("is not the source Q1", f"{q1.SOURCE_DIR}/labels.py", b"# edited")
    for wiki in ("enwiki", "ruwiki"):
        wrong = {w: dict(a) for w, a in record["reference_assignments_sha256"].items()}
        wrong[wiki]["tie"] = "0"
        refuses(f"{wiki}: the frozen models", "q1.json", changed(record, reference_assignments_sha256=wrong))
    refuses("another dataset", "q1.json", changed(record, dataset_sha256="other"))
    asked = []
    monkeypatch.setattr(q1, "changed_since_freeze", lambda archive: asked.append(archive) or ["evaluation.py"])
    with pytest.raises(SystemExit, match="changed since Q1 was frozen: evaluation.py"):
        q1.final_test(conn, out)
    assert asked == [out / q1.SOURCE_DIR] and not (out / "q1_test_started.json").exists()


def test_code_that_decides_the_result_is_compared_with_the_freeze(tmp_path):
    package, archive = tmp_path / "package", tmp_path / "archive"
    for folder in (package, archive):
        shutil.copytree(Path(q1.__file__).parent, folder, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    assert q1.changed_since_freeze(archive) == q1.changed_since_freeze(archive, package) == []
    for name in ("clustering.py", "editor_days.py", "evaluation.py", "labels.py", "split.py"):
        before = (package / name).read_text()
        (package / name).write_text(before + "\nEDITED = 1\n")
        assert q1.changed_since_freeze(archive, package) == [name]
        (package / name).write_text(before)
    before = (package / "q1.py").read_text()
    for name in ("matrix", "outcome_frame", "evaluate"):
        (package / "q1.py").write_text(before.replace(f"def {name}(", f"def {name}(edited, ", 1))
        assert q1.changed_since_freeze(archive, package) == [f"q1.{name}"]
    (package / "q1.py").write_text(before.replace("lo > 0", "True"))
    assert q1.changed_since_freeze(archive, package) == ["q1.evaluate"]
    (package / "q1.py").write_text(before + "\n# a comment\n\n\ndef new_guard():\n    pass\n")
    assert q1.changed_since_freeze(archive, package) == []
    (archive / "evaluation.py").unlink()
    assert q1.changed_since_freeze(archive, package) == ["evaluation.py"]


def small_freeze(b, tmp_path, monkeypatch):
    monkeypatch.setattr(q1.config, "WIKIS", ("enwiki",))
    monkeypatch.setattr(cl, "settings", lambda: [("kmeans", 3, None), ("ward", 3, None), ("gmm", 3, "diag")])
    real, parts = cl.bootstrap_ari, []
    monkeypatch.setattr(cl, "bootstrap_ari", lambda *a, **k: real(*a, **{**k, "n_models": 2, "jobs": 1}))
    real_load = editor_days.load_edits
    monkeypatch.setattr(editor_days, "load_edits", lambda c, w, p: parts.append(p) or real_load(c, w, p))
    known_answer(b)
    known_answer(b, split.TRAIN, first=1001)
    known_answer(b, split.TEST, first=2001)
    conn, out = b.open(), tmp_path / "out"
    return conn, out, parts


def test_freeze_record_is_complete_and_reads_no_test_day(builder, tmp_path, monkeypatch):
    # received late: the last input is known at its receipt, not at its edit time
    late = split.VALIDATION.end + 500.25
    builder.editor("late")
    builder.edit(9000, late, editor_id="late", page=9000, event=split.VALIDATION.end - 10)
    builder.label(9000, late + 172900, "tag_not_observed")
    conn, out, parts = small_freeze(builder, tmp_path, monkeypatch)
    q1.fit_and_freeze(conn, out, 1)
    assert parts == ["train", "validation"]
    record = json.loads((out / "q1.json").read_text())
    assert record["models_file_sha256"] == q1.db.sha256(out / "q1_models.joblib")
    assert datetime.fromisoformat(record["inputs_complete_at"]).timestamp() == late
    assert record["inputs_complete_at"] < record["test_starts_at"] <= record["fitted_at"]
    assert record["dataset_sha256"] == q1.config.DB_SHA256
    assert record["source_sha256"] == q1.source_sha256() == q1.source_sha256(out / q1.SOURCE_DIR)
    assert q1.source_sha256(tmp_path) != q1.source_sha256()
    assert q1.file_hashes(out / q1.SOURCE_DIR) == q1.file_hashes()
    assert len(record["wikis"]["enwiki"]["table"]) == 3
    assert all("converged" in r for r in record["wikis"]["enwiki"]["table"])
    days = editor_days.editor_days(editor_days.load_edits(conn, "enwiki", "validation"))
    frozen = joblib.load(out / "q1_models.joblib")["enwiki"]
    assert record["reference_assignments_sha256"]["enwiki"] == q1.reference_assignments(frozen, days)
    assert len(set(q1.reference_assignments({"a": Constant(), "b": MODELS["winner"]}, days).values())) == 2
    assert {"versions", "clustering", "evaluation", "split"} <= set(record)


def test_inputs_must_be_complete_before_the_test_period(builder, tmp_path, monkeypatch):
    builder.editor("late")
    builder.edit(9000, split.TEST.start, editor_id="late", page=9000, event=split.VALIDATION.end - 10)
    builder.label(9000, split.TEST.start + 172900, "tag_not_observed")
    conn, out, _ = small_freeze(builder, tmp_path, monkeypatch)
    with pytest.raises(AssertionError, match="before the test period"):
        q1.fit_and_freeze(conn, out, 1)
    assert not out.exists()                             # refused before anything is written
