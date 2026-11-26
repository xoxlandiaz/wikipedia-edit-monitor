"""Historical days: the file is made only from recorded rankings and outcomes, and the page shows exactly that."""
import html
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


def cells(page, heading):
    """The table under a heading, as plain text."""
    table = re.search(r"<h2>" + heading + r".*?<tbody>(.*?)</tbody>", page, re.S)[1]
    rows = [re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S) for r in re.findall(r"<tr>(.*?)</tr>", table, re.S)]
    return [[" ".join(html.unescape(re.sub(r"<[^>]+>", "", c)).split()) for c in r] for r in rows]


WORDS = {"above": "better than the rule", "below": "worse than the rule", "no difference shown": "no difference shown"}


@pytest.mark.parametrize("wiki", config.WIKIS)
@pytest.mark.parametrize("verdict", WORDS)
def test_result_table_shows_the_recorded_values_in_the_right_columns(live, models, past, wiki, verdict):
    for i, p in enumerate(("test", "unseen")):              # every cell gets its own value, so that a swap is seen
        for j, m in enumerate(config.METHODS):
            s = past.summary[p]["wikis"][wiki]["methods"][m]
            s["precision"].update(mean=0.1 + i / 4 + j / 50, ci=[0.05 + i / 4 + j / 50, 0.15 + i / 4 + j / 50])
            s.update(verdict=verdict if p == "test" else "no difference shown", robust=m == "lof")
        past.summary[p]["wikis"][wiki]["seeds"]["iforest"] = [[0.1 + i / 4, v] for v in ["below"] * (2 * i + 1) + ["above"] * (4 - 2 * i)]
    page = web.create_app(models, live.path, past=past).test_client().get("/results", query_string={"wiki": wiki}).text
    for j, (m, row) in enumerate(zip(config.METHODS, cells(page, "Result,"), strict=True)):
        test, unseen_ = (f"{100 * v:.1f} % ({100 * v - 5:.1f}-{100 * v + 5:.1f})" for v in (0.1 + j / 50, 0.35 + j / 50))
        word = "-" if m == "baseline" else WORDS[verdict]
        if m == "iforest" and verdict != "no difference shown":
            word += " not if the unknown outcomes all favour it"
        assert row == [charts.NAMES[m], test, word, unseen_, "-" if m == "baseline" else "no difference shown"]
    text = " ".join(re.sub(r"<[^>]+>", "", page).split())
    for part, value, worse in (("test", "10.0", 1), ("additional", "35.0", 3)):
        assert f"Isolation Forest, {part}: five random seeds give {', '.join([value] * 5)} %. The first one was fixed beforehand; " \
               f"{worse} of 5 are worse than the rule." in text


@pytest.mark.parametrize("method", config.METHODS)
def test_tiles_show_the_numbers_of_the_chosen_day(site, past, method):
    d = past.by["ruwiki", 20767]
    own = d["methods"][method]
    page = site.get("/results", query_string={"wiki": "ruwiki", "method": method, "day": charts.iso(20767)}).text
    tiles = dict(re.findall(r'<div class="tile[^"]*"><span>(.*?)</span><b>(.*?)</b>', page))
    notes = re.findall(r'<div class="tile[^"]*">.*?<small>(.*?)</small>', page)
    assert tiles == {f"Tagged edits among the first {d['k']}, {charts.day_name(20767, True)}": str(own["tagged"]),
                     f"A random choice of {d['k']}": f"{d['k'] * d['base_rate']:.1f}",
                     "Compared with random": f"{own['precision'] / d['base_rate']:.1f}×", "Edits scored that day": f"{d['eligible']:,}"}
    assert notes[0].startswith(charts.NAMES[method])
    assert notes[3].startswith(f"{d['outcomes']['tag_observed']} tagged; {100 * own['tagged'] / d['outcomes']['tag_observed']:.1f} %")
    daily = cells(page, "Share of the daily top")
    row = next(r for r in daily if r[0] == charts.day_name(20767))
    assert [c.split(" %")[0] for c in row[2:]] == [f"{100 * d['methods'][m]['precision']:.1f}" for m in config.METHODS] + [
        f"{100 * d['base_rate']:.1f}"]


def test_higher_values_are_drawn_higher(past):
    for wiki in config.WIKIS:
        c = charts.lines(past, wiki, config.METHODS)
        seen = sorted((v, y) for m, values in c["daily"].items() for v, (_, y) in zip(values, c["points"][m], strict=True))
        assert all(a[1] >= b[1] for a, b in zip(seen, seen[1:])) and seen[0][1] > seen[-1][1]
        assert all(a[1] > b[1] for a, b in zip(c["ticks"], c["ticks"][1:])) and c["ticks"][0] == (0, c["bottom"])


def test_building_refuses_models_of_another_record(made, tmp_path):
    conn, out, _ = made
    (out / q2.MODELS).write_bytes((out / q2.MODELS).read_bytes() + b"x")
    with pytest.raises(SystemExit, match="does not belong"):
        history.build(conn, out, tmp_path / "other.json")


DAMAGE = {"no days": lambda r: r.update(days=[]), "one wiki": lambda r: r.update(days=[d for d in r["days"] if d["wiki"] == "enwiki"]),
          "no edits": lambda r: r.pop("edits"), "one edit": lambda r: r["edits"]["ruwiki"].popitem(), "no split": lambda r: r.pop("split"),
          "no summary": lambda r: r["summary"].pop("test"), "no verdict": lambda r: r["summary"]["unseen"]["wikis"]["ruwiki"]["methods"]["lof"].pop("verdict"),
          "no seeds": lambda r: r["summary"]["test"]["wikis"]["enwiki"].pop("seeds"), "no time": lambda r: r.pop("frozen_at"),
          "short list": lambda r: r["days"][3]["methods"]["lof"]["top"].pop(), "no method": lambda r: r["days"][0]["methods"].pop("iforest"),
          "no counts": lambda r: r["days"][0].pop("outcomes"), "a list": None}


@pytest.mark.parametrize("what", DAMAGE)
def test_a_damaged_file_switches_off_the_page_and_nothing_else(live, models, made, tmp_path, caplog, what):
    raw = json.loads(made[2].read_text())
    if DAMAGE[what]:
        DAMAGE[what](raw)
    path = tmp_path / "damaged.json"
    path.write_text(json.dumps(raw if DAMAGE[what] else [1]))
    with pytest.raises(history.HistoryError, match="damaged"):
        history.load(path)
    assert history.load_or_none(path) is None and "switched off" in caplog.text
    client = web.create_app(models, live.path, past=history.load_or_none(path)).test_client()
    assert client.get("/results").status_code == 200 and client.get("/").status_code == client.get("/queue").status_code == 200


@pytest.mark.parametrize("what", ["unreadable", "deep"])
def test_an_unreadable_file_does_not_stop_the_application(tmp_path, caplog, what):
    path = tmp_path / "history.json"
    path.write_text("[" * 200_000 if what == "deep" else "{}")
    if what == "unreadable":
        path.chmod(0)
    assert history.load_or_none(path) is None and "switched off" in caplog.text


def test_dates_do_not_depend_on_the_system():
    assert (charts.day_name(20766), charts.day_name(20766, True), charts.day_name(20776)) == ("9 Nov", "9 Nov 2026", "19 Nov")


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
