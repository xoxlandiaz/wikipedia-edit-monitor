"""New record to review queue, and what happens when something is wrong."""
import dataclasses
import hashlib
import json
import os
import re
import signal
import socket
import sqlite3
import threading
import time
from datetime import datetime, timezone

import joblib
import numpy as np
import pytest
import sklearn

from analysis import features
from app import __main__ as cli
from app import bundle, collecting, config, live_db, queries, scoring, web
from wikimon import config as collector_config
from wikimon import db
from wikimon.collector import initialise
from wikimon.pseudonym import DEMO_KEY, load_key
from wikimon.tests.conftest import START, FakeApi, make_event, sse

T = int(START + 50)          # edit time; the collector's clock in the tests says START + 60


def ev(rev, **over):
    return make_event(rev, ts=T, **over)


def queue(client, **args):
    return client.get("/api/queue", query_string=args).json["edits"]


def token(client, path):
    return re.search(r'name="csrf" value="(\w+)"', client.get(path).text).group(1)


# --- new record, end to end -------------------------------------------------------------------

def test_new_edit_is_collected_scored_shown_and_judged(live, models, client):
    assert queue(client) == []
    live.stream(ev(10, user="~2026-1", comment="", title="Example <b>page</b>"))
    assert live.count("edits") == 1 and queue(client) == []          # stored, not scored yet
    assert live.score(models) == (1, [])
    row, = queue(client)
    # temporary account, few edits, no summary: three signs of five
    assert (row["rev_id"], row["category"], row["score"]) == (10, "temporary", 3.0)
    assert "Example &lt;b&gt;page&lt;/b&gt;" in client.get("/queue").text

    path = "/edit/enwiki/10"
    page = client.get(path).text
    assert page.count("YES:") == 3 and "diff=10&amp;oldid=9" in page
    done = client.post(path + "/judgement", data={"csrf": token(client, path), "judgement": "harmful"},
                       follow_redirects=True)
    assert done.status_code == 200 and "Judgement stored." in done.text
    assert queue(client)[0]["judgement"] == "harmful"


def test_another_new_edit_changes_the_queue(live, models, client):
    live.stream(ev(10, user="~2026-1"))
    live.score(models)
    live.stream(ev(11, user="~2026-2", comment="", length={"old": 100, "new": 10}))
    live.score(models)
    assert [r["rev_id"] for r in queue(client)] == [11, 10]          # more signs, so it goes first
    assert queue(client, wiki="ruwiki") == []


def test_command_line_scores_what_was_collected(live, models, monkeypatch, capsys):
    live.stream(ev(10), ev(11))
    monkeypatch.setattr(bundle, "load", lambda path, **kw: models)
    assert cli.main(["score", "--db", str(live.path)]) == 0
    assert "scored 2 edits, 0 failed" in capsys.readouterr().out


# --- running collector --------------------------------------------------------------------------

def runner_for(live, state, *events):
    """A runner whose stream delivers these events and then asks it to stop."""
    def opener(*_):
        yield from sse([(f"r{i}", e) for i, e in enumerate(events)])
        runner.stop()
        yield from sse([("end", {"wiki": "other"})])
    runner = collecting.Runner(live.path, load_key(live.key), state, api=live.api, opener=opener)
    return runner


def test_runner_collects_resolves_new_accounts_and_closes_the_session(live, models):
    live.api.users["Anna"] = ["user"]
    state = {}
    assert runner_for(live, state, ev(10, user="Anna")).run() == "stopped"
    assert state == {} and live.count("edits") == 1
    assert live.conn.execute("SELECT category FROM editors").fetchone()[0] == "permanent"
    assert live.conn.execute("SELECT end_reason FROM collection_sessions").fetchone()[0] == "stopped"


def test_runner_stopped_before_it_started_collects_nothing(live):
    runner = runner_for(live, {}, ev(10))
    runner.stop()
    assert runner.run() == "stopped" and live.count("collection_sessions") == 0


def test_collector_failure_is_shown_on_the_monitor(live, models):
    state = {}
    live.path.rename(live.path.with_name("gone.sqlite"))
    assert runner_for(live, state).run() == "error"
    live.path.with_name("gone.sqlite").rename(live.path)
    pages = web.create_app(models, live.path, state).test_client()
    for page in ("/", "/monitor"):
        assert "The collector stopped: LiveDbError" in pages.get(page).text


def test_failed_collector_is_not_shown_as_running_and_stops_its_workers(live, monkeypatch):
    state = {}
    runner = runner_for(live, state, ev(10))
    monkeypatch.setattr(collecting.Collector, "end_session", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    assert runner.run() == "error" and "disk full" in state["collector_error"]
    now = time.time()
    assert queries.health(live.conn, now)["collector_running"] is True           # the session was not closed
    assert queries.health(live.conn, now, state)["collector_running"] is False
    assert runner.collector.stop.is_set()


def test_collect_reports_failure(live, monkeypatch):
    monkeypatch.setattr(collecting.Runner, "run", lambda self, s: self.state.update(collector_error="x") or "error")
    assert cli.main(["collect", "--db", str(live.path), "--key-file", str(live.key)]) == 1
    monkeypatch.setattr(collecting.Runner, "run", lambda self, s: "time_limit")
    assert cli.main(["collect", "--db", str(live.path), "--key-file", str(live.key)]) == 0


def test_lock_does_not_depend_on_the_name_of_the_file(live, tmp_path):
    link = tmp_path / "link.sqlite"
    link.symlink_to(live.path)
    lock = collecting.Lock(live.path)
    with pytest.raises(live_db.LiveDbError, match="already running"):
        collecting.Lock(link)
    lock.release()


def test_kill_during_init_leaves_nothing_that_blocks_the_next_start(tmp_path, monkeypatch):
    def killed(path, *_, **__):
        db.create(path).close()
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(5)
    args = ["init", "--db", str(tmp_path / "a.sqlite"), "--key-file", str(tmp_path / "k.key")]
    with monkeypatch.context() as m:
        m.setattr(live_db, "initialise", killed)
        with pytest.raises(SystemExit, match="interrupted"):
            cli.main(args)
    assert [p.name for p in tmp_path.iterdir()] == ["k.key"]


def test_second_interrupt_while_stopping_is_ignored(live, models, monkeypatch):
    monkeypatch.setattr(bundle, "load", lambda path, **kw: models)

    class FakeServer:
        server_port = 0

        def __init__(self, *_, **__):
            pass

        def serve_forever(self):
            os.kill(os.getpid(), signal.SIGINT)
            time.sleep(5)

        def shutdown(self):
            pass
    monkeypatch.setattr("werkzeug.serving.make_server", FakeServer)
    stopped = []

    def again(self):
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(0.1)
        stopped.append(1)
    monkeypatch.setattr(collecting.Runner, "run", lambda self, s=None: time.sleep(1) or "stopped")
    monkeypatch.setattr(collecting.Runner, "stop", again)
    with pytest.raises(SystemExit, match="interrupted"):
        cli.main(["run", "--db", str(live.path), "--key-file", str(live.key)])
    assert stopped == [1]
    collecting.Lock(live.path).release()


def test_second_collector_is_refused(live, models, monkeypatch, capsys):
    lock = collecting.Lock(live.path)
    for cmd in (["collect"], ["run", "--port", "0"]):
        monkeypatch.setattr(bundle, "load", lambda path, **kw: models)
        with pytest.raises(SystemExit, match="already running"):
            cli.main([*cmd, "--db", str(live.path), "--key-file", str(live.key)])
    assert live.count("collection_sessions") == 0
    lock.release()
    collecting.Lock(live.path).release()


def test_wrong_or_missing_key_is_explained_before_anything_starts(live, tmp_path):
    with pytest.raises(live_db.LiveDbError, match="is missing"):
        collecting.load_checked_key(live.path, tmp_path / "none.key")
    other = tmp_path / "other.key"
    other.write_bytes(b"x" * 32)
    with pytest.raises(live_db.LiveDbError, match="does not match"):
        collecting.load_checked_key(live.path, other)
    assert collecting.load_checked_key(live.path, live.key) == load_key(live.key)


def test_run_serves_collects_and_scores_until_stopped(live, models, monkeypatch):
    """`python -m app run` without network: the fake server asks the pages, then stops."""
    seen = {}
    event = ev(10, user="~2026-1")
    live_stop = threading.Event()

    def opener(*_):
        yield from sse([("a", event)])
        live_stop.wait(20)
        yield from sse([("b", {"wiki": "other"})])
    # this collector runs on the real clock, which is earlier than START
    usable = dataclasses.replace(models, info={**models.info, "available_at": 0})
    monkeypatch.setattr(bundle, "load", lambda path, **kw: usable)
    monkeypatch.setattr(config, "SCORE_EVERY_S", 0.05)
    monkeypatch.setattr(config, "PENDING_HOURS", 10 ** 6)
    original = collecting.Runner.__init__
    monkeypatch.setattr(collecting.Runner, "__init__", lambda self, path, key, state: original(
        self, path, key, state, api=live.api, opener=opener))

    class FakeServer:
        server_port = 0

        def __init__(self, host, port, app, threaded, **_):
            assert host == "127.0.0.1"
            self.client = app.test_client()

        def serve_forever(self):
            end = time.time() + 15
            while time.time() < end and not seen.get("edits"):
                seen.update(self.client.get("/api/queue?hours=168").json)
                seen["running"] = self.client.get("/api/status").json["collector_running"]
                time.sleep(0.05)
            live_stop.set()

        def shutdown(self):
            pass
    monkeypatch.setattr("werkzeug.serving.make_server", FakeServer)
    assert cli.main(["run", "--db", str(live.path), "--key-file", str(live.key)]) == 0
    assert [e["rev_id"] for e in seen["edits"]] == [10] and seen["running"] is True
    assert live.conn.execute("SELECT end_reason FROM collection_sessions").fetchone()[0] == "stopped"
    collecting.Lock(live.path).release()                    # free again


def test_collector_ending_by_itself_stops_everything(live, models, monkeypatch):
    """A page without collection would look alive; the process ends, so that a service manager starts it again.
    The real server: the collector may end before it serves."""
    monkeypatch.setattr(bundle, "load", lambda path, **kw: models)
    monkeypatch.setattr(collecting.Runner, "run", lambda self, s=None: "error")
    started = time.monotonic()
    with pytest.raises(SystemExit, match="ended by itself"):
        cli.main(["run", "--port", "0", "--db", str(live.path), "--key-file", str(live.key)])
    assert time.monotonic() - started < 10
    collecting.Lock(live.path).release()                    # the lock ended with the run


def test_busy_port_stops_before_a_session_is_opened(live, models, monkeypatch):
    monkeypatch.setattr(bundle, "load", lambda path, **kw: models)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        with pytest.raises((SystemExit, OSError)):
            cli.main(["run", "--port", str(taken.getsockname()[1]), "--db", str(live.path),
                      "--key-file", str(live.key)])
    assert live.count("collection_sessions") == 0


def test_worker_scores_reports_and_recovers(live, models, monkeypatch):
    live.stream(ev(10), ev(11))
    monkeypatch.setattr(config, "SCORE_EVERY_S", 0.02)
    monkeypatch.setattr(config, "PENDING_HOURS", 10 ** 6)
    original = features.as_of
    stop, state, attempts, errors = threading.Event(), {}, [], []

    def broken(conn, wiki, rev_id, m):
        attempts.append(rev_id)
        if rev_id == 11:
            raise ValueError("broken")
        return original(conn, wiki, rev_id, m)

    def opens():
        if not errors:
            errors.append(1)
            raise sqlite3.OperationalError("disk")
        assert "disk" in state["error"]
        return live_db.open_live(live.path)
    monkeypatch.setattr(features, "as_of", broken)
    thread = threading.Thread(target=scoring.worker, args=(opens, models, stop, state))
    thread.start()
    end = time.time() + 10
    while time.time() < end and state.get("failed") != 1:
        time.sleep(0.02)
    time.sleep(0.2)
    stop.set()
    thread.join(5)
    assert not thread.is_alive() and state["error"] is None and state["failed"] == 1
    assert attempts.count(11) == 1 and {r for _, r, _ in live.scores()} == {10}      # not tried again and again


# --- collection: duplicates, bad events, network ----------------------------------------------

def test_repeated_delivery_gives_one_edit_and_one_score_per_method(live, models):
    live.stream(ev(10), ev(10))
    live.stream(ev(10))
    live.score(models)
    assert live.count("edits") == 1 and live.count("edit_scores") == len(config.METHODS)


def test_bad_event_is_quarantined_and_the_next_one_still_scored(live, models):
    live.stream(ev(10, user=""), ev(11, revision={"old": 1, "new": "x"}), ev(12))
    assert live.score(models) == (1, [])
    assert {r[0] for r in live.conn.execute("SELECT reason FROM quarantine")} == {"missing_user", "bad_revision"}


def test_lost_connection_is_recorded_and_collection_goes_on(live, models, monkeypatch):
    monkeypatch.setattr(collector_config, "RECONNECT_MAX_S", 0)
    live.stream(ev(10), before=OSError("no network"))
    assert [r[0] for r in live.conn.execute("SELECT end_reason FROM stream_connections ORDER BY 1")] == [
        "network: OSError", "stopped"]
    assert live.score(models) == (1, [])


# --- scoring ----------------------------------------------------------------------------------

def test_bots_known_at_receipt_are_not_scored(live, models):
    live.stream(ev(10, bot=True), ev(11, user="Helper"), ev(12, user="Person"), ev(13, user="Late"))
    live.conn.execute("UPDATE editors SET category = 'permanent', groups_bot = 0, resolved_at = ?", (START + 1,))
    who = dict(live.conn.execute("SELECT rev_id, editor_id FROM edits").fetchall())
    for rev, when in ((11, START + 1), (13, START + 999)):      # 13 became known as a bot after its receipt
        live.conn.execute("UPDATE editors SET groups_bot = 1, resolved_at = ? WHERE editor_id = ?", (when, who[rev]))
    live.score(models)
    assert {r for _, r, _ in live.scores()} == {12, 13}


def test_each_wiki_is_scored_by_its_own_models(live, models):
    live.stream(ev(10, comment=""), ev(10, wiki="ruwiki", comment="", meta=None) | {
        "meta": {"id": "ru", "dt": "2027-01-15T08:00:51.000Z", "domain": "ru.wikipedia.org"}})
    live.score(models)
    got = live.scores()
    for wiki in config.WIKIS:
        row = scoring.to_frame([features.as_of(live.conn, wiki, 10, models.lagged)])
        for m in config.METHODS:
            assert got[wiki, 10, models.version(wiki, m)] == pytest.approx(models.models[wiki][m].score(row)[0])
    assert got["enwiki", 10, models.version("enwiki", "iforest")] != got["ruwiki", 10, models.version("ruwiki", "iforest")]


def test_score_does_not_depend_on_rows_received_later(live, models):
    live.stream(ev(10, user="Anna"))
    live.score(models)
    before = live.scores()
    live.clock.t += 60
    live.stream(ev(11, user="Anna", length={"old": 5000, "new": 1}), ev(12, user="Anna"))
    live.conn.execute("INSERT INTO edit_labels VALUES ('enwiki', 10, 'tag_observed', NULL, ?, 172900, 1)",
                      (live.clock.t,))
    live.conn.execute("UPDATE editors SET category = 'permanent', groups_bot = 0, resolved_at = ?", (live.clock.t,))
    live.conn.execute("DELETE FROM edit_scores")
    live.score(models)
    assert {k: v for k, v in live.scores().items() if k[1] == 10} == pytest.approx(before)


def test_edit_received_before_the_models_were_available_is_not_scored(live, models):
    live.stream(ev(10))
    later = dataclasses.replace(models, digest="newer", info={**models.info, "available_at": START + 61})
    assert live.score(later) == (0, [])                          # a replacement does not rescore the past
    live.clock.t += 5
    live.stream(ev(11))
    assert live.score(later) == (1, []) and {r for _, r, _ in live.scores()} == {11}
    row = live.conn.execute("SELECT * FROM models WHERE model_version = ?", (later.version("enwiki", "lof"),)).fetchone()
    assert (row["fitted_at"], row["available_at"], row["train_end_ts"]) == (START - 20, START + 61, START - 30)
    assert "draft" in row["notes"]


def test_score_that_is_not_a_number_is_not_stored(live, models, monkeypatch):
    live.stream(ev(10), ev(11))
    original = models.models["enwiki"]["lof"]

    class Nan:
        def score(self, frame):
            return np.where(frame["rev_id"] == 11, np.nan, original.score(frame))
    monkeypatch.setitem(models.models["enwiki"], "lof", Nan())
    assert live.score(models) == (1, [("enwiki", 11)]) and live.count("edit_scores") == 3


def test_stored_score_is_never_changed(live, models):
    live.stream(ev(10))
    live.score(models)
    live.conn.execute("UPDATE edit_scores SET score = 99")
    live.conn.commit()
    assert live.score(models) == (0, [])
    assert set(live.scores().values()) == {99.0}


def test_second_scorer_does_not_overwrite(live, models):
    live.stream(ev(10))
    live.score(models)
    before = live.scores()
    live.conn.execute("UPDATE edit_scores SET score = 99")
    frame = scoring.to_frame([features.as_of(live.conn, "enwiki", 10, models.lagged)])
    scoring._store_frame(live.conn, models, "enwiki", frame)          # scored by two processes at once
    assert set(live.scores().values()) == {99.0} and live.scores().keys() == before.keys()


def test_one_bad_edit_does_not_stop_the_others(live, models, monkeypatch):
    live.stream(ev(10), ev(11), ev(12))
    original = features.as_of

    def broken(conn, wiki, rev_id, m):
        if rev_id == 11:
            raise ValueError("broken")
        return original(conn, wiki, rev_id, m)
    monkeypatch.setattr(features, "as_of", broken)
    assert live.score(models) == (2, [("enwiki", 11)])
    assert live.score(models, skip={("enwiki", 11)}) == (0, [])
    assert {r for _, r, _ in live.scores()} == {10, 12}


def test_unscorable_row_is_isolated_within_its_batch(live, models, monkeypatch):
    live.stream(ev(10), ev(11))
    original = models.models["enwiki"]["lof"]

    class Breaks:
        def score(self, frame):
            if 11 in set(frame["rev_id"]):
                raise ValueError("bad row")
            return original.score(frame)
    monkeypatch.setitem(models.models["enwiki"], "lof", Breaks())
    assert live.score(models) == (1, [("enwiki", 11)])
    assert {r for _, r, _ in live.scores()} == {10}          # no partial scores of edit 11


def test_backlog_is_scored_in_batches_oldest_first(live, models):
    live.stream(ev(10))
    live.clock.t += 5
    live.stream(ev(11))
    assert live.score(models, limit=1) == (1, []) and {r for _, r, _ in live.scores()} == {10}
    assert live.score(models, since=live.clock.t + 1) == (0, [])
    assert live.score(models) == (1, [])


def test_new_page_without_old_length_is_scored(live, models):
    live.stream(ev(10, type="new", length={"new": 40}, revision={"new": 10}))
    assert live.score(models) == (1, [])


def test_signs_add_up_to_the_baseline_score(live, models):
    live.stream(ev(10, user="~2026-1", comment="", length={"old": 100, "new": 10}), ev(11, user="Anna"),
                ev(12, user="Anna", comment=""))
    live.score(models)
    for rev in (10, 11, 12):
        f = features.as_of(live.conn, "enwiki", rev, models.lagged)
        shown = sum(present for _, present in web.signs(f, models.info["chosen"]["enwiki"]["baseline"]))
        assert shown == live.scores()["enwiki", rev, models.version("enwiki", "baseline")]


# --- queue and pages --------------------------------------------------------------------------

def test_queue_order_period_and_size(live, models, client):
    live.stream(ev(10))
    live.clock.t += 10
    live.stream(ev(11))
    live.score(models)
    live.conn.execute("UPDATE edit_scores SET score = 1")
    live.conn.execute("INSERT INTO edits SELECT wiki, 12, old_rev_id, page_key, page_id, editor_id, 'old', edit_type, "
                      "event_ts, meta_dt_ts, received_ts - 7200, session_id, 0, minor, patrolled, len_old, len_new, "
                      "comment_empty FROM edits WHERE rev_id = 10")
    live.conn.execute("INSERT INTO edit_scores SELECT wiki, 12, model_version, 5, scored_at FROM edit_scores "
                      "WHERE rev_id = 10")
    live.conn.commit()
    assert [r["rev_id"] for r in queue(client)] == [12, 11, 10]      # score, then newest first
    assert [r["rev_id"] for r in queue(client, hours=1)] == [11, 10]
    assert [r["rev_id"] for r in queries.queue(live.conn, models, "enwiki", "lof", 24, 1, START + 300)] == [12]


@pytest.mark.parametrize("query", ["wiki=dewiki", "method=x", "hours=0", "hours=169", "hours=1.5", "hours=-1",
                                   "hours=", "hours=0024", "hours=" + "0" * 400 + "1", "hours=" + "9" * 5006, "hours=%D9%A1", "hours=99999999999999999999", "wiki=' OR 1=1 --"])
def test_invalid_query_is_rejected(client, query):
    reply = client.get("/api/queue?" + query)
    assert reply.status_code == 400 and reply.json["error"]
    assert client.get("/queue?" + query).status_code == 400


def test_judgement_is_validated_and_kept_apart_from_labels(live, models, client):
    live.stream(ev(10))
    live.score(models)
    path, before = "/edit/enwiki/10", features.as_of(live.conn, "enwiki", 10, models.lagged)
    csrf = token(client, path)
    for data, code in (({"csrf": csrf, "judgement": "evil"}, 400), ({"csrf": csrf}, 400),
                       ({"csrf": "x", "judgement": "unsure"}, 400), ({"judgement": "unsure"}, 400)):
        assert client.post(path + "/judgement", data=data).status_code == code
    data = {"csrf": csrf, "judgement": "unsure"}
    assert client.post("/edit/enwiki/999/judgement", data=data).status_code == 404
    assert client.post("/edit/dewiki/10/judgement", data=data).status_code == 400
    assert live.count("patroller_judgements") == 0
    assert client.post(path + "/judgement", data=data).status_code == 302
    assert live.count("patroller_judgements") == 1 and live.count("edit_labels") == 0
    assert features.as_of(live.conn, "enwiki", 10, models.lagged) == before


def test_edit_number_out_of_range_is_not_found(client):
    for rev in (2 ** 63, 10 ** 20):
        assert client.get(f"/edit/enwiki/{rev}").status_code == 404
        assert client.post(f"/edit/enwiki/{rev}/judgement").status_code == 404


def test_only_queue_edits_can_be_judged(live, models, client):
    live.stream(ev(10, bot=True), ev(11))
    live.score(models, limit=0)
    csrf = token(client, "/edit/enwiki/11")
    for rev in (10, 11):                                    # a bot edit; an edit without a score
        assert client.post(f"/edit/enwiki/{rev}/judgement", data={"csrf": csrf, "judgement": "unsure"}).status_code == 400
    assert live.count("patroller_judgements") == 0


def test_tag_outcome_is_hidden_until_this_session_has_judged(live, models, client):
    live.stream(ev(10))
    live.score(models)
    live.conn.execute("INSERT INTO edit_labels VALUES ('enwiki', 10, 'tag_observed', NULL, ?, 172900, 1)", (START + 9,))
    live.conn.execute("INSERT INTO patroller_judgements VALUES (1, 'enwiki', 10, 'unsure', 1, 'someone else')")
    live.conn.commit()
    path = "/edit/enwiki/10"
    assert "tag_observed" not in client.get(path).text
    client.post(path + "/judgement", data={"csrf": token(client, path), "judgement": "harmful"})
    assert "tag_observed" in client.get(path).text


def test_judgement_of_one_wiki_is_not_shown_on_the_other(live, models, client):
    live.stream(ev(10), ev(10, wiki="ruwiki"))
    live.score(models)
    live.conn.execute("INSERT INTO patroller_judgements VALUES (1, 'ruwiki', 10, 'harmful', 1, 'x')")
    live.conn.commit()
    assert queue(client)[0]["judgement"] is None and queue(client, wiki="ruwiki")[0]["judgement"] == "harmful"


def test_security_headers_and_host(client):
    reply = client.get("/")
    assert "default-src 'self'" in reply.headers["Content-Security-Policy"]
    assert "form-action 'self'" in reply.headers["Content-Security-Policy"]
    assert reply.headers["X-Content-Type-Options"] == "nosniff"
    assert "HttpOnly" in reply.headers["Set-Cookie"] and "SameSite=Lax" in reply.headers["Set-Cookie"]
    for page in ("/", "/api/status"):
        assert client.get(page, headers={"Host": "evil.example"}).status_code == 400


def test_warnings_depend_on_what_was_collected_not_on_the_age_of_the_database(live, models):
    def session(start, end):
        live.conn.execute("INSERT INTO collection_sessions (started_at, ended_at, last_heartbeat_at, code_version) "
                          "VALUES (?, ?, ?, 'x')", (start, end, end))
    now = START + 30 * 86400
    session(START, START + 3600)                            # long ago
    assert queries.health(live.conn, now)["history_hours"] == 0
    session(now - 160 * 3600, now - 10)
    h = queries.health(live.conn, now)
    assert h["history_hours"] == pytest.approx(160, abs=0.01) and h["history_complete"] is True
    assert h["collector_running"] is False
    live.conn.execute("INSERT INTO collection_sessions (started_at, last_heartbeat_at, code_version) VALUES (?, ?, 'x')",
                      (now - 60, now - 5))
    assert queries.health(live.conn, now)["collector_running"] is True
    assert queries.health(live.conn, now + 400)["collector_running"] is False


def test_monitor_reports_the_state_of_collection(live, models, client):
    live.stream(ev(10), ev(11, user=""), ev(12, bot=True))
    s = client.get("/api/status").json
    assert s["waiting_for_score"] == 1 and s["quarantine"] == [{"reason": "missing_user", "n": 1}]
    assert s["collector_running"] is False and s["model_status"] == "draft"
    assert s["labels"][0]["edits"] == 2 and s["bursts"] == {"enwiki": None, "ruwiki": None}
    live.score(models)
    assert client.get("/api/status").json["waiting_for_score"] == 0
    assert "not running" in client.get("/monitor").text and "Draft models" in client.get("/queue").text


def test_burst_compares_the_last_hour_with_the_day_before(live):
    live.stream(ev(10))
    w, now = 900, (int(START // 900) + 100) * 900 + 5

    def fill(window, n):
        for i in range(n):
            rev = window * 1000 + i
            live.conn.execute(
                "INSERT INTO edits SELECT wiki, ?, old_rev_id, page_key, page_id, editor_id, ?, edit_type, event_ts, "
                "meta_dt_ts, ?, session_id, 0, minor, patrolled, len_old, len_new, comment_empty FROM edits "
                "WHERE rev_id = 10", (rev, str(rev), window * w + 1))
    current = int(now // w)
    for k in range(1, 101):
        fill(current - k, 9 if k <= 4 else 4)
    live.conn.execute("DELETE FROM label_queue")
    live.conn.execute("DELETE FROM edits WHERE rev_id = 10")
    assert queries.burst(live.conn, "enwiki", now) is None       # the collector did not run during this time
    live.conn.execute("UPDATE collection_sessions SET started_at = ?, ended_at = ?", (now - 100 * w - 10, now))
    live.conn.execute("SAVEPOINT asleep")                        # the session ran on, but nothing arrived
    live.conn.execute("DELETE FROM edits WHERE received_ts < ?", ((current - 10) * w,))
    assert queries.burst(live.conn, "enwiki", now) is None
    live.conn.execute("ROLLBACK TO asleep")
    b = queries.burst(live.conn, "enwiki", now)
    assert (b["recent"], b["usual"], b["ratio"], b["burst"]) == (9, 4, 2.0, True)


# --- wrong database, wrong models -------------------------------------------------------------

@pytest.mark.parametrize("dataset,closed", [("assessed", False), ("assessed", True), ("smoke_test", True)])
def test_assessed_or_closed_database_is_refused_and_not_touched(tmp_path, models, dataset, closed):
    path = tmp_path / "other.sqlite"
    conn = initialise(path, DEMO_KEY, dataset, "test", START, api=FakeApi())
    if closed:
        db.set_meta(conn, "collection_end", START + 9)
    conn.commit()
    conn.close()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(live_db.LiveDbError, match="own live database"):
        live_db.open_live(path)
    with pytest.raises(live_db.LiveDbError):
        live_db.init(path, tmp_path / "k.key", api=FakeApi())
    assert web.create_app(models, path).test_client().get("/api/queue").status_code == 503
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert [p.name for p in tmp_path.iterdir()] == ["other.sqlite"]


def test_database_closed_in_the_write_ahead_log_is_refused(live):
    other = live_db.open_live(live.path)
    db.set_meta(other, "collection_end", START)
    other.commit()                                               # still only in the -wal file
    with pytest.raises(live_db.LiveDbError, match="closed"):
        live_db.open_live(live.path)
    other.close()


def test_database_caught_in_a_checkpoint_is_read_again(live, monkeypatch):
    original, left = live_db._read_meta, [1, 1]

    def halfway(path):
        if left:
            left.pop()
            raise sqlite3.DatabaseError("database disk image is malformed")
        return original(path)
    monkeypatch.setattr(live_db, "_read_meta", halfway)
    monkeypatch.setattr(live_db, "_checked", set())
    live_db.open_live(live.path).close()
    assert not left


def test_missing_or_broken_database_is_explained(tmp_path, models):
    client = web.create_app(models, tmp_path / "none.sqlite").test_client()
    assert client.get("/").status_code == client.get("/queue").status_code == 503
    assert "python -m app init" in client.get("/api/status").json["error"]
    bad = tmp_path / "bad.sqlite"
    bad.write_text("not a database")
    with pytest.raises(live_db.LiveDbError, match="not a collector database"):
        live_db.open_live(bad)


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_failed_init_leaves_nothing_behind(tmp_path, monkeypatch, error):
    def fail(path, *_, **__):
        db.create(path).close()
        raise error("stopped")
    with monkeypatch.context() as m:
        m.setattr(live_db, "initialise", fail)
        with pytest.raises(error):
            live_db.init(tmp_path / "live.sqlite", tmp_path / "hmac.key", api=FakeApi())
    assert [p.name for p in tmp_path.iterdir()] == ["hmac.key"]
    assert live_db.init(tmp_path / "live.sqlite", tmp_path / "hmac.key", api=FakeApi()) is True
    assert live_db.init(tmp_path / "live.sqlite", tmp_path / "hmac.key", api=FakeApi()) is False


def test_database_error_is_reported_not_raised(live, models, client, monkeypatch):
    def fail(*_, **__):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(queries, "queue", fail)
    reply = client.get("/api/queue")
    assert reply.status_code == 503 and "disk" not in json.dumps(reply.json)


def store(path, models, **over):
    joblib.dump({"models": models.models, "lagged": models.lagged}, path)
    info = {**models.info, "versions": {"sklearn": sklearn.__version__, "numpy": np.__version__},
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), **over}
    bundle.record_path(path).write_text(json.dumps(info))


def test_bundle_is_checked_before_it_is_opened(tmp_path, models, monkeypatch):
    path = tmp_path / "b.joblib"
    with pytest.raises(bundle.BundleError, match="build-models"):
        bundle.load(path)
    store(path, models)
    assert bundle.load(path).version("enwiki", "lof") == "live-enwiki-lof-" + hashlib.sha256(
        path.read_bytes()).hexdigest()[:12]
    monkeypatch.setattr(bundle.joblib, "load", lambda p: pytest.fail("opened an unchecked file"))
    store(path, models, versions={"sklearn": "0.1", "numpy": np.__version__})
    with pytest.raises(bundle.BundleError, match="sklearn 0.1"):
        bundle.load(path)
    store(path, models)
    path.write_bytes(path.read_bytes()[:-1])                     # incomplete download
    with pytest.raises(bundle.BundleError, match="does not match"):
        bundle.load(path)
    for damaged in ("", "[]", "{}"):
        bundle.record_path(path).write_text(damaged)
        with pytest.raises(bundle.BundleError, match="damaged"):
            bundle.load(path)


def test_built_bundle_is_available_only_when_it_exists(tmp_path, models, monkeypatch):
    out = tmp_path / "analysis"
    out.mkdir()
    record = {"drafted_at": "2026-11-25T12:00:00+00:00", "available_at": "2026-11-08T00:00:00+00:00",
              "models_file_sha256": "x", "wikis": {w: {"chosen": {m: {"params": {}} for m in config.METHODS}}
                                                  for w in config.WIKIS}}
    monkeypatch.setattr(bundle.q2, "check_record", lambda *_: None)
    monkeypatch.setattr(bundle.lagged, "load", lambda _: (models.lagged, "x"))
    joblib.dump({w: {**m, "lof_seed_1": "left out"} for w, m in models.models.items()}, out / bundle.q2.MODELS)
    with pytest.raises(bundle.BundleError, match="no Q2 draft"):
        bundle.build(out, tmp_path / "b.joblib")
    now = datetime(2026, 11, 26, tzinfo=timezone.utc)
    for name, status in ((bundle.q2.DRAFT, "draft"), (bundle.q2.RECORD, "frozen")):
        (out / name).write_text(json.dumps(record))
        info = bundle.build(out, tmp_path / "b.joblib", now)
        assert (info["status"], info["available_at"]) == (status, now.timestamp())
        loaded = bundle.load(tmp_path / "b.joblib")
        assert loaded.info == info and set(loaded.models["enwiki"]) == set(config.METHODS)
    assert not list(tmp_path.glob("*.part"))


def test_scoring_everything_goes_on_until_nothing_is_left(monkeypatch):
    left, seen = iter([(500, []), (0, ["bad"]), (1, []), (0, [])]), []
    monkeypatch.setattr(scoring, "score_pending", lambda conn, models, skip: (seen.append(set(skip)), next(left))[1])
    assert cli.score_all(None, None) == (501, {"bad"}) and seen[-1] == {"bad"}


def test_shipped_bundle_loads_and_scores(live):
    """The file in the repository, with the installed versions."""
    shipped = bundle.load()
    shipped.info["available_at"] = shipped.supervised["available_at"] = START
    live.stream(ev(10, user="~2026-1", comment=""), ev(11, wiki="ruwiki"))
    assert live.score(shipped) == (2, []) and live.count("edit_scores") == 2 * len(config.METHODS + config.SUPERVISED)


def test_run_without_models_stops_before_creating_anything(tmp_path):
    with pytest.raises(SystemExit, match="build-models"):
        cli.main(["run", "--db", str(tmp_path / "a.sqlite"), "--key-file", str(tmp_path / "k.key"),
                  "--bundle", str(tmp_path / "none.joblib")])
    assert list(tmp_path.iterdir()) == []
