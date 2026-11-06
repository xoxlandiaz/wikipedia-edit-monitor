import json

import pytest

from wikimon import collector as col
from wikimon import db
from wikimon.pseudonym import DEMO_KEY

START = 1_800_000_000.0          # fixed approved collection start for tests


class FakeClock:
    def __init__(self, t=START + 60):
        self.t = t

    def __call__(self):
        return self.t


class FakeApi:
    """Answers the three API calls the collector makes."""
    user_agent = "test-agent"

    def __init__(self):
        self.users = {}           # name -> groups (registered accounts)
        self.tags = {}            # rev_id -> tags
        self.missing_revs = set()
        self.fail = 0             # number of next calls that raise
        self.fail_exc = None      # what they raise (default: an OSError)
        self.calls = []
        self.on_call = None

    def get(self, wiki, params):
        self.calls.append((wiki, params))
        if self.on_call:
            self.on_call()
        if self.fail:
            self.fail -= 1
            raise self.fail_exc or OSError("request failed")
        if params.get("meta") == "siteinfo":
            return {"query": {"autocreatetempuser": {"enabled": True, "genPattern": "~$1",
                                                     "matchPattern": ["~2$1"]}}}
        if params.get("list") == "users":
            out = []
            for name in params["ususers"].split("|"):
                if name in self.users:
                    out.append({"userid": 1, "name": name, "groups": self.users[name]})
                else:
                    out.append({"name": name, "missing": True})
            return {"query": {"users": out}}
        if params.get("prop") == "revisions":
            ids = [int(x) for x in params["revids"].split("|")]
            pages = [{"pageid": 1000 + i, "revisions": [{"revid": i, "tags": self.tags.get(i, [])}]}
                     for i in ids if i not in self.missing_revs]
            bad = {str(i): {"revid": i, "missing": True} for i in ids if i in self.missing_revs}
            return {"query": {"pages": pages, "badrevids": bad}}
        raise AssertionError(params)


def make_event(rev, wiki="enwiki", user="Alice", ts=None, **over):
    ts = int(START + 100) if ts is None else ts
    ev = {"meta": {"id": f"evt-{wiki}-{rev}", "dt": _iso(ts + 1), "domain": f"{wiki[:2]}.wikipedia.org"},
          "type": "edit", "namespace": 0, "title": f"Page {rev % 3}", "comment": "fix typo",
          "timestamp": ts, "user": user, "bot": False, "minor": False,
          "length": {"old": 100, "new": 120}, "revision": {"old": rev - 1, "new": rev}, "wiki": wiki}
    ev.update(over)
    return ev


def _iso(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def sse(events_with_ids):
    lines = []
    for event_id, ev in events_with_ids:
        lines += [b"event: message\n", f"id: {event_id}\n".encode(),
                  f"data: {json.dumps(ev, ensure_ascii=False)}\n".encode(), b"\n"]
    return lines


@pytest.fixture
def api():
    return FakeApi()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def db_path(tmp_path, api):
    path = tmp_path / "test.sqlite"
    col.initialise(path, DEMO_KEY, "smoke_test", "test@example.org", START, api=api).close()
    return path


@pytest.fixture
def collector(db_path, api, clock):
    c = col.Collector(db.connect(db_path), DEMO_KEY, api, clock=clock)
    c.start_session()
    return c
