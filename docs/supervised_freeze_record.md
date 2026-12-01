# Freeze record of the supervised models

Written right after the freeze, before any edit of the main test days was collected and before the secondary test
was run. Rules: `docs/supervised_protocol.md`. The files are in the git-ignored `data/analysis/`; these hashes identify them.

| | |
|---|---|
| Frozen at | 2026-12-01T06:53:42.210858+00:00 |
| Available at (live edits received from) | 2026-12-01T06:53:42.210858+00:00 |
| Last training or validation label used | 2026-11-08T00:00:39.230937+00:00 |
| Main test days (UTC days of `event_ts`) | 3, 4, 5, 6 December 2026 |
| Outcomes final, copy of the live database after | 2026-12-09T06:00:00+00:00 |
| Commit with the frozen code | `c9115c691f8345e1dd76a8c6bed54a1ff6740b78` |
| SHA256 `supervised.json` | `fe80caab61b4c2466722f6d876d6549448835b926dd04e0d4edac28cf6ce98cd` |
| SHA256 `supervised_models.joblib` | `e4c9cefe6a5b2f8cb66c528a482986e9d5d54cd835eaa97039ef297f459ba18c` |
| SHA256 of the frozen Q2 models compared against | `f8aab154203905fe0ff454a1ead7241a4c632f9b8c33e7e05b045bebd01eb87a` |
| Content SHA256 of the train and validation features (= Q2) | `a2ac8d9744239047be22d2888d5bdcec6f39a9ae5741606bd2e2211340c851bc` |
| SHA256 of the checked source hashes (sorted JSON, 19 files incl. `app/scoring.py`, `app/config.py`) | `a3bb0692c50c4ee6640353e2e09363b297d056f0c461c5c69ac30d10578e5bcf` |
| Dataset SHA256 | `822e5eeefae4966bc392885878684c839562431f2cf4fceeca8795f5bf6497d1` |
| Versions | {'python': '3.15.2', 'numpy': '2.5.5', 'pandas': '3.1.1', 'scipy': '1.18.1', 'sklearn': '1.9.1'} |

## Chosen settings (highest validation PR-AUC)

* enwiki: logistic {'C': 0.01, 'class_weight': None}; boosting {'learning_rate': 0.1, 'max_leaf_nodes': 15, 'l2_regularization': 1.0} (trained on 859,435 edits with a definite outcome, 50,576 tagged)
* ruwiki: logistic {'C': 0.01, 'class_weight': None}; boosting {'learning_rate': 0.05, 'max_leaf_nodes': 15, 'l2_regularization': 1.0} (trained on 79,362 edits with a definite outcome, 2,566 tagged)

## Validation (2-5 November; settings chosen here, so optimistic)

| wiki | method | precision@100 (95 %) | minus baseline (95 %) | tie-averaged | PR-AUC |
|---|---|---|---|---|---|
| enwiki | baseline | 0.612 (0.579-0.655) | - | 0.562 | 0.2094 |
| enwiki | logistic | 0.587 (0.547-0.619) | -0.025 (-0.065 to +0.015) | 0.587 | 0.2964 |
| enwiki | boosting | 0.796 (0.732-0.840) | +0.184 (+0.075 to +0.245) | 0.796 | 0.3434 |
| ruwiki | baseline | 0.291 (0.270-0.316) | - | 0.286 | 0.1857 |
| ruwiki | logistic | 0.387 (0.363-0.403) | +0.096 (+0.059 to +0.134) | 0.387 | 0.3134 |
| ruwiki | boosting | 0.409 (0.375-0.448) | +0.119 (+0.075 to +0.168) | 0.409 | 0.3161 |

Notes:
* The baseline row is the frozen Q2 baseline on the same days (`docs/freeze_record.md`).
* On English, one setting not chosen (learning rate 0.1, 15 leaves, no L2) diverged: about 1,200 validation edits got probability 1.0, ties at the cut-off and precision 0.239. The rule rejected it; the chosen setting has at most 2 ties at the cut-off per day.
* Training labels were recorded until 4 November, inside the validation period, so the early validation days are scored by a model that could not have existed then. Validation is only used to choose settings.
* Reviewed independently (read-only) before the freeze, two rounds; the findings are fixed in 08d301d and the commit above.
