"""Read-only access to the assessed database."""
import hashlib
import os
import sqlite3
from pathlib import Path

from . import config


def resolve_path(path=None):
    path = path or os.environ.get(config.DB_ENV)
    if not path:
        raise SystemExit(f"give --db or set {config.DB_ENV} to the path of wikimon.sqlite")
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise SystemExit(f"database not found: {path}")
    return path


def open_readonly(path):
    """Open without writing anything next to the file.

    The database header says WAL, so `mode=ro` alone leaves -wal and -shm files beside the
    original. `immutable=1` avoids that but ignores a WAL, hence the check for pending content.
    """
    path = Path(path).resolve()
    wal = path.with_name(path.name + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise RuntimeError(f"{wal.name} holds data that an immutable open would ignore")
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA cache_size = -500000")
    conn.execute("PRAGMA mmap_size = 4000000000")
    return conn


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            digest.update(chunk)
    return digest.hexdigest()


def verify(path):
    actual = sha256(path)
    if actual != config.DB_SHA256:
        raise SystemExit(f"SHA256 mismatch: {actual}; this is not the final dataset")
    return actual


def collection_start(conn):
    return float(conn.execute(
        "SELECT value FROM collection_meta WHERE key = 'collection_start'").fetchone()[0])
