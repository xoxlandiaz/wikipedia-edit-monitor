# wikimon: assessed collector

Collects article edits (namespace 0) of English and Russian Wikipedia in full from Wikimedia
EventStreams `recentchange` into SQLite, and labels each edit once with the `mw-reverted` tag as
observed at the first successful MediaWiki API check between 48 and 54 hours after the edit.
Approved scope: `docs/wikipedia_scope_revision_2.md` with the clarifications in
`docs/bekov_approval_2026-10-20.md`. Standard library only (Python 3.10+); tests need pytest.

## Commands (from the repository root, macOS or Linux)

```
python3 -m wikimon init   --db data/assessed/wikimon.sqlite --dataset assessed --contact "<contact>"
python3 -m wikimon run    --db data/assessed/wikimon.sqlite
python3 -m wikimon drain  --db data/assessed/wikimon.sqlite
python3 -m wikimon status --db data/assessed/wikimon.sqlite
python3 -m pytest wikimon/tests
```

These are the commands of the assessed collection; the collection is finished, so never run `init`, `run` or `drain`
on that database or on the snapshot. To collect new records, use a new database with `--dataset smoke_test` and its
own key (`--key-file`), as in the top-level README.

`init` fixes the collection start (default: now) and creates the pseudonymisation key if it does not exist, by default
at `~/.wikimon/hmac.key` (`--key-file` for another place). The key stays outside the repository; back it up, because a
run with a different key is refused. `--contact` goes into the User-Agent header that Wikimedia asks automated clients
to send.

Where the collector ran: from 22 October on a Windows PC (the same commands with `python` and backslash paths;
the key at `%USERPROFILE%\.wikimon\hmac.key`; `scripts\run_collector.bat` restarts the collector whenever it stops),
from 4 November on a Linux server as the systemd unit `deploy/wikimon-collector.service` (`deploy/MIGRATION.md`).

`drain` ends the collection period: stop `run` first. On its first run it records
`collection_end` (when the last stream session stopped), the last stored edit
(`last_edit_event_iso`), the number of edits and `labels_complete_by_iso` (last edit + 54 h) in
`collection_meta`, and marks editors still pending as `unknown`. It never opens the stream; it runs
the label checks until `label_queue` is empty and exits 0. After that, `run` refuses this database,
so no stream recovery or backfill can add edits after the cutoff. On the server use
`deploy/wikimon-drain.service` (see `deploy/STOP_COLLECTION.md`).

## What it guarantees

| Rule | Where |
|---|---|
| Only enwiki/ruwiki, namespace 0, `edit`/`new` events; canary events ignored | `events.in_scope` |
| Events dated before the approved collection start are never stored, also during replay | `Collector.handle` (`dropped_pre_start`) |
| Resume from stored Last-Event-ID; first connection starts at the collection start (`since`) | `collection_sessions.last_event_id`, `open_stream` |
| `wiki` + `rev_id` identify an edit; the stream position is stored only in `collection_sessions` | `edits` primary key |
| Duplicates from replay ignored | `INSERT OR IGNORE` on `(wiki, rev_id)` and `event_id` |
| Every session, connection and gap logged (downtime between sessions; jumps > 120 s in stream time) | `collection_sessions`, `stream_connections`, `collection_gaps` |
| Invalid events quarantined with a reason code, without names or comments | `quarantine` |
| User names / IPs pseudonymised (HMAC-SHA256) before storage; no comment text stored | `pseudonym.py` |
| Editor category: temporary (siteinfo name pattern), IP, permanent (confirmed by API), unknown; bot = event flag or `bot` group | `editors.py`, view `v_edits` |
| Label checked once at >= 48 h, up to 3 retries (15/45/90 min), accepted only if completed by 54 h; `observation_age_s` recorded; otherwise `unknown` with reason (`window_missed`, `request_failed`, `late_response`, `revision_not_found`, `revision_suppressed`) | `labels.py` |
| Labels frozen (UPDATE/DELETE blocked by triggers) | `edit_labels` triggers |
| End of collection fixed once; no edits stored after it; labels still completed in their 48-54 h window | `close_collection`, `drain_labels`, `check_database` |
| Patroller judgements and model scores in their own tables; `models.available_at` records model availability | `schema.sql` |

The feasibility pilot (`docs/pilot_sizing.py`, run 2026-10-14) wrote no database; it is not part of
the assessed dataset. Smoke tests use `--dataset smoke_test` and a separate database file.

Note: `recentchange` events carry the page title but no page ID; `page_id` is filled from the
API response at the label check.
