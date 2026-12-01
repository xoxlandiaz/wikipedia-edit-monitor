# Supervised models: decision and protocol

Written on 1 December 2026, before any supervised model was fitted. Issue #25.

## Decision

On 1 December 2026 Aki reported that the teacher had allowed supervised models to be trained in addition to the
approved unsupervised ones. The form of the permission (written or oral) and its wording are still to be added here.

This is an addition to Q2. Nothing frozen changes: Q1 and Q2 (`docs/freeze_record.md`), their test results and the
results on 9-14 November stay as they are, and no frozen file in `analysis/` is edited (new code goes into
`analysis/supervised.py`).

## Question

Does a model trained on the outcome rank a day's eligible edits better than the frozen threshold baseline, by daily
precision@k? The outcome is the same as in Q2: tag observed at the first successful check between 48 and 54 hours.

## What was known before this protocol

- The Q2 validation and test results of the baseline, Isolation Forest and LOF, and the results on 9-14 November.
- Q3: temporary accounts, missing edit summaries, removed bytes and the minor flag go with the tag; no page creation
  was tagged.
- The outcomes of every day of the assessed dataset, 23 October to 18 November.

The model families and grids below were chosen with this knowledge. Any evaluation on days of the assessed dataset is
therefore not a clean test. The clean test is on new edits that the live application collects after the models are
frozen.

## Data and features

- **Training**: the eligible edits of the Q2 training part (23 October to 1 November) with a definite outcome
  (`tag_observed` = 1, `tag_not_observed` = 0). `unknown` edits are left out of training. They are not left out
  of any ranking.
- **Validation** (2-5 November): used only to choose settings.
- **Features**: the frozen Q2 feature table (`features.sqlite`, the same content hash as in `docs/freeze_record.md`)
  and the Q2 design matrix (`q2_design.Design`, fitted on the training edits): 13 scaled numeric columns, 4
  indicators, account category and lagged cluster. These are the inputs of the anomaly detectors, all known at receipt.
  `page_id` and every label field are never inputs.
- Each wiki is fitted, chosen and evaluated on its own. Bots are excluded as in Q2.

## Models and settings

Fixed here, before any fit. Score = predicted probability of the tag.

| model | settings | fixed |
|---|---|---|
| logistic regression (`LogisticRegression`, L2) | `C` 0.01, 0.1, 1.0; `class_weight` none, balanced (6) | `max_iter` 2000, lbfgs |
| gradient boosting (`HistGradientBoostingClassifier`) | `learning_rate` 0.05, 0.1; `max_leaf_nodes` 15, 63; `l2_regularization` 0, 1 (8) | `max_iter` 300, no early stopping, `random_state` 20261201 |

- **Choice**: highest validation PR-AUC on definite outcomes, per wiki and model, the first setting on a tie. This
  is the Q2 rule.
- **No refit**: the chosen model is the one fitted on the training edits only, as in Q2.
- **Baseline and detectors**: the frozen Q2 models with their frozen settings. They are not chosen again.

## Freeze

`python -m analysis.supervised --freeze` writes the record (time, model file and source hashes, chosen settings,
library versions). It is committed in `docs/supervised_freeze_record.md` before the first live test day starts.
The models are available at the later of the freeze and the last validation label used (8 November).

## Main test: live days after the freeze

- **Days**: 3, 4, 5 and 6 December 2026, complete UTC days of `event_ts`. If the freeze is not committed by 2
  December 23:59 UTC, the first four complete UTC days after the freeze commit are used instead.
- **Data**: the live application's database on the server. One consistent read-only copy is taken after every
  outcome is final (the last day + 54 h, 9 December 06:00 UTC). The edits are the application's own collection.
- **Eligible**: edits not known as bots at receipt. This is the same rule as the live scorer.
- **Features**: `app.scoring.live_features` (receipt-time `as_of`, with disturbed windows unknown) and the lagged
  cluster models of the live bundle. The scores of all methods are replayed with the same code on the copy.
- **Ranking and evaluation**: as in Q2 (`analysis.ranking`), unchanged:
  - budget k = min(100, ⌈5 % of the day's eligible edits⌉);
  - ties broken by the fixed hash order, also tie-averaged;
  - `unknown` edits keep their place, with bounds for all-tagged and all-not-observed;
  - paired day-block bootstrap of the difference to the baseline;
  - the Q2 verdict rule (`above` / `below` / `no difference shown`, robust to unknown or not).
- **Compared**: the baseline, logistic regression and gradient boosting. Isolation Forest and LOF are reported too.
- **Order**: features, scores and rankings are written, with hashes of the top lists, before any outcome is read.
  The run happens once.
- **Checks**:
  - replayed baseline scores against the scores the live application stored at receipt (agreement is reported);
  - every test edit has a label row;
  - recorded collector downtime per day is reported. Days are not replaced.

## Secondary: 15-18 November (second use, stated as such)

The same models on the Q2 test days, from the frozen `features_through_test.sqlite`, with the same rules. These
outcomes were already read on 25 November, and the baseline result there was known when this protocol was written. The
result is shown next to the frozen Q2 test results, is never pooled with them or with the live days, and cannot
change the conclusion of the main test.

## Reported

- Validation table of all settings.
- For both tests: the daily table, means with intervals, verdicts and PR-AUC.
- Logistic regression coefficients, on the scaled design, as a description only.

## Limits to state

- Training edits are a cold start (short editor histories).
- The live database started on 25 November, so editor histories and earlier labels are shorter than in validation.
- Training is from late October and the test from December: the distribution may have moved.
- Four days give coarse intervals that are too narrow (Q2 test results).
- The outcome is the tag, not vandalism. On Russian Wikipedia it is a lower bound of reverts.

## Amendments before the freeze (1 December 2026)

Made after the first validation draft (commit 5cfdf97) and an independent review of it, before the freeze. None of them
changes the data, models, settings grid, choice rule or evaluation rules above; the draft was re-run and gave the same
settings table and the same validation top lists.

- **The model class** moved to `analysis/classifier.py`, so that the frozen model file loads outside
  `python -m analysis.supervised`.
- **Frozen code**: the freeze records the hashes of the files that decide a feature, score, ranking or result,
  including the live application's feature rule (`app/scoring.py`, `app/config.py`). Both tests refuse if any of
  them changed. Other files (figures, reproduction, documents) may change before the tests.
- **Test days** are computed from the freeze time in the record. The freeze record is committed on the same UTC day.
- **Lagged-cluster models**: those of `data/analysis`, checked against the frozen Q2 hash. They are the same file as
  in the live bundle.
- **Live copy**: taken on the server with `sqlite3 live.sqlite ".backup copy.sqlite"`; the test checks it with
  `PRAGMA quick_check` and records its SHA256 and its `collection_meta` start before any outcome is read. The replayed
  features of every scored edit are written with the scores.
- **Secondary test**: refuses unless the frozen Q2 models reproduce the Q2 test rankings and the feature file is
  the one the Q2 test used, checked before any outcome is read.
- **Downtime** per day is the union of the recorded downtime intervals.
- **Stored scores**: agreement with the scores stored by the live application is reported per model version, with
  the largest difference.
