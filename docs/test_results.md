# Test results (15-18 November 2026)

A later additional check on 9-14 November, kept apart from these results: `docs/unseen_days_results.md`. It also notes that
no page creation was observed with the tag, which affects how the Isolation Forest results below are read.

Evaluated once, after the freeze (2026-11-25T19:32:48.698810+00:00; `docs/freeze_record.md`): Q2 at 2026-11-25T19:35:55.803133+00:00, Q1 at 2026-11-25T19:36:03.446905+00:00. 
The models were not changed afterwards. Outcomes are "tag observed at the first successful check between 48 and 54 hours", not vandalism; on Russian
Wikipedia they are a lower bound of reverts. Four days are a limited temporal evaluation: the day-block intervals have only 35 different resamples and
are coarse and too narrow (about 80 % instead of 95 % coverage in the reviewer's simulation).

## Q2: precision@100 per day, mean of four days

Verdict rule, fixed before the test: `above` or `below` only if the paired interval excludes zero for the fixed order of equal scores and for the tie-averaged precision.

| wiki | method | precision@100 (95 %) | minus baseline (95 %) | tie-averaged | PR-AUC | verdict | robust to unknown | validation precision |
|---|---|---|---|---|---|---|---|---|
| enwiki | baseline | 0.557 (0.484-0.628) | - | 0.538 | 0.2047 | - | - | 0.612 |
| enwiki | iforest | 0.492 (0.409-0.594) | -0.064 (-0.123 to -0.001) | 0.492 | 0.1258 | no difference shown | no | 0.390 |
| enwiki | lof | 0.149 (0.071-0.219) | -0.408 (-0.524 to -0.317) | 0.149 | 0.0647 | below | yes | 0.191 |
| ruwiki | baseline | 0.233 (0.187-0.259) | - | 0.238 | 0.1497 | - | - | 0.291 |
| ruwiki | iforest | 0.131 (0.098-0.172) | -0.101 (-0.160 to -0.015) | 0.131 | 0.0773 | below | no | 0.127 |
| ruwiki | lof | 0.048 (0.040-0.056) | -0.184 (-0.211 to -0.146) | 0.048 | 0.0285 | below | yes | 0.038 |

Seeds (declared secondary output; the first seed is the main model whatever the others show):

| wiki | method | precision@100, five seeds | verdicts |
|---|---|---|---|
| enwiki | iforest | 0.492, 0.423, 0.333, 0.436, 0.370 | no difference shown, below, below, below, below |
| enwiki | lof | 0.149, 0.114, 0.141, 0.119, 0.149 | below, below, below, below, below |
| ruwiki | iforest | 0.131, 0.141, 0.147, 0.119, 0.125 | below, below, below, below, below |

Russian LOF is fitted on all training edits and has no seed. Unknown outcomes in the Isolation Forest top 100 on Russian: 11, 13, 16, 20 of 100 per day, against 0, 3, 1, 1 for the baseline.

| wiki | day | method | tagged | unknown | precision | base rate |
|---|---|---|---|---|---|---|
| enwiki | 15 Nov | baseline | 44 | 0 | 0.440 | 0.0557 |
| enwiki | 16 Nov | baseline | 61 | 1 | 0.616 | 0.0599 |
| enwiki | 17 Nov | baseline | 64 | 0 | 0.640 | 0.0643 |
| enwiki | 18 Nov | baseline | 53 | 0 | 0.530 | 0.0610 |
| enwiki | 15 Nov | iforest | 39 | 1 | 0.394 | 0.0557 |
| enwiki | 16 Nov | iforest | 65 | 0 | 0.650 | 0.0599 |
| enwiki | 17 Nov | iforest | 50 | 0 | 0.500 | 0.0643 |
| enwiki | 18 Nov | iforest | 42 | 1 | 0.424 | 0.0610 |
| enwiki | 15 Nov | lof | 15 | 0 | 0.150 | 0.0557 |
| enwiki | 16 Nov | lof | 4 | 1 | 0.040 | 0.0599 |
| enwiki | 17 Nov | lof | 24 | 1 | 0.242 | 0.0643 |
| enwiki | 18 Nov | lof | 16 | 1 | 0.162 | 0.0610 |
| ruwiki | 15 Nov | baseline | 25 | 0 | 0.250 | 0.0247 |
| ruwiki | 16 Nov | baseline | 16 | 3 | 0.165 | 0.0270 |
| ruwiki | 17 Nov | baseline | 26 | 1 | 0.263 | 0.0235 |
| ruwiki | 18 Nov | baseline | 25 | 1 | 0.253 | 0.0331 |
| ruwiki | 15 Nov | iforest | 12 | 11 | 0.135 | 0.0247 |
| ruwiki | 16 Nov | iforest | 17 | 13 | 0.195 | 0.0270 |
| ruwiki | 17 Nov | iforest | 8 | 16 | 0.095 | 0.0235 |
| ruwiki | 18 Nov | iforest | 8 | 20 | 0.100 | 0.0331 |
| ruwiki | 15 Nov | lof | 4 | 0 | 0.040 | 0.0247 |
| ruwiki | 16 Nov | lof | 4 | 1 | 0.040 | 0.0270 |
| ruwiki | 17 Nov | lof | 5 | 1 | 0.051 | 0.0235 |
| ruwiki | 18 Nov | lof | 6 | 2 | 0.061 | 0.0331 |

### Reading

* On English the baseline has the highest precision on the mean. The main Isolation Forest is not separable from it by the rule (`no difference shown`), but the four other seeds are all `below`: the main seed is the best of the five, so this verdict must not be read as equality.
* On Russian both detectors are `below` the baseline; for Isolation Forest this does not hold in the least favourable treatment of unknown outcomes, because its top 100 contains many unknown ones.
* The baseline is above the base rate on every day; the Russian baseline is lower than on validation (0.233 against 0.291), as expected of settings chosen on those days and of four days.

## Q1: eta squared with the tag outcome

| wiki | grouping | eta squared (95 %) | minus category (95 %) | NMI | validation |
|---|---|---|---|---|---|
| enwiki | category (baseline) | 0.104 (0.094-0.115) | - | 0.111 | 0.101 |
| enwiki | kmeans | 0.026 (0.022-0.029) | -0.078 (-0.090 to -0.068) | 0.018 | 0.027 |
| enwiki | ward | 0.026 (0.023-0.030) | -0.078 (-0.089 to -0.068) | 0.016 | 0.030 |
| enwiki | gmm | 0.028 (0.024-0.032) | -0.076 (-0.088 to -0.065) | 0.016 | 0.033 |
| ruwiki | category (baseline) | 0.094 (0.075-0.114) | - | 0.113 | 0.161 |
| ruwiki | kmeans | 0.042 (0.033-0.053) | -0.052 (-0.073 to -0.031) | 0.025 | 0.042 |
| ruwiki | ward | 0.050 (0.039-0.063) | -0.044 (-0.066 to -0.023) | 0.025 | 0.047 |
| ruwiki | gmm | 0.030 (0.021-0.042) | -0.064 (-0.085 to -0.042) | 0.010 | 0.020 |

No clustering explains more of the tag outcome than the editor category on either wiki. Losing this comparison does not show that clusters carry no information beyond the category.

Full numbers: `data/analysis/q2_test.json`, `q1_test.json` (not in git). Labels of the test days were read once and the results are reported whatever they show.
