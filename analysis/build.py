"""Write the feature table (SQLite) by replaying stored edits in receipt order."""
import hashlib
import json
import os
import random
import sqlite3
from contextlib import closing
import time
from itertools import batched
from pathlib import Path

from . import config, features, q1, split

COLUMNS = features.META + features.FEATURES
TEXT = {"wiki", "part", "editor_category", "prev_cluster"}
INTEGER = {"rev_id", "prior_labelled", "history_7d_complete", "size_delta", "is_new", "is_minor",
           "empty_comment", "edits_24h", "edits_7d", "pages_7d", "win_1", "win_2", "win_3", "win_4",
           "win_late", "prev_cluster_age"}


def build(conn, out_path, parts, models, wikis=config.WIKIS, report=print, dataset_sha256=None,
          models_sha256=None):
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".partial")
    tmp.unlink(missing_ok=True)
    out = sqlite3.connect(tmp)
    types = {c: "TEXT" if c in TEXT else "INTEGER" if c in INTEGER else "REAL" for c in COLUMNS}
    out.execute("CREATE TABLE features (" + ", ".join(f"{c} {types[c]}" for c in COLUMNS)
                + ", PRIMARY KEY (wiki, rev_id))")
    out.execute("CREATE TABLE build_info (key TEXT PRIMARY KEY, value TEXT)")
    out.executemany("INSERT INTO build_info VALUES (?, ?)",
                    [("parts", ",".join(parts)), ("dataset_sha256", dataset_sha256),
                     ("lagged_models_sha256", models_sha256),
                     ("source_files_sha256", json.dumps(q1.file_hashes()))])
    insert = f"INSERT INTO features VALUES ({', '.join('?' * len(COLUMNS))})"
    for wiki in wikis:
        t, n = time.time(), 0
        rows = (tuple(f[c] for c in COLUMNS) for f in features.replay(conn, wiki, parts, models))
        for chunk in batched(rows, 20000):
            out.executemany(insert, chunk)
            n += len(chunk)
        out.commit()
        report(f"{wiki}: {n:,} edits in {time.time() - t:.0f} s")
    out.execute("CREATE INDEX features_part ON features(wiki, part, t_r)")
    out.commit()
    out.close()
    os.replace(tmp, out_path)
    return out_path


def info(features_path):
    table = sqlite3.connect(f"{Path(features_path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        return dict(table.execute("SELECT key, value FROM build_info"))
    finally:
        table.close()


def content_sha256(features_path, parts):
    """Hash of all rows of the given parts, independent of the file layout and of other parts."""
    digest = hashlib.sha256()
    with closing(sqlite3.connect(f"{Path(features_path).resolve().as_uri()}?mode=ro", uri=True)) as table:
        for part in parts:
            for row in table.execute(f"SELECT {', '.join(COLUMNS)} FROM features WHERE part = ? ORDER BY wiki, rev_id",
                                     (part,)):
                digest.update(repr(row).encode())
    return digest.hexdigest()


def made_by(features_path, hashes):
    """Whether the table was built by the code with these file hashes."""
    then = json.loads(info(features_path).get("source_files_sha256") or "{}")
    return all(then.get(f) == h for f, h in hashes.items() if f not in q1.NOT_FROZEN)


def compare(conn, features_path, sample, models, seed=20261124, sample_part=None):
    """Check the row set against plain SQL and a random sample against the SQL reference.

    Returns (checked, differences)."""
    table = sqlite3.connect(f"{Path(features_path).resolve().as_uri()}?mode=ro", uri=True)
    table.row_factory = sqlite3.Row
    rng, checked, differences = random.Random(seed), 0, []
    parts = info(features_path)["parts"].split(",")
    for wiki in config.WIKIS:
        for part in parts:
            p = split.PARTS[part]
            expected = {r[0] for r in conn.execute(
                "SELECT e.rev_id FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id "
                "WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? AND e.bot_flag = 0 AND "
                "NOT (COALESCE(d.groups_bot, 0) = 1 AND COALESCE(d.resolved_at < e.received_ts, 0))",
                (wiki, p.start, p.end))}
            found = {r[0] for r in table.execute(
                "SELECT rev_id FROM features WHERE wiki = ? AND part = ?", (wiki, part))}
            differences += [(wiki, r, "row set", r in found, r in expected) for r in sorted(expected ^ found)]
    rowids = [r[0] for r in table.execute("SELECT rowid FROM features WHERE ? IS NULL OR part = ?",
                                          (sample_part, sample_part))]
    for rowid in sorted(rng.sample(rowids, min(sample, len(rowids)))):
        row = table.execute("SELECT * FROM features WHERE rowid = ?", (rowid,)).fetchone()
        ref = features.as_of(conn, row["wiki"], row["rev_id"], models)
        checked += 1
        for c in COLUMNS:
            if row[c] != ref[c]:
                differences.append((row["wiki"], row["rev_id"], c, row[c], ref[c]))
    table.close()
    return checked, differences
