
import pytest

from wikimon import db as collector_db

from analysis import db, split

SCHEMA_START = split.TRAIN.start - 10 * 86400     # enough history for every feature


class Builder:
    """Small database with the real schema."""

    def __init__(self, path):
        self.path = path
        self.conn = collector_db.create(path)
        self.conn.execute("INSERT INTO collection_sessions (session_id, started_at, code_version) "
                          "VALUES (1, ?, 'test')", (SCHEMA_START,))
        for key, value in (("collection_start", SCHEMA_START), ("collection_end", split.TEST.end)):
            collector_db.set_meta(self.conn, key, value)

    def editor(self, editor_id, category="permanent", groups_bot=0, resolved_at=SCHEMA_START, wiki="enwiki"):
        self.conn.execute("INSERT INTO editors VALUES (?, ?, ?, NULL, ?, ?, ?)",
                          (wiki, editor_id, category, groups_bot, SCHEMA_START, resolved_at))

    def edit(self, rev_id, received, editor_id="a", page=1, wiki="enwiki", event=None, **over):
        self.conn.execute("INSERT OR IGNORE INTO pages (page_key, wiki, title, first_seen_ts) "
                          "VALUES (?, ?, ?, ?)", (page, wiki, f"P{page}", received))
        row = dict(wiki=wiki, rev_id=rev_id, page_key=page, editor_id=editor_id,
                   event_id=f"{wiki}{rev_id}", edit_type="edit", old_rev_id=1,
                   event_ts=received - 2 if event is None else event, meta_dt_ts=received - 1,
                   received_ts=received, session_id=1, bot_flag=0, minor=0, len_old=100, len_new=150,
                   comment_empty=0)
        row.update(over)
        self.conn.execute(f"INSERT INTO edits ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                          list(row.values()))

    def label(self, rev_id, checked, state="tag_observed", reason=None, wiki="enwiki"):
        age = None if state == "unknown" else 172900
        self.conn.execute("INSERT INTO edit_labels VALUES (?, ?, ?, ?, ?, ?, 1)",
                          (wiki, rev_id, state, reason, checked, age))

    def open(self):
        """Commit, leave WAL mode and open the way the analysis does."""
        self.conn.commit()
        self.conn.execute("PRAGMA journal_mode = DELETE")
        return db.open_readonly(self.path)


@pytest.fixture
def builder(tmp_path):
    b = Builder(tmp_path / "test.sqlite")
    yield b
    b.conn.close()


@pytest.fixture
def make_builder(tmp_path):
    made = []

    def make(name):
        made.append(Builder(tmp_path / f"{name}.sqlite"))
        return made[-1]
    yield make
    for b in made:
        b.conn.close()
