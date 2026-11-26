"""Live charts of the collection monitor: numbers against the database, closed windows, bots, empty database, refresh."""
import pytest

from app import live_charts, queries, web
from wikimon.tests.conftest import START, make_event

T = int(START + 50)                  # received at START + 60 by the collector's clock; START is a window boundary
AFTER = START + 905                  # the first 15-minute window is closed by then


def ev(rev, **over):
    return make_event(rev, ts=T, **over)


def band(chart, i=-1):
    """Tooltip rows of one band as {class: value text}."""
    return dict(row.split("\t")[:2] for row in chart["tips"][i]["tip"].split("\n")[1:])


def test_monitor_page_loads_the_refresh_script_and_its_live_part(client):
    page = client.get("/monitor")
    assert page.status_code == 200
    assert 'data-src="/monitor/live"' in page.text and "/static/live.js" in page.text and "<noscript>" in page.text
    part = client.get("/monitor/live")
    assert part.status_code == 200 and "Edits arriving" in part.text
    assert "<html" not in part.text and "<script" not in part.text           # a fragment, nothing to execute
    assert part.headers["Content-Security-Policy"] == page.headers["Content-Security-Policy"]
    script = client.get("/static/live.js")
    assert script.status_code == 200 and "replaceChildren" in script.text and "document.hidden" in script.text
    script.close()


def test_empty_database_draws_no_chart(client):
    part = client.get("/monitor/live").text
    assert part.count("No data in this period yet.") == 2 * 4 and part.count("No human edit in this period yet.") == 2
    assert "<svg" not in part


def test_flow_counts_humans_and_bots_and_leaves_out_the_open_window(live):
    live.stream(ev(10), ev(11, bot=True), ev(12, user="Helper"))
    live.conn.execute("UPDATE editors SET groups_bot = 1 WHERE editor_id = (SELECT editor_id FROM edits WHERE rev_id = 12)")
    live.conn.commit()
    still_open = live_charts.flow(live.conn, "enwiki", START + 300)
    assert still_open["total"] == 0 and still_open["empty"]                  # the window of receipt is not closed yet
    c = live_charts.flow(live.conn, "enwiki", AFTER)
    assert (c["total"], c["human"]) == (3, 1)
    assert band(c) == {"human": "1", "bot": "2"} and band(c, -2) == {"human": "0", "bot": "0"}
    assert len(c["tips"]) == live_charts.WINDOWS and not c["marks"]
    assert live_charts.flow(live.conn, "ruwiki", AFTER)["total"] == 0        # wikis apart


def test_a_burst_marks_the_last_hour(live, monkeypatch):
    live.stream(ev(10))
    monkeypatch.setattr(queries, "burst", lambda *_: {"burst": True, "recent": 9, "usual": 4, "ratio": 2.0})
    c = live_charts.flow(live.conn, "enwiki", AFTER)
    tips = [t["x"] + t["w"] / 2 for t in c["tips"]]
    assert [m["x"] for m in c["marks"]] == pytest.approx(tips[-4:], abs=0.1)          # the four windows of the last hour


def test_queue_chart_counts_each_queue_by_hour_of_receipt(live, models):
    live.stream(*[ev(10 + i, user=f"~2026-{i}", comment="" if i % 2 else "x") for i in range(6)], ev(30, bot=True))
    live.score(models)
    now = START + 300
    c = live_charts.queue(live.conn, models, "enwiki", now)
    assert (c["scored"], c["k"]) == (6, 6)                                    # the bot edit is not scored
    for m in ("baseline", "iforest", "lof"):
        assert band(c)[m] == str(len(queries.queue(live.conn, models, "enwiki", m, 24, now=now)))
    assert band(c)["expected"] == "6"
    assert [p["dashed"] for p in c["paths"]] == [False, False, False, True]


def test_lag_is_the_delay_from_receipt_to_the_stored_score(live, models):
    live.stream(ev(10), ev(11))
    live.score(models)
    live.conn.execute("UPDATE edit_scores SET scored_at = (SELECT received_ts FROM edits e WHERE e.wiki = edit_scores.wiki "
                      "AND e.rev_id = edit_scores.rev_id) + CASE rev_id WHEN 10 THEN 2 ELSE 6 END")
    c = live_charts.lag(live.conn, models, "enwiki", START + 300)
    assert c["mean"] == 4.0 and band(c) == {"lag": "4", "lagmax": "6"}
    assert live_charts.lag(live.conn, models, "ruwiki", START + 300)["mean"] is None


def test_accounts_leave_out_bots_and_add_up_to_all_human_edits(live):
    live.stream(ev(10, user="~2026-1"), ev(11, user="~2026-2"), ev(12), ev(13, bot=True))
    a = live_charts.accounts(live.conn, "enwiki", START + 300)
    expected = {r[0] if r[0] in ("permanent", "temporary", "pending") else "other": r[1] for r in live.conn.execute(
        "SELECT editor_category, COUNT(*) FROM v_edits WHERE wiki = 'enwiki' AND is_bot = 0 GROUP BY 1")}
    assert a["total"] == 3 and {p["name"]: p["edits"] for p in a["parts"] if p["edits"]} == expected
    assert expected["temporary"] == 2 and sum(p["share"] for p in a["parts"]) == pytest.approx(100)


def test_label_days_keep_unknown_and_not_checked_apart(live):
    live.stream(ev(10), ev(11), ev(12), ev(13))
    live.conn.executemany("INSERT INTO edit_labels VALUES ('enwiki', ?, ?, NULL, ?, ?, 1)",
                          [(10, "tag_observed", START + 172900, 172840), (11, "tag_not_observed", START + 172900, 172840),
                           (12, "unknown", START + 194500, None)])
    c = live_charts.label_days(live.conn, "enwiki", START + 300)
    assert band(c) == {"tag_observed": "1", "tag_not_observed": "1", "unk": "1", "waiting": "1"}
    assert len(c["tips"]) == live_charts.DAYS and band(c, 0) == {"tag_observed": "0", "tag_not_observed": "0", "unk": "0",
                                                                 "waiting": "0"}


@pytest.mark.parametrize("peak,top,step", [(0, 1, 1), (3, 5, 1), (7, 10, 2), (11, 20, 5), (48, 50, 10), (101, 200, 50),
                                           (1234, 2000, 500)])
def test_axis_top_and_ticks(peak, top, step):
    assert live_charts.nice_top(peak) == (top, step)


def test_chart_geometry_stacks_bars_and_breaks_lines_at_missing_values():
    names = [(None, "a"), (None, "b"), (None, "c")]
    c = live_charts.chart(names, stacks=(("human", "h", [2, 0, 1]), ("bot", "b", [3, 0, 0])),
                          lines=(("lag", "l", [1, None, 2], False),))
    first = [b for b in c["bars"] if b["x"] == c["bars"][0]["x"]]
    assert [b["cls"] for b in first] == ["human", "bot"] and first[1]["y"] + first[1]["h"] == pytest.approx(first[0]["y"])
    assert first[1]["y"] == c["top"]                                          # the tallest stack reaches the top (5)
    assert c["paths"][0]["d"].count("M") == 2 and "L" not in c["paths"][0]["d"]
    assert [t for t, _ in c["ticks"]] == ["0", "1", "2", "3", "4", "5"]
    assert live_charts.tick_text(10000) == "10k" and live_charts.tick_text(1500) == "1.5k"


def copy(live, rev, received, src=10):
    """Another stored edit like `src`, received at a chosen time."""
    live.conn.execute("INSERT INTO edits SELECT wiki, ?, old_rev_id, page_key, page_id, editor_id, ?, edit_type, ?, ?, ?, "
                      "session_id, bot_flag, minor, patrolled, len_old, len_new, comment_empty FROM edits WHERE rev_id = ?",
                      (rev, f"copy-{rev}", received - 2, received - 1, received, src))


def test_flow_windows_include_their_start_and_exclude_their_end(live):
    live.stream(ev(10))
    live.conn.execute("DELETE FROM label_queue")
    live.conn.execute("UPDATE edits SET received_ts = ? WHERE rev_id = 10", (START - 96 * 900 - 1,))   # before the first
    copy(live, 11, START - 96 * 900)            # exactly the start of the first window shown
    copy(live, 12, START - 1)                   # last second of the last closed window
    copy(live, 13, START)                       # start of the open window: left out
    c = live_charts.flow(live.conn, "enwiki", START + 5)
    assert c["total"] == 2 and band(c, 0)["human"] == "1" and band(c, -1)["human"] == "1"


def test_mean_delay_is_over_edits_not_over_hours(live, models):
    live.stream(ev(10), ev(11), ev(12), ev(13))
    live.score(models)
    live.conn.execute("UPDATE edits SET received_ts = received_ts - 3600 WHERE rev_id = 10")       # one edit an hour earlier
    live.conn.execute("UPDATE edit_scores SET scored_at = (SELECT received_ts FROM edits e WHERE e.wiki = edit_scores.wiki "
                      "AND e.rev_id = edit_scores.rev_id) + CASE rev_id WHEN 10 THEN 100 ELSE 2 END")
    c = live_charts.lag(live.conn, models, "enwiki", START + 300)
    assert c["mean"] == pytest.approx((100 + 3 * 2) / 4)                    # 26.5, not the mean of hours (51)
    assert band(c, -2) == {"lag": "100", "lagmax": "100"} and band(c) == {"lag": "2", "lagmax": "2"}


def test_queue_chart_puts_edits_in_their_hour_and_spreads_the_expected_line(live, models):
    live.stream(*[ev(10 + i, user=f"~2026-{i}", comment="") for i in range(4)])
    live.score(models)
    live.conn.execute("UPDATE edits SET received_ts = received_ts - 3600 WHERE rev_id = 10")
    now = START + 300
    c = live_charts.queue(live.conn, models, "enwiki", now)
    for m in ("baseline", "iforest", "lof"):
        hours = [int(r["received_ts"] // 3600) for r in queries.queue(live.conn, models, "enwiki", m, 24, now=now)]
        assert (band(c, -2)[m], band(c)[m]) == (str(hours.count(int(now // 3600) - 1)), str(hours.count(int(now // 3600))))
    assert (band(c, -2)["expected"], band(c)["expected"]) == ("1", "3")     # 4 scored edits: 1 and 3 by hour
    assert c["table"][-1][0] == c["tips"][-1]["tip"].split("\n")[0]


def test_label_days_split_at_utc_midnight(live):
    live.stream(ev(10))
    live.conn.execute("DELETE FROM label_queue")
    midnight = (int(START // 86400)) * 86400
    live.conn.execute("UPDATE edits SET received_ts = ? WHERE rev_id = 10", (midnight - 1,))
    copy(live, 11, midnight)
    c = live_charts.label_days(live.conn, "enwiki", START + 300)
    assert band(c, -2)["waiting"] == "1" and band(c, -1)["waiting"] == "1"


def test_every_chart_number_is_also_in_a_table_of_the_page(live, models):
    live.stream(ev(10), ev(11, bot=True))
    live.score(models)
    live.conn.execute("UPDATE edit_scores SET scored_at = ?", (START + 63,))
    live.conn.commit()
    part = web.create_app(models, live.path, clock=lambda: AFTER).test_client().get("/monitor/live").text
    assert part.count('<details class="numbers"') == 4                     # the four enwiki charts; ruwiki has no edit
    assert part.count("the numbers are in the table under the chart") == 4
    c = live_charts.flow(live.conn, "enwiki", AFTER)
    assert "<td>1</td><td>1</td>" in part                                   # last window: 1 human, 1 bot
    assert all(t["tip"].split("\n")[0] in part.replace("&#39;", "'") for t in c["tips"][-3:])


def test_whole_database_totals_are_reused_for_five_minutes_in_the_reloaded_part(live, models):
    live.stream(ev(10))
    totals = {}
    first = queries.status(live.conn, models, now=START + 300, totals=totals)
    live.stream(ev(11))
    again = queries.status(live.conn, models, now=START + 500, totals=totals)
    assert again["labels"] == first["labels"] and again["totals_at"] == START + 300
    later = queries.status(live.conn, models, now=START + 300 + 300, totals=totals)
    assert later["labels"][0]["edits"] == 2 and later["totals_at"] == START + 600
    assert queries.status(live.conn, models, now=START + 500)["labels"][0]["edits"] == 2   # the full page is always fresh
