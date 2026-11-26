"""The home page: live titles around the globe and edits per minute, from the live database only."""
import math

import pytest

from app import config, queries, web
from wikimon.tests.conftest import START, make_event


def received_at(live, t, *events):
    """Store these events as received at `t` (the collector's clock)."""
    live.clock.t = t
    live.stream(*events)


def recent(client, since=None):
    reply = client.get("/api/recent", query_string={} if since is None else {"since": since})
    assert reply.status_code == 200
    return reply.json


def test_home_page_has_the_globe_the_script_and_the_queue_moved(client):
    page = client.get("/")
    assert page.status_code == 200 and 'id="globe"' in page.text and "/static/home.js" in page.text
    assert 'data-recent="/api/recent"' in page.text and 'data-pulse="/api/pulse"' in page.text and "<noscript>" in page.text
    assert 'href="/" aria-current=page' in page.text and "Wikimedia Foundation" in page.text
    queue = client.get("/queue")
    assert queue.status_code == 200 and "Edits to review first" in queue.text and 'href="/queue" aria-current=page' in queue.text
    script = client.get("/static/home.js")
    assert script.status_code == 200 and "textContent" in script.text and "innerHTML" not in script.text
    assert "prefers-reduced-motion" in script.text and "document.hidden" in script.text
    script.close()


def test_recent_edits_come_in_the_order_of_receipt_without_accounts(live, models):
    received_at(live, START + 100, make_event(10, user="Alice", title="First <b>"))
    received_at(live, START + 110, make_event(11, wiki="ruwiki", user="Robot", bot=True, title="Вторая"),
                make_event(12, user="~2026-1", title="New page", type="new", length={"new": 900},
                           revision={"new": 12}))
    client = web.create_app(models, live.path, clock=lambda: START + 120).test_client()
    data = recent(client, since=START)
    assert [(e["wiki"], e["rev_id"]) for e in data["edits"]] == [("enwiki", 10), ("ruwiki", 11), ("enwiki", 12)]
    first, bot, new = data["edits"]
    assert first["title"] == "First <b>" and first["delta"] == 20 and not first["bot"] and not first["new_page"]
    assert bot["bot"] and new["new_page"] and new["delta"] == 900
    assert set(first) == {"wiki", "rev_id", "title", "received_ts", "new_page", "delta", "bot"}     # no account
    assert [e["rev_id"] for e in recent(client, since=START + 105)["edits"]] == [11, 12]
    assert recent(client, since=START + 110)["edits"] == [] and data["now"] == START + 120


def test_recent_edits_never_come_from_the_future_or_from_long_ago(live, models):
    received_at(live, START + 100, make_event(10))
    received_at(live, START + 200, make_event(11))
    early = web.create_app(models, live.path, clock=lambda: START + 150).test_client()
    assert [e["rev_id"] for e in recent(early, since=0)["edits"]] == [10]                 # 11 not received yet
    late = web.create_app(models, live.path, clock=lambda: START + 100 + config.RECENT_S + 50).test_client()
    assert [e["rev_id"] for e in recent(late, since=0)["edits"]] == [11]                  # 10 is too old
    assert [e["rev_id"] for e in recent(late)["edits"]] == []                             # opening: the last minute


def test_the_limit_keeps_the_newest_edits(live):
    received_at(live, START + 100, *[make_event(r) for r in range(10, 20)])
    found = queries.recent(live.conn, START, START + 120, limit=3)
    assert [e["rev_id"] for e in found] == [17, 18, 19]


@pytest.mark.parametrize("since", ["abc", "nan", "inf", "-inf", "1e400", "0x10", " "])
def test_invalid_since_is_rejected(client, since):
    reply = client.get("/api/recent", query_string={"since": since})
    assert reply.status_code == 400 and reply.json["error"]


def test_pulse_counts_closed_minutes_per_wiki_and_splits_bots(live, models):
    minute = math.floor((START + 600) / 60) * 60
    received_at(live, minute - 50, make_event(10), make_event(11, user="Bot", bot=True), make_event(12, wiki="ruwiki"))
    received_at(live, minute + 5, make_event(13))                                         # the open minute
    client = web.create_app(models, live.path, clock=lambda: minute + 30).test_client()
    data = client.get("/api/pulse").json
    en, ru = data["minutes"]["enwiki"], data["minutes"]["ruwiki"]
    assert len(en) == len(ru) == config.PULSE_MINUTES and en[-1]["minute"] == minute - 60
    assert (en[-1]["human"], en[-1]["bot"]) == (1, 1) and (ru[-1]["human"], ru[-1]["bot"]) == (1, 0)
    assert sum(r["human"] + r["bot"] for r in en) == 2                                    # 13 is not counted yet
    assert all(r["minute"] - q["minute"] == 60 for q, r in zip(en, en[1:]))
    assert data["collector_running"] is False                                            # the test collector stopped


def test_home_api_keeps_to_the_allowed_hosts(client):
    for page in ("/", "/api/recent", "/api/pulse"):
        assert client.get(page, headers={"Host": "evil.example"}).status_code == 400


def test_an_account_in_the_bot_group_is_a_bot_without_the_flag(live, models):
    minute = math.floor((START + 600) / 60) * 60
    received_at(live, minute - 30, make_event(10, user="Helper"), make_event(11, user="Alice"))
    live.conn.execute("UPDATE editors SET groups_bot = 1 WHERE editor_id = "
                      "(SELECT editor_id FROM edits WHERE wiki = 'enwiki' AND rev_id = 10)")
    live.conn.commit()
    client = web.create_app(models, live.path, clock=lambda: minute + 10).test_client()
    assert [(e["rev_id"], e["bot"]) for e in recent(client, since=0)["edits"]] == [(10, True), (11, False)]
    last = client.get("/api/pulse").json["minutes"]["enwiki"][-1]
    assert (last["human"], last["bot"]) == (1, 1)


def test_pulse_starts_exactly_at_the_first_shown_minute(live):
    current = math.floor((START + 7200) / 60)
    first = current - config.PULSE_MINUTES
    received_at(live, first * 60 - 1, make_event(10))
    received_at(live, first * 60, make_event(11))
    rows = queries.pulse(live.conn, current * 60 + 1)["enwiki"]
    assert rows[0]["minute"] == first * 60 and rows[0]["human"] == 1 and sum(r["human"] for r in rows) == 1


def test_an_unknown_size_is_not_shown_as_a_removal(live):
    received_at(live, START + 100, make_event(10, length={"old": 5000}))
    edit, = queries.recent(live.conn, START, START + 120)
    assert edit["delta"] is None


@pytest.mark.parametrize("since", ["-1e308", "1e308", "0", "-5"])
def test_far_away_since_values_are_kept_to_the_window(live, models, since):
    received_at(live, START + 100, make_event(10))
    client = web.create_app(models, live.path, clock=lambda: START + 120).test_client()
    expected = [] if since == "1e308" else [10]
    assert [e["rev_id"] for e in recent(client, since=since)["edits"]] == expected


def test_the_stopped_collector_banner_follows_the_collector(live, models):
    page = web.create_app(models, live.path, clock=lambda: START + 120).test_client().get("/").text
    assert 'id="home-stopped">' in page                        # the test collector is not running: shown
    live.conn.execute("INSERT INTO collection_sessions (started_at, last_heartbeat_at, code_version) VALUES (?, ?, 'x')",
                      (START + 100, START + 110))
    live.conn.commit()
    page = web.create_app(models, live.path, clock=lambda: START + 120).test_client().get("/").text
    assert 'id="home-stopped" hidden>' in page
    failed = web.create_app(models, live.path, clock=lambda: START + 120, state={"collector_error": "disk full"})
    assert "The collector stopped: disk full" in failed.test_client().get("/").text
