# AI use record

Compiled on 6 December 2026 by Claude Code at the student's request (issue #23). This is a record made after the
work, not notes taken at the time.

**Sources**
- the Claude Code transcripts on the student's Mac (24 November to 6 December 2026);
- pull request descriptions and commit trailers (`Co-Authored-By: Claude ...`), whose web sessions are linked from
  the pull requests;
- the documents in this repository;
- the student's own account of 6 December.

The October and early November work was done in a claude.ai project and in Claude Code web sessions, and their
transcripts are not on this computer. For those entries the request is described from the pull request or document,
not quoted. Russian requests are translated, with the original in brackets.

The module allows full use of AI in this project. The student set the questions and made every decision that needed
approval: scope, server move, freezes, supervised models, deployment, merges. The student ran the collector and the
server, read the results and approved each change.

## Tools

| Tool | Used for | Period |
|---|---|---|
| Claude (claude.ai project) | scope revision and reply to the Module Leader; collector code of the first commit | October 2026 |
| Claude Code on the web (project threads) | PRs #1, #2, #3: deployment files, network-outage fix, drain mode | 4-19 November |
| Claude Code in the terminal (Claude Opus models) | analysis, application, tests, documentation, issues, pull requests, this record, the first draft of the report | 24 November - |
| Claude subagents in separate sessions | independent code and method reviews before merging | 24 November - |

No other AI tool appears in these sources, and the student named none.

## Entries

| # | Period | Date | Request | Output | How it was checked |
|---|---|---|---|---|---|
| 1 | CP1 | between 14 and 20 Oct (no exact session date) | Answer the Module Leader's "Revisions required" on six points | Revised scope and letter, `docs/wikipedia_scope_revision_2.md` | The student checked the pilot numbers (pilot run 14 Oct) and the source terms before sending. **Corrected**: an earlier draft claimed a CC0 licence for the stream without checking the source; it was removed and replaced by cited terms. Approved 20 Oct (`docs/bekov_approval_2026-10-20.md`) |
| 2 | CP1 | by 22 Oct | Build the collector of the approved plan | `wikimon/` in the first commit `8bdc3fe` (committed by the student) | 19 automated tests; a live run stored new edits. Rerun from that commit on 26 Nov: 100 new edits in 36 s (`docs/checkpoint_register.md`) |
| 3 | CP2 | 4 Nov | Put the files used for the move to the server into the repository | `deploy/`, read-only check scripts, scope documents (PR #1, commit `ad281d0`) | The student carried out the move with them; the database shows 12.5 min of downtime and no lost edits (`docs/server_move_decision.md`) |
| 4 | CP2 | 6 Nov | Label checks failed while the server's DNS was down | Network failures no longer spend retries (PR #2, `d8b0a82`) | 4 new tests, 23 pass. The 10,950 labels lost before the fix stay `unknown`; this is reported, not hidden (issue #29) |
| 5 | CP3 | 19 Nov | End the collection but let the last labels finish | `drain` command and service (PR #3, `f5a3b7e`, `12c8d0a`) | 2 new tests, 25 pass; CLI smoke test on a new database; on 21 Nov every edit was labelled |
| 6 | CP4 | 24 Nov | "Do the split as in the plan, create the analysis package" (давай split по плану, создавай пакет analysis) | Chronological split, receipt-time features, Q1 (PR #5) | Future-information test (features unchanged when later rows are added). The read-only audit found that `page_id` would leak the outcome; it was **excluded before any fit** (issue #32) |
| 7 | CP4 | 25 Nov | "Isn't keeping the collected data in git wrong?" (разве хранить данные сбора в гите правильно?) | Explanation of the brief's snapshot requirement; compressed snapshot in parts (PR #7) | Restore script rebuilds a byte-identical file, checked by SHA256 and 7 tests (issue #31) |
| 8 | CP4 | 25 Nov | Live application for Checkpoint 4 | Collector, scorer, queue, judgement form, monitor (PR #8) | Two independent AI reviews. **Corrected**: the first found 2 high and 9 medium problems, fixed in `133abbe`; the second found 4 medium, fixed in `abcee90`. Live run: 158 edits in 75 s |
| 9 | CP4 | 25-26 Nov | Freeze Q1 and Q2, then test once | Freeze record and test results (PR #10) | File hashes recorded before any test outcome was read (`docs/freeze_record.md`); `make reproduce` later reproduced the frozen model byte for byte |
| 10 | CP4 | 26 Nov | "Why is Isolation Forest below the simple rule?" (а почему у isolation forest меньше чем у простого правила?) | Explanation from the results; seed and unknown-outcome checks already declared | No model or verdict was changed after the test. The Q3 report's reading of the hour terms was **corrected after an AI review** (`docs/q3_results.md`, "Differences from the protocol") |
| 11 | CP4 | 26 Nov | Open the live page to the local network | Sign-in, HTTPS and network binding (PR #22) | 542 tests and a security review passed, but the student **rejected the network mode on the server** the same evening and kept only 127.0.0.1 with an SSH tunnel |
| 12 | after CP4 | 30 Nov | "Make the issues for now" (сделай пока что issues); then record past problems, which the teacher allowed retroactively | Issues #23-#28; retroactive issues #29-#37, each saying on its first line that it was recorded after the fact | Each was checked against the commits and PRs it cites |
| 13 | after CP4 | 1 Dec | "The teacher allowed training supervised models" (Преподаватель разрешил дообучить модели с учителем) | Protocol before any fit, models, freeze, secondary result (PR #38, issue #25) | Two review rounds before the freeze; the freeze record holds the model and source hashes; the main test on live edits of 3-6 Dec runs once after 9 Dec |
| 14 | after CP4 | 1 Dec | "Let's do the README for a clean clone" (давай пока займёмся README для чистого клона) | README steps (PR #39, issue #24) | Run step by step from a fresh GitHub clone; results recorded in the README |
| 15 | after CP4 | 6 Dec | Write the final report and show it for approval | First draft of the report (not in the repository) | Numbers taken only from committed result pages; the student reviews and approves the text before submission |
| 16 | after CP4 | 9 Dec | "Run the test on 3-6 December" (запускай тест на 3–6 декабря), after the AI found why the live collection had stopped | Diagnosis of the server's lost internet access from the copy and the server logs; the main supervised test run once; results page and figure handle a day without known outcomes (issue #25) | The test refused twice before reading any outcome (a changed frozen file, a copy taken during the outage); it was run from the frozen file versions, not by changing the check. Replayed scores agree with the stored ones (all within 1e-9 except 2 LOF scores, at most 2.1e-6). The lost outcomes are reported, and the days were not replaced (`docs/supervised_results.md`) |
| 17 | after CP4 | 10 Dec | "Make a separate supervised model check page" (нужно будет сделать наверное отдельную страницу supervised model check) and "put 3-6 December next to IF and LOF" (результаты 3-6 декабря поставить для сравнения с IF и LOF) | `/check` page on the running database; Isolation Forest and LOF added to the supervised part of `/results` | The page's top lists were compared with the stored main-test rankings of 3-6 December (equal) and are tested against the evaluation code; it is labelled a running check, not a test. The IF and LOF numbers of 15-18 November equal the frozen Q2 test |
| 18 | after CP4 | 10 Dec | "Update the server" (обнови сервер) and "add 3-6 Dec" (залить 3–6 дек) | Server updated to `main` from the uv cache (PyPI is not reachable from it); the main-test supervised scores of 3-6 December added to its database; `/check` marks scores stored long after receipt | Hash of the scores checked before and after the copy; every edit present and none scored before; service stopped while writing; `quick_check` ok; the server's days equal the main test. A first write attempt failed before writing anything (URI not enabled) and was repeated |

## Corrected or rejected output

The rows above marked in bold are the main cases:

- an unverified licence claim was removed (1);
- a leaking feature was excluded (6);
- review findings were fixed (8, 10);
- a working feature was not used (11).
