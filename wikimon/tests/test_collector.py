import json
import sqlite3

import pytest

from wikimon import collector as col
from wikimon import config, db, events
from wikimon.editors import EditorResolver
from wikimon.labels import LabelWorker
from wikimon.pseudonym import Pseudonymiser, DEMO_KEY

from .conftest import START, make_event, sse


def feed(c, *evs):
    for ev in evs:
        c.handle(ev["meta"]["id"] if isinstance(ev.get("meta"), dict) else None,
                 json.dumps(ev), c.clock())
    c.commit(force=True)


def count(c, table):
    return c.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_sse_parser_reads_ids_and_multiline_data():
    lines = [b": comment\n", b"id: [{\"offset\":1}]\n", b"data: {\"a\":\n", b"data: 1}\n", b"\n",
             b"data: x\n", b"\n"]
    assert list(events.iter_sse(lines)) == [('[{"offset":1}]', '{"a":\n1}'), (None, "x")]


def test_only_article_edits_of_en_and_ru_are_stored(collector):
    feed(collector,
         make_event(10), make_event(11, wiki="ruwiki"),
         make_event(12, wiki="dewiki"),                  # other wiki
         make_event(13, namespace=1),                    # talk namespace
         make_event(14, type="log"),                     # log event
         make_event(15, meta={"id": "c", "dt": "2027-01-15T08:00:00Z", "domain": "canary"}),
         make_event(16, type="new", revision={"new": 16}))
    rows = collector.conn.execute("SELECT wiki, rev_id, edit_type FROM edits ORDER BY rev_id").fetchall()
    assert [tuple(r) for r in rows] == [("enwiki", 10, "edit"), ("ruwiki", 11, "edit"), ("enwiki", 16, "new")]
    assert count(collector, "label_queue") == 3


def test_events_before_approved_start_are_never_stored(collector):
    # e.g. a replay that reaches back before the approved collection period
    feed(collector, make_event(20, ts=int(START) - 3600), make_event(21))
    assert [r[0] for r in collector.conn.execute("SELECT rev_id FROM edits")] == [21]
    assert collector.counts["dropped_pre_start"] == 1


def test_replayed_events_are_not_duplicated(collector):
    feed(collector, make_event(30), make_event(30), make_event(31))
    assert count(collector, "edits") == 2
    assert collector.counts["duplicates"] == 1


def test_invalid_events_are_quarantined_without_personal_data(collector):
    feed(collector, make_event(40, user="Secret Name", revision={"old": 1, "new": "x"}),
         make_event(41, user="Secret Name", timestamp="yesterday"))
    rows = collector.conn.execute("SELECT * FROM quarantine").fetchall()
    assert sorted(r["reason"] for r in rows) == ["bad_revision", "bad_timestamp"]
    assert count(collector, "edits") == 0
    assert "Secret Name" not in json.dumps([dict(r) for r in rows])


def test_no_raw_user_names_or_comments_stored(collector, db_path):
    feed(collector, make_event(50, user="Jane Doe", comment="my private comment"),
         make_event(51, user="192.0.2.7"), make_event(52, user="~2026-123-45"))
    collector.conn.commit()
    dump = "\n".join(sqlite3.connect(db_path).iterdump())
    for raw in ("Jane Doe", "192.0.2.7", "~2026-123-45", "my private comment"):
        assert raw not in dump
    assert collector.conn.execute("SELECT editor_id FROM edits WHERE rev_id = 50").fetchone()[0] == \
        Pseudonymiser(DEMO_KEY)("Jane Doe")


def test_editor_categories_and_bot_groups(collector, api, db_path):
    api.users = {"Alice": [], "HelperBot": ["bot", "user"]}
    resolver = EditorResolver(db.connect(db_path), api)
    collector.resolver = resolver
    feed(collector, make_event(60, user="Alice"), make_event(61, user="HelperBot"),
         make_event(62, user="~2026-1-1"), make_event(63, user="2001:db8::1"),
         make_event(64, user="Ghost"))
    feed(collector, make_event(65, user="Alice"))   # existing editor: not queued again
    assert resolver.queue.qsize() == 3               # only names needing an API check
    resolver.drain()
    got = {r["rev_id"]: (r["editor_category"], r["is_bot"]) for r in
           collector.conn.execute("SELECT rev_id, editor_category, is_bot FROM v_edits")}
    assert got == {60: ("permanent", 0), 61: ("permanent", 1), 62: ("temporary", 0),
                   63: ("ip", 0), 64: ("unknown", 0), 65: ("permanent", 0)}


def test_label_states_after_48_hours(collector, api, clock, db_path):
    feed(collector, make_event(70), make_event(71), make_event(72))
    api.tags = {70: ["mw-reverted", "mobile edit"]}
    api.missing_revs = {72}
    worker = LabelWorker(db.connect(db_path), api, clock=clock)
    edit_ts = START + 100
    clock.t = edit_ts + config.LABEL_OPEN_S - 1
    assert worker.run_once() == 0                       # not before 48 h
    clock.t = edit_ts + config.LABEL_OPEN_S + 600
    assert worker.run_once() == 3
    labels = {r["rev_id"]: dict(r) for r in collector.conn.execute("SELECT * FROM edit_labels")}
    assert labels[70]["state"] == "tag_observed"
    assert labels[71]["state"] == "tag_not_observed"
    assert (labels[72]["state"], labels[72]["reason"]) == ("unknown", "revision_not_found")
    assert labels[70]["observation_age_s"] == config.LABEL_OPEN_S + 600
    assert collector.conn.execute("SELECT page_id FROM edits WHERE rev_id = 70").fetchone()[0] == 1070
    assert count(collector, "label_queue") == 0


def test_failed_checks_retry_three_times_then_unknown(collector, api, clock, db_path):
    feed(collector, make_event(80))
    worker = LabelWorker(db.connect(db_path), api, clock=clock)
    clock.t = START + 100 + config.LABEL_OPEN_S
    api.fail = 99
    for delay in (0, *config.LABEL_RETRY_BACKOFF_S):
        clock.t += delay
        worker.run_once()
    label = collector.conn.execute("SELECT * FROM edit_labels").fetchone()
    assert (label["state"], label["reason"], label["attempts"]) == ("unknown", "request_failed", 4)
    assert clock.t - (START + 100) < config.LABEL_CLOSE_S        # all retries inside the window


def dns_failure():
    import socket
    import urllib.error
    return urllib.error.URLError(socket.gaierror(-2, "Name or service not known"))


def test_own_network_outage_spends_no_retry(collector, api, clock, db_path):
    # e.g. the server's DNS fails for hours: the edit keeps all its retries for later
    feed(collector, make_event(85), make_event(86))
    worker = LabelWorker(db.connect(db_path), api, clock=clock)
    clock.t = START + 100 + config.LABEL_OPEN_S
    api.fail, api.fail_exc = 99, dns_failure()
    for _ in range(10):
        worker.run_once()
        clock.t += config.NETWORK_WAIT_S
    assert count(collector, "edit_labels") == 0
    assert [r[0] for r in collector.conn.execute("SELECT attempts FROM label_queue")] == [0, 0]
    assert len([c for c in api.calls if c[1].get("prop") == "revisions"]) == 10   # one try per poll
    api.fail = 0
    clock.t = START + 100 + config.LABEL_OPEN_S + 4 * 3600         # network back, still < 54 h
    worker.run_once()
    labels = collector.conn.execute("SELECT state, attempts, observation_age_s FROM edit_labels").fetchall()
    assert [tuple(r) for r in labels] == [("tag_not_observed", 1, config.LABEL_OPEN_S + 4 * 3600)] * 2


def test_outage_past_54_hours_still_closes_the_window(collector, api, clock, db_path):
    feed(collector, make_event(87))
    worker = LabelWorker(db.connect(db_path), api, clock=clock)
    clock.t = START + 100 + config.LABEL_OPEN_S
    api.fail, api.fail_exc = 99, dns_failure()
    worker.run_once()
    clock.t = START + 100 + config.LABEL_CLOSE_S + 1
    worker.run_once()
    label = collector.conn.execute("SELECT * FROM edit_labels").fetchone()
    assert (label["state"], label["reason"]) == ("unknown", "window_missed")


def test_network_errors_are_told_apart_from_api_errors():
    import io
    import urllib.error
    from wikimon.mwapi import is_network_down
    assert is_network_down(dns_failure())
    assert is_network_down(urllib.error.URLError(ConnectionRefusedError()))
    assert is_network_down(TimeoutError())
    assert not is_network_down(urllib.error.HTTPError("u", 503, "Unavailable", {}, io.BytesIO()))
    assert not is_network_down(OSError("request failed"))


def test_editor_lookup_waits_out_network_outage(collector, api, db_path):
    resolver = EditorResolver(db.connect(db_path), api)
    collector.resolver = resolver
    feed(collector, make_event(88, user="Alice"))
    api.users = {"Alice": []}
    api.fail, api.fail_exc = 5, dns_failure()
    for _ in range(5):
        resolver.drain()
    assert collector.conn.execute("SELECT category FROM editors").fetchone()[0] == "pending"
    resolver.drain()
    assert collector.conn.execute("SELECT category FROM editors").fetchone()[0] == "permanent"


def test_no_check_after_54_hours(collector, api, clock, db_path):
    feed(collector, make_event(90))
    clock.t = START + 100 + config.LABEL_CLOSE_S + 1           # collector was off for the window
    LabelWorker(db.connect(db_path), api, clock=clock).run_once()
    label = collector.conn.execute("SELECT * FROM edit_labels").fetchone()
    assert (label["state"], label["reason"]) == ("unknown", "window_missed")
    assert not [c for c in api.calls if c[1].get("prop") == "revisions"]


def test_response_after_54_hours_is_unknown(collector, api, clock, db_path):
    feed(collector, make_event(95))
    clock.t = START + 100 + config.LABEL_CLOSE_S - 5
    api.on_call = lambda: setattr(clock, "t", clock.t + 10)     # slow response crosses 54 h
    LabelWorker(db.connect(db_path), api, clock=clock).run_once()
    label = collector.conn.execute("SELECT * FROM edit_labels").fetchone()
    assert (label["state"], label["reason"]) == ("unknown", "late_response")


def test_labels_are_frozen(collector, api, clock, db_path):
    feed(collector, make_event(100))
    clock.t = START + 100 + config.LABEL_OPEN_S
    LabelWorker(db.connect(db_path), api, clock=clock).run_once()
    with pytest.raises(sqlite3.DatabaseError, match="frozen"):
        collector.conn.execute("UPDATE edit_labels SET state = 'tag_observed'")
    with pytest.raises(sqlite3.DatabaseError, match="frozen"):
        collector.conn.execute("DELETE FROM edit_labels")


def test_resume_from_stored_last_event_id_and_gap_log(db_path, api, clock):
    opened = []

    def opener(last_id, since, ua):
        opened.append(last_id)
        if last_id is None:
            return sse([("pos-1", make_event(110)), ("pos-2", make_event(111))])
        # replay resumes, then the stream jumps by 10 minutes (data the stream lost)
        late = make_event(113, ts=int(START + 800))
        return sse([("pos-3", make_event(112)), ("pos-4", late)])

    c1 = col.Collector(db.connect(db_path), DEMO_KEY, api, opener=opener, clock=clock)
    c1.start_session()
    c1.run_connection()
    c1.end_session("stopped")
    clock.t += 3600
    c2 = col.Collector(db.connect(db_path), DEMO_KEY, api, opener=opener, clock=clock)
    c2.start_session()
    c2.run_connection()
    assert opened == [None, "pos-2"]
    sessions = c2.conn.execute("SELECT last_event_id FROM collection_sessions ORDER BY session_id").fetchall()
    assert [s[0] for s in sessions] == ["pos-2", "pos-4"]
    gaps = [(g["kind"], round(g["seconds"])) for g in c2.conn.execute("SELECT * FROM collection_gaps")]
    assert gaps == [("collector_downtime", 3600), ("stream_data_gap", 700)]
    modes = [r[0] for r in c2.conn.execute("SELECT resume_mode FROM stream_connections")]
    assert modes == ["since_start", "last_event_id"]
    assert count(c2, "edits") == 4


def test_crashed_session_is_closed_and_pending_editors_marked(db_path, api, clock):
    c1 = col.Collector(db.connect(db_path), DEMO_KEY, api, clock=clock)
    c1.start_session()
    feed(c1, make_event(120, user="Bob"))            # killed before Bob was resolved
    c2 = col.Collector(db.connect(db_path), DEMO_KEY, api, clock=clock)
    c2.start_session()
    first = c2.conn.execute("SELECT end_reason FROM collection_sessions WHERE session_id = 1").fetchone()
    assert first[0] == "crash_or_killed"
    ed = c2.conn.execute("SELECT category, category_reason FROM editors").fetchone()
    assert tuple(ed) == ("unknown", "unresolved_at_shutdown")


def test_other_key_or_uninitialised_database_is_refused(db_path, api, tmp_path):
    with pytest.raises(col.SetupError, match="key"):
        col.Collector(db.connect(db_path), b"another-key-0123456789", api)
    with pytest.raises(col.SetupError, match="initialised"):
        col.Collector(db.create(tmp_path / "empty.sqlite"), DEMO_KEY, api)
    with pytest.raises(col.SetupError, match="already"):
        col.initialise(db_path, DEMO_KEY, "assessed", "x", START + 999, api=api)


def test_time_limit_stops_inside_a_long_connection(db_path, api, clock):
    def opener(last_id, since, ua):
        def endless():
            n = 200
            while True:
                n += 1
                clock.t += 1
                yield from sse([(f"pos-{n}", make_event(n))])
        return endless()

    c = col.Collector(db.connect(db_path), DEMO_KEY, api, opener=opener, clock=clock)
    assert c.run(max_seconds=30) == "time_limit"
    assert 25 <= count(c, "edits") <= 31


def test_api_waits_and_retries_on_http_429():
    import io
    import urllib.error
    from wikimon.mwapi import MwApi
    calls, slept = [], []

    def fetch(url, ua, timeout):
        calls.append(ua)
        if len(calls) < 3:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"Retry-After": "7"}, io.BytesIO())
        return {"query": {}}

    api = MwApi("UA (contact: x)", fetch_json=fetch, sleep=slept.append, delay_s=0)
    assert api.get("enwiki", {"action": "query"}) == {"query": {}}
    assert len(calls) == 3 and slept.count(7.0) == 2
    slow = MwApi("UA", fetch_json=lambda *a: {"query": {}}, sleep=lambda s: None, delay_s=1.0)
    slow._delay_s = 10.0                                   # as after several 429s
    for _ in range(40):
        slow.get("enwiki", {"action": "query"})
    assert slow._delay_s == 1.0                            # back to the normal pace
    assert "python-urllib" not in config.user_agent("x")


def test_temporary_account_pattern_from_live_siteinfo_shape():
    from wikimon.editors import temp_prefixes_from_siteinfo, classify_name
    live = {"query": {"autocreatetempuser": {"enabled": True, "matchPatterns": ["~2$1"]}}}
    prefixes = temp_prefixes_from_siteinfo(live)
    assert prefixes == ("~2",)
    assert classify_name("~2026-12345-67", prefixes) == "temporary"
    assert classify_name("~Tilde", prefixes) == "pending"


def test_stream_times_parse_with_any_fraction_length():
    assert events.parse_dt("2026-10-20T16:05:01Z") == events.parse_dt("2026-10-20T16:05:01.000Z")
    assert abs(events.parse_dt("2026-10-20T16:05:01.12Z") - events.parse_dt("2026-10-20T16:05:01.120Z")) < 1e-6
    assert events.parse_dt("2026-10-20T16:05:01.1234567Z") > events.parse_dt("2026-10-20T16:05:01Z")


def test_drain_closes_collection_and_labels_every_edit_without_stream(collector, api, clock, db_path):
    import threading
    feed(collector, make_event(300, ts=int(START + 100)), make_event(301, ts=int(START + 200)),
         make_event(302, user="Pending", ts=int(START + 300)))
    api.tags[301] = ["mw-reverted"]
    collector.commit(force=True)
    clock.t += 1                     # stream stopped; "Pending" was never resolved
    collector.end_session("interrupted")
    end_ts = clock.t
    conn = db.connect(db_path)
    info = col.close_collection(conn, clock=clock)
    assert info["edits_at_close"] == "3"
    assert info["last_edit_event_iso"].startswith(col._iso(START + 300)[:19])
    assert float(db.get_meta(conn, "collection_end")) == end_ts
    # no resolver ran in this test, so both names were still pending at the stop
    assert conn.execute("SELECT COUNT(*) FROM editors WHERE category = 'pending'").fetchone()[0] == 0
    assert {tuple(r) for r in conn.execute("SELECT category, category_reason FROM editors")} == \
        {("unknown", "unresolved_at_shutdown")}
    # the stream collector can never run on this database again (no backfill after the cutoff)
    with pytest.raises(col.SetupError, match="closed"):
        col.Collector(db.connect(db_path), DEMO_KEY, api, clock=clock)
    # a second close keeps the first cutoff
    clock.t += 999
    assert col.close_collection(conn, clock=clock)["collection_end_iso"] == info["collection_end_iso"]

    stop = threading.Event()
    seen = []

    def report(left):
        seen.append(left)
        clock.t += 3600              # each poll an hour later
    labeller = LabelWorker(conn, api, clock=clock)
    assert col.drain_labels(labeller, stop, poll_s=0, report=report) == "labels_complete"
    labels = dict(conn.execute("SELECT rev_id, state FROM edit_labels").fetchall())
    assert labels == {300: "tag_not_observed", 301: "tag_observed", 302: "tag_not_observed"}
    ages = [r[0] for r in conn.execute("SELECT observation_age_s FROM edit_labels")]
    assert all(config.LABEL_OPEN_S <= a <= config.LABEL_CLOSE_S for a in ages)
    assert seen[-1] == 0 and seen[0] == 3
    assert count(collector, "stream_connections") == 0 and count(collector, "edits") == 3


def test_drain_refuses_while_stream_collector_is_running(collector, clock, db_path):
    feed(collector, make_event(310))          # heartbeat just written, session not ended
    with pytest.raises(col.SetupError, match="running"):
        col.close_collection(db.connect(db_path), clock=clock)
    clock.t += col.RUNNING_HEARTBEAT_S + 1    # killed without a clean stop
    info = col.close_collection(db.connect(db_path), clock=clock)
    reason = collector.conn.execute("SELECT end_reason FROM collection_sessions").fetchone()[0]
    assert reason == "crash_or_killed" and info["edits_at_close"] == "1"
