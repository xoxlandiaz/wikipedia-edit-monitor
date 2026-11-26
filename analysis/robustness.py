"""Robustness investigations of Q1-Q3, collected from the stored results.

Nothing is fitted, ranked or tested again here: every number is read from the result files written by `analysis.q1`,
`analysis.q2` and `analysis.q3` with their main results, and by `analysis.unseen` after the test was read (`q2_unseen.json`:
the unseen-day rows), whose SHA256 is recorded in the output. Each wiki is reported apart.

    python -m analysis.robustness            # writes data/analysis/robustness.json and robustness.md
"""
import argparse
import json
from pathlib import Path

from . import config, db

INPUTS = ("q1.json", "q1_test.json", "q2.json", "q2_test.json", "q2_unseen.json", "q3.json")
METHODS = ("iforest", "lof")
GROUPINGS = ("baseline", "kmeans", "ward", "gmm")
PERIODS = (("validation", "q2.json", "validation"), ("test", "q2_test.json", "test"), ("unseen", "q2_unseen.json", "unseen"))
VARIANTS = {"complete_history_only": "training rows with a complete 7-day history only",
            "without_prev_cluster": "without the editor's previous-day cluster",
            "without_backfilled_context": "without edits whose window context holds backfilled receipts"}
Q3_SENSITIVITIES = {"without_busiest_pages": "without the 1 % most-edited pages",
                    "unknown_as_not_observed": "`unknown` counted as not observed",
                    "first_edit_per_editor": "one edit per editor (the first definite one)"}


def load(folder):
    folder = Path(folder)
    return ({name: json.loads((folder / name).read_text(encoding="utf-8")) for name in INPUTS},
            {name: db.sha256(folder / name) for name in INPUTS})


def seeds(results, method):
    """Mean precision@100 of the main model and of every other seed in one period, with each seed's verdict."""
    main = results[method]
    others = sorted((int(k.rsplit("_", 1)[1]), v) for k, v in results.items() if k.startswith(method + "_seed_"))
    if not others:
        return None
    rows = [{"seed": "main", "precision": main["precision"]["mean"], "verdict": main["verdict"]}]
    rows += [{"seed": s, "precision": v["precision"]["mean"], "verdict": v["verdict"]} for s, v in others]
    values = [r["precision"] for r in rows]
    return {"rows": rows, "min": min(values), "max": max(values),
            "same_verdict": sum(r["verdict"] == main["verdict"] for r in rows[1:]), "of": len(rows) - 1}


def unknown(results, method):
    """The main model's precision with unknown outcomes left out, counted as not observed (low) and as tagged (high),
    its verdict against the baseline and whether that verdict survives the case least favourable to it."""
    r = results[method]
    return {"low": r["low"]["mean"], "precision": r["precision"]["mean"], "high": r["high"]["mean"],
            "diff_ci": r["precision"]["diff_ci"], "tie_diff_ci": r["tie_averaged"]["diff_ci"], "verdict": r["verdict"],
            "robust": r["robust_to_unknown"]}


def variants(q2_wiki):
    """Validation precision@100 of each training variant against the main settings and the baseline."""
    main = q2_wiki["validation"]
    rows = []
    for name, entries in q2_wiki["robustness"].items():
        for e in entries:
            m = main[e["method"]]["precision"]
            rows.append({"variant": name, "method": e["method"], "precision": e["precision"], "main": m["mean"],
                         "diff": e["diff"], "main_diff": m["diff"], "below_baseline": e["diff"] < 0,
                         "against": e["precision"] - e["diff"]})     # the baseline this variant was compared with
    return {"baseline": main["baseline"]["precision"]["mean"], "rows": rows}


def unseen(q2_test_wiki, q2_unseen_wiki):
    """Verdict of each method on the test days and on the unseen days 9-14 November (never pooled)."""
    return [{"method": m, "test": q2_test_wiki["test"][m]["verdict"], "test_precision": q2_test_wiki["test"][m]["precision"]["mean"],
             "unseen": q2_unseen_wiki["unseen"][m]["verdict"], "unseen_precision": q2_unseen_wiki["unseen"][m]["precision"]["mean"],
             "same": q2_test_wiki["test"][m]["verdict"] == q2_unseen_wiki["unseen"][m]["verdict"]}
            for m in ("baseline",) + METHODS]


def q1_unknown(main, sensitivity):
    """eta squared of each grouping with definite labels only and with `unknown` counted as not observed."""
    return {"unknown_share": main["unknown_share"], "rows": [
        {"grouping": g, "eta2": main["groups"][g]["eta2"], "ci": main["groups"][g]["ci"],
         "eta2_unknown": sensitivity["groups"][g]["eta2"], "ci_unknown": sensitivity["groups"][g]["ci"],
         "beats": main["groups"][g]["beats_baseline"], "beats_unknown": sensitivity["groups"][g]["beats_baseline"]}
        for g in GROUPINGS]}


def odds(edit_level):
    return {term: o for t in edit_level["tests"] for term, o in t.get("odds", {}).items()}


def excludes_one(o):
    return o["ci"][0] > 1 or o["ci"][1] < 1


def q3_directions(q3_wiki):
    """For every odds ratio of the joint model whose interval excludes 1, does each sensitivity keep its direction and
    its interval? Odds ratios whose interval excludes 1 only in the sensitivity are listed apart."""
    main = odds(q3_wiki["main"]["edit_level"])
    clear = {t: o for t, o in main.items() if excludes_one(o)}
    out = {}
    for name in Q3_SENSITIVITIES:
        sens = odds(q3_wiki["sensitivity"][name]["edit_level"])
        rows = [{"term": t, "main": o["or"], "or": sens[t]["or"], "ci": sens[t]["ci"],
                 "kept": (sens[t]["or"] > 1) == (o["or"] > 1), "still_clear": excludes_one(sens[t])}
                for t, o in clear.items() if t in sens]
        new = [{"term": t, "main": o["or"], "main_ci": o["ci"], "or": sens[t]["or"], "ci": sens[t]["ci"]}
               for t, o in main.items() if t not in clear and t in sens and excludes_one(sens[t])]
        out[name] = {"rows": rows, "kept": sum(r["kept"] for r in rows), "still_clear": sum(r["still_clear"] for r in rows),
                     "of": len(rows), "new": new, "missing": sorted(set(main) - set(sens))}
    return out


def build(results):
    q1, q1_test, q2, q2_test, q2_unseen, q3 = (results[n] for n in INPUTS)
    record = {"wikis": {}}
    for wiki in config.WIKIS:
        periods = {name: results[file]["wikis"][wiki][key] for name, file, key in PERIODS}
        record["wikis"][wiki] = {
            "seeds": {m: {p: seeds(r, m) for p, r in periods.items()} for m in METHODS},
            "unknown": {p: {m: unknown(r, m) for m in ("baseline",) + METHODS} for p, r in periods.items()},
            "variants": variants(q2["wikis"][wiki]),
            "unseen": unseen(q2_test["wikis"][wiki], q2_unseen["wikis"][wiki]),
            "q1_unknown": {"validation": q1_unknown(q1["wikis"][wiki]["validation"], q1["wikis"][wiki]["unknown_as_not"]),
                           "test": q1_unknown(q1_test["wikis"][wiki]["test"], q1_test["wikis"][wiki]["unknown_as_not"])},
            "q3": q3_directions(q3["wikis"][wiki])}
    return record


# --- report -----------------------------------------------------------------------------------------------------------

def pct(x):
    return f"{100 * x:.1f}"


def interval(ci, f="{:.3f}"):
    return f"{f.format(ci[0])} to {f.format(ci[1])}"


def markdown(record):
    out = ["# Robustness investigations", "",
           "Generated by `python -m analysis.robustness` from the stored results; nothing is fitted, ranked or tested "
           "again. Precision is the mean daily precision@100 in %. Each wiki apart. Outcome: tag observed at the first "
           "successful check between 48 and 54 hours; `unknown` is kept apart from not observed.", ""]
    for wiki, r in record["wikis"].items():
        out += [f"## {wiki}", ""]

        out += ["### R1. Random seed of Isolation Forest and LOF (Q2)", "",
                "| method | period | main seed | other seeds | range | other seeds with the main seed's verdict |",
                "|---|---|---|---|---|---|"]
        for m, by_period in r["seeds"].items():
            for p, s in by_period.items():
                if s is None:
                    out.append(f"| {m} | {p} | - | no other seed (fitted on all rows) | - | - |")
                    continue
                others = ", ".join(pct(x["precision"]) for x in s["rows"][1:])
                out.append(f"| {m} | {p} | {pct(s['rows'][0]['precision'])} | {others} | {pct(s['min'])}-{pct(s['max'])} | "
                           f"{s['same_verdict']} of {s['of']} |")

        out += ["", "### R2. Unknown outcomes inside the top 100 (Q2)", "",
                "Unknown left out (main), counted as not observed (low) and as tagged (high). A method is `above` or "
                "`below` the baseline only if both intervals of the difference exclude 0 (fixed order of equal scores, and "
                "equal scores averaged). \"Robust\": the verdict also holds when the unknown outcomes count against it.", "",
                "| period | method | low | main | high | minus baseline (95 %) | same, equal scores averaged | verdict | robust |",
                "|---|---|---|---|---|---|---|---|---|"]
        for p, by_method in r["unknown"].items():
            for m, u in by_method.items():
                diff = "-" if m == "baseline" else interval([100 * x for x in u["diff_ci"]], "{:+.1f}")
                tie = "-" if m == "baseline" else interval([100 * x for x in u["tie_diff_ci"]], "{:+.1f}")
                verdict = "-" if m == "baseline" else u["verdict"]
                robust = "-" if m == "baseline" else ("yes" if u["robust"] else "no")
                out.append(f"| {p} | {m} | {pct(u['low'])} | {pct(u['precision'])} | {pct(u['high'])} | {diff} | {tie} | {verdict} | {robust} |")

        v = r["variants"]
        out += ["", "### R3. Training variants (Q2, validation days, never used to choose)", "",
                f"Baseline on the validation days: {pct(v['baseline'])}. Each variant is compared with the baseline ranked "
                "on the same edits (column \"baseline\"): without backfilled context fewer edits are ranked.", "",
                "| variant | method | precision | main settings | baseline | minus baseline | main minus baseline |",
                "|---|---|---|---|---|---|---|"]
        for x in v["rows"]:
            out.append(f"| {VARIANTS[x['variant']]} | {x['method']} | {pct(x['precision'])} | {pct(x['main'])} | "
                       f"{pct(x['against'])} | {100 * x['diff']:+.1f} | {100 * x['main_diff']:+.1f} |")

        out += ["", "### R4. Unseen days 9-14 November against the test days 15-18 November (Q2)", "",
                "| method | test precision | test verdict | unseen precision | unseen verdict | same |", "|---|---|---|---|---|---|"]
        for x in r["unseen"]:
            same = "-" if x["method"] == "baseline" else ("yes" if x["same"] else "no")
            tv = "-" if x["method"] == "baseline" else x["test"]
            uv = "-" if x["method"] == "baseline" else x["unseen"]
            out.append(f"| {x['method']} | {pct(x['test_precision'])} | {tv} | {pct(x['unseen_precision'])} | {uv} | {same} |")

        out += ["", "### R5. Unknown labels counted as not observed (Q1, eta squared of the tag indicator)", "",
                "| period | unknown share | grouping | definite only (95 %) | unknown as not observed (95 %) | beats the baseline |",
                "|---|---|---|---|---|---|"]
        for p, q in r["q1_unknown"].items():
            for x in q["rows"]:
                beats = "-" if x["grouping"] == "baseline" else f"{'yes' if x['beats'] else 'no'} / {'yes' if x['beats_unknown'] else 'no'}"
                out.append(f"| {p} | {pct(q['unknown_share'])} % | {x['grouping']} | {x['eta2']:.3f} ({interval(x['ci'])}) | "
                           f"{x['eta2_unknown']:.3f} ({interval(x['ci_unknown'])}) | {beats} |")

        out += ["", "### R6. Sensitivities of the joint model (Q3, odds ratios whose interval excludes 1)", "",
                "| sensitivity | direction kept | interval still excludes 1 | no longer excludes 1 | changes over 25 % | "
                "excludes 1 only here |", "|---|---|---|---|---|---|"]
        for name, s in r["q3"].items():
            big = [f"{x['term']} {x['main']:.2f} to {x['or']:.2f}" for x in s["rows"]
                   if max(x["or"], x["main"]) / min(x["or"], x["main"]) > 1.25]
            lost = [f"{x['term']} {x['or']:.2f} ({interval(x['ci'], '{:.2f}')})" for x in s["rows"] if not x["still_clear"]]
            new = [f"{x['term']} {x['main']:.2f} to {x['or']:.2f} ({interval(x['ci'], '{:.2f}')})" for x in s["new"]]
            if s["missing"]:
                raise ValueError(f"{wiki} {name}: terms missing in the sensitivity: {s['missing']}")
            out.append(f"| {Q3_SENSITIVITIES[name]} | {s['kept']} of {s['of']} | {s['still_clear']} of {s['of']} | "
                       f"{', '.join(lost) or 'none'} | {', '.join(big) or 'none'} | {', '.join(new) or 'none'} |")
        out.append("")
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.robustness")
    parser.add_argument("--out", default=config.OUTPUT_DIR)
    args = parser.parse_args(argv)
    out = Path(args.out)
    results, hashes = load(out)
    record = {"inputs_sha256": hashes, "source_sha256": db.sha256(__file__), **build(results)}
    (out / "robustness.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    (out / "robustness.md").write_text(markdown(record), encoding="utf-8")
    print(out / "robustness.md")


if __name__ == "__main__":
    main()
