"""Minimal MediaWiki Action API client: serial requests, User-Agent, maxlag handling."""
import errno
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config

log = logging.getLogger(__name__)


class ApiError(Exception):
    pass


def is_network_down(exc):
    """True when the request never reached Wikimedia (DNS failure, no route, refused, timeout).

    Such failures say nothing about the revision or the API, so callers wait for the network
    instead of spending a retry. HTTP errors (429, 503, ...) are answers and do not count.
    """
    if isinstance(exc, urllib.error.HTTPError):
        return False
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, BaseException):
        exc = exc.reason
    if isinstance(exc, (socket.gaierror, ConnectionError, TimeoutError, socket.timeout)):
        return True
    return isinstance(exc, OSError) and exc.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH,
                                                      errno.ENETDOWN)


def _urlopen_json(url, user_agent, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


class MwApi:
    """One shared client; a lock keeps requests serial across threads."""

    def __init__(self, user_agent, fetch_json=_urlopen_json, sleep=time.sleep,
                 delay_s=config.API_DELAY_S):
        self.user_agent = user_agent
        self._fetch_json = fetch_json
        self._sleep = sleep
        self._delay_s = delay_s
        self._base_delay_s = delay_s
        self._lock = threading.Lock()
        self._last_request = 0.0

    def _fetch_throttled(self, url, wiki):
        """One request; on HTTP 429 wait for Retry-After and slow down before retrying."""
        for attempt in range(config.API_THROTTLE_RETRIES + 1):
            try:
                return self._fetch_json(url, self.user_agent, config.API_TIMEOUT_S)
            except urllib.error.HTTPError as exc:
                if exc.code != 429 or attempt == config.API_THROTTLE_RETRIES:
                    raise
                try:
                    wait = float(exc.headers.get("Retry-After", config.API_THROTTLE_WAIT_S))
                except (TypeError, ValueError):
                    wait = config.API_THROTTLE_WAIT_S
                self._delay_s = min(self._delay_s * 2, 10.0)
                log.warning("HTTP 429 from %s; waiting %.0f s, delay now %.1f s", wiki, wait, self._delay_s)
                self._sleep(wait)
            finally:
                self._last_request = time.time()

    def get(self, wiki, params):
        query = {"format": "json", "formatversion": "2",
                 "maxlag": str(config.API_MAXLAG_S), **params}
        url = config.WIKIS[wiki]["api"] + "?" + urllib.parse.urlencode(query)
        with self._lock:
            for _ in range(config.API_MAXLAG_RETRIES + 1):
                wait = self._last_request + self._delay_s - time.time()
                if wait > 0:
                    self._sleep(wait)
                data = self._fetch_throttled(url, wiki)
                err = data.get("error") if isinstance(data, dict) else None
                if not err:
                    # after 429 slow-downs, return gradually to the normal pace
                    self._delay_s = max(self._base_delay_s, self._delay_s * 0.9)
                    return data
                if err.get("code") == "maxlag":
                    log.info("maxlag on %s, waiting", wiki)
                    self._sleep(config.API_MAXLAG_S)
                    continue
                raise ApiError(err.get("code", "api_error"))
            raise ApiError("maxlag")
