"""The robustness report only collects stored results: every number must come from the result files, unchanged."""
from pathlib import Path

import pytest

from analysis import robustness

ROOT = Path(__file__).resolve().parents[2]


def ranked(mean, verdict="below", low=None, high=None, robust=True, diff_ci=(-0.2, -0.1), tie_ci=(-0.2, -0.05)):
    return {"precision": {"mean": mean, "diff_ci": list(diff_ci)}, "tie_averaged": {"diff_ci": list(tie_ci)},
            "low": {"mean": mean if low is None else low}, "high": {"mean": mean if high is None else high},
            "verdict": verdict, "robust_to_unknown": robust}


def test_seeds_report_every_seed_with_its_verdict_and_the_main_one_first():
    period = {"iforest": ranked(0.49, "no difference shown"), "iforest_seed_20261128": ranked(0.33),
              "iforest_seed_20261127": ranked(0.42), "lof": ranked(0.15)}
    s = robustness.seeds(period, "iforest")
    assert [r["seed"] for r in s["rows"]] == ["main", 20261127, 20261128]
    assert (s["min"], s["max"], s["same_verdict"], s["of"]) == (0.33, 0.49, 0, 2)  # the main seed is not counted
    assert robustness.seeds(period, "lof") is None                  # fitted on all rows: no other seed


def test_unknown_bounds_and_verdict_are_copied_unchanged():
    u = robustness.unknown({"iforest": ranked(0.13, low=0.11, high=0.26, robust=False)}, "iforest")
    assert u == {"low": 0.11, "precision": 0.13, "high": 0.26, "diff_ci": [-0.2, -0.1], "tie_diff_ci": [-0.2, -0.05],
                 "verdict": "below", "robust": False}


def test_variants_are_set_against_the_main_settings_and_the_baseline():
    q2 = {"validation": {"baseline": ranked(0.6), "iforest": {"precision": {"mean": 0.39, "diff": -0.21}}},
          "robustness": {"complete_history_only": [{"method": "iforest", "precision": 0.27, "diff": -0.33, "pr_auc": 0.1}]}}
    v = robustness.variants(q2)
    assert v["baseline"] == 0.6 and v["rows"] == [{"variant": "complete_history_only", "method": "iforest", "precision": 0.27,
                                                   "main": 0.39, "diff": -0.33, "main_diff": -0.21, "below_baseline": True,
                                                   "against": pytest.approx(0.6)}]


def test_unseen_verdicts_are_compared_per_method():
    test = {"test": {m: ranked(0.5, v) for m, v in (("baseline", "no difference shown"), ("iforest", "below"), ("lof", "below"))}}
    seen = {"unseen": {m: ranked(0.4, v) for m, v in (("baseline", "no difference shown"), ("iforest", "no difference shown"),
                                                       ("lof", "below"))}}
    assert [r["same"] for r in robustness.unseen(test, seen)] == [True, False, True]


def model(hour=None, **terms):
    """A joint model with one test per term, and the hour as one test of two terms (sine, cosine)."""
    tests = [{"characteristic": t, "odds": {t: {"or": o, "ci": list(ci)}}} for t, (o, ci) in terms.items()]
    if hour:
        tests.append({"characteristic": "hour", "odds": {t: {"or": o, "ci": list(ci)} for t, (o, ci) in hour.items()}})
    return {"edit_level": {"tests": tests}}


def test_q3_directions_use_only_clear_odds_ratios_and_count_flips_and_lost_intervals():
    main_hour = {"hour_sin": (0.9, (0.8, 0.95)), "hour_cos": (0.95, (0.87, 1.01))}
    wiki = {"main": model(a=(2.0, (1.5, 2.5)), b=(0.5, (0.4, 0.6)), c=(1.1, (0.9, 1.3)), hour=main_hour),
            "sensitivity": {
                "without_busiest_pages": model(a=(0.8, (0.6, 0.9)), b=(0.6, (0.5, 0.7)), c=(3, (2, 4)), hour=main_hour),
                "unknown_as_not_observed": model(a=(2.0, (1.5, 2.5)), b=(0.9, (0.7, 1.1)), c=(1.1, (0.9, 1.3)),
                                                 hour={"hour_sin": (0.95, (0.9, 1.01)), "hour_cos": (1.05, (1.02, 1.08))}),
                "first_edit_per_editor": model(a=(2.0, (1.5, 2.5)), c=(1.1, (0.9, 1.3)), hour=main_hour)}}
    out = robustness.q3_directions(wiki)
    pages = out["without_busiest_pages"]
    assert [r["term"] for r in pages["rows"]] == ["a", "b", "hour_sin"]   # c and hour_cos: their main interval holds 1
    assert (pages["kept"], pages["still_clear"], pages["of"]) == (2, 3, 3)  # a changes side of 1
    assert [x["term"] for x in pages["new"]] == ["c"]                       # c excludes 1 only here
    unk = out["unknown_as_not_observed"]
    assert (unk["kept"], unk["still_clear"]) == (3, 1)                      # b and hour_sin lose their interval
    assert [x["term"] for x in unk["new"]] == ["hour_cos"]                  # the other hour term of the same test gains one
    assert out["first_edit_per_editor"]["missing"] == ["b"]


def test_report_renders_a_wiki_without_seeds_and_names_lost_intervals():
    seeds = {"rows": [{"seed": "main", "precision": 0.4, "verdict": "below"}, {"seed": 1, "precision": 0.2, "verdict": "below"}],
             "min": 0.2, "max": 0.4, "same_verdict": 2, "of": 2}
    unk = {m: robustness.unknown({m: ranked(0.3)}, m) for m in ("baseline", "iforest", "lof")}
    q1 = {"unknown_share": 0.01, "rows": [{"grouping": "baseline", "eta2": 0.1, "ci": [0.09, 0.11], "eta2_unknown": 0.1,
                                           "ci_unknown": [0.09, 0.11], "beats": False, "beats_unknown": False}]}
    q3 = {name: {"rows": [{"term": "hour_sin", "main": 0.9, "or": 0.95, "ci": [0.9, 1.01], "kept": True, "still_clear": False}],
                 "kept": 1, "still_clear": 0, "of": 1, "new": [], "missing": []} for name in robustness.Q3_SENSITIVITIES}
    record = {"wikis": {"ruwiki": {"seeds": {"iforest": {"test": seeds}, "lof": {"test": None}}, "unknown": {"test": unk},
                                   "variants": {"baseline": 0.3, "rows": []}, "unseen": [], "q1_unknown": {"test": q1}, "q3": q3}}}
    text = robustness.markdown(record)
    assert "| lof | test | - | no other seed (fitted on all rows) |" in text and "| iforest | test | 40.0 | 20.0 | 20.0-40.0 | 2 of 2 |" in text
    assert "hour_sin 0.95 (0.90 to 1.01)" in text and text.count("## ruwiki") == 1


def test_a_term_missing_in_a_sensitivity_stops_the_report():
    q3 = {name: {"rows": [], "kept": 0, "still_clear": 0, "of": 0, "new": [], "missing": ["b"]}
          for name in robustness.Q3_SENSITIVITIES}
    record = {"wikis": {"enwiki": {"seeds": {}, "unknown": {}, "variants": {"baseline": 0.5, "rows": []}, "unseen": [],
                                   "q1_unknown": {}, "q3": q3}}}
    with pytest.raises(ValueError, match="missing"):
        robustness.markdown(record)


def test_q1_unknown_takes_each_grouping_from_both_readings():
    def groups(*values):
        return {g: {"eta2": v, "ci": [v - 0.01, v + 0.01], "beats_baseline": g == "ward"} for g, v in zip(robustness.GROUPINGS, values)}
    q = robustness.q1_unknown({"unknown_share": 0.02, "groups": groups(0.10, 0.03, 0.04, 0.02)},
                              {"groups": groups(0.09, 0.02, 0.05, 0.02)})
    assert q["unknown_share"] == 0.02 and [r["grouping"] for r in q["rows"]] == list(robustness.GROUPINGS)
    assert (q["rows"][0]["eta2"], q["rows"][0]["eta2_unknown"]) == (0.10, 0.09)
    assert (q["rows"][2]["beats"], q["rows"][2]["beats_unknown"], q["rows"][1]["beats"]) == (True, True, False)


def fake_results():
    """The six result files, reduced to what the report reads; different numbers per wiki and period."""
    def q2_period(base):
        p = {m: ranked(base + d) for m, d in (("baseline", 0.2), ("iforest", 0.1), ("lof", 0.0))}
        p["iforest_seed_20261127"] = ranked(base + 0.05)
        return p
    def q1_period(v):
        return {"unknown_share": v / 10, "groups": {g: {"eta2": v, "ci": [v, v], "beats_baseline": False} for g in robustness.GROUPINGS}}
    term = model(a=(2.0, (1.5, 2.5)))
    q3 = {"main": term, "sensitivity": {n: term for n in robustness.Q3_SENSITIVITIES}}
    wikis = {"enwiki": 0.3, "ruwiki": 0.1}
    return {"q1.json": {"wikis": {w: {"validation": q1_period(v), "unknown_as_not": q1_period(v + 1)} for w, v in wikis.items()}},
            "q1_test.json": {"wikis": {w: {"test": q1_period(v + 2), "unknown_as_not": q1_period(v + 3)} for w, v in wikis.items()}},
            "q2.json": {"wikis": {w: {"validation": {**q2_period(v), "iforest": {**ranked(v + 0.1), "precision": {
                "mean": v + 0.1, "diff": -0.1, "diff_ci": [-0.2, -0.1]}}}, "robustness": {}} for w, v in wikis.items()}},
            "q2_test.json": {"wikis": {w: {"test": q2_period(v + 0.01)} for w, v in wikis.items()}},
            "q2_unseen.json": {"wikis": {w: {"unseen": q2_period(v + 0.02)} for w, v in wikis.items()}},
            "q3.json": {"wikis": {w: q3 for w in wikis}}}


def test_build_reads_each_period_from_its_own_file_and_keeps_the_wikis_apart():
    r = robustness.build(fake_results())["wikis"]
    assert list(r) == ["enwiki", "ruwiki"]
    seeds = r["ruwiki"]["seeds"]["iforest"]
    assert [seeds[p]["rows"][0]["precision"] for p in ("validation", "test", "unseen")] == pytest.approx([0.2, 0.21, 0.22])
    assert r["enwiki"]["unknown"]["test"]["baseline"]["precision"] == pytest.approx(0.51)
    assert [r["ruwiki"]["q1_unknown"][p]["rows"][0]["eta2_unknown"] for p in ("validation", "test")] == [1.1, 3.1]
    assert r["enwiki"]["unseen"][1]["unseen_precision"] == pytest.approx(0.42)
    assert r["ruwiki"]["q3"]["without_busiest_pages"]["of"] == 1


@pytest.mark.skipif(not (ROOT / "data/analysis/q3.json").exists(), reason="needs the stored results")
def test_committed_page_equals_the_report_of_the_stored_results():
    results, _ = robustness.load(ROOT / "data/analysis")
    generated = robustness.markdown(robustness.build(results)).split("\n")
    page = (ROOT / "docs/robustness.md").read_text(encoding="utf-8").split("\n")
    assert page[page.index("## enwiki"):] == generated[generated.index("## enwiki"):]


@pytest.mark.skipif(not (ROOT / "data/analysis/q3.json").exists(), reason="needs the stored results")
def test_numbers_written_by_hand_on_the_page_equal_the_stored_results():
    results, _ = robustness.load(ROOT / "data/analysis")
    r = robustness.build(results)["wikis"]
    en, ru = r["enwiki"], r["ruwiki"]
    test_seeds = en["seeds"]["iforest"]["test"]
    assert (round(100 * test_seeds["min"], 1), round(100 * test_seeds["max"], 1), test_seeds["same_verdict"]) == (33.3, 49.2, 0)
    assert en["seeds"]["iforest"]["unseen"]["same_verdict"] == 2
    assert [round(100 * ru["unknown"][p]["iforest"]["high"], 1) for p in ("test", "validation", "unseen")] == [26.2, 28.3, 29.3]
    gaps = [-x["diff"] for w in (en, ru) for x in w["variants"]["rows"]]
    assert min(gaps) >= 0.15
    changes = [abs(x["eta2"] - x["eta2_unknown"]) for w in (en, ru) for q in w["q1_unknown"].values() for x in q["rows"]]
    assert round(max(changes), 3) == 0.009
    assert all(s["kept"] == s["of"] for w in (en, ru) for s in w["q3"].values())
    assert all(x["same"] for w in (en, ru) for x in w["unseen"])
