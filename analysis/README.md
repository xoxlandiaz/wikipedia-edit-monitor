# analysis: split, audit and live features

Read-only on the assessed database. Python 3.12+; tests need pytest.

```
python3 -m venv .venv && .venv/bin/pip install -r analysis/requirements.txt
export WIKIMON_DB=/path/to/wikimon.sqlite          # SHA256 is checked before use
.venv/bin/python -m analysis split
.venv/bin/python -m analysis audit                 # data/analysis/audit.md
.venv/bin/python -m analysis.q1 --jobs 8           # Q1, writes the frozen models
.venv/bin/python -m analysis lagged                # lagged-cluster models (needs frozen Q1)
.venv/bin/python -m analysis features              # train + validation (needs the lagged models)
.venv/bin/python -m analysis check-features --sample 500
.venv/bin/python -m pytest analysis/tests wikimon/tests
```

All steps in order, from the snapshot into a fresh folder, with a comparison: `make reproduce` (top-level README).

| Rule | Where |
|---|---|
| Split fixed in code; validation labels final (54 h) before the test period | `split.py` |
| `read_labels` refuses test outcomes without `final_evaluation=True` (a guard against accidents, not access control); every edit is returned, `unknown` too | `labels.read_labels` |
| Database opened with `mode=ro&immutable=1` (WAL header: `mode=ro` alone leaves side files) | `db.open_readonly` |
| Features read only `received_ts < t_r` and `checked_at < t_r`; edits with equal `t_r` do not see each other | `features.as_of`, `features.replay` |
| History, label and window counts computed in two independent ways that agree; row set checked by plain SQL | `check-features`, `tests/test_features.py` |
| Lagged cluster: rows received before `t_r` only, never the edit's own day, models fitted on the past only | `lagged.py`, `tests/test_lagged.py` |
| `page_id` is never read: it is filled by the label check and is missing exactly when the label is `unknown` | `features.py` |
| Editor category and bot group used only once recorded (`resolved_at < t_r`); temporary and IP names are known from the event | `known_category`, `known_bot` |
| Audit output does not depend on tag outcomes after the training part (label availability is reported for all days) | `audit.py` |

## Documented choices

- Split days are complete UTC days of `event_ts`; prediction time is `received_ts`.
- Editor history counts receipts in `[t_r - window, t_r)`, bots' earlier edits included. Distinct pages
  are counted over 7 days by stored title (`page_key`).
- `prior_tag_share` uses all definite labels recorded before `t_r` since the collection start.
- `size_rel = (len_new - len_old) / max(len_old, len_new, 1)`.
- Wiki windows are 15-minute UTC windows of `received_ts`, edits without the bot flag.
  `win_dev = ln((1 + mean of the four) / (1 + median of the 96 windows before them))`; it is missing for
  about the first 10 hours of 23 Oct (too few windows since the collection start).
- Backfill makes artificial bursts (and silences) in the windows on 26-27 Oct, 4 Nov (a validation day)
  and 6 Nov. `receipt_lag_s` marks a late edit itself; `win_late` counts late receipts in the four
  closed windows and so also marks on-time edits whose context is affected. Neither is a model input.
- `history_7d_complete = 0` marks edits whose 7-day history starts before the collection (cold start).
- Eligibility is decided at `t_r`: an edit of an account whose bot group was recorded only later stays in
  the table (12 edits in train and validation), so the table has slightly more rows than the audit's human counts.
- `features --through test` writes its own file, because its `prior_tag_share` uses labels of test edits
  once they are recorded. The command refuses until `q2.json` exists.

## Lagged editor cluster (`prev_cluster`)

- Reference day: UTC day of `min(event_ts, t_r)`, so an edit received after midnight still never sees the
  summary of its own day. The lagged day is the editor's latest active day before it, from 23 Oct on (22 Oct
  is a partial day), without a limit on its age; `prev_cluster_age` (not a model input) keeps the age in days.
  Editors without such a day get `no_history`; this is every edit of 23 Oct, which has no completed day.
- Summary: edits without bot flag received before `t_r`, with the Q1 editor-day definition. A late receipt can
  therefore change the summary of an old day, but only for edits after it.
- K-means is used because its bootstrap ARI is the highest on both wikis (0.996 and 0.979); tag outcomes
  played no part. k = 6 comes from the frozen Q1 record.
- Training days: refit for each day on the editor-days before it, as known when the day began. Later days: the
  frozen Q1 model, once its last input was received (8.2 s after 2 Nov 00:00 on enwiki, 1.2 s on ruwiki; until
  then the refit for 2 Nov). The method and k themselves were chosen label-free with the validation days, so
  they are hindsight for training and validation edits; the test edits come later than both. That is why
  `q1.json` (`inputs_complete_at`, 6 Nov) gives a later time than `ready` (2 Nov): it counts the choice of k.
- A rerun of `lagged` changes centres in the last digits, so the file hash changes and `features` must be
  rebuilt; the rebuilt table was identical in all 1,315,189 rows.
- Refits are assumed available at 00:00:00 of their day; fitting takes seconds and is not modelled.
- Cluster numbers: each refit is matched to the one before it on its own inputs, and the frozen model to the
  last refit, so a stored number never depends on later rows (tested through the whole path). They therefore
  differ from the Q1 numbers (`q1_number_of_cluster` in `lagged.json` maps them) and are not comparable between wikis.
- `data/analysis/lagged.json` holds the label-free diagnostics. Refits agree with the frozen model on at least
  99.28 % (enwiki) and 98.12 % (ruwiki) of their own inputs, the lowest on 24 Oct, when one day was available.
- The collection start leaves a trend: `no_history` falls from 31.8 % (24 Oct) to 15.9-18.5 % (1-5 Nov) on
  enwiki and from 28.2 % to 10.6-13.8 % on ruwiki, and the lagged day gets older on average (1.29 to 1.58 days
  and 1.27 to 1.47, training to validation).

## Q1: clustering of completed editor-days

`.venv/bin/python -m analysis.q1 --jobs 8` (about 5 minutes) writes `q1.md`, `q1.json` and
`q1_models.joblib` to `data/analysis`. It reads training and validation days only; the test days are
evaluated once, after Q1 and Q2 are frozen.

- Unit: one human editor on one complete UTC day of `event_ts`. Bots are excluded with everything known
  about them (retrospective analysis), so the bot flag is constant and the baseline `category x bot`
  reduces to the editor category.
- "Beats the baseline" is read as the plan states it: clusters INSTEAD of the category. Losing that
  comparison does not show that clusters carry no information beyond the category.
- `q1.json` records settings, seeds, versions, source and dataset hashes and when the model inputs were
  complete; `q1_source/` keeps the package as it was frozen. It is replaced only with `--refreeze` and not at
  all once Q2 is frozen. `--final-test` runs once and is the only caller that unlocks test labels. Before it
  reads a test day it checks: model file, `q1_source/` against the recorded hash, the code that decides the
  result unchanged since then (five files and `matrix`, `outcome_frame`, `evaluate` of `q1.py`; Q2 code goes into
  new modules), same dataset, recorded reference clusters reproduced, and a `q2.json` that names the same Q1
  and lagged model files (`q1_models_file_sha256`, `lagged_models_file_sha256`). `q1_test_started.json` marks
  the attempt, so an interrupted one counts as a read. All guards work per output folder, against accidents only.
- Seven features (`editor_days.FEATURES`), standardised on training data; no label, category or bot flag.
  The time span of the day was dropped before any fit (training r = 0.84-0.86 with the edit count).
- K-means (`n_init=10`) and Gaussian mixture (`reg_covar=1e-3`, one initialisation, at most 200
  iterations) use all training editor-days. Ward: English on a fixed random subsample of 10,000 training
  editor-days, Russian in full; unseen days go to the nearest Ward centroid.
- Settings (k = 3-8, mixture covariance) are chosen per wiki and method without labels: best silhouette on
  the reference set among settings with median bootstrap ARI >= 0.7, otherwise the most stable one.
- Reference set: fixed random 10,000 validation editor-days (all if fewer). ARI: 20 bootstrap models, 190
  pairs; resampling unit is the editor, whole editors with replacement. The pairs share 20 models, so the
  5-95 % range describes their spread and is not a confidence interval. Each bootstrap Ward model draws
  its own English subsample (the frozen model uses the one fixed sample), so its ARI includes that variation.
- eta squared and NMI refer to the edit-level tag indicator, definite labels only; `unknown` as not
  observed is the sensitivity run. Intervals: 1,000 paired bootstrap draws of editors.

## Q2: live ranking of edits

`.venv/bin/python -m analysis.q2` fits every setting on the training edits, ranks all eligible validation edits
and only then reads the validation outcomes; it writes `q2_draft.json`, `q2.md` and `q2_models.joblib`.
`--freeze` turns the reviewed draft into `q2.json`, `features --through test` then becomes possible, and
`--final-test` evaluates the test days once. Every daily top k is a **retrospective evaluation of receipt-time
scores**: the scores were computed after the collection by replaying the stored edits, each from what was recorded
before its receipt, and stored before any outcome was joined to them. The outcome is "tag observed at the first successful check between 48 and 54 hours"; it is
not vandalism, and on Russian Wikipedia it is a lower bound of reverts.

Fixed on 2026-11-25 in code, before any validation outcome was read for Q2 (the Q1 validation tag shares by
category and cluster, 24 Nov, were known by then and may have informed the baseline signs):

- **Eligible**: every edit not known as a bot at `t_r`. Each wiki is its own stratum.
- **Budget**: k = min(100, ceil(5 % of the day's eligible scored edits)). The plan counts labelled edits;
  clarification 3 of the approval makes the budget independent of label availability. On these volumes k is 100.
- **Day**: UTC day of `event_ts`. **Equal scores**: pseudo-random order by SHA-256 of seed, wiki and revision, the
  same for every method; `tie-averaged` precision is expected tagged / expected definite over all orders.
- **Unknown outcomes** keep their place and are never replaced. Precision@k = tagged / definite in the top k;
  also reported: every unknown as not observed, every unknown as tagged, and the coverage.
- **Threshold baseline**: number of signs (0-5): account not known to be permanent; at most *a* edits in 7 days;
  at least the share *r* of the page removed; no edit summary; at least the share *c* of the editor's already
  labelled edits tagged. Grid: a in 0, 2, 10; r in 0.05, 0.2, 0.5; c in 0.02, 0.1, 0.3. It encodes the direction
  of risk, which the unsupervised detectors do not know. It has 27 settings against 6 and 3, so it gets the most
  validation optimism; its PR-AUC has only six steps, which works against it.
- **Isolation Forest**: 300 trees, `max_samples` 256, 1024, 4096, `max_features` 0.5, 1.0, all training edits.
- **LOF** (`novelty=True`): `n_neighbors` 20, 50, 100; English on a fixed random sample of 20,000 training edits,
  Russian on all 80,428.
- **Choice**: highest validation PR-AUC (definite outcomes) per wiki and method. The validation results are
  therefore optimistic; only the test days compare the methods fairly.
- **Design matrix** (`q2_design.py`): 13 numeric columns standardised on training data (sizes, counts and windows
  on a log scale, hour as sine and cosine), 4 indicators, category (`unknown` and IP as `other`) and `prev_cluster`
  one-hot and not scaled. A missing `prior_tag_share` is 0 with the indicator `no_prior_label`; windows missing in
  the first collection hours take the training median.
- **Intervals**: day-block bootstrap of the mean over days, all n^n resamples enumerated. Four days give only 35
  different resamples, so intervals are coarse, and too narrow: in a simulation by the reviewer (normal data, no
  difference) they covered about 80 % instead of 95 %, and the lower end lay above zero in 10 % of runs.
- **Seeds**: five seeds of Isolation Forest and of the English LOF subsample, a declared secondary output of
  validation and test. 20261126 was fixed first and is the main model whatever the others show.
- **Robustness** (never used to choose): training rows with a complete 7-day history only, without
  `prev_cluster`, without edits whose window context contains backfilled receipts.
- **Resources**: the draft took 3.5 minutes on 10 cores (`n_jobs=-1`) with other work running, 3.2 GB maximum resident
  memory and 4.5 GB peak footprint (macOS), measured once.
- **Availability**: `available_at` is the last `checked_at` of a validation label used for the choice.

Added on 2026-11-25 after the validation results and before any test outcome, because the independent review
asked for it; the chosen settings were not touched:

- **Verdict rule for the test**: a method is called `above` or `below` the baseline only if the interval of the
  paired difference excludes zero both for the fixed order of equal scores and for the tie-averaged precision;
  otherwise `no difference shown`. `robust_to_unknown` states whether this still holds in the case least
  favourable to the verdict (all unknown outcomes counted as tagged for one method and as not observed for the
  other), again for both the fixed and the averaged order of equal scores.
- **Stored for the report**: reasons of the unknown outcomes inside the top k, precision@1..100, PR-curve points,
  and the scores and ranks of all eligible test edits (`q2_test_scores.sqlite`). Joining these with the outcomes
  later is presentation only, never another choice. In precision@1..100 a day whose first edits are all unknown is
  left out until its first definite edit; PR-curve points are evenly spaced in recall, so few describe the top k.
- **Order on the test**: features, scores and rankings are written before outcomes are joined to rankings. The
  features themselves contain labels of earlier edits once recorded before `t_r`, as the approved scope allows.
- **Checks before the first test outcome**: model, Q1 and lagged files, unchanged code and library versions, the
  validation rankings reproduced, training and validation rows of the through-test table equal to the frozen ones
  (`features_content_sha256`), that table made by the frozen code, its test rows complete (plain SQL) with a sample
  of 200 equal to the SQL reference, all four days present, every test edit with a label row.
- Code for later questions goes into new modules; editing any file frozen with Q2 (all but `audit.py`) blocks the
  test evaluation of Q1 and Q2. `data/analysis/q2_source/` keeps the frozen sources.

Limits to state with the results: training edits are a cold start (36-38 % have a complete 7-day history against
100 % in validation; 38 % against 20 % have no labelled earlier edit on English, 31 % against 13 % on Russian), so
the detectors partly score collection age. Baseline ranks inside a tie are arbitrary. On 4 Nov about three hours
of outcomes are missing.

## Additional evaluation on 9-14 November

`.venv/bin/python -m analysis.unseen --features`, then `--run` (once). The frozen Q2 models rank six gap days that were not
used for anything; rules in `docs/unseen_days_protocol.md`, results in `docs/unseen_days_results.md`. Needs the frozen Q2
and its test result, the same code, models and library versions. It writes `q2_unseen_ranking.json` before it reads an
outcome, and `q2_unseen.json`. A robustness check decided after the test was read: nothing is pooled or changed.

## Q3: edit characteristics and the tag

`.venv/bin/python -m analysis.q3` (about a minute) reads the 27 complete days and writes `q3.json` and `q3.md`. Rules in `docs/q3_protocol.md`, results and differences
from the protocol in `docs/q3_results.md`. Editor-level tests (each editor counted once) and the edit-level model
(logistic GEE with working independence, clustered by editor) are kept apart; Holm within each family per wiki.

## Exploration and figures

`.venv/bin/python -m analysis.explore` (under a minute) runs the nine queries in `analysis/queries/` (one question each,
`Q-E1` to `Q-E9`) and writes `explore.json` and `explore.md`; `.venv/bin/python -m analysis.figures` then draws all
figures in `docs/figures/` from `q3.json`, `q2_test.json`, `explore.json` and `bots.json` (run `analysis.bots` below
first). Findings and the list of figures: `docs/exploration.md`.

- Written on 2026-11-26, after Q1-Q3: it informed no choice. Nothing is fitted; the Q1 profiles and shares use the frozen
  Q1 models, the anomaly timeline the stored Q2 test scores (file hash checked).
- The Q1 shares and the timeline read the test outcomes again, for presentation only. The code stops unless the Q1 groups
  have the edit counts and tagged shares of `q1_test.json`, and the scored days, their eligible edits and the daily top k
  of Isolation Forest (tagged, unknown, precision) equal `q2_test.json`.
- Intervals of the Q1 shares: 1,000 resamples of whole editors, seed 20261129. Cluster names come from the profile: the
  feature at least 0.8 training SD above the mean (largest), otherwise "few edits" or "mixed".
- Burst: an hour whose number of edits in the day's top 100 has a Poisson upper tail below 0.05 / 96, against the 100
  spread over the day's hours like all eligible edits. A descriptive marker, not a test.

## Bot profile

`.venv/bin/python -m analysis.bots` (about 15 s, assessed database read-only) describes the bot edits that Q1-Q3 and the
live ranking leave out: marking (event flag, bot group, both), share of the work, edits per bot account (no identifier
is read; edits without the bot flag), edit characteristics and tagged share against human edits, and UTC hours per
day, summarised as the median day because a few one-off runs dominate the summed Russian hours (queries `Q-E10` to
`Q-E12`). It writes `bots.json` and `bots.md`; `analysis.figures` draws `docs/figures/bots.png` from them. Descriptive
only, written on 2026-11-26 after Q1-Q3. Findings: `docs/bots.md`.

## Robustness investigations

`.venv/bin/python -m analysis.robustness` (a second) collects six robustness investigations: Q2 seeds, unknown
outcomes in the top 100, training variants (run by `q2` with its main results), the unseen days 9-14 November (run by
`analysis.unseen` after the test was read); Q1 with unknown labels as not observed; the Q3 sensitivities. It reads
only the stored result files (their SHA256 is recorded), fits and tests nothing, and writes `robustness.json` and
`robustness.md`. Questions, timing and findings: `docs/robustness.md`, whose tables a test compares with the generated
report.

## Supervised models (addition to Q2, issue #25)

Rules fixed before any fit: `docs/supervised_protocol.md`. Logistic regression and gradient boosting on the Q2 design
matrix, trained on the definite outcomes of the training days, settings chosen by validation PR-AUC, compared with the
frozen Q2 baseline by the Q2 ranking rules. Needs the frozen Q2 (`q2.json`); no frozen file is changed.

```
.venv/bin/python -m analysis.supervised                 # fit and choose: supervised_draft.json, supervised.md
.venv/bin/python -m analysis.supervised --freeze        # supervised.json, with the live test days
.venv/bin/python -m analysis.supervised --live COPY     # main test, once: read-only copy of the live database
.venv/bin/python -m analysis.supervised --past-test     # secondary, once: 15-18 November (second use of these days)
```

- Training uses only `tag_observed` and `tag_not_observed`; `unknown` edits are left out of training, never out of a ranking.
- The main test replays `app.scoring.live_features` on the copy for every method, so all methods see the same
  features as the live scorer; it compares the replayed Q2 scores with the scores the application stored at receipt.
- Both tests write their rankings and top-list hashes before they read an outcome and refuse a second run.
