"""The live database: created and filled by the collector, separate from the assessed one."""
import sqlite3
import time
from pathlib import Path

from wikimon import db
from wikimon.collector import SetupError, initialise
from wikimon.pseudonym import create_key, load_key

from . import config


# The 15-minute window counts read a day of edits for every score; the index answers them without the table.
WINDOW_INDEX = "CREATE INDEX IF NOT EXISTS live_windows ON edits(wiki, received_ts, bot_flag, event_ts)"


class LiveDbError(Exception):
    pass


def open_live(path=None):
    """Open the live database, or explain why it must not be used."""
    path = Path(path or config.LIVE_DB)
    if not path.is_file():
        raise LiveDbError(f"{path} not found; run `python -m app init`")
    _refuse_foreign(path)               # read-only, so that the assessed database is never opened for writing
    conn = db.connect(path)
    if db.get_meta(conn, "collection_end") is not None:     # may still be in the write-ahead log
        conn.close()
        raise LiveDbError(f"{path} is closed; the application only uses its own live database")
    return conn


_checked = set()
READ_ATTEMPTS = 5


def _read_meta(path):
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        return dict(conn.execute("SELECT key, value FROM collection_meta "
                                 "WHERE key IN ('dataset', 'collection_end')"))
    finally:
        conn.close()


def _refuse_foreign(path):
    """Once per file: the read ignores the write-ahead log, so it is not repeated while the collector writes."""
    key = (str(path.resolve()), path.stat().st_dev, path.stat().st_ino)
    if key in _checked:
        return
    for attempt in range(READ_ATTEMPTS):
        try:
            meta = _read_meta(path)
            break
        except sqlite3.Error as exc:
            # this read can meet a checkpoint of a running collector halfway
            if attempt == READ_ATTEMPTS - 1:
                raise LiveDbError(f"{path} is not a collector database: {exc}") from exc
            time.sleep(0.1)
    if meta.get("dataset") != config.DATASET or "collection_end" in meta:
        raise LiveDbError(f"{path} is the {meta.get('dataset', 'unknown')} dataset"
                          f"{' (closed)' if 'collection_end' in meta else ''}; "
                          "the application only uses its own live database")
    _checked.add(key)


def init(path=None, key_file=None, api=None, now=time.time):
    """Create the live database and its own pseudonymisation key. Returns False if it already exists."""
    path, key_file = Path(path or config.LIVE_DB), Path(key_file or config.KEY_FILE)
    if path.exists():
        open_live(path).close()         # refuses a database that is not ours
        return False
    create_key(key_file)
    try:
        conn = initialise(path, load_key(key_file), config.DATASET, config.CONTACT, now(), api=api)
        conn.execute(WINDOW_INDEX)
        conn.commit()
        conn.close()
    except SetupError as exc:
        raise LiveDbError(str(exc)) from exc
    except BaseException:               # also Ctrl+C: a half-made database would block the next attempt
        for suffix in ("", "-wal", "-shm"):
            Path(str(path) + suffix).unlink(missing_ok=True)
        raise
    return True
