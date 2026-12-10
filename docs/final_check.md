# Final check from a clean checkout (issue #28)

**Checked commit:** `89029c8dac4e644a7261761f5ff7b39bd83fc66e` (`main`, merge of PR #48), cloned from GitHub on
10 December 2026. The commit that adds this page changes only `README.md` and `docs/`; the submitted commit is the
merge of this page, and `git diff --stat 89029c8 <submitted commit>` must list only those files.

**Environment:** macOS 27.2.1, Apple M5, 10 cores, Python 3.15.2 (Homebrew), a new virtual environment made by
`make setup`. Nothing was copied from another working copy; every step followed `README.md` in order. Logs of each
step were kept in the clone's git-ignored `data/check_logs/`.

| step (UTC, 10 Dec) | command | result |
|---|---|---|
| clone | `git clone https://github.com/xoxlandiaz/wikipedia-edit-monitor.git` | `89029c8`, `git status` clean |
| 1. set up (08:52) | `make setup PYTHON=/opt/homebrew/bin/python3.15` | 20 s |
| 2. new record (08:52-08:54) | `wikimon init`, `run --max-minutes 1`, `status`, the README query | new database and key; 194 new edits stored (189 enwiki, 5 ruwiki), 0 duplicates, 1 quarantined (`missing_user`); listed by `status` and the query. One HTTP 429 from the API was waited out |
| 3. tests (08:54) | `make test` | 581 passed, 4 skipped, 3 min 35 s (4 min 15 s with start-up). The 4 skipped tests need the original `data/analysis`, which a clone does not have |
| 4. application (08:58-09:01) | `python -m app run --port 8766` | all six pages answered 200 (`/`, `/queue`, `/edit/<wiki>/<rev_id>`, `/monitor`, `/results`, `/check`); the queue listed 89 newly scored edits after 2 min. In 2.5 min: 471 edits stored, of which 111 by humans; 110 were scored by all five methods (baseline, Isolation Forest, LOF, logistic regression, gradient boosting), the last one arrived while stopping; bot edits are not scored, by design. The edit page showed the warning signs, the five scores and the judgement form (no judgement was stored). Ctrl+C (SIGINT) stopped everything in 2 s; the session closed with `stopped`, `integrity_check` ok |
| 5. supervised main test (09:01) | `make verify-live-test` | 24 s; data and top-list hashes, scores and every number equal the committed result |
| 6. reproduction (09:02-09:49) | `make reproduce` | 46 min 45 s; "the reproduction agrees with the committed results": freeze matched, 500 edits' features rechecked with 0 differences, all 88 result rows found, 4 of 4 generated pages equal, 12 of 12 figures byte-identical, live bundle with the same Q2 models and settings |

**Notes.**

- Port 8765, the README default, was taken on this Mac by another program, so step 4 used `--port 8766`.
- The reproduction took 46 min 45 s, against 17 min on 1 December on the same kind of laptop. Most of it was Q1
  (bootstrap ARI on English: 1,136 s). The outputs are identical, so only the time changed; the cause (other load on
  the machine) was not established. Allow up to about 50 minutes.
- After the application stops, its database is in WAL mode without a `-shm` file, so the `sqlite3` command line opens
  it read-only only with `?mode=ro&immutable=1`; a plain `mode=ro` URI reports "unable to open database file".
- `git status` stayed clean apart from `.omc/`, a folder written by the AI assistant's own tooling, not by any step
  above.

**Repository content.**

- Snapshot parts: largest 94,371,840 bytes (`snapshot/` and `snapshot/live/`), below GitHub's 100 MB limit; the
  database restored by `make reproduce` passed its SHA256 check, as did the live copy in step 5.
- A scan of every tracked file (except the compressed snapshot parts) for private keys, passwords, tokens, API keys,
  e-mail addresses, private IP addresses and server names found none. The matches were the password prompt of
  `app set-password`, made-up passwords and the address `10.0.0.5` in `app/tests/test_login.py`, and the student's
  name in the approved plan. No key, log or uncompressed database file is tracked; the only database content is
  the compressed snapshot parts that `README.md` ("Data rules") lists.
