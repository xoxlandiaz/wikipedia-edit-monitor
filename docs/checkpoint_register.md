# Checkpoint evidence register

**How this register was made.** It was written on 2026-11-26 from the git history; it is not evidence that existed at
the earlier deadlines. Each listed commit was exported from git and its own tests were run that day; the collector of
Checkpoints 1-3 was also run against the live stream for 36 s into a throwaway database. Value statements and test
specifications of Checkpoints 1-3 were worded on 2026-11-26 and describe what the commit already contained.

**Deadlines.** Taken from the student's calendar (teaching break 9-15 November), not yet confirmed on the LMS. The
commit of each checkpoint is the last state of `main` before that date; it must be replaced by the hash in the submitted
checkpoint form if they differ. All times are UTC+5.

| Checkpoint | Deadline and full commit hash | Operational component and substantive change | Tests and verifiable results |
|---|---|---|---|
| 1 | 30 Oct 2026 (unconfirmed)<br>`8bdc3fe7421835df7148529d4135623989486db7`<br>committed 22 Oct 13:54 | Collector for English and Russian Wikipedia: EventStreams to SQLite, validation, quarantine, pseudonyms, provenance, frozen labels. First commit (PR: none). | 19 tests pass. Live run: 100 new edits (97 en, 3 ru), no duplicates. |
| 2 | 6 Nov 2026 (unconfirmed)<br>`7ac00018258418e10adb350bb0d1126e8fc346ee`<br>merged 6 Nov 16:41 | Reliable collection: server deployment, read-only health and outage checks (PR #1); label checks survive a network outage (PR #2). | 23 tests pass. Live run: 109 new edits (105 en, 4 ru), no duplicates. |
| 3 | 20 Nov 2026 (unconfirmed)<br>`15fbe216d9df700fc0e347d25c43b61be7bf3ff3`<br>merged 19 Nov 13:33 | End of collection with complete labels (`drain`, PR #3). **No statistical analysis was in `main` by this date**; see below. | 25 tests pass. Live run: 171 new edits (162 en, 9 ru), no duplicates. |
| 4 | 27 Nov 2026 (unconfirmed)<br>`35c7d45c2af21fa15a1806f71b3b04b735a84dd5`<br>merged 26 Nov 12:20 | Live application: collect, score at receipt, review queue, judgement form, monitor (PR #8, #9); Q2 (PR #6); data snapshot (PR #7); Q1 and Q2 frozen and tested once (`docs/freeze_record.md`, `docs/test_results.md`, PR #10); model check page on unseen days, additional evaluation of 9-14 November and Q3 (PR #11). | 381 tests pass on `35c7d45` in the working copy (not in a fresh clone). Earlier: 301 tests on `366a381`. A fresh GitHub clone of `133abbe` (PR #8): 295 passed, new environment, live run with 41 edits in the queue. Live run: see `app/README.md`. |

## Checkpoint 1: data collection

*Value.* This component enables the *project's patroller-support analysis* to *obtain every new article edit of two
wikis with its origin and time* by *automatic collection, validation and storage*, resulting in *a dataset that no
ready-made source provides*.

| | |
|---|---|
| Inputs | public EventStreams `recentchange` events |
| Start | `python -m wikimon init --db x/smoke.sqlite --key-file x/k --dataset smoke_test --contact "..."`, then `run --db x/smoke.sqlite --key-file x/k --max-minutes 1`, then `status` with the same `--db` |
| Tests | `python -m pytest wikimon/tests` |
| Accepted if | new edits are stored once, with session, event ID, event and receipt time; invalid events go to `quarantine` without personal data |
| Result (2026-11-26) | accepted: 100 edits stored in 36 s, 0 quarantined, retrieved by `status`; 19 tests passed |
| Covers | valid input, invalid input, persistence and provenance, duplicates, own key only |
| Collected by 30 Oct 23:59 | 995,347 English and 144,837 Russian edits (final database, by receipt time) |
| Limitations | ran on one PC; the approval letter was added to the repository on 4 Nov (PR #1); no linked issue |

## Checkpoint 2: reliable collection and data quality

*Value.* This component enables the *person running the collection* to *see outages and unknown labels and decide
whether data are missing* by *health and outage checks and by label checks that wait for the network*, resulting in
*fewer labels lost to the collector's own outages*.

| | |
|---|---|
| Change since 1 | `deploy/`, four read-only scripts, scope and approval documents; network errors are told apart from API errors |
| Start | as Checkpoint 1; `python scripts/check_health.py` (reads a collected database) |
| Tests | `python -m pytest wikimon/tests` |
| Accepted if | a check that never reached Wikimedia spends no retry; labels outside 48-54 h become `unknown`; labels cannot be changed |
| Result (2026-11-26) | accepted: 23 tests passed, live run stored 109 edits |
| Collected by 6 Nov 16:41 | 1,814,531 English and 217,771 Russian edits; 290 events quarantined |
| Defect and correction | on 6 Nov the server's DNS was down; 10,950 labels were lost as `request_failed`. Cause and fix: PR #2. The lost labels cannot be recovered |
| Limitations | the collector moved from a PC to a server on 4 Nov; the Module Leader was told orally and no written approval exists (decision record: `docs/server_move_decision.md`, issue #26) |

## Checkpoint 3: analysis and decision support

**State on 20 Nov:** collection and label completion only. The statistical component reached `main` on 25 Nov, five days
after this date:

| Commit in `main` | When | What | Tests run 2026-11-26 |
|---|---|---|---|
| `d0bdae660c26044413833a36dac1b88d3fb9bcb9` | 25 Nov 13:22, PR #5 | split, features without future information, Q1 clustering against a baseline (validation days), lagged cluster | 149 passed (`wikimon` and `analysis`) |
| `ef31911be5c2ae167e1d2d96a7c1e6e6b13a5bbb` | 25 Nov 23:24, PR #6 | Q2 ranking: baseline, Isolation Forest, LOF (validation days; draft) | 226 passed |
| `fcc3493548bbe009208f551c4717648f3ef93d97` | 26 Nov 00:28, branch `q2-freeze` | code of the freeze of Q1 and Q2; frozen 26 Nov 00:32, test evaluated once 26 Nov 00:35-00:36 | 301 passed |

If Checkpoint 3 was due on 20 Nov, these commits are late; this register does not present them as on time.

*Value.* This component enables *patrollers* to *judge which signal deserves their review time* by *comparing
clustering and anomaly scores with a simple baseline*, resulting in *a measured reason to keep the baseline as the
default queue order*.

| | |
|---|---|
| Inputs | the collected database (`snapshot/restore.py`, or `WIKIMON_DB`) |
| Start and tests | `analysis/README.md`; `python -m pytest wikimon analysis` |
| Data target (by 20 Nov) | at least 20 days; English at least 1,000,000 and Russian at least 250,000 edits. Collected by 19 Nov 13:33: 3,465,946 and 388,187 |
| Accepted if | features do not change when later rows are added; settings are chosen on validation days only; wikis are never pooled |
| Result | validation only. Q2 precision@100, baseline / Isolation Forest / LOF: English 0.612 / 0.390 / 0.191, Russian 0.291 / 0.127 / 0.038. Q1 eta squared, category / best cluster method: English 0.101 / 0.033, Russian 0.161 / 0.047 |
| Done later | Q1 and Q2 frozen and tested once on 26 Nov (`docs/test_results.md`); Q3 and its figures on 26 Nov (`docs/q3_results.md`) |
| Not done | Q3, assumption checks and the figures are missing |
| Limitations | no linked issue; the tag targets were checked only after the test was read on 26 Nov: English about 4,900-5,600 tagged edits per test day (target 300); Russian about 7,400 tagged edits in the whole collection (target 3,000) |

## Checkpoint 4: integrated system

*Value, test specification, choices and limitations:* `app/README.md`. Evidence of the new-record test: live run of
2026-11-25 (158 edits in 75 s, queues 71 and 7; 30 s later 97 and 9) and
`app/tests/test_app.py::test_new_edit_is_collected_scored_shown_and_judged`. Independent review of the first version:
2 high and 9 medium findings; corrections in commit `133abbe`; the second review approved it with 4 medium and 9 low findings, corrected in `abcee90` (not reviewed again).

The models are frozen (record status `frozen`). PR #11 adds the page `/results` (model check on 9-18 November, without live data),
the additional evaluation (`docs/unseen_days_results.md`) and Q3 (`docs/q3_results.md`). Independent review of PR #11: two
rounds, no wrong number; the findings of the second round were corrected in `8e5d8cd`, and `df8f135` strengthens one test (neither reviewed again).
The hash of `366a381` (freeze and test only) was the earlier candidate for this checkpoint.

## Open items for the student

* Confirm the four deadlines and, for each checkpoint, the hash entered in the submitted form.
* Linked issues or decision records with acceptance criteria: none exist (0 issues). None is created afterwards.
* AI assistance: commits `ad281d0`, `d8b0a82`, `f5a3b7e`, `12c8d0a` and `03ada8b` carry the author name "Claude"; later
  commits carry a `Co-Authored-By` line. The dated record of what was asked, changed and checked is
  `docs/ai_use_log.md` (issue #23).
* Checkpoint tags: none exist.
