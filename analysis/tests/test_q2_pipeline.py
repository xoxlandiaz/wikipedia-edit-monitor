"""Q2 end to end on a small database: order of scoring and reading outcomes, freezing, the single test."""
import json
import shutil
import sqlite3
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from analysis import __main__ as cli
from analysis import build, config, db, detectors, editor_days, evaluation, features, labels, lagged, q1, q2, q2_design, ranking, split
from analysis.tests.test_lagged import START, freeze_q1

DAY = 86400
GRID = {"baseline": [dict(max_edits_7d=0, min_removed=2.0, min_tag_share=2.0),
                     dict(max_edits_7d=10, min_removed=0.2, min_tag_share=0.5)],
        "iforest": [dict(max_samples=64, max_features=1.0), dict(max_samples=32, max_features=0.5)],
        "lof": [dict(n_neighbors=3), dict(n_neighbors=10)]}


def add_days(b, wiki, first):
    """40 edits on each validation and test day; large removals without summary are tagged, some are unknown."""
    rng, rev = np.random.default_rng(first), first
    for e in range(10):
        b.editor(f"v{e}", "temporary" if e < 2 else "permanent", wiki=wiki)
    for d in (*range(10, 14), *range(23, 27)):
        for i in range(40):
            bad = i % 10 == 0
            at = START + d * DAY + 30000 + 60 * i
            b.edit(rev, at, editor_id=f"v{0 if bad else i % 10}", wiki=wiki, page=rev, comment_empty=int(bad),
                   len_old=5000, len_new=40 + int(rng.integers(50)) if bad else 5000 + int(rng.integers(200)))
            state = "unknown" if i == 5 else "tag_observed" if bad else "tag_not_observed"
            b.label(rev, at + 173000 + 7200 * (wiki == "enwiki"), state, "revision_not_found" if state == "unknown" else None, wiki=wiki)
            rev += 1


@pytest.fixture
def world(builder, tmp_path, monkeypatch):
    """Database, frozen Q1, lagged models and the feature table, all with the real code."""
    monkeypatch.setattr(db, "verify", lambda path: config.DB_SHA256)
    monkeypatch.setattr(detectors, "GRID", GRID)
    monkeypatch.setattr(detectors, "IF_TREES", 30)
    monkeypatch.setattr(detectors, "LOF_SAMPLE", {"enwiki": 60})
    monkeypatch.setattr(q2, "ROBUST_SEEDS", (1, 2))
    add_days(builder, "enwiki", 700000), add_days(builder, "ruwiki", 800000)
    freeze_q1(builder, tmp_path).close()
    for wiki, offset in (("enwiki", 90000), ("ruwiki", 95000)):         # validation edits of the Q1 fixture
        for r in (*range(8), 50):
            builder.label(offset + r, split.VALIDATION.start + 200000, "tag_not_observed", wiki=wiki)
    builder.conn.commit()
    conn = db.open_readonly(builder.path)
    record = json.loads((tmp_path / "q1.json").read_text())
    shutil.copytree(Path(q1.__file__).parent, tmp_path / q1.SOURCE_DIR, ignore=shutil.ignore_patterns("tests", "*.pyc"))
    models = joblib.load(tmp_path / "q1_models.joblib")
    days = {w: editor_days.editor_days(editor_days.load_edits(conn, w, "validation")) for w in config.WIKIS}
    (tmp_path / "q1.json").write_text(json.dumps(record | {
        "dataset_sha256": config.DB_SHA256, "source_sha256": q1.source_sha256(),
        "reference_assignments_sha256": {w: q1.reference_assignments(models[w], days[w]) for w in config.WIKIS}}))
    common = ["--db", str(builder.path), "--out", str(tmp_path)]
    assert cli.main(["lagged", *common]) == 0 and cli.main(["features", *common]) == 0
    return conn, tmp_path, common


def quiet(conn, out):
    return q2.draft(conn, out, report=lambda _: None)


def freeze_all(world):
    conn, out, common = world
    quiet(conn, out)
    q2.freeze(out)
    assert cli.main(["features", "--through", "test", *common]) == 0
    return conn, out


def test_draft_chooses_by_validation_pr_auc_and_records_everything(world):
    conn, out, _ = world
    record = quiet(conn, out)
    saved = json.loads((out / q2.DRAFT).read_text())
    assert saved["q1_models_file_sha256"] == db.sha256(out / "q1_models.joblib")
    assert saved["lagged_models_file_sha256"] == db.sha256(out / lagged.MODELS_FILE)
    assert saved["models_file_sha256"] == db.sha256(out / q2.MODELS)
    assert saved["source_files_sha256"] == q1.file_hashes() and saved["dataset_sha256"] == config.DB_SHA256
    assert saved["available_at"] < saved["test_starts_at"]
    last = {w: conn.execute("SELECT MAX(l.checked_at) FROM edit_labels l JOIN edits e USING (wiki, rev_id) WHERE "
                            "e.wiki = ? AND e.event_ts < ?", (w, split.VALIDATION.end)).fetchone()[0]
            for w in config.WIKIS}
    assert last["enwiki"] > last["ruwiki"] and saved["available_at"] == q2.iso(last["enwiki"])
    models = joblib.load(out / q2.MODELS)
    for wiki in config.WIKIS:
        r = record["wikis"][wiki]
        frame = q2_design.load(out / "features.sqlite", wiki, "validation")
        train = q2_design.load(out / "features.sqlite", wiki, "train")
        state = q2.outcomes(conn, wiki, "validation")[0]
        assert r["validation_edits"] == len(frame) and r["train_edits"] == len(train)
        for m in q2.METHODS:
            auc = []
            for params in GRID[m]:
                ranked = ranking.rank(wiki, frame["rev_id"], frame["event_ts"],
                                      detectors.fit(m, params, train, wiki, r["k_clusters"]).score(frame))
                auc.append(ranking.pr_auc(ranked, state))
            assert [s["pr_auc"] for s in r["settings"] if s["method"] == m] == pytest.approx(auc)
            assert r["chosen"][m]["index"] == int(np.argmax(auc))
            ranked = ranking.rank(wiki, frame["rev_id"], frame["event_ts"], models[wiki][m].score(frame))
            assert r["validation"][m]["pr_auc"] == pytest.approx(max(auc))
            assert r["validation_top_sha256"][m] == q2.top_hash(ranked)
        assert r["validation"]["baseline"]["precision"]["diff"] == 0
        assert len(r["validation"]["lof"]["days"]) == 4
        assert r["labels"]["states"]["unknown"] == 4 and r["labels"]["unknown_reasons"] == {"revision_not_found": 4}
        assert r["labels"]["last_checked_at"] < split.TEST.start
        seeds = {"iforest_seed_1", "iforest_seed_2"} | ({"lof_seed_1", "lof_seed_2"} if wiki == "enwiki" else set())
        assert set(r["validation"]) == set(models[wiki]) == set(q2.METHODS) | seeds
        for name in seeds:
            m, seed = name.split("_seed_")
            ref = detectors.fit(m, r["chosen"][m]["params"], train, wiki, r["k_clusters"], int(seed)).score(frame)
            assert np.allclose(models[wiki][name].score(frame), ref)
        for m in q2.METHODS:
            v = r["validation"][m]
            ranked = ranking.rank(wiki, frame["rev_id"], frame["event_ts"], models[wiki][m].score(frame))
            base = ranking.rank(wiki, frame["rev_id"], frame["event_ts"], models[wiki]["baseline"].score(frame))
            reason = q2.outcomes(conn, wiki, "validation")[1].set_index("rev_id")["reason"]
            d, b = (ranking.daily(x, state, reason) for x in (ranked, base))
            for column in ("precision", "low", "high", "tie_averaged"):
                assert v[column] == ranking.compare(d, b, column)
            assert v["unknown_bounds"] == ranking.bounds(d, b)
            assert (v["verdict"], v["robust_to_unknown"]) == tuple(
                ranking.verdict(v["precision"], v["tie_averaged"], v["unknown_bounds"],
                                v["tie_unknown_bounds"]).values())
            assert v["tie_unknown_bounds"] == ranking.bounds(d, b, "tie_low", "tie_high")
            cover = np.mean([x["coverage"] for x in v["days"]])
            assert f"| {v['low']['mean']:.3f} / {v['high']['mean']:.3f} | {v['tie_averaged']['mean']:.3f} | {cover:.3f} |" \
                in (out / "q2.md").read_text()
            assert v["days"] == d.to_dict("records")
            assert v["curve_precision"] == ranking.precision_curve(ranked, state)
            assert v["curve_pr"] == ranking.pr_curve(ranked, state)
            assert v["pr_auc_unknown_as_not"] == ranking.pr_auc(ranked, state, True)
    text = (out / "q2.md").read_text()
    assert "## enwiki" in text and "## ruwiki" in text and "test days not read" in text
    assert "first successful check between 48 and 54 hours" in text and "retrospective evaluation" in text
    v = record["wikis"]["ruwiki"]["validation"]["lof"]
    assert f"| {v['low']['mean']:.3f} / {v['high']['mean']:.3f} |" in text
    assert saved["features_content_sha256"] == build.content_sha256(out / "features.sqlite", ("train", "validation"))
    assert saved["versions"] == q1.versions() and saved["settings"]["robust_seeds"] == [1, 2]
    assert saved["settings"]["seed"] == detectors.SEED and saved["settings"]["tie_seed"] == ranking.TIE_SEED


def test_outcomes_are_read_only_after_every_edit_is_ranked(world, monkeypatch):
    conn, out, _ = world
    log, real_read, real_rank = [], labels.read_labels, ranking.rank
    monkeypatch.setattr(labels, "read_labels", lambda c, w, p, **k: log.append(("labels", w, p)) or real_read(c, w, p, **k))
    monkeypatch.setattr(ranking, "rank", lambda w, *a: log.append(("rank", w)) or real_rank(w, *a))
    quiet(conn, out)
    n = sum(len(g) for g in GRID.values())
    assert log[:n + 1] == [("rank", "enwiki")] * n + [("labels", "enwiki", "validation")]
    assert [x for x in log if x[0] == "labels"] == [("labels", w, "validation") for w in config.WIKIS]


def test_rankings_do_not_depend_on_the_outcomes(world, monkeypatch):
    conn, out, _ = world
    quiet(conn, out)
    table, models = out / "features.sqlite", joblib.load(out / q2.MODELS)
    frame = q2_design.load(table, "enwiki", "validation")
    before = {m: q2.top_hash(r) for m, r in q2.rank_all("enwiki", frame, models["enwiki"]).items()}
    real = q2.outcomes

    def flipped(*a, **k):
        state, rows = real(*a, **k)
        return state.map({"tag_observed": "unknown", "tag_not_observed": "tag_observed",
                          "unknown": "tag_not_observed"}), rows
    monkeypatch.setattr(q2, "outcomes", flipped)
    monkeypatch.setattr(q2, "choose", lambda table: {m: next(r for r in table if r["method"] == m) for m in q2.METHODS})
    a = quiet(conn, out)["wikis"]["enwiki"]["validation_top_sha256"]
    monkeypatch.setattr(q2, "outcomes", real)
    assert a == quiet(conn, out)["wikis"]["enwiki"]["validation_top_sha256"]
    assert set(q2.METHODS) < set(before)


def test_hash_of_the_heads_depends_on_the_edits_and_their_order():
    def hashed(score):
        return q2.top_hash(ranking.rank("enwiki", range(1, 41), [5.0] * 40, score))
    up, down = np.arange(40.0), -np.arange(40.0)
    assert hashed(up) == hashed(up * 1.0000001) and len({hashed(up), hashed(down)}) == 2
    second = up.copy()
    second[[38, 0]] = second[[0, 38]]                   # only the second place (of k = 2) changes
    assert hashed(second) != hashed(up)


def test_robustness_checks_do_what_they_say(world):
    conn, out, _ = world
    table = out / "features.sqlite"
    train, val = (q2_design.load(table, "enwiki", p) for p in ("train", "validation"))
    rng = np.random.default_rng(0)
    train["history_7d_complete"] = (rng.random(len(train)) < 0.5).astype(int)
    val["win_late"] = (rng.random(len(val)) < 0.3).astype(int)
    state = q2.outcomes(conn, "enwiki", "validation")[0]
    chosen = {m: {"params": GRID[m][1]} for m in q2.METHODS}
    models = {m: detectors.fit(m, GRID[m][1], train, "enwiki", 2) for m in q2.METHODS}
    got = q2.robustness("enwiki", 2, train, val, chosen, models, state)

    def expect(method, model, frame=val):
        r, b = (ranking.rank("enwiki", frame["rev_id"], frame["event_ts"], x.score(frame))
                for x in (model, models["baseline"]))
        p, q = (ranking.daily(x, state)["precision"].mean() for x in (r, b))
        return pytest.approx({"precision": p, "pr_auc": ranking.pr_auc(r, state), "diff": p - q})

    def row(rows, method):
        found = [{k: r[k] for k in ("precision", "pr_auc", "diff")} for r in rows if r["method"] == method]
        assert len(found) == 1
        return found[0]
    clean, full = val[val["win_late"] == 0], train[train["history_7d_complete"] == 1]
    for m in ("iforest", "lof"):
        p = GRID[m][1]
        assert row(got["without_backfilled_context"], m) == expect(m, models[m], clean)
        assert row(got["complete_history_only"], m) == expect(m, detectors.fit(m, p, full, "enwiki", 2))
        assert row(got["without_prev_cluster"], m) == expect(
            m, detectors.fit(m, p, train, "enwiki", 2, use_cluster=False))


def test_choice_takes_the_best_and_the_first_of_equals():
    def row(m, i, auc):
        return {"method": m, "index": i, "pr_auc": auc}
    table = [row("baseline", 0, .1), row("baseline", 1, .3), row("baseline", 2, .3), row("iforest", 0, .9),
             row("lof", 0, .2), row("lof", 1, .1)]
    assert {m: r["index"] for m, r in q2.choose(table).items()} == {"baseline": 1, "iforest": 0, "lof": 0}


def test_draft_needs_the_right_tables_and_stops_once_frozen(world):
    conn, out, _ = world
    table = out / "features.sqlite"
    for key, message in (("dataset_sha256", "verified dataset"), ("lagged_models_sha256", "other lagged")):
        with sqlite3.connect(table) as c:
            old = c.execute("SELECT value FROM build_info WHERE key = ?", (key,)).fetchone()[0]
            c.execute("UPDATE build_info SET value = 'x' WHERE key = ?", (key,))
        c.close()
        with pytest.raises(SystemExit, match=message):
            quiet(conn, out)
        with sqlite3.connect(table) as c:
            c.execute("UPDATE build_info SET value = ? WHERE key = ?", (old, key))
        c.close()
    for name in (q2.RECORD, q2.RANKING, q2.STARTED, q2.RESULT, "q1_test_started.json", "q1_test.json"):
        (out / name).write_text("{}")
        with pytest.raises(SystemExit, match="can no longer be refitted"):
            quiet(conn, out)
        with pytest.raises(SystemExit, match="can no longer be refitted"):
            q2.freeze(out)
        (out / name).unlink()


def test_validation_labels_must_be_recorded_before_the_test_period(world, monkeypatch):
    conn, out, _ = world
    real = q2.label_summary
    monkeypatch.setattr(q2, "label_summary", lambda *a: real(*a) | {"last_checked_at": split.TEST.start})
    with pytest.raises(AssertionError, match="before the test period"):
        quiet(conn, out)
    assert not (out / q2.DRAFT).exists()


def test_freeze_takes_the_reviewed_draft_only(world, monkeypatch):
    conn, out, _ = world
    with pytest.raises(SystemExit, match="no draft"):
        q2.freeze(out)
    record = quiet(conn, out)

    def refuses(message, name, content):
        before = (out / name).read_bytes()
        (out / name).write_bytes(content)
        with pytest.raises(SystemExit, match=message):
            q2.freeze(out)
        (out / name).write_bytes(before)
        assert not (out / q2.RECORD).exists()

    def edited(**over):
        return json.dumps(json.loads((out / q2.DRAFT).read_text()) | over).encode()
    refuses("does not belong", q2.MODELS, b"x")
    refuses("other Q1 models", q2.DRAFT, edited(q1_models_file_sha256="x"))
    refuses("other lagged", q2.DRAFT, edited(lagged_models_file_sha256="x"))
    refuses("another dataset", q2.DRAFT, edited(dataset_sha256="x"))
    refuses("changed since the draft: ranking.py", q2.DRAFT,
            edited(source_files_sha256=record["source_files_sha256"] | {"ranking.py": "x"}))
    shutil.copy(out / "features.sqlite", out / "kept.sqlite")
    with sqlite3.connect(out / "features.sqlite") as c:
        c.execute("UPDATE features SET edits_7d = edits_7d + 1 WHERE rev_id = (SELECT MIN(rev_id) FROM features)")
    c.close()
    with pytest.raises(SystemExit, match="features.sqlite changed"):
        q2.freeze(out)
    shutil.move(out / "kept.sqlite", out / "features.sqlite")
    refuses("is not the source Q1", f"{q1.SOURCE_DIR}/labels.py", b"# edited")
    monkeypatch.setattr(q1, "changed_since_freeze", lambda archive: ["evaluation.py"])
    with pytest.raises(SystemExit, match="changed since Q1 was frozen"):
        q2.freeze(out)
    monkeypatch.undo()
    monkeypatch.setattr(db, "verify", lambda path: config.DB_SHA256)
    (out / q2.SOURCE_DIR).mkdir()
    (out / q2.SOURCE_DIR / "stale.py").write_text("")
    q2.freeze(out)
    saved = json.loads((out / q2.RECORD).read_text())
    assert saved.pop("frozen_at") and saved == json.loads((out / q2.DRAFT).read_text())
    assert q1.file_hashes(out / q2.SOURCE_DIR) == saved["source_files_sha256"]


def test_later_modules_are_allowed_but_edits_are_not(tmp_path):
    then = q1.file_hashes()
    package = tmp_path / "package"
    shutil.copytree(Path(q2.__file__).parent, package, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    (package / "later_module.py").write_text("x = 1\n")
    (package / "audit.py").write_text("x = 1\n")
    assert q1.changed_files(then) == q1.changed_files(then, package) == []
    names = [n for n in then if n not in ("audit.py", "labels.py")]
    for name in names:
        (package / name).write_text("# edited\n")
    (package / "labels.py").unlink()
    assert set(q1.changed_files(then, package)) == {*names, "labels.py"}
    assert {"__main__.py", "config.py", "db.py", "evaluation.py", "q1.py", "q2.py", "features.py"} <= set(names)


def test_single_test_evaluation(world, monkeypatch):
    conn, out = freeze_all(world)
    log, real = [], labels.read_labels

    def read(c, w, part, **k):
        log.append((w, part, (out / q2.RANKING).exists(), (out / q2.SCORES).exists(), (out / q2.STARTED).exists()))
        return real(c, w, part, **k)
    monkeypatch.setattr(labels, "read_labels", read)
    given, real_evaluate = [], q2.evaluate
    monkeypatch.setattr(q2, "evaluate", lambda r, st, reason: given.append(reason) or real_evaluate(r, st, reason))
    q2.final_test(conn, out)
    for reason in given:            # the reasons reach the evaluation although no unknown edit is in these top k
        assert (reason == "revision_not_found").sum() == 4 and reason.notna().sum() == 4
    assert len(given) == 2
    # rankings and scores of both wikis are on disk before any test outcome is read
    assert log == [(w, "test", True, True, True) for w in config.WIKIS]
    models, saved = joblib.load(out / q2.MODELS), json.loads((out / q2.RESULT).read_text())
    ranking_file = json.loads((out / q2.RANKING).read_text())
    assert ranking_file["scores_file_sha256"] == db.sha256(out / q2.SCORES)
    assert ranking_file["features_file_sha256"] == db.sha256(out / "features_through_test.sqlite")
    assert saved["versions"] == q1.versions()
    with sqlite3.connect(out / q2.SCORES) as c:
        scores = pd.read_sql_query("SELECT * FROM edit_scores", c)
        info = {r[0]: r[1:] for r in c.execute("SELECT model_version, wiki, fitted_at, available_at, train_end_ts "
                                               "FROM models")}
    c.close()
    record = json.loads((out / q2.RECORD).read_text())
    prefix = db.sha256(out / q2.MODELS)[:12]
    assert set(info) == {f"q2-{w}-{m}-{prefix}" for w in config.WIKIS for m in models[w]}
    for version, (wiki, fitted, available, train_end) in info.items():
        assert version.startswith(f"q2-{wiki}-") and train_end == split.TRAIN.end < available < split.TEST.start < fitted
        assert available == record["wikis"][wiki]["labels"]["last_checked_at"]
    assert set(scores["model_version"]) == set(info)
    for wiki in config.WIKIS:
        frame = q2_design.load(out / "features_through_test.sqlite", wiki, "test")
        assert saved["wikis"][wiki]["edits"] == len(frame) == 160
        assert saved["wikis"][wiki]["labels"]["states"]["unknown"] == 4
        assert set(saved["wikis"][wiki]["test"]) == set(models[wiki])
        state = real(conn, wiki, "test", final_evaluation=True)
        reason = q2.outcomes(conn, wiki, "test", final_evaluation=True)[1].set_index("rev_id")["reason"]
        state = pd.Series({r["rev_id"]: r["state"] for r in state})
        for m in q2.METHODS:
            ranked = ranking.rank(wiki, frame["rev_id"], frame["event_ts"], models[wiki][m].score(frame))
            got = saved["wikis"][wiki]["test"][m]
            assert got["pr_auc"] == pytest.approx(ranking.pr_auc(ranked, state))
            assert got["precision"]["mean"] == pytest.approx(ranking.daily(ranked, state)["precision"].mean())
            assert ranking_file["top_sha256"][wiki][m] == q2.top_hash(ranked)
            assert sum(d["unknown"] for d in got["days"]) == sum(sum(d["unknown_reasons"].values()) for d in got["days"])
            assert got["days"] == ranking.daily(ranked, state, reason).to_dict("records")
            assert len(got["curve_precision"]) == 40 and got["curve_pr"]["recall"] and got["verdict"]
            mine = scores[scores["model_version"] == f"q2-{wiki}-{m}-{prefix}"].set_index("rev_id")
            assert mine["scored_at"].to_dict() == frame.set_index("rev_id")["t_r"].to_dict()
            assert np.allclose(mine["score"].reindex(ranked["rev_id"]), ranked["score"])
            assert mine["rank"].reindex(ranked["rev_id"]).tolist() == ranked["rank"].tolist()
        assert set(ranking_file["budget"][wiki].values()) == {2}
    with pytest.raises(SystemExit, match="already evaluated once"):
        q2.final_test(conn, out)
    (out / q2.RESULT).unlink()
    with pytest.raises(SystemExit, match="did not finish"):
        q2.final_test(conn, out)


def test_interrupted_test_evaluation_leaves_a_trace(world, monkeypatch):
    conn, out = freeze_all(world)
    monkeypatch.setattr(labels, "read_labels", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        q2.final_test(conn, out)
    monkeypatch.undo()
    with pytest.raises(SystemExit, match="did not finish"):
        q2.final_test(conn, out)


def test_nothing_of_the_test_days_is_scored_unless_everything_is_frozen(world, monkeypatch):
    conn, out, _ = world
    with pytest.raises(SystemExit, match="freeze Q2 first"):
        q2.final_test(conn, out)
    freeze_all(world)
    real = q2_design.load

    def load(table, wiki, part):
        assert part == "validation"
        return real(table, wiki, part)
    monkeypatch.setattr(q2_design, "load", load)
    monkeypatch.setattr(labels, "read_labels", lambda *a, **k: pytest.fail("labels read"))

    def refuses(message, name, content):
        before = (out / name).read_bytes()
        (out / name).unlink() if content is None else (out / name).write_bytes(content)
        with pytest.raises(SystemExit, match=message):
            q2.final_test(conn, out)
        (out / name).write_bytes(before)
        assert not (out / q2.STARTED).exists() and not (out / q2.SCORES).exists()
    record = json.loads((out / q2.RECORD).read_text())

    def edited(**over):
        return json.dumps(record | over).encode()
    refuses("does not belong", q2.MODELS, b"x")
    refuses("other Q1 models", q2.RECORD, edited(q1_models_file_sha256="x"))
    refuses("other lagged", q2.RECORD, edited(lagged_models_file_sha256="x"))
    refuses("another dataset", q2.RECORD, edited(dataset_sha256="x"))
    refuses("changed since Q2 was frozen: lagged.py", q2.RECORD,
            edited(source_files_sha256=record["source_files_sha256"] | {"lagged.py": "x"}))
    refuses("library versions differ", q2.RECORD, edited(versions=record["versions"] | {"sklearn": "0"}))
    refuses("not found", "features_through_test.sqlite", None)
    for wiki in config.WIKIS:
        wrong = json.loads(json.dumps(record["wikis"]))
        wrong[wiki]["validation_top_sha256"]["lof"] = "x"
        refuses(f"{wiki}: the frozen models", q2.RECORD, edited(wikis=wrong))


def alter(table, sql, *args):
    with sqlite3.connect(table) as c:
        assert c.execute(sql, args).rowcount != 0
    c.close()


@pytest.mark.parametrize("sql, message", [
    ("DELETE FROM features WHERE part = 'test' AND event_ts >= 1794873600", "differs from the database"),
    ("DELETE FROM features WHERE rev_id = (SELECT MAX(rev_id) FROM features WHERE part = 'test')", "differs from the database"),
    ("UPDATE features SET prior_tag_share = 1, edits_7d = 0 WHERE part = 'test'", "differs from the database"),
    ("UPDATE features SET win_late = win_late + 1 WHERE part = 'validation'", "training or validation rows"),
    ("UPDATE features SET edits_7d = edits_7d + 1 WHERE part = 'train'", "training or validation rows"),
    ("UPDATE build_info SET value = json_set(value, '$.\"features.py\"', 'x') WHERE key = 'source_files_sha256'", "other code"),
    ("DELETE FROM build_info WHERE key = 'source_files_sha256'", "other code"),
    ("UPDATE build_info SET value = json_set(value, '$.\"audit.py\"', 'x', '$.\"later_module.py\"', 'y') "
     "WHERE key = 'source_files_sha256'", None),
])
def test_test_features_must_be_complete_and_made_by_the_frozen_code(world, monkeypatch, sql, message):
    conn, out = freeze_all(world)
    monkeypatch.setattr(q2, "TEST_SAMPLE", 400)
    alter(out / "features_through_test.sqlite", sql)
    monkeypatch.setattr(labels, "read_labels", lambda *a, **k: 1 / 0)
    if message is None:
        with pytest.raises(ZeroDivisionError):          # every check passed
            q2.final_test(conn, out)
    else:
        with pytest.raises(SystemExit, match=message):
            q2.final_test(conn, out)
        assert not (out / q2.STARTED).exists() and not (out / q2.SCORES).exists()


def test_a_missing_label_row_does_not_burn_the_test(world, builder):
    conn, out = freeze_all(world)
    rev = builder.conn.execute("SELECT MAX(rev_id) FROM edits WHERE wiki = 'ruwiki' AND event_ts >= ?",
                               (split.TEST.start,)).fetchone()[0]
    for trigger in [r[0] for r in builder.conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")]:
        builder.conn.execute(f"DROP TRIGGER {trigger}")
    builder.conn.execute("DELETE FROM edit_labels WHERE wiki = 'ruwiki' AND rev_id = ?", (rev,))
    builder.conn.commit()
    with pytest.raises(SystemExit, match="1 test edits have no label row"):
        q2.final_test(db.open_readonly(builder.path), out)
    assert not (out / q2.STARTED).exists()


def test_a_second_attempt_must_give_the_same_rankings(world, monkeypatch):
    conn, out = freeze_all(world)
    monkeypatch.setattr(q2, "now", lambda: 1 / 0 if (out / q2.RANKING).exists() else "t")
    with pytest.raises(ZeroDivisionError):              # stopped after the rankings, before the start marker
        q2.final_test(conn, out)
    monkeypatch.undo()
    assert (out / q2.RANKING).exists() and not (out / q2.STARTED).exists()
    good = (out / q2.RANKING).read_text()
    other = json.loads(good)
    other["top_sha256"]["enwiki"]["lof"] = "x"
    (out / q2.RANKING).write_text(json.dumps(other))
    with pytest.raises(SystemExit, match="earlier attempt differs"):
        q2.final_test(conn, out)
    (out / q2.RANKING).write_text("{}")
    with pytest.raises(SystemExit, match="earlier attempt differs"):
        q2.final_test(conn, out)
    (out / q2.RANKING).write_text(good)
    q2.final_test(conn, out)
    assert (out / q2.RESULT).exists()


def test_verdict_gets_both_orders_of_equal_scores_and_the_bounds(monkeypatch):
    rev = np.arange(1, 161)
    ts = np.repeat([5.0, DAY + 5.0, 2 * DAY + 5.0, 3 * DAY + 5.0], 40)
    tied = ranking.rank("enwiki", rev, ts, np.zeros(160))
    best = ranking.rank("enwiki", rev, ts, -rev.astype(float))
    state = pd.Series(np.where(rev % 40 < 6, "tag_observed", "tag_not_observed"), index=rev)
    seen = []
    monkeypatch.setattr(ranking, "verdict", lambda *a: seen.append(a) or {"verdict": "x", "robust_to_unknown": True})
    out = q2.evaluate({"baseline": best, "iforest": tied}, state, pd.Series(None, index=rev, dtype=object))
    for name, args in zip(("baseline", "iforest"), seen, strict=True):
        assert args == (out[name]["precision"], out[name]["tie_averaged"], out[name]["unknown_bounds"],
                        out[name]["tie_unknown_bounds"])
    assert out["iforest"]["precision"] != out["iforest"]["tie_averaged"]


def test_comparison_can_be_limited_to_one_part(world, monkeypatch):
    conn, out, _ = world
    seen, real = [], features.as_of
    monkeypatch.setattr(features, "as_of", lambda c, w, r, m: seen.append((w, r)) or real(c, w, r, m))
    models = lagged.load(out)[0]
    table = out / "features.sqlite"
    with sqlite3.connect(table) as c:
        parts = {(w, r): p for w, r, p in c.execute("SELECT wiki, rev_id, part FROM features")}
    c.close()
    assert build.compare(conn, table, 30, models, sample_part="validation") == (30, [])
    assert {parts[x] for x in seen} == {"validation"}
    seen.clear()
    build.compare(conn, table, 60, models)
    assert {parts[x] for x in seen} == {"train", "validation"}


def test_outcomes_of_the_test_days_need_the_final_evaluation(world):
    with pytest.raises(labels.TestLabelsLocked):
        q2.outcomes(world[0], "enwiki", "test")


def test_draft_and_freeze_need_features_of_the_current_code(world):
    conn, out, _ = world
    quiet(conn, out)
    table = out / "features.sqlite"
    kept = table.read_bytes()
    for sql, ok in (
            ("UPDATE build_info SET value = json_set(value, '$.\"features.py\"', 'x') WHERE key = 'source_files_sha256'", False),
            ("DELETE FROM build_info WHERE key = 'source_files_sha256'", False),
            ("UPDATE build_info SET value = json_set(value, '$.\"audit.py\"', 'x') WHERE key = 'source_files_sha256'", True)):
        alter(table, sql)
        if not ok:
            with pytest.raises(SystemExit, match="built by other code; rebuild"):
                quiet(conn, out)
            with pytest.raises(SystemExit, match="built by other code than the draft"):
                q2.freeze(out)
            assert not (out / q2.RECORD).exists()
            table.write_bytes(kept)
    quiet(conn, out)
    q2.freeze(out)


def test_seeds_exclude_the_main_one_and_the_full_lof(world, monkeypatch):
    _, out, _ = world
    monkeypatch.setattr(q2, "ROBUST_SEEDS", (detectors.SEED, 1))
    chosen = {m: {"params": GRID[m][0]} for m in q2.METHODS}
    ks = {w: r["k"] for w, r in json.loads((out / lagged.RECORD_FILE).read_text())["wikis"].items()}
    for wiki, expected in (("enwiki", {"iforest_seed_1", "lof_seed_1"}), ("ruwiki", {"iforest_seed_1"})):
        assert set(q2.seed_models(wiki, ks[wiki], q2_design.load(out / "features.sqlite", wiki, "train"), chosen)) == expected


def test_declared_number_of_test_rows_is_recomputed(world, monkeypatch):
    conn, out = freeze_all(world)
    asked, real = [], build.compare
    monkeypatch.setattr(build, "compare", lambda *a, **k: asked.append((a[2], k)) or real(*a, **k))
    q2.ready_for_test(conn, out)
    assert q2.TEST_SAMPLE == 200 and asked == [(200, {"sample_part": "test"})]


def test_label_summary_counts_eligible_edits_only(world, builder):
    conn, _, _ = world
    rows = q2.outcomes(conn, "enwiki", "validation")[1]
    one = rows[rows["state"] == "unknown"]["rev_id"].iloc[:1]
    got = q2.label_summary(rows, [*one, *rows[rows["state"] == "tag_observed"]["rev_id"].iloc[:2]])
    assert got["states"] == {"tag_observed": 2, "unknown": 1} and got["unknown_reasons"] == {"revision_not_found": 1}


def test_command_line(world, monkeypatch, capsys):
    conn, out, common = world
    q2.main(common)
    q2.main(["--freeze", "--out", str(out)])
    assert (out / q2.RECORD).exists()
    called = []
    monkeypatch.setattr(db, "verify", lambda path: called.append("db"))
    with pytest.raises(SystemExit, match="can no longer be refitted"):
        q2.main(common)
    assert called == []                                 # refused before the database is touched
    monkeypatch.setattr(q2, "final_test", lambda c, o: called.append(("test", o)))
    q2.main(["--final-test", *common])
    assert called == ["db", ("test", out)]


def test_both_final_tests_run_on_one_freeze(world, monkeypatch):
    conn, out = freeze_all(world)
    monkeypatch.setattr(evaluation, "BOOTSTRAP", 20)
    with pytest.raises(SystemExit, match="are frozen"):
        lagged.fit(conn, out)
    with pytest.raises(SystemExit, match="Q2 is frozen"):
        q1.check_not_frozen(out, True)
    q1.final_test(conn, out)
    q2.final_test(conn, out)
    assert (out / "q1_test.json").exists() and (out / q2.RESULT).exists()
