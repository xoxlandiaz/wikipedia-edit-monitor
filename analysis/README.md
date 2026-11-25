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
