"""Check a reproduction (`make reproduce`) against the committed results.

1. Before the test outcomes are read (`--check-freeze`, run by the Makefile between the freeze and the final test): the
   reproduced Q2 record must match `docs/freeze_record.md` - dataset, the content of the train and validation
   features, the frozen source files, the Q2 model file and the Q2 chosen settings. Otherwise the test would be read
   for models that were never frozen. The Q1 model file is not byte-stable (K-means centres differ by about 1e-15), so
   Q1 is anchored only where the original `data/analysis/q1.json` exists (chosen settings and assignment hashes);
   elsewhere it is checked after its test, by its result rows.
2. Every expected output exists.
3. The generated pages: `docs/exploration.md`, `docs/q3_results.md`, `docs/robustness.md` and `docs/bots.md` end with the
   reproduced `explore.md`, `q3.md`, `robustness.md` and `bots.md` from their first wiki heading on, byte for byte.
4. The result tables of the hand-written pages `docs/test_results.md` and `docs/unseen_days_results.md` (main
   results, seeds, days, labels) are rebuilt from the reproduced records; every rebuilt row must be a whole line there,
   and every data row of these pages must be rebuilt (apart from the table of new pages).
5. The live model bundle must record the same Q2 model file and settings, and `history.json` the same values.
6. With `--reference` (earlier outputs, data/analysis on the machine that made them; the default when it exists): every
   JSON record is compared value by value, apart from times, library versions and the hashes listed in `SKIP_KEYS`
   and `SKIP_PATHS`.

Figure bytes and the live bundle's bytes are reported only: a PNG can change with a font or library build, and the
bundle embeds the K-means centres, which differ by about 1e-15 between runs.

    python -m analysis.reproduce --out data/reproduce [--reference data/analysis] [--check-freeze]
"""
import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
ORIGINAL = ROOT / "data" / "analysis"
PAGES = {"explore.md": "exploration.md", "q3.md": "q3_results.md", "robustness.md": "robustness.md",
         "bots.md": "bots.md"}
RECORDS = ("bots.json", "explore.json", "lagged.json", "q1.json", "q1_test.json", "q1_test_started.json", "q2.json",
           "q2_draft.json", "q2_test.json", "q2_test_ranking.json", "q2_test_started.json", "q2_unseen.json",
           "q2_unseen_ranking.json", "q2_unseen_started.json", "q3.json", "robustness.json")
APP_FILES = ("live_models.joblib", "live_models.json", "history.json")
WIKIS = ("enwiki", "ruwiki")
METHODS = ("baseline", "iforest", "lof")
DETECTORS = ("iforest", "lof")
GROUPS = ("baseline", "kmeans", "ward", "gmm")
# The analysis files whose hashes the freeze recorded (`analysis/` at commit fcc3493); later files are not part of it.
FROZEN_SOURCES = ("__init__.py", "__main__.py", "audit.py", "build.py", "clustering.py", "config.py", "db.py",
                  "detectors.py", "editor_days.py", "evaluation.py", "features.py", "labels.py", "lagged.py", "q1.py",
                  "q2.py", "q2_design.py", "ranking.py", "split.py")
# Keys that record when or with what a step ran, not what it found:
# - times and library versions (versions are checked against the freeze record instead);
# - hashes of source files, which change with every later commit (the frozen ones are checked by --check-freeze);
# - hashes of the Q1 and lagged model files, and of files that embed them or other hashes (features, scores, the
#   inputs of robustness), because the K-means centres differ by about 1e-15 between runs. Every value computed from
#   them is compared: assignments, features (by content hash), rankings (by hash of the top edits), all results.
# The Q2 model file is deterministic, so its hash (`models_file_sha256` of q2*.json) is compared.
SKIP_KEYS = {"made_at", "fitted_at", "drafted_at", "frozen_at", "evaluated_at", "ranked_at", "started_at", "built_at",
             "versions", "source_files_sha256", "source_sha256", "unseen_source_sha256", "q1_source_sha256",
             "q1_models_file_sha256", "lagged_models_file_sha256", "scores_file_sha256", "features_file_sha256",
             "file_sha256", "inputs_sha256", "queries_sha256"}
SKIP_PATHS = {("q1.json", "/models_file_sha256"), ("lagged.json", "/models_file_sha256")}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def chosen_lines(q2_record):
    return [f"* {w}: " + "; ".join(f"{m} {c['params']}" for m, c in q2_record["wikis"][w]["chosen"].items())
            for w in q2_record["wikis"]]


def freeze_anchors(docs=DOCS):
    """The values of `docs/freeze_record.md` that the reproduction must match before the test."""
    text = (docs / "freeze_record.md").read_text(encoding="utf-8")

    def row(label):
        found = re.search(r"^\| " + re.escape(label) + r" \| `?([^`|]+)`? \|$", text, re.M)
        return found.group(1).strip() if found else None

    return {"dataset": row("Dataset SHA256"), "features": row("Content SHA256 of the train and validation features"),
            "sources": row("SHA256 of the frozen source hashes (sorted JSON)"),
            "models": row("SHA256 `q2_models.joblib`"), "versions": row("Versions"),
            "chosen": [line for line in text.splitlines() if re.match(r"^\* \w+wiki: baseline ", line)]}


def check_freeze(out, docs=DOCS, original=None):
    """(problems, notes) of the reproduced freeze against the committed freeze record."""
    path = out / "q2.json"
    if not path.exists():
        return ["q2.json not reproduced: run the freeze first"], []
    anchors = freeze_anchors(docs)
    try:
        record = load(path)
    except ValueError as e:
        return [f"q2.json cannot be read: {e!r}"], []
    if not isinstance(record, dict):
        return ["q2.json is not a record"], []
    sources = record.get("source_files_sha256") or {}
    missing = [name for name in FROZEN_SOURCES if name not in sources]
    frozen = {name: sources[name] for name in FROZEN_SOURCES if name in sources}
    try:
        chosen = chosen_lines(record)
    except (KeyError, TypeError, AttributeError):
        chosen = None
    made = {"dataset": record.get("dataset_sha256"), "features": record.get("features_content_sha256"),
            "sources": hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest(),
            "models": sha256(out / "q2_models.joblib") if (out / "q2_models.joblib").exists() else None,
            "chosen": chosen}
    problems = [f"{key}: {made[key]!r} against {anchors[key]!r} in docs/freeze_record.md"
                for key in ("dataset", "features", "sources", "models", "chosen")
                if not anchors[key] or made[key] != anchors[key]]
    problems += [f"frozen source file {name} has no hash in q2.json" for name in missing]
    versions = str(record.get("versions"))
    notes = ["library versions " + ("as at the freeze" if versions == anchors["versions"] else
                                    f"differ from the freeze: {versions} against {anchors['versions']}")]
    q1_problems, q1_note = check_q1(out, original)
    return problems + q1_problems, notes + [q1_note]


def q1_choice(record):
    return {w: {g: (c["method"], c["k"], c["covariance"]) for g, c in v["chosen"].items()}
            for w, v in record["wikis"].items()}, record.get("reference_assignments_sha256")


def check_q1(out, original=None):
    """(problems, note) of the reproduced Q1 fit against the original record, when there is one."""
    original = ORIGINAL if original is None else original
    reference, made = original / "q1.json", out / "q1.json"
    if not reference.exists():
        return [], "Q1: no original q1.json here, so Q1 is checked after its test by its result rows"
    if reference.resolve() == made.resolve():
        return [], "Q1: this folder is the original, not compared with itself"
    if not made.exists():
        return ["q1.json not reproduced"], "Q1: compared with the original q1.json"
    try:
        (a, a_hash), (b, b_hash) = q1_choice(load(made)), q1_choice(load(reference))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return [f"q1.json cannot be read as a Q1 record: {e!r}"], "Q1: compared with the original q1.json"
    problems = ([f"Q1 chosen settings: {a} against {b}"] if a != b else []) + (
        ["Q1 reference assignments differ or are missing"] if a_hash != b_hash or not a_hash else [])
    return problems, "Q1: chosen settings and assignments compared with the original q1.json"


def page_tail(text):
    lines = text.rstrip("\n").split("\n")
    first = next((i for i, line in enumerate(lines) if line.startswith("## ")), None)
    return None if first is None else lines[first:]


def check_pages(out, docs=DOCS):
    """Generated page name -> problem or None."""
    found = {}
    for generated, page in PAGES.items():
        path = out / generated
        if not path.exists():
            found[generated] = "not reproduced"
            continue
        tail = page_tail(path.read_text(encoding="utf-8"))
        lines = (docs / page).read_text(encoding="utf-8").rstrip("\n").split("\n")
        found[generated] = None if tail and lines[-len(tail):] == tail else f"docs/{page} does not end with it"
    return found


def num(x, digits=3, sign=False):
    return f"{x:+.{digits}f}" if sign and x > 0 else f"{x:.{digits}f}"


def day_text(day):
    return datetime.fromtimestamp(day * 86400, timezone.utc).strftime("%d %b")


def level(mean, ci):
    """`0.557 (0.484-0.628)`."""
    return f"{num(mean)} ({num(ci[0])}-{num(ci[1])})"


def difference(diff, ci):
    """`-0.064 (-0.123 to -0.001)`."""
    return f"{num(diff, sign=True)} ({num(ci[0], sign=True)} to {num(ci[1], sign=True)})"


def q2_rows(result, part, extra):
    """Rows of a Q2 result page; `extra(wiki, method)` gives the last columns of the main table."""
    rows = []
    for wiki, w in result["wikis"].items():
        r = w[part]
        for m in METHODS:
            p, base = r[m]["precision"], m == "baseline"
            rows.append(f"| {wiki} | {m} | {level(p['mean'], p['ci'])} | "
                        f"{'-' if base else difference(p['diff'], p['diff_ci'])} | {num(r[m]['tie_averaged']['mean'])} | "
                        f"{r[m]['pr_auc']:.4f} | {'-' if base else r[m]['verdict']} | "
                        f"{'-' if base else ('yes' if r[m]['robust_to_unknown'] else 'no')} | {extra(wiki, m)} |")
        for m in DETECTORS:
            seeds = [m] + sorted(k for k in r if k.startswith(m + "_seed_"))
            if len(seeds) == 1:                     # fitted on all training edits, no seed (Russian LOF)
                continue
            rows.append(f"| {wiki} | {m} | {', '.join(num(r[s]['precision']['mean']) for s in seeds)} | "
                        f"{', '.join(r[s]['verdict'] for s in seeds)} |")
        for m in METHODS:
            for d in r[m]["days"]:
                rows.append(f"| {wiki} | {day_text(d['day'])} | {m} | {d['tagged']} | {d['unknown']} | "
                            f"{num(d['precision'])} | {d['base_rate']:.4f} |")
    return rows


def test_rows(test, q2):
    return q2_rows(test, "test", lambda w, m: num(q2["wikis"][w]["chosen"][m]["precision"]))


def unseen_rows(unseen, test):
    def extra(w, m):
        t = test["wikis"][w]["test"][m]
        if m == "baseline":
            return f"{num(t['precision']['mean'])} | -"
        same = "yes" if t["verdict"] == unseen["wikis"][w]["unseen"][m]["verdict"] else "no"
        return f"{num(t['precision']['mean'])}, {t['verdict']} | {same}"

    rows = q2_rows(unseen, "unseen", extra)
    for wiki, w in unseen["wikis"].items():
        s = w["labels"]["states"]
        rows.append(f"| {wiki} | {w['edits']:,} | {s.get('tag_observed', 0):,} | {s.get('tag_not_observed', 0):,} | "
                    f"{s.get('unknown', 0):,} |")
    return rows


def q1_rows(test, q1):
    rows = []
    for wiki, w in test["wikis"].items():
        for g in GROUPS:
            e = w["test"]["groups"][g]
            name = "category (baseline)" if g == "baseline" else g
            diff = "-" if g == "baseline" else difference(e["diff"], e["diff_ci"])
            rows.append(f"| {wiki} | {name} | {level(e['eta2'], e['ci'])} | {diff} | {num(e['nmi'])} | "
                        f"{num(q1['wikis'][wiki]['validation']['groups'][g]['eta2'])} |")
    return rows


def check_results(out, docs=DOCS):
    """Check -> (rows rebuilt from the reproduced records, those that are not a whole line of the page)."""
    checks = (("Q2 test -> test_results.md", "test_results.md", ("q2_test.json", "q2.json"), test_rows),
              ("Q1 test -> test_results.md", "test_results.md", ("q1_test.json", "q1.json"), q1_rows),
              ("unseen days -> unseen_days_results.md", "unseen_days_results.md", ("q2_unseen.json", "q2_test.json"),
               unseen_rows))
    found, rebuilt = {}, {}
    for name, page, records, rows in checks:
        absent = [r for r in records if not (out / r).exists()]
        if absent:
            found[name] = (0, [f"{', '.join(absent)} not reproduced"])
            continue
        lines = set((docs / page).read_text(encoding="utf-8").splitlines())
        built = rows(*(load(out / r) for r in records))
        rebuilt.setdefault(page, set()).update(built)
        found[name] = (len(built), [r for r in built if r not in lines] + ([] if built else ["no rows"]))
    for page in sorted({c[1] for c in checks}):
        data = data_rows((docs / page).read_text(encoding="utf-8"))
        found[f"{page}: its rows rebuilt"] = (len(data), [line for line in data if line not in rebuilt.get(page, ())])
    return found


def data_rows(text):
    """Rows of the result tables of a page, apart from the table of new pages (`| wiki | method | part | new pages |`)."""
    rows, skipped = [], False
    for line in text.splitlines():
        if not line.startswith("|"):
            skipped = False                         # a table ends at the first line that is not a row
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[:4] == ["wiki", "method", "part", "new pages"]:
            skipped = True
        elif cells[0] in WIKIS and not skipped:
            rows.append(line)
    return rows


# Figures in docs/figures that the reproduction does not draw: issue #25, from the supervised tests, which ran once
# after the reproduced results (python -m analysis.supervised_figure)
NOT_REPRODUCED = ("supervised_daily.png",)


def docs_figures(docs=DOCS):
    return [p for p in sorted((docs / "figures").glob("*.png")) if p.name not in NOT_REPRODUCED]


def check_expected(out, docs=DOCS):
    """Expected outputs that the reproduction lacks."""
    names = list(RECORDS) + list(PAGES) + list(APP_FILES)
    names += [f"figures/{p.name}" for p in docs_figures(docs)]
    return [name for name in names if not (out / name).exists()]


def differences(a, b, path="", tol=1e-9, record=""):
    """Paths where two JSON values differ (`SKIP_KEYS` skipped; floats to a relative tolerance)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k in SKIP_KEYS or (record, f"{path}/{k}") in SKIP_PATHS:
                continue
            if k not in a or k not in b:
                out.append(f"{path}/{k}: only in {'reproduction' if k in a else 'reference'}")
            else:
                out += differences(a[k], b[k], f"{path}/{k}", tol, record)
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: {len(a)} items against {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{path}[{i}]", tol, record)]
    if isinstance(a, bool) or isinstance(b, bool):
        return [] if type(a) is type(b) and a == b else [f"{path}: {a!r} against {b!r}"]
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and (
                math.isclose(a, b, rel_tol=tol, abs_tol=1e-12) or (math.isnan(a) and math.isnan(b))):
            return []
        return [f"{path}: {a!r} against {b!r}"]
    return [] if a == b else [f"{path}: {a!r} against {b!r}"]


# Records in data/analysis that the reproduction does not make: issue #25, the supervised models and their tests,
# made once after the reproduced results (analysis.supervised)
NOT_REPRODUCED_RECORDS = "supervised"


def check_reference(out, reference):
    """Record name -> differing paths, for every analysis record in either folder (the application files are
    compared with the committed ones by `check_app`; the supervised records are not reproduced)."""
    found = {}
    names = {p.name for p in out.glob("*.json")} | {p.name for p in reference.glob("*.json")}
    names = {n for n in names if not n.startswith(NOT_REPRODUCED_RECORDS)}
    for name in sorted(names - {n for n in APP_FILES if n.endswith(".json")}):
        made, ref = out / name, reference / name
        if not made.exists() or not ref.exists():
            found[name] = [f"only in the {'reproduction' if made.exists() else 'reference'}"]
        else:
            found[name] = differences(load(made), load(ref), record=name)
    return found


def check_app(out):
    """(problems, notes) of the live bundle and the history against the committed files."""
    problems, notes = [], []
    for name in ("app/model_files/live_models.json", "app/model_files/live_models.joblib", "app/history_files/history.json"):
        if not (ROOT / name).exists():
            problems.append(f"{name} is not in the repository")
    made, committed = out / "live_models.json", ROOT / "app/model_files/live_models.json"
    if made.exists() and committed.exists():
        a, b = load(made), load(committed)
        problems += [f"live_models.json {k}: {a.get(k)!r} against {b.get(k)!r}"
                     for k in ("status", "train_end_ts", "q2_models_file_sha256", "chosen") if a.get(k) != b.get(k)]
        same = (out / "live_models.joblib").exists() and (ROOT / "app/model_files/live_models.joblib").exists() and \
            sha256(out / "live_models.joblib") == sha256(ROOT / "app/model_files/live_models.joblib")
        notes.append("live_models.joblib: " + ("same bytes" if same else "other bytes (the K-means centres of the "
                                                                          "lagged clusters; the Q2 models are the same file)"))
    made, committed = out / "history.json", ROOT / "app/history_files/history.json"
    if made.exists() and committed.exists():
        problems += [f"history.json{d}" for d in differences(load(made), load(committed))]
    return problems, notes


def check_figures(out, docs=DOCS):
    found = {}
    for p in docs_figures(docs):
        made = out / "figures" / p.name
        found[p.name] = "not reproduced" if not made.exists() else (
            "same bytes" if sha256(made) == sha256(p) else "other bytes")
    return found


def section(lines, title, problems, fine):
    lines += ["", f"## {title}", ""]
    lines += [f"- FAILED: {p}" for p in problems[:20]] or [f"- {fine}"]
    if len(problems) > 20:
        lines.append(f"- ... {len(problems) - 20} more")
    return not problems


def report(out, reference=None):
    """Markdown report and whether the reproduction agrees."""
    lines, ok = [f"# Reproduction check of {out}"], True
    problems, notes = check_freeze(out)
    ok &= section(lines, "Freeze against docs/freeze_record.md", problems, "Q2 dataset, features, frozen sources, "
                                                                          "model file and chosen settings as frozen")
    lines += [f"- {n}" for n in notes]
    missing = check_expected(out)
    ok &= section(lines, "Expected outputs", [f"{m} not reproduced" for m in missing], "all present")
    pages = check_pages(out)
    ok &= section(lines, "Generated pages", [f"{n}: {p}" for n, p in pages.items() if p],
                  f"all {len(pages)} equal to the end of their docs page")
    lines += ["", "## Result tables of the hand-written pages", ""]
    for name, (built, rows_missing) in check_results(out).items():
        ok &= not rows_missing
        lines.append(f"- {name}: " + (f"all {built} rows found" if not rows_missing else
                                      f"FAILED, {len(rows_missing)} of {built} rows not found: " + "; ".join(rows_missing[:3])))
    problems, notes = check_app(out)
    ok &= section(lines, "Live application files", problems, "bundle records the same Q2 models and settings; history "
                                                              "has the same values")
    lines += [f"- {n}" for n in notes]
    if reference is not None:
        lines += ["", f"## Records against {reference}", ""]
        for name, diff in check_reference(out, reference).items():
            ok &= not diff
            lines.append(f"- {name}: " + ("same values" if not diff else f"FAILED, {len(diff)} differences: "
                                          + "; ".join(diff[:3])))
    figures = check_figures(out)
    same = sum(state == "same bytes" for state in figures.values())
    lines += ["", "## Figures (bytes reported, not failed)", "", f"- {same} of {len(figures)} byte-identical to docs/figures"]
    lines += [f"- {name}: {state}" for name, state in figures.items() if state != "same bytes"]
    lines += ["", "Result: " + ("the reproduction agrees with the committed results." if ok else "DIFFERENCES FOUND."), ""]
    return "\n".join(lines), ok


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.reproduce")
    parser.add_argument("--out", type=Path, default=Path("data/reproduce"), help="folder of the reproduction")
    parser.add_argument("--reference", type=Path, help="folder of earlier outputs to compare record by record "
                                                       "(default: data/analysis when it exists and is not --out)")
    parser.add_argument("--check-freeze", action="store_true", help="only compare the freeze with "
                                                                    "docs/freeze_record.md (before the final test)")
    args = parser.parse_args(argv)
    out = args.out
    if not out.is_dir():
        raise SystemExit(f"{out} is not a folder of a reproduction")
    original = ORIGINAL.is_dir() and out.resolve() == ORIGINAL.resolve()
    if args.reference is not None and args.reference.resolve() == out.resolve():
        raise SystemExit("--reference is the folder being checked")
    if args.check_freeze:
        problems, notes = check_freeze(out)
        print("\n".join([f"FAILED: {p}" for p in problems] + notes))
        if problems:
            raise SystemExit("the reproduced freeze differs from docs/freeze_record.md: the test is not read")
        print("freeze as recorded in docs/freeze_record.md")
        return
    reference = args.reference
    if reference is None and ORIGINAL.is_dir() and not original:
        reference = ORIGINAL
    text, ok = report(out, reference)
    if not original:                        # the original outputs are never written to
        (out / "reproduce_check.md").write_text(text, encoding="utf-8")
    print(text)
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
