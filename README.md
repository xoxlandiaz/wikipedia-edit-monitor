# Wikipedia Edit Behaviour Monitor

Individual data science and database development project (UDE5014CM).

The system collects article edits of English and Russian Wikipedia from Wikimedia EventStreams
and the MediaWiki API into SQLite, labels each edit with the `mw-reverted` tag observed 48–54 h
after the edit, and supports the analysis (clustering, anomaly detection, ranking of edits for review).

- `wikimon/` — collector package (standard library only, Python 3.10+); see [wikimon/README.md](wikimon/README.md)
- `wikimon/tests/` — automated tests (`python -m pytest wikimon/tests`)
- `scripts/run_collector.bat` — restarts the collector on Windows if it stops
- `docs/pilot_sizing*.py` — feasibility pilot (2026-10-14), not part of the assessed dataset

- `snapshot/` — the collected, pseudonymised database as compressed parts; see [snapshot/README.md](snapshot/README.md)

- `app/` — live application and model check on historical days; see [app/README.md](app/README.md)
- `analysis/` — features, Q1-Q3; see [analysis/README.md](analysis/README.md)

## Reproduce

```
make setup        # .venv with the pinned libraries of app/requirements.txt (includes analysis/)
make reproduce    # restore the snapshot, rebuild every result into data/reproduce, then compare
```

The frozen run used Python 3.15.2 with these pinned libraries (`docs/freeze_record.md`, "Versions"). The freeze check
below requires the Q2 model file to be byte-identical, and a pickled model changes with the Python or library build, so
on another stack the run is expected to stop at that check, before any test outcome is read.

`make reproduce` restores `snapshot/` (about 20 s, 1.9 GB) and runs every step in order: audit, Q1, lagged clusters,
features, Q2 draft and freeze, a check of the freeze, the Q2 and Q1 tests, the unseen days, Q3, exploration, the bot
profile, robustness, the figures and the live model bundle. It took about 15 minutes on a 10-core laptop. Everything
goes to `data/reproduce` (set `OUT=...` for another folder), which must be empty: the one-time steps refuse to run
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

Apart from this one snapshot and `app/history_files/history.json` (daily top lists of ten days, an exception approved by the
owner on 2026-11-26), collected data, databases, logs and the pseudonymisation key are never committed.
