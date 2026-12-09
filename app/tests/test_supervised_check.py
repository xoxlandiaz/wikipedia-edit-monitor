"""Supervised check page: the same top k as the evaluation, unknown outcomes kept in place, bots left out, days shown
only when their outcomes are final."""
import random

import pandas as pd

from analysis import config as acfg
from analysis import ranking
from app import charts, live_db, supervised_check, web
from wikimon.tests.conftest import START, make_event

T = int(START + 50)
DAY = int(T // acfg.DAY_S)
FINAL = (DAY + 1) * acfg.DAY_S + acfg.LABEL_CLOSE_S          # the first moment the day's outcomes are all final


def filled(live, models, n=60, seed=7):
    """n human edits and one bot edit of one day, scored, with outcomes; baseline scores have many ties."""
    live.stream(*[make_event(100 + i, ts=T + i) for i in range(n)], make_event(999, ts=T, bot=True))
    live.score(models)
    rnd = random.Random(seed)
    for (rev_id, version) in live.conn.execute("SELECT rev_id, model_version FROM edit_scores").fetchall():
        score = float(rnd.randint(0, 3)) if "baseline" in version else rnd.random()
        live.conn.execute("UPDATE edit_scores SET score = ? WHERE rev_id = ? AND model_version = ?",
                          (100.0 if rev_id == 999 else score, rev_id, version))
    states = {100 + i: rnd.choice(["tag_observed", "tag_not_observed", "unknown"]) for i in range(n)}
    states[999] = "tag_observed"
    live.conn.executemany("INSERT INTO edit_labels VALUES ('enwiki', ?, ?, NULL, ?, ?, 1)",
                          [(r, s, T + 172900, None if s == "unknown" else 172840) for r, s in states.items()])
    live.conn.commit()
    return states


def test_a_day_matches_the_evaluation_and_keeps_unknown_outcomes_in_place(live, models):
    states = filled(live, models)
    got = supervised_check.Check(models).build(live.conn, "enwiki", FINAL)
    assert [d["day"] for d in got["days"]] == [DAY]
    day = got["days"][0]
    assert day["eligible"] == 60                                          # the bot edit is left out
    for method in models.methods:
        rows = live.conn.execute("SELECT s.rev_id, e.event_ts, s.score FROM edit_scores s JOIN edits e USING (wiki, rev_id) "
                                 "WHERE s.model_version = ? AND e.bot_flag = 0",
                                 (models.version("enwiki", method),)).fetchall()
        ranked = ranking.rank("enwiki", *zip(*rows))
        want = ranking.daily(ranked, pd.Series(states)).iloc[0]
        own = day["methods"][method]
        assert own["k"] == 3 == want["k"]
        assert (own["tagged"], own["unknown"]) == (want["tagged"], want["unknown"])
        assert own["precision"] == (None if pd.isna(want["precision"]) else want["precision"])


def test_a_day_is_shown_only_when_its_outcomes_are_final(live, models):
    filled(live, models)
    check = supervised_check.Check(models)
    early = check.build(live.conn, "enwiki", FINAL - 1)
    assert early["days"] == [] and early["waiting_from"] == DAY
    assert [d["day"] for d in check.build(live.conn, "enwiki", FINAL)["days"]] == [DAY]


def test_the_page_shows_the_day_and_says_it_is_not_a_test(live, models):
    filled(live, models)
    client = web.create_app(models, live.path, clock=lambda: FINAL + 60).test_client()
    page = client.get("/check")
    assert page.status_code == 200
    assert "not a test" in page.text and "Simple rule (baseline)" in page.text and "Supervised check" in page.text
    assert "without the file of the supervised models" in page.text           # the test bundle has none
    assert client.get("/check?wiki=dewiki").status_code == 400


def test_an_empty_database_says_when_the_first_day_comes(live, models):
    client = web.create_app(models, live.path, clock=lambda: START + 300).test_client()
    page = client.get("/check?wiki=ruwiki")
    today = int((START + 300) // acfg.DAY_S)
    assert page.status_code == 200 and "No day has final outcomes yet" in page.text
    assert f"{charts.day_name(today, year=True)} on {charts.day_name(today + 3, year=True)} at 06:00 UTC" in page.text


def test_the_page_lists_the_chosen_top_with_outcomes_overlap_and_a_chart(live, models):
    states = filled(live, models)
    client = web.create_app(models, live.path, clock=lambda: FINAL + 60).test_client()
    day = charts.iso(DAY)
    page = client.get(f"/check?wiki=enwiki&method=iforest&day={day}")
    assert page.status_code == 200
    own = supervised_check.Check(models).build(live.conn, "enwiki", FINAL)["days"][0]["methods"]
    top, rule = own["iforest"]["top"], {r[0] for r in own["baseline"]["top"]}
    cells = page.text.split('<div class="cells">')[1].split("</div>")[0]
    assert cells.count("<a ") == own["iforest"]["k"] == 3
    assert cells.count("✓") == sum(states[r[0]] == "tag_observed" for r in top)
    assert f"{sum(r[0] in rule for r in top)} of 3" in page.text                  # also in the rule's list
    assert f"diff={top[0][0]}" in cells and '<svg class="chart"' in page.text
    assert client.get("/check?wiki=enwiki&day=1999-01-01").status_code == 400
    assert client.get("/check?wiki=enwiki&method=boosting").status_code == 400    # not in this bundle


def test_kept_days_survive_a_restart_and_an_incomplete_day_is_not_kept(live, models, monkeypatch):
    filled(live, models)
    first = supervised_check.Check(models, live.path).build(live.conn, "enwiki", FINAL)
    assert (live.path.parent / "live.sqlite.check.json").is_file()

    def refuse(*_):
        raise AssertionError("a kept day was computed again")
    with monkeypatch.context() as m:
        m.setattr(supervised_check, "day", refuse)
        again = supervised_check.Check(models, live.path).build(live.conn, "enwiki", FINAL)
    assert again["days"] == first["days"]
    (live.path.parent / "live.sqlite.check.json").unlink()
    live.stream(make_event(500, ts=T + 70))                                       # its outcome is not written yet
    live.score(models)
    check = supervised_check.Check(models, live.path)
    assert check.build(live.conn, "enwiki", FINAL)["days"][0]["complete"] is False and check.kept == {}


def test_warming_up_keeps_both_wikis_and_a_failure_does_not_stop_the_application(live, models):
    filled(live, models)
    check = supervised_check.Check(models, live.path)
    supervised_check.warm(check, lambda: live_db.open_live(live.path), lambda: FINAL)
    assert {k.split("|")[0] for k in check.kept} == {"enwiki"} and len(check.kept) == 1
    supervised_check.warm(check, lambda: 1 / 0, lambda: FINAL)                 # logged, not raised


def test_scores_stored_long_after_receipt_are_marked_as_added_later(live, models):
    filled(live, models)
    version = models.version("enwiki", "iforest")
    live.conn.execute("UPDATE edit_scores SET scored_at = (SELECT e.received_ts FROM edits e WHERE e.wiki = "
                      "edit_scores.wiki AND e.rev_id = edit_scores.rev_id) + ?",
                      (60,))                                                    # every score a minute after receipt
    live.conn.execute("UPDATE edit_scores SET scored_at = scored_at + 7200 WHERE model_version = ? AND rev_id < 110",
                      (version,))
    live.conn.commit()
    own = supervised_check.Check(models).build(live.conn, "enwiki", FINAL)["days"][0]["methods"]
    assert own["iforest"]["late"] == 10 and own["baseline"]["late"] == 0
    client = web.create_app(models, live.path, clock=lambda: FINAL + 60).test_client()
    assert "10 of the 60 scores" in client.get(f"/check?method=iforest&day={charts.iso(DAY)}").text
    assert "were added later" not in client.get(f"/check?method=baseline&day={charts.iso(DAY)}").text
