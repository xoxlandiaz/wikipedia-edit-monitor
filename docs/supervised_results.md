# Supervised models: results

Rules: `docs/supervised_protocol.md`; freeze: `docs/supervised_freeze_record.md`. Outcome: tag observed at the first
successful check between 48 and 54 hours; not vandalism, and on Russian Wikipedia a lower bound of reverts.

## Main test: live edits of 3-6 December 2026

Not run yet: the outcomes of these days are final after 9 December 06:00 UTC, when the copy of the live database is taken.

## Secondary: 15-18 November (second use of these days)

Evaluated once at 2026-12-01T06:54:28.676034+00:00. The outcomes of these days were read on 25 November for Q2, and the baseline result
there was known when the protocol was written, so this is not a clean test and is never pooled with the main test or
with the frozen Q2 results (`docs/test_results.md`). Before any outcome was read, the frozen Q2 models reproduced the
rankings of the Q2 test; their rows below equal those in `docs/test_results.md`.

| wiki | method | precision@100 (95 %) | minus baseline (95 %) | tie-averaged | PR-AUC | verdict | robust to unknown |
|---|---|---|---|---|---|---|---|
| enwiki | baseline | 0.557 (0.484-0.628) | - | 0.538 | 0.2047 | - | - |
| enwiki | logistic | 0.550 (0.460-0.640) | -0.007 (-0.127 to +0.125) | 0.550 | 0.2922 | no difference shown | no |
| enwiki | boosting | 0.780 (0.700-0.855) | +0.223 (+0.190 to +0.245) | 0.779 | 0.3383 | above | yes |
| enwiki | iforest | 0.492 (0.409-0.594) | -0.064 (-0.123 to -0.001) | 0.492 | 0.1258 | no difference shown | no |
| enwiki | lof | 0.149 (0.071-0.219) | -0.408 (-0.524 to -0.317) | 0.149 | 0.0647 | below | yes |
| ruwiki | baseline | 0.233 (0.187-0.259) | - | 0.238 | 0.1497 | - | - |
| ruwiki | logistic | 0.370 (0.351-0.391) | +0.138 (+0.098 to +0.179) | 0.370 | 0.2827 | above | yes |
| ruwiki | boosting | 0.359 (0.332-0.390) | +0.126 (+0.088 to +0.164) | 0.359 | 0.2664 | above | yes |
| ruwiki | iforest | 0.131 (0.098-0.172) | -0.101 (-0.160 to -0.015) | 0.131 | 0.0773 | below | no |
| ruwiki | lof | 0.048 (0.040-0.056) | -0.184 (-0.211 to -0.146) | 0.048 | 0.0285 | below | yes |

| wiki | day | method | tagged | unknown | precision |
|---|---|---|---|---|---|
| enwiki | 15 Nov | baseline | 44 | 0 | 0.440 |
| enwiki | 16 Nov | baseline | 61 | 1 | 0.616 |
| enwiki | 17 Nov | baseline | 64 | 0 | 0.640 |
| enwiki | 18 Nov | baseline | 53 | 0 | 0.530 |
| enwiki | 15 Nov | logistic | 63 | 0 | 0.630 |
| enwiki | 16 Nov | logistic | 65 | 0 | 0.650 |
| enwiki | 17 Nov | logistic | 46 | 0 | 0.460 |
| enwiki | 18 Nov | logistic | 46 | 0 | 0.460 |
| enwiki | 15 Nov | boosting | 67 | 0 | 0.670 |
| enwiki | 16 Nov | boosting | 79 | 0 | 0.790 |
| enwiki | 17 Nov | boosting | 88 | 0 | 0.880 |
| enwiki | 18 Nov | boosting | 78 | 0 | 0.780 |
| ruwiki | 15 Nov | baseline | 25 | 0 | 0.250 |
| ruwiki | 16 Nov | baseline | 16 | 3 | 0.165 |
| ruwiki | 17 Nov | baseline | 26 | 1 | 0.263 |
| ruwiki | 18 Nov | baseline | 25 | 1 | 0.253 |
| ruwiki | 15 Nov | logistic | 40 | 0 | 0.400 |
| ruwiki | 16 Nov | logistic | 36 | 1 | 0.364 |
| ruwiki | 17 Nov | logistic | 34 | 1 | 0.343 |
| ruwiki | 18 Nov | logistic | 37 | 1 | 0.374 |
| ruwiki | 15 Nov | boosting | 36 | 0 | 0.360 |
| ruwiki | 16 Nov | boosting | 34 | 2 | 0.347 |
| ruwiki | 17 Nov | boosting | 40 | 1 | 0.404 |
| ruwiki | 18 Nov | boosting | 32 | 1 | 0.323 |

Reading (secondary only):

* English: gradient boosting is `above` the baseline on every day, robust to unknown outcomes; logistic regression
  shows no difference.
* Russian: both supervised models are `above` the baseline, robust to unknown outcomes, and their top 100 holds
  few unknown edits (Isolation Forest's held 11-20 per day).
* Four days give coarse intervals that are too narrow (Q2 test results). Whether this holds on new edits is the
  question of the main test.

Figure: `docs/figures/supervised_daily.png` (daily shares of both wikis; the live days are added after the main test).
The application shows the same numbers on `/results` ("Models trained on the outcome").
