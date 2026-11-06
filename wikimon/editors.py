"""Editor category (permanent / temporary / IP-based / unknown) and bot group membership.

Temporary accounts and IP addresses are recognised from the name form. Any other name is
treated as a permanent account only after the MediaWiki API confirms the account exists.
Raw names are kept in memory only until that check; the database stores the pseudonym.
"""
import ipaddress
import json
import logging
import queue
import threading
import time

from . import config
from .mwapi import is_network_down

log = logging.getLogger(__name__)

FALLBACK_TEMP_PREFIXES = ("~",)


def temp_prefixes_from_siteinfo(data):
    """Prefixes of temporary-account names from meta=siteinfo&siprop=autocreatetempuser."""
    info = data.get("query", {}).get("autocreatetempuser", {})
    if not info.get("enabled"):
        return ()
    patterns = (info.get("matchPatterns") or info.get("matchPattern")
                or info.get("genPattern") or [])
    if isinstance(patterns, str):
        patterns = [patterns]
    prefixes = tuple(sorted({p.split("$1")[0] for p in patterns if p.split("$1")[0]}))
    return prefixes


def fetch_temp_prefixes(api, wiki):
    try:
        data = api.get(wiki, {"action": "query", "meta": "siteinfo", "siprop": "autocreatetempuser"})
        prefixes = temp_prefixes_from_siteinfo(data)
        return prefixes, json.dumps(data.get("query", {}).get("autocreatetempuser", {}))
    except Exception as exc:
        log.warning("siteinfo for %s failed (%s); using fallback prefix", wiki, exc)
        return FALLBACK_TEMP_PREFIXES, "fallback"


def classify_name(name, temp_prefixes):
    """Category from the name form alone; 'pending' means an API check is needed."""
    if any(name.startswith(p) for p in temp_prefixes):
        return "temporary"
    try:
        ipaddress.ip_address(name)
        return "ip"
    except ValueError:
        return "pending"


def parse_users(data, names):
    """Map each requested name to (category, reason, groups_bot) from a list=users response."""
    query = data.get("query", {})
    renamed = {n["to"]: n["from"] for n in query.get("normalized", [])}
    out = {}
    for user in query.get("users", []):
        name = renamed.get(user.get("name"), user.get("name"))
        if user.get("missing") or user.get("invalid") or not user.get("userid"):
            out[name] = ("unknown", "user_not_found", None)
        else:
            out[name] = ("permanent", None, int("bot" in user.get("groups", [])))
    return {n: out.get(n, ("unknown", "not_in_response", None)) for n in names}


class EditorResolver:
    def __init__(self, conn, api, clock=time.time):
        self.conn = conn
        self.api = api
        self.clock = clock
        self.queue = queue.Queue()
        self._attempts = {}

    def submit(self, wiki, name, editor_id):
        self.queue.put((wiki, name, editor_id))

    def _update(self, wiki, editor_id, category, reason, groups_bot):
        self.conn.execute(
            "UPDATE editors SET category = ?, category_reason = ?, groups_bot = ?, resolved_at = ? "
            "WHERE wiki = ? AND editor_id = ? AND category = 'pending'",
            (category, reason, groups_bot, self.clock(), wiki, editor_id))

    def resolve(self, wiki, items):
        names = [name for name, _ in items]
        try:
            data = self.api.get(wiki, {"action": "query", "list": "users",
                                       "ususers": "|".join(names), "usprop": "groups"})
            results = parse_users(data, names)
        except Exception as exc:
            log.warning("user lookup failed for %s (%d names): %s", wiki, len(names), exc)
            if is_network_down(exc):         # nothing was asked; keep the names, spend no attempt
                for name, editor_id in items:
                    self.queue.put((wiki, name, editor_id))
                return True
            for name, editor_id in items:
                key = (wiki, editor_id)
                self._attempts[key] = self._attempts.get(key, 0) + 1
                if self._attempts[key] >= config.USER_MAX_ATTEMPTS:
                    self._update(wiki, editor_id, "unknown", "user_lookup_failed", None)
                    self._attempts.pop(key)
                else:
                    self.queue.put((wiki, name, editor_id))
            self.conn.commit()
            return False
        for name, editor_id in items:
            self._attempts.pop((wiki, editor_id), None)
            self._update(wiki, editor_id, *results[name])
        self.conn.commit()
        return False

    def drain(self, max_items=None):
        """Resolve everything currently queued (in batches per wiki)."""
        pending = {}
        n = 0
        while max_items is None or n < max_items:
            try:
                wiki, name, editor_id = self.queue.get_nowait()
            except queue.Empty:
                break
            pending.setdefault(wiki, {})[editor_id] = name
            n += 1
        network_down = False
        for wiki, by_id in pending.items():
            items = [(name, eid) for eid, name in by_id.items()]
            for i in range(0, len(items), config.USER_BATCH):
                if network_down:               # don't hammer a dead network; requeue the rest
                    for name, eid in items[i:i + config.USER_BATCH]:
                        self.queue.put((wiki, name, eid))
                    continue
                network_down = self.resolve(wiki, items[i:i + config.USER_BATCH])
        return n

    def run(self, stop: threading.Event):
        while not stop.is_set():
            stop.wait(config.USER_FLUSH_S)
            try:
                self.drain(max_items=config.USER_BATCH * 20)
            except Exception:
                log.exception("editor resolver error")
        try:
            self.drain()          # names still queued at shutdown would otherwise be lost
        except Exception:
            log.exception("editor resolver error at shutdown")
