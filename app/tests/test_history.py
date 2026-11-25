"""Historical days: the file is made only from recorded rankings and outcomes, and the page shows exactly that."""
import json
import re

import joblib
import pytest

from analysis import config as analysis_config
from analysis import db as analysis_db
from analysis import q2, q2_design, ranking, unseen
from analysis.tests.conftest import builder  # noqa: F401 (fixture)
from analysis.tests.test_q2_pipeline import world  # noqa: F401 (fixture)
from analysis.tests.test_unseen import gap_days, ready  # noqa: F401 (fixtures)
from app import charts, config, history, web
from app import __main__ as cli
from app.signs import SIGNS
from wikimon.tests.conftest import START


@pytest.fixture
def made(ready, tmp_path):                                                      # noqa: F811
    conn, out = ready
    unseen.run(conn, out)
    return conn, out, history.build(conn, out, tmp_path / "site" / "history.json")


@pytest.fixture
def past(made):
    return history.load(made[2])


@pytest.fixture
def site(live, models, past):
    return web.create_app(models, live.path, clock=lambda: START + 300, past=past).test_client()


def test_file_holds_the_daily_top_lists_and_their_outcomes(made, past):
    conn, out, _ = made
    assert past.days == list(range(20766, 20776))
    assert [past.period[d] for d in past.days] == ["unseen"] * 6 + ["test"] * 4
    models = joblib.load(out / q2.MODELS)
    frame = q2_design.load(out / "features_through_test.sqlite", "ruwiki", "test")
    state = q2.outcomes(conn, "ruwiki", "test", final_evaluation=True)[0]
    for m in q2.METHODS:
        ranked = ranking.rank("ruwiki", frame["rev_id"], frame["event_ts"], models["ruwiki"][m].score(frame))
        for day in range(20772, 20776):
            top = ranked[(ranked["day"] == day) & (ranked["rank"] <= ranked["k"])]
            shown = past.top("ruwiki", day, m)
            assert [r["rev_id"] for r in shown] == top["rev_id"].tolist()
            assert [r["state"] for r in shown] == [state[r] for r in top["rev_id"]]
            own = past.by["ruwiki", day]["methods"][m]
            assert own["tagged"] == sum(r["state"] == "tag_observed" for r in shown)
            assert own["unknown"] == sum(r["state"] == "unknown" for r in shown)
    result = json.loads((out / unseen.RESULT).read_text())
    s = past.summary["unseen"]["wikis"]["enwiki"]["methods"]["iforest"]
    assert s["precision"]["mean"] == result["wikis"]["enwiki"]["unseen"]["iforest"]["precision"]["mean"]
    assert s["verdict"] == result["wikis"]["enwiki"]["unseen"]["iforest"]["verdict"]


def test_signs_add_up_to_the_baseline_score(past):
    for wiki in config.WIKIS:
        for day in past.days:
            assert all(r["signs"].count("1") == r["score"] for r in past.top(wiki, day, "baseline"))


def test_file_has_no_editor_and_no_title_of_an_unknown_edit(made, past):
    text = made[2].read_text()
    assert "editor_id" not in text and not re.search(r'"v\d"', text)
    rows = [e for found in past.raw["edits"].values() for e in found.values()]
    assert {e["title"] is None for e in rows if e["state"] == 2} == {True}
    assert all(e["title"] for e in rows if e["state"] != 2)
    assert all(set(e) == {"old", "title", "new", "category", "delta", "at", "signs", "state"} for e in rows)


def test_building_refuses_other_rankings_or_outcomes_than_recorded(made, tmp_path):
    conn, out, _ = made
    for name, change, message in (
            (unseen.RANKING, lambda d: d["top_sha256"]["enwiki"].update(lof="x"), "rankings differ"),
            (q2.RESULT, lambda d: d["wikis"]["ruwiki"]["test"]["iforest"]["days"][1].update(tagged=99), "outcomes differ")):
        before = (out / name).read_text()
        data = json.loads(before)
        change(data)
        (out / name).write_text(json.dumps(data))
        with pytest.raises(history.HistoryError, match=message):
            history.build(conn, out, tmp_path / "other.json")
        (out / name).write_text(before)
    assert not (tmp_path / "other.json").exists()


def test_page_opens_on_the_day_fixed_in_the_protocol(site, past):
    page = site.get("/results")
    assert page.status_code == 200
    d = past.by["enwiki", 20766]
    assert f"first {d['k']}, 9 Nov 2026" in page.text and "/static/style.css" in page.text
    first = site.get("/api/history").json
    assert (first["wiki"], first["method"], first["day"], first["part"]) == ("enwiki", "baseline", "2026-11-09", "unseen")
    assert page.text.count('class="hit baseline"') == d["methods"]["baseline"]["tagged"]
    for text in ("between 48 and 54 hours", "decided after the test was read", "The two parts are not combined"):
        assert text in page.text


@pytest.mark.parametrize("method", config.METHODS)
def test_every_day_and_method_has_a_page_with_its_own_numbers(site, past, method):
    for wiki in config.WIKIS:
        for day in past.days:
            page = site.get("/results", query_string={"wiki": wiki, "method": method, "day": charts.iso(day)})
            own = past.by[wiki, day]["methods"][method]
            assert page.status_code == 200 and f"<b>{own['tagged']}</b>" in page.text
            assert page.text.count('data-tip="') >= past.by[wiki, day]["k"]
            assert page.text.count("? unknown") >= own["unknown"]


def test_invalid_choices_are_refused(site):
    for bad in ({"wiki": "dewiki"}, {"method": "x"}, {"day": "2026-11-08"}, {"day": "<b>"}):
        assert site.get("/results", query_string=bad).status_code == 400
        assert site.get("/api/history", query_string=bad).status_code == 400


def test_titles_are_escaped(live, models, past):
    row = past.top("enwiki", 20766, "baseline")[0]
    past.raw["edits"]["enwiki"][str(row["rev_id"])]["title"] = '<script>x</script>" onmouseover="y'
    page = web.create_app(models, live.path, past=past).test_client().get("/results").text
    assert "<script>x" not in page and '" onmouseover="y' not in page


def test_site_works_without_the_file(live, models, tmp_path):
    assert history.load(tmp_path / "missing.json") is None
    client = web.create_app(models, live.path).test_client()
    assert "build-history" in client.get("/results").text and client.get("/api/history").status_code == 404
    (tmp_path / "bad.json").write_text("{}")
    with pytest.raises(history.HistoryError, match="damaged"):
        history.load(tmp_path / "bad.json")


def test_command_builds_from_the_verified_read_only_database(made, builder, tmp_path, monkeypatch, capsys):
    _, out, _ = made
    asked = []
    monkeypatch.setattr(analysis_db, "verify", lambda path: asked.append(path) or analysis_config.DB_SHA256)
    target = tmp_path / "cli.json"
    assert cli.main(["build-history", "--db", str(builder.path), "--analysis", str(out), "--target", str(target)]) == 0
    assert asked == [builder.path.resolve()] and json.loads(target.read_text())["days"]
    (out / unseen.RESULT).unlink()
    with pytest.raises(SystemExit, match="is missing"):
        cli.main(["build-history", "--db", str(builder.path), "--analysis", str(out), "--target", str(target)])


def test_lines_break_between_the_two_parts_and_stay_in_the_chart(past):
    c = charts.lines(past, "enwiki", config.METHODS)
    for m, path in c["paths"].items():
        assert path.count("M") == 2 and path.count("L") == 8
        assert all(c["left"] < x < c["right"] and c["top"] <= y <= c["bottom"] for x, y in c["points"][m])
    assert c["daily"]["random"][0] == past.by["enwiki", 20766]["base_rate"]
    y = [v for v, _ in c["labels"]]
    assert all(b - a >= 15 for a, b in zip(y, y[1:]))
    parts = charts.timeline(past)
    assert [p[1] for p in parts] == [10, 4, 3, 6, 4] and parts[3][3] == "9 Nov - 14 Nov"


def test_shipped_file_is_the_one_of_the_recorded_models():
    shipped = history.load()
    record = json.loads((config.BUNDLE.with_suffix(".json")).read_text())
    assert shipped.raw["models_file_sha256"] == record["q2_models_file_sha256"]
    assert shipped.raw["dataset_sha256"] == analysis_config.DB_SHA256 and len(shipped.raw["days"]) == 20
    for d in shipped.raw["days"]:
        for m in config.METHODS:
            rows = shipped.top(d["wiki"], d["day"], m)
            assert len(rows) == d["k"] == 100
            assert sum(r["state"] == "tag_observed" for r in rows) == d["methods"][m]["tagged"]
            assert all(len(r["signs"]) == len(SIGNS) for r in rows)
