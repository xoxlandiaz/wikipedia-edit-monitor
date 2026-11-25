"""Q1 pipeline: python -m analysis.q1 --db PATH

1. choose settings per wiki and method without labels (training fits, validation reference set);
2. fit the chosen models on the training editor-days and freeze them;
3. compare them with the category baseline on the VALIDATION editor-days.

A frozen record is never replaced silently, and not at all once Q2 is frozen. The test days are evaluated
once with `--final-test`, from the frozen models and only when a Q2 record built on them exists. These
guards work per output folder and protect against accidents, not against intent.
"""
import argparse
import ast
import hashlib
import json
import platform
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import scipy
import sklearn

from . import clustering as cl
from . import config, db, editor_days, evaluation, labels, split

X = list(editor_days.FEATURES)
SOURCE_DIR = "q1_source"        # copy of the package as it was when Q1 was frozen
# code that decides the test result; must be unchanged since the freeze
FROZEN_CODE = ("clustering.py", "editor_days.py", "evaluation.py", "labels.py", "split.py")
NOT_FROZEN = ("audit.py",)      # cannot change a feature, a score or a result
FROZEN_FUNCTIONS = ("matrix", "outcome_frame", "evaluate")      # of this file, which also holds the guards


def matrix(days):
    return days[X].to_numpy(float)


def select(wiki, train, validation, jobs=-1, report=print):
    """Return (table of all settings, chosen rows, fitted models of the chosen settings)."""
    x, codes = matrix(train), pd.factorize(train["editor_id"])[0]
    reference = matrix(validation)[cl.reference_rows(len(validation))]
    wanted = cl.settings()
    t = time.time()
    sample = cl.WARD_SAMPLE.get(wiki)
    ari = cl.bootstrap_ari(x, codes, reference, wanted, sample, jobs=jobs)
    report(f"  bootstrap ARI: {time.time() - t:.0f} s")
    models, table = cl.fit_many(x, wanted, cl.SEED, sample), []
    for s in wanted:
        m = models[s]
        z, member = m.scaler.transform(reference), m.assign(reference)
        sizes = np.bincount(m.assign(x)) / len(x)
        table.append(dict(method=s[0], k=s[1], covariance=s[2], ari=ari[s][0], ari_p5=ari[s][1],
                          ari_p95=ari[s][2], silhouette=cl.silhouette(z, member),
                          smallest_share=float(sizes[sizes > 0].min()),
                          nonempty=int((sizes > 0).sum()), converged=m.model.converged))
    chosen = cl.choose(table)
    return table, chosen, {m: models[m, r["k"], r["covariance"]] for m, r in chosen.items()}


def outcome_frame(conn, wiki, part, edits, days, models, final_evaluation=False):
    """Edits of the part with tag indicator, baseline group and cluster of their editor-day."""
    days = days.copy()
    groups = {"baseline": pd.factorize(days["category"], sort=True)[0]}
    groups.update({name: m.assign(matrix(days)) for name, m in models.items()})
    for name, g in groups.items():
        days[f"g_{name}"] = g
    rows = labels.read_labels(conn, wiki, part, final_evaluation=final_evaluation)
    state = pd.DataFrame([(r["rev_id"], r["state"]) for r in rows], columns=["rev_id", "state"])
    frame = edits[["rev_id", "editor_id", "day"]].merge(
        days[["editor_id", "day"] + [f"g_{n}" for n in groups]], on=["editor_id", "day"], how="left",
        validate="many_to_one").merge(state, on="rev_id", how="left", validate="one_to_one")
    if frame.isna().any().any():
        raise AssertionError("every edit needs an editor-day group and a label row")
    return frame, list(groups)


def evaluate(frame, names, unknown_as_not_observed=False):
    used = frame if unknown_as_not_observed else frame[frame["state"] != "unknown"]
    y = (used["state"] == "tag_observed").to_numpy(float)
    codes = pd.factorize(used["editor_id"])[0]
    groups = {n: used[f"g_{n}"].to_numpy() for n in names}
    draws = evaluation.bootstrap_eta(groups, y, codes)
    out = {"edits": len(used), "tagged": int(y.sum()), "unknown_share": float(
        (frame["state"] == "unknown").mean()), "groups": {}}
    for n in names:
        diff = draws[n] - draws["baseline"]
        lo, hi = evaluation.interval(diff)
        out["groups"][n] = {
            "eta2": float(evaluation.eta_squared(groups[n], y)),
            "ci": evaluation.interval(draws[n]),
            "diff": float(evaluation.eta_squared(groups[n], y)
                          - evaluation.eta_squared(groups["baseline"], y)),
            "diff_ci": (lo, hi),
            "beats_baseline": bool(n != "baseline" and lo > 0),
            "nmi": evaluation.nmi(groups[n], y),
            "nmi_with_baseline": evaluation.nmi(groups[n], groups["baseline"]),
            "shares": [{"group": int(g), "edits": int((groups[n] == g).sum()),
                        "tag_pct": round(100 * float(y[groups[n] == g].mean()), 2)}
                       for g in np.unique(groups[n])],
        }
    return out


def profiles(train, models):
    out = {}
    for name, m in models.items():
        g = train.assign(cluster=m.assign(matrix(train)))
        p = g.groupby("cluster")[["edits"] + X].mean()
        p.insert(0, "share_of_days", g["cluster"].value_counts(normalize=True).sort_index())
        p["temporary"] = g.assign(t=g["category"] == "temporary").groupby("cluster")["t"].mean()
        out[name] = p
    return out


def markdown(results):
    lines = ["# Q1 on the validation days (test days not read)", ""]
    for wiki, r in results.items():
        lines += [f"## {wiki}", "", "### Settings (chosen without labels)", "",
                  "| method | k | cov | median ARI (5-95 %) | silhouette | smallest | chosen |",
                  "|---|---|---|---|---|---|---|"]
        picked = {(c["method"], c["k"], c["covariance"]) for c in r["chosen"].values()}
        for s in r["table"]:
            mark = "yes" if (s["method"], s["k"], s["covariance"]) in picked else ""
            lines.append(f"| {s['method']} | {s['k']} | {s['covariance'] or ''} | {s['ari']:.3f} "
                         f"({s['ari_p5']:.2f}-{s['ari_p95']:.2f}) | {s['silhouette']:.3f} | "
                         f"{s['smallest_share']:.4f} | {mark} |")
        for title, key in (("Validation, definite labels", "validation"),
                           ("Sensitivity: unknown counted as not observed", "unknown_as_not")):
            e = r[key]
            lines += ["", f"### {title}: {e['edits']:,} edits, {e['tagged']:,} tagged", "",
                      "| grouping | eta2 (95 % CI) | minus baseline (95 % CI) | NMI | NMI with baseline |",
                      "|---|---|---|---|---|"]
            for n, v in e["groups"].items():
                lines.append(f"| {n} | {v['eta2']:.4f} ({v['ci'][0]:.4f}-{v['ci'][1]:.4f}) | "
                             f"{v['diff']:+.4f} ({v['diff_ci'][0]:+.4f} to {v['diff_ci'][1]:+.4f}) | "
                             f"{v['nmi']:.4f} | {v['nmi_with_baseline']:.4f} |")
        for n, p in r["profiles"].items():
            lines += ["", f"### {n}: training profiles", "", "| " + " | ".join(
                ["cluster"] + list(p.columns)) + " |", "|---" * (len(p.columns) + 1) + "|"]
            shares = {s["group"]: s["tag_pct"] for s in r["validation"]["groups"][n]["shares"]}
            for i, row in p.iterrows():
                lines.append(f"| {i} | " + " | ".join(f"{v:.3f}" for v in row) + " |")
            lines.append("")
            lines.append("Validation tag share by cluster, %: " + ", ".join(
                f"{g}: {v}" for g, v in shares.items()))
        lines.append("")
    return "\n".join(lines)


def source_sha256(folder=Path(__file__).parent):
    """One hash of the package sources, because the code may be frozen before it is committed."""
    digest = hashlib.sha256()
    for path in sorted(Path(folder).glob("*.py")):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def file_hashes(folder=Path(__file__).parent):
    return {p.name: db.sha256(p) for p in sorted(Path(folder).glob("*.py"))}


def changed_files(then, package=Path(__file__).parent):
    """Files that differ from their hash in `then`; files added later are allowed."""
    current = file_hashes(package)
    return [f for f, h in then.items() if f not in NOT_FROZEN and current.get(f) != h]


def functions(path):
    """{name: code} of the top-level functions of a file, without comments and layout."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    return {n.name: ast.dump(n) for n in tree.body if isinstance(n, ast.FunctionDef)}


def changed_since_freeze(archive, package=Path(__file__).parent):
    then, now = file_hashes(archive), file_hashes(package)
    old, new = functions(Path(archive) / "q1.py"), functions(Path(package) / "q1.py")
    return ([f for f in FROZEN_CODE if then.get(f) != now.get(f)]
            + [f"q1.{f}" for f in FROZEN_FUNCTIONS if old.get(f) != new.get(f)])


def versions():
    return {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
            "scipy": scipy.__version__, "sklearn": sklearn.__version__}


def reference_assignments(models, validation):
    """Hash per model of its clusters on the reference set: independent of file format and last digits."""
    reference = matrix(validation)[cl.reference_rows(len(validation))]
    return {n: hashlib.sha256(m.assign(reference).astype(np.int8).tobytes()).hexdigest()
            for n, m in models.items()}


def inputs_complete_at(conn):
    """Receipt of the last training or validation edit: the models could not exist before it."""
    return conn.execute("SELECT MAX(received_ts) FROM edits WHERE event_ts < ?",
                        (split.VALIDATION.end,)).fetchone()[0]


def check_not_frozen(out, refreeze):
    if (out / "q1_test.json").exists() or (out / "q1_test_started.json").exists():
        raise SystemExit("the test days were already evaluated; Q1 can no longer be refitted")
    if (out / "q2.json").exists():
        raise SystemExit("Q2 is frozen on this Q1; Q1 can no longer be refitted")
    if (out / "q1.json").exists() and not refreeze:
        raise SystemExit("Q1 is frozen in q1.json; pass --refreeze to replace it")


def fit_and_freeze(conn, out, jobs):
    complete = inputs_complete_at(conn)
    if complete >= split.TEST.start:
        raise AssertionError("model inputs must be complete before the test period")
    results, frozen, assignments = {}, {}, {}
    for wiki in config.WIKIS:                       # separate strata
        print(wiki)
        train = editor_days.editor_days(editor_days.load_edits(conn, wiki, "train"))
        val_edits = editor_days.load_edits(conn, wiki, "validation")
        validation = editor_days.editor_days(val_edits)
        table, chosen, models = select(wiki, train, validation, jobs)
        frame, names = outcome_frame(conn, wiki, "validation", val_edits, validation, models)
        results[wiki] = {"table": table, "chosen": chosen, "profiles": profiles(train, models),
                         "train_days": len(train), "validation_days": len(validation),
                         "validation": evaluate(frame, names),
                         "unknown_as_not": evaluate(frame, names, unknown_as_not_observed=True)}
        frozen[wiki] = models
        assignments[wiki] = reference_assignments(models, validation)
        print("  chosen:", {m: (c["k"], c["covariance"], round(c["ari"], 3), round(c["silhouette"], 3))
                            for m, c in chosen.items()})
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / SOURCE_DIR, ignore_errors=True)
    shutil.copytree(Path(__file__).parent, out / SOURCE_DIR,
                    ignore=lambda _, names: [n for n in names if not n.endswith(".py")])
    joblib.dump(frozen, out / "q1_models.joblib")
    (out / "q1.md").write_text(markdown(results), encoding="utf-8")
    record = {
        "fitted_at": datetime.now(timezone.utc).isoformat(),
        # fitted retrospectively; in the replayed timeline the models can exist from here on
        "inputs_complete_at": datetime.fromtimestamp(complete, timezone.utc).isoformat(),
        "test_starts_at": datetime.fromtimestamp(split.TEST.start, timezone.utc).isoformat(),
        "dataset_sha256": config.DB_SHA256, "source_sha256": source_sha256(),
        "versions": versions(),
        "split": {p.name: [p.start, p.end] for p in split.PARTS.values()}, "features": X,
        "clustering": {"seed": cl.SEED, "ward_sample": cl.WARD_SAMPLE, "bootstrap_models": cl.BOOTSTRAP_MODELS,
                       "reference_sample": cl.REFERENCE_SAMPLE, "ari_target": cl.ARI_TARGET,
                       "kmeans_init": cl.KMEANS_INIT, "gmm_reg": cl.GMM_REG, "gmm_max_iter": cl.GMM_MAX_ITER},
        "evaluation": {"seed": evaluation.SEED, "draws": evaluation.BOOTSTRAP},
        "reference_assignments_sha256": assignments,
        "models_file_sha256": db.sha256(out / "q1_models.joblib"),
        "wikis": {w: {k: v for k, v in r.items() if k != "profiles"} for w, r in results.items()}}
    (out / "q1.json").write_text(json.dumps(record, indent=1, default=float), encoding="utf-8")
    print(out / "q1.md")


def frozen_for_test(conn, out):
    """The frozen models after every check that needs no test day."""
    for name in ("q1.json", "q2.json"):
        if not (out / name).exists():
            raise SystemExit(f"{name} is missing: the test days are read only after Q1 and Q2 are frozen")
    if (out / "q1_test.json").exists():
        raise SystemExit("the test days were already evaluated once")
    if (out / "q1_test_started.json").exists():
        raise SystemExit("an earlier evaluation read test labels and did not finish; see q1_test_started.json")
    record = json.loads((out / "q1.json").read_text(encoding="utf-8"))
    if db.sha256(out / "q1_models.joblib") != record["models_file_sha256"]:
        raise SystemExit("q1_models.joblib is not the frozen file")
    q2 = json.loads((out / "q2.json").read_text(encoding="utf-8"))
    if q2.get("q1_models_file_sha256") != record["models_file_sha256"]:
        raise SystemExit("q2.json was not frozen on these Q1 models")
    lagged = out / "lagged_models.joblib"
    if not lagged.exists() or q2.get("lagged_models_file_sha256") != db.sha256(lagged):
        raise SystemExit("q2.json was not frozen on these lagged-cluster models")
    changed = changed_files(q2.get("source_files_sha256", {"q2 sources": ""}))
    if changed:
        raise SystemExit("changed since Q2 was frozen: " + ", ".join(changed))
    if source_sha256(out / SOURCE_DIR) != record["source_sha256"]:
        raise SystemExit(f"{out / SOURCE_DIR} is not the source Q1 was frozen with")
    if record["dataset_sha256"] != config.DB_SHA256:
        raise SystemExit("Q1 was frozen on another dataset")
    changed = changed_since_freeze(out / SOURCE_DIR)
    if changed:
        raise SystemExit("changed since Q1 was frozen: " + ", ".join(changed))
    frozen = joblib.load(out / "q1_models.joblib")
    for wiki in config.WIKIS:
        validation = editor_days.editor_days(editor_days.load_edits(conn, wiki, "validation"))
        if reference_assignments(frozen[wiki], validation) != record["reference_assignments_sha256"][wiki]:
            raise SystemExit(f"{wiki}: the frozen models no longer give the recorded reference clusters")
    return frozen


def final_test(conn, out):
    """The single evaluation on the test days, from the frozen models."""
    frozen, results = frozen_for_test(conn, out), {}
    # a crash after this point still counts as a read of the test labels
    (out / "q1_test_started.json").write_text(json.dumps(
        {"started_at": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
    for wiki in config.WIKIS:
        edits = editor_days.load_edits(conn, wiki, "test")
        days = editor_days.editor_days(edits)
        frame, names = outcome_frame(conn, wiki, "test", edits, days, frozen[wiki], final_evaluation=True)
        results[wiki] = {"test": evaluate(frame, names),
                         "unknown_as_not": evaluate(frame, names, unknown_as_not_observed=True)}
    (out / "q1_test.json").write_text(json.dumps(
        {"evaluated_at": datetime.now(timezone.utc).isoformat(), "source_files_sha256": file_hashes(),
         "versions": versions(), "wikis": results}, indent=1, default=float), encoding="utf-8")
    print(out / "q1_test.json")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.q1")
    parser.add_argument("--db", help=f"assessed database (default: ${config.DB_ENV})")
    parser.add_argument("--out", default=config.OUTPUT_DIR)
    parser.add_argument("--jobs", type=int, default=-1)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--refreeze", action="store_true", help="replace the frozen Q1 record")
    action.add_argument("--final-test", action="store_true", help="evaluate the test days, once")
    args = parser.parse_args(argv)
    out = Path(args.out)
    if not args.final_test:
        check_not_frozen(out, args.refreeze)
    path = db.resolve_path(args.db)
    db.verify(path)
    conn = db.open_readonly(path)
    if args.final_test:
        final_test(conn, out)
    else:
        fit_and_freeze(conn, out, args.jobs)


if __name__ == "__main__":
    main()
