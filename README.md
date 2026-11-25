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

Apart from this one snapshot and `app/history_files/history.json` (daily top lists of ten days, an exception approved by the
owner on 2026-11-26), collected data, databases, logs and the pseudonymisation key are never committed.
