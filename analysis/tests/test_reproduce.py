"""The reproduction check: freeze anchors, pages, result rows, record comparison, and the Makefile's guards."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from analysis import reproduce

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = ROOT / "data/analysis"


def est(mean, lo, hi, diff=0.0, dlo=0.0, dhi=0.0):
    return {"mean": mean, "ci": [lo, hi], "diff": diff, "diff_ci": [dlo, dhi]}


def method(p, verdict="below", robust=True):
    return {"precision": p, "tie_averaged": {"mean": p["mean"]}, "pr_auc": 0.12345, "verdict": verdict,
            "robust_to_unknown": robust,
            "days": [{"day": 20772, "tagged": 44, "unknown": 1, "precision": 0.4444444, "base_rate": 0.0556765}]}


def q2_record(part="test"):
    r = {"baseline": method(est(0.5571, 0.4839, 0.6281)),
         "iforest": method(est(0.492, 0.409, 0.594, -0.0644, -0.1229, 0.0821), "no difference shown", False),
         "iforest_seed_1": method(est(0.4234, 0, 0)), "lof": method(est(0.149, 0.071, 0.219, -0.408, -0.524, -0.317))}
    return {"wikis": {"enwiki": {"edits": 1234, "labels": {"states": {"tag_observed": 34, "tag_not_observed": 1190,
                                                                      "unknown": 10}}, part: r}}}


def q2_chosen():
    return {"wikis": {"enwiki": {"chosen": {m: {"precision": p, "params": {}} for m, p in
                                            (("baseline", 0.612), ("iforest", 0.3904), ("lof", 0.19080))}}}}


def test_q2_rows_follow_the_page_format():
    rows = reproduce.test_rows(q2_record(), q2_chosen())
    assert rows[0] == "| enwiki | baseline | 0.557 (0.484-0.628) | - | 0.557 | 0.1235 | - | - | 0.612 |"
    assert rows[1] == ("| enwiki | iforest | 0.492 (0.409-0.594) | -0.064 (-0.123 to +0.082) | 0.492 | 0.1235 | "
                       "no difference shown | no | 0.390 |")
    assert rows[2].endswith("| below | yes | 0.191 |")
    assert rows[3] == "| enwiki | iforest | 0.492, 0.423 | no difference shown, below |"   # LOF has no seed: no row
    assert rows[4] == "| enwiki | 15 Nov | baseline | 44 | 1 | 0.444 | 0.0557 |" and len(rows) == 7


def test_unseen_rows_carry_the_test_columns_and_the_labels():
    rows = reproduce.unseen_rows(q2_record("unseen"), q2_record("test"))
    assert rows[0].endswith("| - | - | 0.557 | - |")
    assert rows[1].endswith("| no difference shown | no | 0.492, no difference shown | yes |")
    assert rows[-1] == "| enwiki | 1,234 | 34 | 1,190 | 10 |"


def test_q1_rows_follow_the_page_format():
    groups = {g: {"eta2": 0.1037, "ci": [0.094, 0.1147], "diff": -0.0781, "diff_ci": [-0.0899, -0.0679], "nmi": 0.1107}
              for g in reproduce.GROUPS}
    validation = {"wikis": {"ruwiki": {"validation": {"groups": {g: {"eta2": 0.1009} for g in reproduce.GROUPS}}}}}
    rows = reproduce.q1_rows({"wikis": {"ruwiki": {"test": {"groups": groups}}}}, validation)
    assert rows[0] == "| ruwiki | category (baseline) | 0.104 (0.094-0.115) | - | 0.111 | 0.101 |"
    assert rows[1] == "| ruwiki | kmeans | 0.104 (0.094-0.115) | -0.078 (-0.090 to -0.068) | 0.111 | 0.101 |"


def test_pages_must_end_with_the_generated_text(tmp_path):
    docs, out = tmp_path / "docs", tmp_path / "out"
    docs.mkdir(), out.mkdir()
    generated = "# Title\n\nGenerated.\n\n## enwiki\n\n| a | b |\n"
    for name, page in reproduce.PAGES.items():
        (out / name).write_text(generated)
        (docs / page).write_text("# Page\n\nHand-written.\n\n## enwiki\n\n| a | b |\n")
    assert set(reproduce.check_pages(out, docs).values()) == {None}
    (docs / "bots.md").write_text("# Page\n\n## enwiki\n\n| a | c |\n")
    (docs / "robustness.md").write_text("# Page\n\n## enwiki\n\n| a | b |\n\nAn old paragraph left after the tables.\n")
    (out / "q3.md").unlink()
    found = reproduce.check_pages(out, docs)
    assert found["bots.md"] == "docs/bots.md does not end with it" and found["q3.md"] == "not reproduced"
    assert found["robustness.md"] == "docs/robustness.md does not end with it" and found["explore.md"] is None


def test_rows_must_be_whole_lines_of_the_page(tmp_path):
    docs, out = tmp_path / "docs", tmp_path / "out"
    docs.mkdir(), out.mkdir()
    (out / "q2_test.json").write_text(json.dumps(q2_record()))
    (out / "q2.json").write_text(json.dumps(q2_chosen()))
    rows = reproduce.test_rows(q2_record(), q2_chosen())
    page = rows[1:] + [rows[0].replace("| 0.612 |", "| 0.612 | 0.999 |")]    # an extra column is not the same row
    (docs / "test_results.md").write_text("\n".join(page))
    (docs / "unseen_days_results.md").write_text("")
    found = reproduce.check_results(out, docs)
    assert found["Q2 test -> test_results.md"] == (7, [rows[0]])
    assert found["test_results.md: its rows rebuilt"] == (7, [page[-1]])
    assert found["Q1 test -> test_results.md"] == (0, ["q1_test.json, q1.json not reproduced"])
    assert found["unseen days -> unseen_days_results.md"] == (0, ["q2_unseen.json not reproduced"])


def freeze_page(docs, models, chosen):
    docs.mkdir(exist_ok=True)
    sources = {name: "h" for name in reproduce.FROZEN_SOURCES}
    lines = ["| Dataset SHA256 | `d` |", "| Content SHA256 of the train and validation features | `f` |",
             f"| SHA256 of the frozen source hashes (sorted JSON) | `{hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()}` |",
             f"| SHA256 `q2_models.joblib` | `{models}` |", "| Versions | {'python': '3'} |", "", chosen]
    (docs / "freeze_record.md").write_text("\n".join(lines) + "\n")
    return sources


def test_the_freeze_must_match_the_freeze_record(tmp_path):
    out, docs = tmp_path / "out", tmp_path / "docs"
    out.mkdir()
    (out / "q2_models.joblib").write_bytes(b"models")
    sources = freeze_page(docs, hashlib.sha256(b"models").hexdigest(), "* enwiki: baseline {'a': 1}; lof {'k': 20}")
    record = {"dataset_sha256": "d", "features_content_sha256": "f", "versions": {"python": "3"},
              "source_files_sha256": {**sources, "later.py": "x"},            # files added after the freeze are fine
              "wikis": {"enwiki": {"chosen": {"baseline": {"params": {"a": 1}}, "lof": {"params": {"k": 20}}}}}}
    (out / "q2.json").write_text(json.dumps(record))
    problems, notes = reproduce.check_freeze(out, docs, original=tmp_path / "none")
    assert problems == [] and notes[0] == "library versions as at the freeze" and notes[1].startswith("Q1: no original")
    record["wikis"]["enwiki"]["chosen"]["lof"]["params"]["k"] = 100
    record["source_files_sha256"]["q2.py"] = "changed"
    (out / "q2.json").write_text(json.dumps(record))
    (out / "q2_models.joblib").write_bytes(b"other models")
    problems, _ = reproduce.check_freeze(out, docs, original=tmp_path / "none")
    assert [p.split(":")[0] for p in problems] == ["sources", "models", "chosen"]
    freeze_page(docs, "m", "no chosen lines")                     # an anchor missing from the page fails too
    (docs / "freeze_record.md").write_text((docs / "freeze_record.md").read_text().replace("| Dataset SHA256 | `d` |\n", ""))
    problems, _ = reproduce.check_freeze(out, docs, original=tmp_path / "none")
    assert {"dataset", "chosen"} <= {p.split(":")[0] for p in problems}
    (out / "q2.json").write_text("{}")                             # a broken record fails, it does not crash
    assert len(reproduce.check_freeze(out, docs, original=tmp_path / "none")[0]) >= 5


def test_q1_is_compared_with_the_original_record_when_there_is_one(tmp_path):
    out, original = tmp_path / "out", tmp_path / "original"
    out.mkdir(), original.mkdir()
    record = {"wikis": {"enwiki": {"chosen": {"kmeans": {"method": "kmeans", "k": 6, "covariance": None, "ari": 0.99}}}},
              "reference_assignments_sha256": {"enwiki": {"kmeans": "a"}}}
    (original / "q1.json").write_text(json.dumps(record))
    record["wikis"]["enwiki"]["chosen"]["kmeans"]["ari"] = 0.98                # not a setting
    (out / "q1.json").write_text(json.dumps(record))
    assert reproduce.check_q1(out, original)[0] == []
    record["wikis"]["enwiki"]["chosen"]["kmeans"]["k"] = 7
    record["reference_assignments_sha256"]["enwiki"]["kmeans"] = "b"
    (out / "q1.json").write_text(json.dumps(record))
    problems, _ = reproduce.check_q1(out, original)
    assert len(problems) == 2 and problems[0].startswith("Q1 chosen settings")
    assert reproduce.check_q1(original, original)[0] == []            # the original is not compared with itself


def test_record_differences_skip_times_and_respect_the_tolerance():
    a = {"made_at": "x", "wikis": {"en": {"p": 0.1 + 0.2, "n": 3, "list": [1, 2], "only": 1}}, "versions": {"a": 1}}
    b = {"made_at": "y", "wikis": {"en": {"p": 0.3, "n": 4, "list": [1, 2, 3]}}, "versions": {"a": 2}}
    assert reproduce.differences(a, b) == ["/wikis/en/list: 2 items against 3", "/wikis/en/n: 3 against 4",
                                           "/wikis/en/only: only in reproduction"]
    assert reproduce.differences({"x": 1.0}, {"x": 1.0 + 1e-6}) == ["/x: 1.0 against 1.000001"]
    assert reproduce.differences({"x": float("nan")}, {"x": float("nan")}) == []
    assert reproduce.differences({"x": True}, {"x": 1}) == ["/x: True against 1"]


def test_only_the_q1_and_lagged_model_hashes_are_skipped():
    a, b = {"models_file_sha256": "a"}, {"models_file_sha256": "b"}
    assert reproduce.differences(a, b, record="q1.json") == reproduce.differences(a, b, record="lagged.json") == []
    assert reproduce.differences(a, b, record="q2.json") == ["/models_file_sha256: 'a' against 'b'"]


def test_reference_comparison_covers_records_in_either_folder(tmp_path):
    out, ref = tmp_path / "out", tmp_path / "ref"
    out.mkdir(), ref.mkdir()
    (out / "a.json").write_text('{"v": 1}')
    (ref / "a.json").write_text('{"v": 2}')
    (out / "b.json").write_text('{"v": 1}')
    (ref / "c.json").write_text('{"v": 1}')
    (out / "history.json").write_text("{}")                     # application files are checked elsewhere
    (ref / "supervised_past.json").write_text('{"v": 1}')      # made once after the reproduction, not reproduced
    assert reproduce.check_reference(out, ref) == {"a.json": ["/v: 1 against 2"], "b.json": ["only in the reproduction"],
                                                   "c.json": ["only in the reference"]}


def test_missing_outputs_are_failures(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    figures = len(reproduce.docs_figures())
    # every figure in docs/figures is reproduced except the named ones, which are not drawn by the reproduction
    from analysis import figures as report_figures
    drawn = {p.name for p in (ROOT / "docs/figures").glob("*.png")}
    assert drawn - set(reproduce.NOT_REPRODUCED) == set(report_figures.FIGURES)
    assert len(reproduce.check_expected(out)) == len(reproduce.RECORDS) + len(reproduce.PAGES) + len(reproduce.APP_FILES) + figures
    _, ok = reproduce.report(out)
    assert not ok


def test_main_refuses_a_missing_folder_and_never_writes_to_the_original(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="is not a folder"):
        reproduce.main(["--out", str(tmp_path / "missing")])
    original = tmp_path / "analysis"
    original.mkdir()
    monkeypatch.setattr(reproduce, "ORIGINAL", original)
    with pytest.raises(SystemExit) as done:
        reproduce.main(["--out", str(original)])
    assert done.value.code == 1 and list(original.iterdir()) == []
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(SystemExit):
        reproduce.main(["--out", str(out)])
    assert "## Records against" in (out / "reproduce_check.md").read_text()     # the original is the default reference
    with pytest.raises(SystemExit, match="is the folder being checked"):
        reproduce.main(["--out", str(out), "--reference", str(out)])


@pytest.mark.skipif(not (ORIGINAL / "q2_test.json").exists(), reason="needs the stored results")
def test_the_committed_pages_and_freeze_record_agree_with_the_stored_results():
    assert reproduce.check_freeze(ORIGINAL)[0] == []
    assert set(reproduce.check_pages(ORIGINAL).values()) == {None}
    assert all(not missing and built for built, missing in reproduce.check_results(ORIGINAL).values())


def make(*args):
    return subprocess.run(["make", "-s", *args, "PY=false"], cwd=ROOT, capture_output=True, text=True)


@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
@pytest.mark.parametrize("target", ["reproduce", "rebuild"])
def test_make_refuses_a_folder_that_is_not_empty(tmp_path, target):
    db, out = tmp_path / "db.sqlite", tmp_path / "out"
    db.write_text("")
    out.mkdir()
    (out / "q2.json").write_text("{}")
    done = make(target, f"DB={db}", f"OUT={out}")
    assert done.returncode != 0 and "is not empty" in done.stdout and list(out.iterdir()) == [out / "q2.json"]
    (tmp_path / "file").write_text("")
    assert "is not a folder" in make(target, f"DB={db}", f"OUT={tmp_path / 'file'}").stdout


def test_the_live_bundle_and_history_must_match_the_committed_ones(tmp_path, monkeypatch):
    root, out = tmp_path / "root", tmp_path / "out"
    (root / "app/model_files").mkdir(parents=True), (root / "app/history_files").mkdir(parents=True), out.mkdir()
    info = {"status": "frozen", "train_end_ts": 1.0, "q2_models_file_sha256": "q", "chosen": {"enwiki": {}},
            "built_at": "now"}
    (root / "app/model_files/live_models.json").write_text(json.dumps({**info, "built_at": "then"}))
    (root / "app/model_files/live_models.joblib").write_bytes(b"a")
    (root / "app/history_files/history.json").write_text('{"days": [1, 2]}')
    (out / "live_models.json").write_text(json.dumps(info))
    (out / "live_models.joblib").write_bytes(b"b")
    (out / "history.json").write_text('{"days": [1, 2]}')
    monkeypatch.setattr(reproduce, "ROOT", root)
    problems, notes = reproduce.check_app(out)
    assert problems == [] and notes[0].startswith("live_models.joblib: other bytes")
    (out / "live_models.json").write_text(json.dumps({**info, "chosen": {"enwiki": {"lof": 1}}}))
    (out / "history.json").write_text('{"days": [1, 3]}')
    assert reproduce.check_app(out)[0] == ["live_models.json chosen: {'enwiki': {'lof': 1}} against {'enwiki': {}}",
                                           "history.json/days[1]: 3 against 2"]


def test_page_rows_the_records_do_not_give_are_failures(tmp_path):
    """A record that lost a wiki, a day or a seed must not pass just because its remaining rows are on the page."""
    docs, out = tmp_path / "docs", tmp_path / "out"
    docs.mkdir(), out.mkdir()
    full = q2_record()
    page = reproduce.test_rows(full, q2_chosen()) + ["", "| wiki | method | part | new pages | of them unknown | places |",
                                                     "| enwiki | iforest | test | 29 | 2 | 400 |"]   # not rebuilt
    (docs / "test_results.md").write_text("\n".join(page))
    (docs / "unseen_days_results.md").write_text("")
    (out / "q2.json").write_text(json.dumps(q2_chosen()))
    (out / "q2_test.json").write_text(json.dumps(full))
    assert reproduce.check_results(out, docs)["test_results.md: its rows rebuilt"] == (7, [])
    del full["wikis"]["enwiki"]["test"]["lof"]["days"][0]
    del full["wikis"]["enwiki"]["test"]["iforest_seed_1"]
    (out / "q2_test.json").write_text(json.dumps(full))
    found = reproduce.check_results(out, docs)
    assert found["Q2 test -> test_results.md"][1] == [] and len(found["test_results.md: its rows rebuilt"][1]) == 2


def test_data_rows_skip_the_new_pages_table_and_text_lines():
    page = "\n".join(["enwiki is the English Wikipedia", "", "| wiki | day | method |", "|---|---|---|",
                      "| enwiki | 15 Nov | lof |", "", "| wiki | method | part | new pages | of them unknown | places |",
                      "|---|---|---|---|---|---|", "| enwiki | lof | test | 21 | 2 | 400 |", "",
                      "| wiki | method | other |", "| ruwiki | lof | test |"])
    assert reproduce.data_rows(page) == ["| enwiki | 15 Nov | lof |", "| ruwiki | lof | test |"]


def test_unreadable_records_fail_without_a_traceback(tmp_path):
    out, original = tmp_path / "out", tmp_path / "original"
    out.mkdir(), original.mkdir()
    (out / "q2.json").write_text("not json")
    assert reproduce.check_freeze(out)[0][0].startswith("q2.json cannot be read")
    (out / "q2.json").write_text("[]")
    assert reproduce.check_freeze(out)[0] == ["q2.json is not a record"]
    (original / "q1.json").write_text('{"wikis": {"enwiki": {"chosen": {"kmeans": {"k": 6}}}}}')
    (out / "q1.json").write_text('{"wikis": {"enwiki": {"chosen": {"kmeans": {"k": 6}}}}}')
    assert reproduce.check_q1(out, original)[0][0].startswith("q1.json cannot be read")
    assert reproduce.check_q1(original, original) == ([], "Q1: this folder is the original, not compared with itself")
