"""Server-sent events parsing, scope filter and validation of recentchange events."""
import re
from datetime import datetime

from . import config


def iter_sse(lines):
    """Yield (event_id, data) from an iterable of SSE byte or str lines."""
    event_id, data = None, []
    for raw in lines:
        line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        line = line.rstrip("\r\n")
        if not line:
            if data:
                yield event_id, "\n".join(data)
            event_id, data = None, []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]
        if field == "data":
            data.append(value)
        elif field == "id":
            event_id = value
    if data:
        yield event_id, "\n".join(data)


def parse_dt(value):
    """ISO 8601 stream time (e.g. 2026-10-20T16:05:01.123Z) to Unix seconds."""
    value = value.replace("Z", "+00:00")
    # Python 3.10 accepts only 3- or 6-digit fractions: pad or cut to 6 digits
    m = re.match(r"^(.*T\d\d:\d\d:\d\d)(?:\.(\d+))?(.*)$", value)
    if m and m.group(2):
        value = f"{m.group(1)}.{m.group(2)[:6].ljust(6, '0')}{m.group(3)}"
    return datetime.fromisoformat(value).timestamp()


def in_scope(ev):
    return (ev.get("wiki") in config.WIKIS and ev.get("namespace") == config.NAMESPACE
            and ev.get("type") in config.EDIT_TYPES)


def _int(v, positive=False):
    return isinstance(v, int) and not isinstance(v, bool) and (v > 0 if positive else True)


def validate(ev):
    """Return None for a valid in-scope event, otherwise a reason code for quarantine."""
    meta = ev.get("meta")
    if not isinstance(meta, dict) or not isinstance(meta.get("id"), str) or not meta["id"]:
        return "missing_event_id"
    try:
        parse_dt(meta["dt"])
    except (KeyError, TypeError, ValueError):
        return "bad_meta_dt"
    if not _int(ev.get("timestamp"), positive=True):
        return "bad_timestamp"
    if not isinstance(ev.get("user"), str) or not ev["user"].strip():
        return "missing_user"
    rev = ev.get("revision")
    if not isinstance(rev, dict) or not _int(rev.get("new"), positive=True):
        return "bad_revision"
    if ev["type"] == "edit" and not _int(rev.get("old"), positive=True):
        return "bad_old_revision"
    if not isinstance(ev.get("title"), str) or not ev["title"]:
        return "missing_title"
    if not isinstance(ev.get("bot"), bool):
        return "bad_bot_flag"
    length = ev.get("length", {})
    if not isinstance(length, dict) or any(
            v is not None and not _int(v) for v in (length.get("old"), length.get("new"))):
        return "bad_length"
    return None
