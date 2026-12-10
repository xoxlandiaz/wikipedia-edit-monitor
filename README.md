# Wikipedia Edit Behaviour Monitor

Individual data science and database development project (UDE5014CM).

The system collects article edits of English and Russian Wikipedia from Wikimedia EventStreams
and the MediaWiki API into SQLite, labels each edit with the `mw-reverted` tag observed 48–54 h
after the edit, and supports the analysis (clustering, anomaly detection, ranking of edits for review)
and a live application that ranks new edits for patrollers.

## Requirements

- macOS or Linux, `git`, `make`, and internet access (Wikimedia EventStreams, the MediaWiki API, and PyPI for setup).
- **Python 3.15.2.** The stored models are pickled with it and with the pinned libraries in `app/requirements.txt`,
  and are refused with other versions. The collector alone (`wikimon/`) needs only Python 3.10+ and its standard library.
- About 3 GB of free disk space to restore the data snapshot.
- No account, password, API key or private service. The pseudonymisation key is created by the first command that
  needs it, and new data go to a new database, never to the assessed one.

Tested from a fresh clone on macOS (see "Checked from a fresh clone" at the end).

## 1. Set up

```
git clone https://github.com/xoxlandiaz/wikipedia-edit-monitor.git
cd wikipedia-edit-monitor
make setup                       # .venv with the pinned libraries (analysis and application)
```

`make setup` uses `python3`; if that is not 3.15.2, run `make setup PYTHON=/path/to/python3.15`.

## 2. Collect new records

A new database, its own key, one minute of live edits, then the stored records:

```
.venv/bin/python -m wikimon init --db data/demo/wikimon.sqlite --key-file data/demo/hmac.key \
    --dataset smoke_test --contact "UDE5014CM student project"
.venv/bin/python -m wikimon run --db data/demo/wikimon.sqlite --key-file data/demo/hmac.key --max-minutes 1
.venv/bin/python -m wikimon status --db data/demo/wikimon.sqlite
sqlite3 data/demo/wikimon.sqlite "SELECT wiki, rev_id, edit_type, datetime(event_ts, 'unixepoch') AS edit_time,
    ROUND(received_ts - event_ts, 1) AS delay_s, bot_flag FROM edits ORDER BY received_ts DESC LIMIT 5"
```

`init` creates the schema (`wikimon/schema.sql`) and records the collection start. `run` validates every event,
stores each new edit once with its session, event ID, event time and receipt time, quarantines invalid events, and
stops after one minute. `status` and the query show what was stored. Labels follow 48–54 h after each edit while
`run` is running; a one-minute run shows none. Details and guarantees: `wikimon/README.md`.

## 3. Run the tests

```
make test                        # wikimon, analysis, app and snapshot tests; about 5 minutes, no network
```

## 4. Start the live application

```
.venv/bin/python -m app run      # collector + scorer + page; Ctrl+C stops all
```

Open <http://127.0.0.1:8765> (if that port is taken, add `--port 8766` and open that port). On the first start the application creates its own database and key in `data/live/`.

- `/`: the latest edits around a globe.
- `/queue`: the review queue, with newly scored edits after a minute.
- `/edit/<wiki>/<rev_id>`: one edit with its warning signs and the judgement form.
- `/monitor`: the collection monitor.
- `/results`: how the frozen models ranked historical days. It needs no live data.
- `/check`: the supervised check: how each method's stored scores ranked the recent days whose outcomes are final.
  A running check, not a test; the first day appears about 2.5 days after collection starts.

Details, test specification and limitations: `app/README.md`.

## 5. Reproduce the results

```
make reproduce    # restore the snapshot, rebuild every result into data/reproduce, then compare
```

The frozen run used Python 3.15.2 with these pinned libraries (`docs/freeze_record.md`, "Versions"). The freeze check
below requires the Q2 model file to be byte-identical, and a pickled model changes with the Python or library build, so
on another stack the run is expected to stop at that check, before any test outcome is read.

`make reproduce` restores `snapshot/` (about 20 s, 1.9 GB) and runs every step in order: audit, Q1, lagged clusters,
features, Q2 draft and freeze, a check of the freeze, the Q2 and Q1 tests, the unseen days, Q3, exploration, the bot
profile, robustness, the figures and the live model bundle. It took 17 and 47 minutes on two runs on a 10-core laptop
(`docs/final_check.md`). Everything goes to `data/reproduce` (set `OUT=...` for another folder), which must be empty: the one-time steps refuse to run
twice, and earlier outputs, including `data/analysis`, are never written to. The database is opened read-only and its
SHA256 is checked first.

The reproduction re-reads the test outcomes with the frozen code into its own folder and replaces nothing. Before it
does, `python -m analysis.reproduce --check-freeze` stops the run unless the reproduced Q2 freeze matches
`docs/freeze_record.md`: dataset, content of the train and validation features, the frozen source files, the Q2 model
file and the Q2 chosen settings. The Q1 model file is not byte-stable (see below), so Q1 is compared before its test
only where the original `data/analysis/q1.json` exists (chosen settings and assignment hashes); elsewhere Q1 is
checked after its test, by its result rows.

`make compare` (run at the end) writes `data/reproduce/reproduce_check.md` and fails on any of these:

- an expected output is missing;
- `docs/exploration.md`, `docs/q3_results.md`, `docs/robustness.md` and `docs/bots.md` do not end with the reproduced
  tables, line for line from their first wiki heading;
- a row of the result tables of `docs/test_results.md` and `docs/unseen_days_results.md` (main results, seeds, days,
  labels; 88 rows), rebuilt from the reproduced records, is not a whole line of the page, or a data row of these pages
  is not rebuilt (so a lost wiki, day or seed fails). Their prose and the table of new pages are not checked;
- the live model bundle records other Q2 models or settings than `app/model_files/live_models.json`, or `history.json`
  has other values than `app/history_files/history.json`;
- where earlier outputs exist (`data/analysis`, not in the repository), a JSON record differs from them, apart from
  times, versions and the hashes listed in `analysis/reproduce.py`.

Figure bytes are reported, not failed. On 26 November 2026 everything agreed: all 16 records had the same values, the
12 figures were byte-identical to `docs/figures`, and the Q2 model file was byte-identical. Only the K-means centres
(Q1 and lagged clusters) differ, by about 1e-15, from parallel arithmetic; no assignment, feature, score, ranking or
result changes.

To work with the collected data directly, without the full reproduction: `python3 snapshot/restore.py`
(`snapshot/README.md`), then open `data/snapshot/wikimon.sqlite` read-only.

The main test of the supervised models (3-6 December 2026, `docs/supervised_results.md`) ran once on the live
application's own data. It is not part of `make reproduce`; it is checked from its committed data and stored rankings:

```
make verify-live-test    # under a minute, 1.6 GB free; restores snapshot/live into data/live_check, then compares
```

It scores the stored features again with the frozen models, checks the recorded hashes of the data and of the top
lists, evaluates the rankings again with the test's own code and compares every number (what this can and cannot
show: `snapshot/live/README.md`).

## Repository

- `wikimon/`: the collector (standard library only), with `wikimon/tests/`. See `wikimon/README.md`.
- `snapshot/`: the collected, pseudonymised database as compressed parts, with a restore script. See `snapshot/README.md`.
  `snapshot/live/`: the live application's data and stored rankings of the supervised main test (`snapshot/live/README.md`).
- `analysis/`: features and Q1–Q3, with SQL queries in `analysis/queries/`. See `analysis/README.md`.
- `app/`: the live application and the model check on historical days. See `app/README.md`.
- `docs/`: the approved plan and approval, protocols, results, the checkpoint register and the figures. The dated AI use
  record is `docs/ai_use_log.md`; the move of the collector to a server is recorded in `docs/server_move_decision.md`.
- `deploy/`: the server set-up (systemd units, scripts and guides).
- `scripts/`: read-only check scripts used during the collection.
- `docs/pilot_sizing*.py`: the feasibility pilot (2026-10-14). It is not part of the assessed dataset.

## Data rules

Apart from this one snapshot, `snapshot/live/` (the live application's data and stored rankings of the supervised
main test, an exception approved by the owner on 2026-12-09) and `app/history_files/history.json` (daily top lists of
ten days, an exception approved by the owner on 2026-11-26), collected data, databases, logs and the pseudonymisation key are never committed. Everything under
`data/` is git-ignored.

## Checked from a fresh clone

On 10 December 2026, a fresh clone of `main` at `89029c8` from GitHub, on macOS 27 (Apple M5, 10 cores) with
Python 3.15.2, following the steps above in order (full record: `docs/final_check.md`):

| step | result |
|---|---|
| 1. `make setup` | 20 s |
| 2. new database, `run --max-minutes 1`, `status`, query | 194 new edits stored (189 enwiki, 5 ruwiki), 1 quarantined, listed by `status` and the query |
| 3. `make test` | 581 passed, 4 skipped (they need the original `data/analysis`, which a clone does not have), 3 min 35 s |
| 4. `app run` | all six pages answered; the queue showed 89 newly scored edits after 2 min; Ctrl+C closed the session |
| 5. `make verify-live-test` | 24 s; every number equals the committed result of the supervised main test |
| 6. `make reproduce` | 47 min; "the reproduction agrees with the committed results": freeze matched, all 88 result rows found, 12 of 12 figures byte-identical |

No step wrote outside the git-ignored `data/`, so `git status` stayed clean. An earlier check of the README
steps, on 1 December at `ffd4e8f`, also passed (538 tests, reproduction in 17 min).
