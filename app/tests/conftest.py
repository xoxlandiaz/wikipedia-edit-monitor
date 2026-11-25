"""A live database fed by the real collector from synthetic events, and small models fitted on synthetic features."""
import itertools
import signal
import socket

import numpy as np
import pytest

from analysis import detectors, lagged
from analysis.tests.test_q2 import frame
from app import bundle, live_db, scoring, web
from wikimon import collector as col
from wikimon.pseudonym import load_key
from wikimon.tests.conftest import START, FakeApi, FakeClock, sse

PARAMS = {"baseline": dict(max_edits_7d=2, min_removed=0.2, min_tag_share=0.3),
          "iforest": dict(max_samples=64, max_features=1.0), "lof": dict(n_neighbors=5)}


@pytest.fixture(autouse=True)
def signals():
    """`main` replaces the handlers of the process."""
    before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    yield
    for s, handler in before.items():
        signal.signal(s, handler)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("a test tried to use the network")
    monkeypatch.setattr(socket.socket, "connect", refuse)


class OneCluster:
    def assign(self, x):
        return np.zeros(len(x), dtype=int)


def small_models(seed):
    train = frame(200, seed)
    return {m: detectors.fit(m, p, train, "ruwiki", 2) for m, p in PARAMS.items()}


@pytest.fixture(scope="session")
def models():
    """Differently trained models per wiki, so that using the wrong one is noticed."""
    one = OneCluster()
    wikis = {"enwiki": small_models(1), "ruwiki": small_models(2)}
    return bundle.Bundle(wikis, lagged.Models({w: {} for w in wikis}, dict.fromkeys(wikis, one),
                                              dict.fromkeys(wikis, 0.0)),
                         {"status": "draft", "fitted_at": START - 20, "available_at": START - 10,
                          "train_end_ts": START - 30, "chosen": dict.fromkeys(wikis, PARAMS)}, "test")


class Live:
    """The live database of a test with its collector."""

    def __init__(self, folder):
        self.path, self.key = folder / "live.sqlite", folder / "hmac.key"
        self.api, self.clock = FakeApi(), FakeClock()
        live_db.init(self.path, self.key, api=self.api, now=lambda: START)
        self.conn = live_db.open_live(self.path)
        self.ids = itertools.count(1)

    def stream(self, *events, before=None):
        """Run the collector over one connection that delivers these events; `before` opens the first attempt."""
        attempts = iter([before] if before else [])
        left = len(events)

        def opener(*_):
            fail = next(attempts, None)
            if fail is not None:
                raise fail
            return iter(sse([(f"id{next(self.ids)}", e) for e in events]))

        c = col.Collector(self.conn, load_key(self.key), self.api, opener=opener, clock=self.clock)
        handle = c.handle

        def counted(*args):                 # the last event ends the run
            nonlocal left
            handle(*args)
            left -= 1
            if left == 0:
                c.stop.set()
        c.handle = counted
        c.run()
        return c

    def score(self, models, **kw):
        return scoring.score_pending(self.conn, models, **kw)

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def scores(self):
        return {tuple(r)[:3]: r[3] for r in self.conn.execute(
            "SELECT wiki, rev_id, model_version, score FROM edit_scores")}


@pytest.fixture
def live(tmp_path):
    out = Live(tmp_path)
    yield out
    out.conn.close()


@pytest.fixture
def client(live, models):
    return web.create_app(models, live.path, clock=lambda: START + 300).test_client()
