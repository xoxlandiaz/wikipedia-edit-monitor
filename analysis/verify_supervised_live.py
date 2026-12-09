"""Quick check of the main supervised test (issue #25) from committed files: python -m analysis.verify_supervised_live

The test itself ran once (`python -m analysis.supervised --live`, about five hours of feature building) and is not run
again. This check takes minutes and builds no feature or score. It restores the committed scores and the committed
copy of the live database (`snapshot/live/`), then:

1. checks both files against the SHA256 recorded with the rankings;
2. scores the stored features again with the frozen supervised models, whose SHA256 the freeze record
   (`docs/supervised_freeze_record.md`, committed on 1 December, before the test days) names, and compares the
   logistic and boosting scores;
3. rebuilds every method's daily ranking from the stored ranks, checks that the ranks follow the scores, that k is the
   budget and that every method ranks the same edits, and checks the recorded hashes of the top lists;
4. evaluates these rankings against the outcomes in the copy with the code of the test (`supervised.live_outcomes`,
   `q2.evaluate`, `q2.label_summary`, `supervised.stored_agreement`, `supervised.downtime`) and compares every
   number with the committed result and with the results file published before this data was committed
   (`app/history_files/supervised.json`).

What it cannot show: the ranking record and the scores file were first committed with this data, so the time order
"rankings before outcomes" rests on the test's own refusal rules, not on git. What ties the result to earlier commits:
the frozen models (point 2), the copy's SHA256 (in `docs/supervised_results.md` before this data), the published
results file (point 4), and the scores the live application stored at receipt inside the copy, which equal the
replayed baseline, Isolation Forest and LOF scores (`stored_scores` of the result).

It exits with an error at the first difference.
"""
import argparse
import importlib.util
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import joblib
import pandas as pd

from . import db, q2, ranking, supervised

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "snapshot" / "live"
WORK = ROOT / "data" / "live_check"
PUBLISHED = ROOT / "app" / "history_files" / "supervised.json"
COPY, SCORES, MODELS = "live.sqlite", "supervised_live_scores.sqlite", "supervised_models.joblib"
FREEZE_RECORD = ROOT / "docs" / "supervised_freeze_record.md"
UNUSED_HERE = {"app/scoring.py", "app/config.py"}   # feature rule: changed after the freeze (47765ef), not used below


class Mismatch(SystemExit):
    pass


def _restore_module():
    spec = importlib.util.spec_from_file_location("snapshot_restore", ROOT / "snapshot" / "restore.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def restored(source, work, name):
    """The file restored from its committed parts; an existing file is reused only if its hash is the listed one."""
    restore = _restore_module()
    path = work / name
    if path.exists() and db.sha256(path) != restore.expected(source / "SHA256SUMS", name):
        raise Mismatch(f"{path} is not the committed {name}; remove it and run again")
    return path if path.exists() else restore.restore(source, path, name)


def stored_rankings(path):
    """{wiki: {method: frame(rev_id, day, score, rank, k)}} in the order the test ranked them."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
        frame = pd.read_sql("SELECT wiki, method, rev_id, day, score, rank, k FROM scores ORDER BY wiki, method, day, rank",
                            conn)
    out = {}
    for (wiki, method), r in frame.groupby(["wiki", "method"], sort=False):
        r = r[["rev_id", "day", "score", "rank", "k"]].reset_index(drop=True)
        for day, d in r.groupby("day"):
            if (d["score"].isna().any() or list(d["rank"]) != list(range(1, len(d) + 1))
                    or (d["score"].diff().dropna() > 0).any()):
                raise Mismatch(f"{wiki} {method} {day}: the ranks do not follow the scores")
            if set(d["k"]) != {ranking.budget(len(d))}:
                raise Mismatch(f"{wiki} {method} {day}: k is not the budget of {len(d)} edits")
        out.setdefault(wiki, {})[method] = r
    for wiki, methods in out.items():
        edits = {m: sorted(map(tuple, r[["day", "rev_id"]].to_numpy().tolist())) for m, r in methods.items()}
        if any(e != edits["baseline"] for e in edits.values()):
            raise Mismatch(f"{wiki}: the methods do not rank the same edits")
    return out


def frozen_scores(source, scores_path):
    """Logistic regression and gradient boosting scored again from the stored features with the frozen models."""
    path = source / MODELS
    if f"`{db.sha256(path)}`" not in FREEZE_RECORD.read_text(encoding="utf-8"):
        raise Mismatch(f"{MODELS} is not the file named in {FREEZE_RECORD.name}")
    models = joblib.load(path)                          # a pickle runs code: loaded only after the hash check
    out = {}
    with closing(sqlite3.connect(f"file:{scores_path}?mode=ro", uri=True)) as conn:
        for wiki in models:
            frame = pd.read_sql("SELECT * FROM features WHERE wiki = ?", conn, params=(wiki,))
            for method in supervised.METHODS:
                out[wiki, method] = pd.Series(models[wiki][method].score(frame), index=frame["rev_id"])
    return out


def published(wikis, path, evaluated_at):
    """The live part of the results file published before this data, rebuilt from the evaluation."""
    from app import supervised_results as sr
    raw = json.loads(path.read_text(encoding="utf-8"))["periods"]["live"]
    if raw["evaluated_at"] != evaluated_at:
        raise Mismatch(f"{path.name} was published for another run of the test")
    raw = raw["wikis"]
    mine = {w: {"edits": r["edits"],
                "days": [sr._day(d, {m: r["test"][m]["days"][i] for m in sr.METHODS})
                         for i, d in enumerate(r["test"]["baseline"]["days"])],
                "summary": {m: sr._summary(r["test"][m]) for m in sr.METHODS}} for w, r in wikis.items()}
    return mine, raw


def canonical(value):
    return json.dumps(json.loads(json.dumps(value, default=float)), sort_keys=True)


def check(source=SOURCE, work=WORK, report=print):
    record = json.loads((source / "supervised_live_ranking.json").read_text(encoding="utf-8"))
    result = json.loads((source / "supervised_live.json").read_text(encoding="utf-8"))
    work.mkdir(parents=True, exist_ok=True)
    scores, copy = restored(source, work, SCORES), restored(source, work, COPY)
    if db.sha256(scores) != record["scores_file_sha256"]:
        raise Mismatch("the scores file is not the one recorded with the rankings")
    if not db.sha256(copy) == record["copy_sha256"] == result["copy_sha256"]:
        raise Mismatch("the copy of the live database is not the one the test read")
    if record["days"] != result["days"] or record["collection_meta"] != result["collection_meta"]:
        raise Mismatch("the ranking record and the result name other days or another database")
    changed = set(supervised.changed_sources(record["sources_sha256"]))
    if changed - UNUSED_HERE:
        raise Mismatch(f"code of the evaluation changed since the test: {sorted(changed - UNUSED_HERE)}")
    report(f"files: scores and copy match the recorded hashes; evaluation code as at the test")
    ranked = stored_rankings(scores)
    for (wiki, method), again in frozen_scores(source, scores).items():
        stored = ranked[wiki][method].set_index("rev_id")["score"]
        if len(again) != len(stored) or not ((again[stored.index] - stored).abs() <= 1e-12).all():
            raise Mismatch(f"{wiki} {method}: the stored scores are not those of the frozen models")
    report("scores: logistic regression and gradient boosting equal the frozen models' scores of the stored features")
    tops = {w: {m: q2.top_hash(r) for m, r in methods.items()} for w, methods in ranked.items()}
    if tops != record["top_sha256"]:
        raise Mismatch("the top lists differ from those recorded before any outcome was read")
    report(f"rankings: {sum(map(len, tops.values()))} top-list hashes equal the recorded ones")
    days, wikis = record["days"], {}
    if set(ranked) != set(result["wikis"]):
        raise Mismatch("the stored rankings and the result cover other wikis")
    with closing(db.open_readonly(copy)) as conn:
        for wiki, methods in ranked.items():
            state, rows = supervised.live_outcomes(conn, wiki, days)
            rev_ids = methods["baseline"]["rev_id"]
            wikis[wiki] = {"edits": len(rev_ids), "labels": q2.label_summary(rows, rev_ids),
                           "test": q2.evaluate(methods, state, rows.set_index("rev_id")["reason"]),
                           "stored_scores": supervised.stored_agreement(conn, wiki, methods)}
        downtime = supervised.downtime(conn, days)
    for name, mine, theirs in (("downtime", downtime, result["downtime_s"]),
                               *((wiki, wikis[wiki], result["wikis"][wiki]) for wiki in result["wikis"]),
                               ("published results file", *published(wikis, PUBLISHED, result["evaluated_at"]))):
        if canonical(mine) != canonical(theirs):
            raise Mismatch(f"{name}: the evaluation differs from the committed result")
    for wiki, w in wikis.items():
        verdicts = ", ".join(f"{m} {v['verdict']}" for m, v in w["test"].items() if m != "baseline")
        report(f"{wiki}: {w['edits']:,} edits, every number equals the committed result ({verdicts})")
    return wikis


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.verify_supervised_live", description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--work", type=Path, default=WORK, help="where the two files are restored (git-ignored)")
    args = parser.parse_args(argv)
    check(args.source, args.work)
    print("the main supervised test is reproduced from its stored rankings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
