import sqlite3
from datetime import datetime, timezone

import pytest

from analysis import audit, config, db, labels, split


def day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def test_split_boundaries_are_the_approved_ones():
    assert [(p.name, day(p.start)[:10], day(p.end)[:10], p.days) for p in split.PARTS.values()] == [
        ("train", "2026-10-23", "2026-11-02", 10), ("validation", "2026-11-02", "2026-11-06", 4),
        ("gap", "2026-11-06", "2026-11-15", 9), ("test", "2026-11-15", "2026-11-19", 4)]


def test_validation_labels_are_final_before_the_test_period():
    assert day(split.VALIDATION.end + config.LABEL_CLOSE_S) == "2026-11-08T06:00:00+00:00"
    assert split.VALIDATION.end + config.LABEL_CLOSE_S < split.TEST.start


def test_parts_do_not_overlap_and_partial_days_are_outside():
    assert split.part_of(split.TRAIN.start - 1) is None
    assert split.part_of(split.TRAIN.end) == "validation"
    assert split.part_of(split.VALIDATION.end) == split.part_of(split.TEST.start - 1) == "gap"
    assert split.part_of(split.TEST.end - 1) == "test"
    assert split.part_of(split.TEST.end) is None


def labelled(b, test_state):
    b.editor("a")
    for i, (part, state) in enumerate([(split.TRAIN, "tag_observed"), (split.VALIDATION, test_state),
                                       (split.GAP, test_state), (split.TEST, test_state)], 1):
        b.edit(i, part.start + 100, page=i)
        b.label(i, part.start + 100 + 172900, state)
        b.conn.execute("UPDATE edits SET page_id = 5 WHERE rev_id = ?", (i,))
    b.conn.execute("UPDATE collection_sessions SET events_matched = 4, events_stored = 4")


def test_test_labels_are_locked(builder):
    labelled(builder, "tag_observed")
    conn = builder.open()
    assert [r["rev_id"] for r in labels.read_labels(conn, "enwiki", "train")] == [1]
    with pytest.raises(labels.TestLabelsLocked):
        labels.read_labels(conn, "enwiki", "test")
    assert [r["rev_id"] for r in labels.read_labels(conn, "enwiki", "test", final_evaluation=True)] == [4]
    with pytest.raises(ValueError):
        labels.read_labels(conn, "enwiki", "everything")


def test_unknown_labels_are_not_dropped(builder):
    builder.editor("a")
    builder.edit(1, split.TRAIN.start + 100)
    builder.label(1, split.TRAIN.start + 200000, "unknown", "revision_not_found")
    rows = labels.read_labels(builder.open(), "enwiki", "train")
    assert [(r["state"], r["reason"]) for r in rows] == [("unknown", "revision_not_found")]


def test_audit_does_not_depend_on_outcomes_after_training(make_builder):
    a, b = make_builder("a"), make_builder("b")
    labelled(a, "tag_observed")
    labelled(b, "tag_not_observed")
    (report_a, failed_a), (report_b, failed_b) = audit.run(a.open()), audit.run(b.open())
    assert report_a == report_b
    assert failed_a == failed_b == []


def test_audit_reports_a_missing_label(builder):
    labelled(builder, "tag_observed")
    builder.edit(9, split.TRAIN.start + 500)
    assert "edits without a label" in audit.run(builder.open())[1]


def test_database_is_opened_without_side_files_and_cannot_be_written(builder, tmp_path):
    builder.conn.commit()
    builder.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    builder.conn.close()
    path = tmp_path / "wal_header.sqlite"
    path.write_bytes(builder.path.read_bytes())           # WAL header, no side files: like the snapshot
    assert path.read_bytes()[18:20] == b"\x02\x02"
    conn = db.open_readonly(path)
    assert conn.execute("SELECT COUNT(*) FROM wikis").fetchone()[0] == 2
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM wikis")
    assert [p.name for p in tmp_path.glob("wal_header.sqlite*")] == ["wal_header.sqlite"]


def test_pending_wal_content_is_refused(tmp_path):
    path = tmp_path / "x.sqlite"
    sqlite3.connect(path).execute("CREATE TABLE t (a)").connection.close()
    (tmp_path / "x.sqlite-wal").write_bytes(b"data")
    with pytest.raises(RuntimeError):
        db.open_readonly(path)


def test_wrong_file_is_refused(tmp_path):
    path = tmp_path / "other.sqlite"
    path.write_bytes(b"not the dataset")
    with pytest.raises(SystemExit):
        db.verify(path)


def test_labels_are_bound_to_the_part_and_the_wiki(builder):
    builder.editor("a")
    builder.editor("a", wiki="ruwiki")
    s = split.VALIDATION
    for rev, t in ((1, s.start - 1), (2, s.start), (3, s.end - 1), (4, s.end)):
        builder.edit(rev, t + 2, event=t)
    builder.edit(5, s.start + 10, wiki="ruwiki", page=2)
    builder.label(2, s.start + 172900)
    rows = labels.read_labels(builder.open(), "enwiki", "validation")
    assert [(r["rev_id"], r["state"]) for r in rows] == [(2, "tag_observed"), (3, None)]   # unlabelled kept


def break_label_edit(b):
    b.conn.commit()                              # the pragma is ignored inside a transaction
    b.conn.execute("PRAGMA foreign_keys = OFF")
    b.label(77, split.TRAIN.start + 172900)


BREAKERS = {
    "labels without an edit": break_label_edit,
    "edits still waiting for a label": lambda b: b.conn.execute(
        "INSERT INTO label_queue VALUES ('enwiki', 1, 0, 0, 0, NULL)"),
    "matched events not accounted for": lambda b: b.conn.execute(
        "UPDATE collection_sessions SET events_matched = 5"),
    "matched events not accounted for ": lambda b: b.conn.execute(
        "UPDATE collection_sessions SET dropped_pre_start = 1"),
    "stored events minus edits": lambda b: b.conn.execute(
        "UPDATE collection_sessions SET events_stored = 5, events_matched = 5"),
    "edits outside the collection period": lambda b: b.conn.execute(
        "UPDATE edits SET event_ts = 5 WHERE rev_id = 1"),
    "receipt order running backwards": lambda b: b.conn.execute(
        "UPDATE edits SET received_ts = 5 WHERE rev_id = 3"),
    "page_id missing <> label unknown": lambda b: b.conn.execute(
        "UPDATE edits SET page_id = NULL WHERE rev_id = 1"),
    "labels recorded before their edit was received": lambda b: b.conn.execute(
        "UPDATE edits SET received_ts = received_ts + 1e6 WHERE rev_id = 4"),
    "quarantined revisions stored later": lambda b: b.conn.execute(
        "INSERT INTO quarantine (session_id, received_ts, wiki, rev_id, reason) "
        "VALUES (1, 0, 'enwiki', 1, 'x')"),
}


@pytest.mark.parametrize("check", BREAKERS)
def test_each_audit_check_can_fail(builder, check):
    labelled(builder, "tag_observed")
    BREAKERS[check](builder)
    assert check.strip() in audit.run(builder.open())[1]


def test_missing_revision_is_attributed_to_its_own_time(builder):
    """Revision 20 was lost inside a gap; its page is edited again (30) after the gap."""
    t = split.TRAIN.start + 1000
    builder.editor("a")
    builder.conn.execute("INSERT INTO collection_gaps (session_id, kind, gap_start_ts, gap_end_ts, seconds, "
                         "detected_at) VALUES (1, 'stream_data_gap', ?, ?, 100, 0)", (t + 100, t + 200))
    builder.edit(10, t, page=1)
    builder.edit(21, t + 150, page=2)            # stored during the gap, next number after the lost one
    builder.edit(30, t + 5000, page=1, old_rev_id=20)
    report = audit.run(builder.open())[0]
    assert "| enwiki | 0 | 2 | 0 | 0.0 |" in report and "| enwiki | 1 | 1 | 1 | 1000.0 |" in report


def test_output_never_overwrites_the_input(builder, tmp_path):
    from analysis.__main__ import main
    builder.open().close()
    target = tmp_path / "features.sqlite"
    target.write_bytes(builder.path.read_bytes())
    before = target.read_bytes()
    with pytest.raises(SystemExit, match="overwrite"):
        main(["features", "--skip-hash", "--db", str(target), "--out", str(tmp_path)])
    assert target.read_bytes() == before
