# CLAUDE.md

Context for Claude Code in this repository. Owner: Aki (student Akmal; module UDE5014CM,
supervisor Sanjar Bekov). **Aki writes in Russian: answer in Russian.** Code, comments,
commit messages and report text stay in English.

## Project

**Wikipedia Edit Behaviour Monitor**, approved by Bekov on 2026-10-20. Automated collection of
English and Russian Wikipedia article edits from Wikimedia EventStreams + MediaWiki API into
SQLite, then analysis and an application for patrollers:

- **Q1** (retrospective): cluster completed human editor-days (K-means, Ward with
  nearest-centroid assignment, Gaussian mixture) vs the baseline editor category × bot flag;
  η² with editor-clustered bootstrap CIs, NMI, bootstrap ARI (target median ≥ 0.7).
- **Q2** (live): edit-level anomaly scores at receipt time (Isolation Forest, LOF
  `novelty=True`) vs a threshold baseline; daily precision@k,
  k = min(100, ⌈5 % of the day's labelled non-bot edits⌉), day-block bootstrap; PR-AUC secondary.
- **Q3** (association): which edit characteristics differ between tagged / not tagged human edits.
- App: risk-ranked edits, patroller judgement form, collection monitor. ≥ 6 visualisations.

The approved plan is the method. Read before designing anything:
`docs/wikipedia_scope_revision_2.md` (sections 3–10) and `docs/bekov_approval_2026-10-20.md`.

## Hard rules

- **All code is written from scratch.** The old country/FX prototype (`app.py`, `collector.py`,
  `ml_pipeline.py`, `country_intelligence.db`, `models/`, `visuals/` in Aki's old folder) is
  not used and not copied from.
- **The assessed DB is read-only.** Never write to it, never run `wikimon run|drain|init` on it.
  Open it with `sqlite3.connect("file:<path>?mode=ro", uri=True)` or work on a copy.
  `wikimon.db.connect` sets pragmas, so do not use it on the original either.
- **English and Russian are separate strata**: fit, tune and evaluate per wiki; never pool results.
- **Bots** are stored but excluded from the live ranking and from Q2/Q3; profiled separately.
  Q1 uses human editor-days.
- **No future information.** Live features are built by an `as_of(t_r)` function that reads
  only rows with `received_ts < t_r` and labels with `checked_at < t_r`. Use `received_ts`, not
  `event_ts`, as the prediction time.
- Pilot data (`docs/pilot_sizing*.py`, 2026-10-14) is feasibility evidence only, never analysed.
- Never commit data, databases, logs or the HMAC key (`.gitignore` covers them). No secrets,
  passwords or server details in the repo. No API keys or paid sources.

## Bekov's clarifications (part of the approved method)

1. **Label wording**: "tag observed at the first successful check between 48 and 54 hours", not an
   exact 48 h outcome. Report `observation_age_s`. Keep `tag_not_observed` and `unknown` apart.
   Absence of the tag does not mean the edit was never reverted (ruwiki flagged revisions make
   its rate a lower bound).
2. **Freeze the model before testing.** All validation labels used to choose settings must be
   available before the test period starts: allow the full 54 h, not just a 48 h gap. Earlier
   labels may inform later predictions if already recorded at prediction time. Record model
   availability (`models.available_at`) and feature and label timestamps.
3. **Ranking independent of label availability.** Fix the review budget and the top-ranked
   edits from eligible scored edits before looking at outcomes. Do not drop unknown-label edits
   and back-fill with lower-ranked labelled ones. Report label coverage inside the rankings and
   how unknowns affect precision. Daily top-k = retrospective evaluation of stored receipt-time
   scores.
4. **Proportionate statistics.** Define editor-level summaries precisely (each editor counted
   once) and keep their findings separate from edit-level GEE (clustered by editor). Removing
   the 1 % busiest pages is a sensitivity check, not control for page dependence. Four held-out
   days are a limited temporal evaluation: say so when interpreting bootstrap CIs. Holm within
   each test family per wiki.
5. **Document implementation choices**: threshold baseline rule, clustering features, Ward and
   LOF fitting-sample sizes (fixed random training subsample, seed recorded), bootstrap
   settings, resource limits. Keep ≥ 5 useful DB queries, ≥ 3 robustness investigations,
   ≥ 8 meaningful automated tests **including the future-information test** (features must not
   change when future rows are added to the DB).

Split from the plan: training → validation (settings chosen here only) → gap → test (used once).
Fix the exact day boundaries in code and in the report before reading any test labels.

## Final dataset (verified 2026-11-24)

- Local copy (Mac): `/Users/user/DS/wikimon_final_2026-11-24/wikimon.sqlite`,
  SHA256 `822e5eee…f6497d1` (full value in the `SHA256SUMS` file made with the copy). Check the hash before use.
- Collection: `2026-10-22T08:57:12Z` → `2026-11-19T08:41:05.458Z` (`collection_end_iso`;
  last edit 08:40:59Z). No edits after the end. All edits labelled (drain finished 2026-11-21).
- **3,854,522 edits**: enwiki 3,466,275, ruwiki 388,247.
- Labels (`edit_labels.state`): enwiki tag_observed 4.25 %, unknown 0.40 %; ruwiki tag_observed
  1.90 %, unknown 0.98 %. Label age 48.0–50.9 h.
- **unknown = 17,820**: `request_failed` 10,950 (all edits of 4 Nov 05:44–08:35 UTC, whose
  checks fell into the server's DNS outage on 6 Nov; unrecoverable, report as a collection
  network failure) + `revision_not_found` 6,870.
- ~1.7 % of edits were received > 10 min after `event_ts` (26–27 Oct, 4 and 6 Nov; max 5.4 h):
  EventStreams lag / network loss, backfilled from the stream, no edits lost.
- 63 `collection_gaps` rows of type `stream_data_gap` (about 12 h in total) are detector false
  positives per a sample check (stream lag, not missing data). Document in the method.
- 549 events quarantined with `missing_user`, all ruwiki.
- Editors: temporary accounts (`~…` names) present; the IP category is effectively empty
  (IPs hidden on both wikis). Usernames are HMAC-pseudonymised; analysis needs no key.

Main tables: `edits` (PK `wiki, rev_id`; `event_ts`, `received_ts`, `bot_flag`, `minor`,
`len_old/len_new`, `comment_empty`), `editors` (category, bot), `edit_labels` (frozen by
triggers), `models`, `edit_scores`, `patroller_judgements` (never merged into labels, never used
for training), `collection_sessions`, `collection_gaps`, `quarantine`, `collection_meta`;
views `v_edits`, `v_daily_collection`. Schema: `wikimon/schema.sql`.

## Layout and commands

- `wikimon/` — collector (stdlib only, Python 3.10+). Collection is finished; treat it as frozen
  evidence. Change it only with a reason, and keep its tests green.
- `wikimon/tests/` — collector tests: `python3 -m pytest wikimon/tests`
- `scripts/` — read-only check scripts; `deploy/` — server setup, `STOP_COLLECTION.md`.
- `docs/` — approved plan, Bekov's letter, pilot scripts.
- Analysis, models, app and their tests do not exist yet; put them in new packages
  (e.g. `analysis/`, `app/`) with their own `requirements.txt`, separate from `wikimon/`.

```
python3 -m wikimon status --db <copy>.sqlite     # summary; run on a copy only
python3 -m pytest wikimon/tests
```

Plan (section 11): the repo will ship a pseudonymised snapshot, and one command
(`make reproduce`) rebuilds features, models, tables and figures from it.
