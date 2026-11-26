# Robustness investigations

Six investigations of whether the conclusions of Q1-Q3 depend on a choice that could have been made otherwise. R1-R3,
R5 and R6 were run by `analysis.q1`, `analysis.q2` and `analysis.q3` with the main results; R4, and the unseen-day rows
of R1 and R2, by `analysis.unseen` after the test was read. This page only collects them (`python -m analysis.robustness`
reads the stored result files; nothing is fitted or tested again). None of them was used to choose a setting. Each wiki
is reported apart; the tables below are equal to the generated `data/analysis/robustness.md` from its first wiki heading
on.

Outcome everywhere: tag observed at the first successful check between 48 and 54 hours. `unknown` is kept apart from
not observed. A tag not observed does not mean the edit was never reverted; on Russian (flagged revisions) the tagged
share is a lower bound of reverts.

| | question | changed | decided | full tables |
|---|---|---|---|---|
| R1 | Does the Q2 verdict depend on the random seed? | Isolation Forest and the English LOF subsample refitted with four more seeds | in `bc3d55a` (25 Nov), with the Q2 draft, as a declared secondary output; the first seed is the main model | `docs/test_results.md`, `docs/unseen_days_results.md` |
| R2 | Do the unknown outcomes in the top 100 change the Q2 verdict? | unknown counted as not observed and as tagged | bounds, verdict rule and "robust" in `bc3d55a` (25 Nov), before the draft and any test outcome | `docs/test_results.md`, `docs/unseen_days_results.md` |
| R3 | Does the Q2 result depend on how the training rows were built? | complete 7-day history only; without the previous-day cluster; without backfilled window context | in `bc3d55a`, with the Q2 draft; validation days only | `q2.md` (generated, not in git) |
| R4 | Does the Q2 verdict hold on other days? | the frozen models on 9-14 November, not used in fitting or choosing anything | after the test was read (`docs/unseen_days_protocol.md`, committed before the run) | `docs/unseen_days_results.md` |
| R5 | Does Q1 depend on the unknown labels? | unknown counted as not observed | with the Q1 method | `q1.md` (validation) and `q1_test.json` (test); generated, not in git |
| R6 | Do the Q3 associations depend on busy pages, unknown labels or repeated editors? | without the 1 % most-edited pages; unknown as not observed; one edit per editor | in `docs/q3_protocol.md`, before Q3 was run | `docs/q3_results.md` |

## What they show

* **R1, seed.** On English the result of Isolation Forest depends on its seed: its mean precision@100 on the test days
  ranges from 33.3 to 49.2 % over the five seeds, and only the main seed, the best one, is `no difference shown`
  against the baseline; none of the four others is (all `below`). The verdict `no difference shown` therefore must not
  be read as "as good as the baseline". English LOF and Russian Isolation Forest keep their verdict (`below`) with every
  seed in every period. Russian LOF uses all training edits and has no seed.
* **R2, unknown outcomes.** On English the bounds lie within about 3 points of the main value, and LOF's `below` holds
  in the least favourable case. On Russian, Isolation Forest puts many edits with an unknown outcome into its top 100
  (11-20 of 100 per test day, all `revision_not_found`). Counted as tagged, its precision would be 26.2 % on the test
  days (28.3 and 29.3 % on the validation and unseen days), near the baseline's, so its `below` on Russian is not robust
  to the unknown outcomes; LOF's is. This upper bound is an extreme case: 58 of those 60 unknown places on the test
  days are page creations, and no Russian page creation with a definite outcome carries the tag
  (`docs/unseen_days_results.md`, noticed after the test; a likely reason, not checked for single pages). The verdict
  rule is not changed because of it.
* **R3, training rows.** No variant brings a method near the baseline on either wiki: every variant stays 15 or more
  points below the baseline it is compared with. Keeping only training rows with a complete 7-day history lowers
  English Isolation Forest from 39.0 to 26.9 % and English LOF from 19.1 to 3.8 %; dropping backfilled window context
  changes little.
* **R4, unseen days.** On 9-14 November the four main-model verdicts equal the test verdicts on both wikis. With the
  other seeds English Isolation Forest is `no difference shown` for 2 of 4 seeds on these days, against none on the test
  days. These days were chosen after the test was read; they are a second look, not a second test, and are never pooled
  with the test days.
* **R5, Q1.** Counting unknown labels as not observed changes eta squared by at most 0.009 (Russian baseline on the
  validation days, 0.161 to 0.152). No clustering beats the account-category baseline in either reading.
* **R6, Q3.** Every odds ratio of the joint model whose interval excludes 1 keeps its direction under all three
  sensitivities. One edit per editor shrinks the temporary-account odds ratio most (English 11.2 to 3.9, Russian 25.8 to
  3.9): a large part of the edit-level figure comes from active permanent editors, whose many edits are rarely tagged
  (`docs/q3_results.md`). With one edit per editor the Russian `hour_sin` term no longer excludes 1 (joint hour test,
  Holm p 0.42 against 0.008), while on English the hour association becomes stronger (`hour_cos` now excludes 1) and
  the small "other" account category (62 editors) does too; with unknown labels as not
  observed the Russian `log_added` term (0.98) newly excludes 1. Not in this table: on Russian, the editor-level size
  effects change with the unknown labels (`docs/q3_results.md`). Removing the busiest pages is a check, not control for
  page dependence.

## Limits

Four test days give coarse day-block intervals that cover less than 95 % (`analysis/README.md`, Q2). R4 was decided
after the test was read. The seed check covers only the four further seeds that were declared in advance. Files marked
"not in git" are written by the analysis commands of `analysis/README.md`.

## enwiki

### R1. Random seed of Isolation Forest and LOF (Q2)

| method | period | main seed | other seeds | range | other seeds with the main seed's verdict |
|---|---|---|---|---|---|
| iforest | validation | 39.0 | 36.2, 20.3, 28.1, 16.7 | 16.7-39.0 | 4 of 4 |
| iforest | test | 49.2 | 42.3, 33.3, 43.6, 37.0 | 33.3-49.2 | 0 of 4 |
| iforest | unseen | 48.2 | 46.6, 22.5, 43.1, 31.8 | 22.5-48.2 | 2 of 4 |
| lof | validation | 19.1 | 11.9, 12.4, 16.0, 14.1 | 11.9-19.1 | 4 of 4 |
| lof | test | 14.9 | 11.4, 14.1, 11.9, 14.9 | 11.4-14.9 | 4 of 4 |
| lof | unseen | 15.2 | 10.1, 14.2, 14.0, 17.9 | 10.1-17.9 | 4 of 4 |

### R2. Unknown outcomes inside the top 100 (Q2)

Unknown left out (main), counted as not observed (low) and as tagged (high). A method is `above` or `below` the baseline only if both intervals of the difference exclude 0 (fixed order of equal scores, and equal scores averaged). "Robust": the verdict also holds when the unknown outcomes count against it.

| period | method | low | main | high | minus baseline (95 %) | same, equal scores averaged | verdict | robust |
|---|---|---|---|---|---|---|---|---|
| validation | baseline | 60.8 | 61.2 | 61.5 | - | - | - | - |
| validation | iforest | 37.8 | 39.0 | 42.2 | -28.8 to -15.5 | -23.6 to -10.7 | below | yes |
| validation | lof | 18.8 | 19.1 | 20.2 | -50.9 to -33.3 | -46.0 to -28.1 | below | yes |
| test | baseline | 55.5 | 55.7 | 55.8 | - | - | - | - |
| test | iforest | 49.0 | 49.2 | 49.5 | -12.3 to -0.1 | -11.3 to +2.2 | no difference shown | no |
| test | lof | 14.8 | 14.9 | 15.5 | -52.4 to -31.7 | -51.7 to -27.7 | below | yes |
| unseen | baseline | 48.8 | 48.9 | 49.0 | - | - | - | - |
| unseen | iforest | 48.0 | 48.2 | 48.5 | -8.7 to +8.2 | -9.2 to +3.7 | no difference shown | no |
| unseen | lof | 15.0 | 15.2 | 15.7 | -41.7 to -24.8 | -42.4 to -29.1 | below | yes |

### R3. Training variants (Q2, validation days, never used to choose)

Baseline on the validation days: 61.2. Each variant is compared with the baseline ranked on the same edits (column "baseline"): without backfilled context fewer edits are ranked.

| variant | method | precision | main settings | baseline | minus baseline | main minus baseline |
|---|---|---|---|---|---|---|
| training rows with a complete 7-day history only | iforest | 26.9 | 39.0 | 61.2 | -34.2 | -22.2 |
| training rows with a complete 7-day history only | lof | 3.8 | 19.1 | 61.2 | -57.4 | -42.1 |
| without the editor's previous-day cluster | iforest | 23.2 | 39.0 | 61.2 | -38.0 | -22.2 |
| without the editor's previous-day cluster | lof | 16.6 | 19.1 | 61.2 | -44.6 | -42.1 |
| without edits whose window context holds backfilled receipts | iforest | 40.2 | 39.0 | 61.1 | -20.8 | -22.2 |
| without edits whose window context holds backfilled receipts | lof | 17.5 | 19.1 | 61.1 | -43.6 | -42.1 |

### R4. Unseen days 9-14 November against the test days 15-18 November (Q2)

| method | test precision | test verdict | unseen precision | unseen verdict | same |
|---|---|---|---|---|---|
| baseline | 55.7 | - | 48.9 | - | - |
| iforest | 49.2 | no difference shown | 48.2 | no difference shown | yes |
| lof | 14.9 | below | 15.2 | below | yes |

### R5. Unknown labels counted as not observed (Q1, eta squared of the tag indicator)

| period | unknown share | grouping | definite only (95 %) | unknown as not observed (95 %) | beats the baseline |
|---|---|---|---|---|---|
| validation | 2.2 % | baseline | 0.101 (0.094 to 0.110) | 0.098 (0.090 to 0.106) | - |
| validation | 2.2 % | kmeans | 0.027 (0.024 to 0.030) | 0.026 (0.024 to 0.030) | no / no |
| validation | 2.2 % | ward | 0.030 (0.027 to 0.033) | 0.029 (0.026 to 0.032) | no / no |
| validation | 2.2 % | gmm | 0.033 (0.030 to 0.037) | 0.033 (0.029 to 0.036) | no / no |
| test | 0.1 % | baseline | 0.104 (0.094 to 0.115) | 0.104 (0.094 to 0.114) | - |
| test | 0.1 % | kmeans | 0.026 (0.022 to 0.029) | 0.026 (0.023 to 0.029) | no / no |
| test | 0.1 % | ward | 0.026 (0.023 to 0.030) | 0.026 (0.023 to 0.030) | no / no |
| test | 0.1 % | gmm | 0.028 (0.024 to 0.032) | 0.028 (0.024 to 0.032) | no / no |

### R6. Sensitivities of the joint model (Q3, odds ratios whose interval excludes 1)

| sensitivity | direction kept | interval still excludes 1 | no longer excludes 1 | changes over 25 % | excludes 1 only here |
|---|---|---|---|---|---|
| without the 1 % most-edited pages | 6 of 6 | 6 of 6 | none | none | none |
| `unknown` counted as not observed | 6 of 6 | 6 of 6 | none | none | none |
| one edit per editor (the first definite one) | 6 of 6 | 6 of 6 | none | temporary 11.24 to 3.94 | other 1.62 to 2.36 (1.32 to 4.22), hour_cos 0.99 to 1.04 (1.03 to 1.06) |

## ruwiki

### R1. Random seed of Isolation Forest and LOF (Q2)

| method | period | main seed | other seeds | range | other seeds with the main seed's verdict |
|---|---|---|---|---|---|
| iforest | validation | 12.7 | 12.0, 11.1, 13.2, 11.0 | 11.0-13.2 | 4 of 4 |
| iforest | test | 13.1 | 14.1, 14.7, 11.9, 12.5 | 11.9-14.7 | 4 of 4 |
| iforest | unseen | 16.6 | 13.4, 13.4, 13.8, 13.0 | 13.0-16.6 | 4 of 4 |
| lof | validation | - | no other seed (fitted on all rows) | - | - |
| lof | test | - | no other seed (fitted on all rows) | - | - |
| lof | unseen | - | no other seed (fitted on all rows) | - | - |

### R2. Unknown outcomes inside the top 100 (Q2)

Unknown left out (main), counted as not observed (low) and as tagged (high). A method is `above` or `below` the baseline only if both intervals of the difference exclude 0 (fixed order of equal scores, and equal scores averaged). "Robust": the verdict also holds when the unknown outcomes count against it.

| period | method | low | main | high | minus baseline (95 %) | same, equal scores averaged | verdict | robust |
|---|---|---|---|---|---|---|---|---|
| validation | baseline | 28.3 | 29.1 | 31.3 | - | - | - | - |
| validation | iforest | 10.2 | 12.7 | 28.3 | -22.7 to -10.9 | -22.6 to -10.4 | below | no |
| validation | lof | 3.8 | 3.8 | 4.7 | -28.0 to -23.3 | -27.0 to -22.8 | below | yes |
| test | baseline | 23.0 | 23.3 | 24.2 | - | - | - | - |
| test | iforest | 11.3 | 13.1 | 26.2 | -16.0 to -1.5 | -16.5 to -2.7 | below | no |
| test | lof | 4.8 | 4.8 | 5.8 | -21.1 to -14.6 | -21.6 to -15.8 | below | yes |
| unseen | baseline | 28.2 | 28.6 | 29.7 | - | - | - | - |
| unseen | iforest | 14.2 | 16.6 | 29.3 | -14.4 to -9.8 | -14.4 to -10.3 | below | no |
| unseen | lof | 4.8 | 4.9 | 6.0 | -28.4 to -18.6 | -29.3 to -18.7 | below | yes |

### R3. Training variants (Q2, validation days, never used to choose)

Baseline on the validation days: 29.1. Each variant is compared with the baseline ranked on the same edits (column "baseline"): without backfilled context fewer edits are ranked.

| variant | method | precision | main settings | baseline | minus baseline | main minus baseline |
|---|---|---|---|---|---|---|
| training rows with a complete 7-day history only | iforest | 11.0 | 12.7 | 29.1 | -18.0 | -16.3 |
| training rows with a complete 7-day history only | lof | 6.1 | 3.8 | 29.1 | -23.0 | -25.3 |
| without the editor's previous-day cluster | iforest | 13.1 | 12.7 | 29.1 | -15.9 | -16.3 |
| without the editor's previous-day cluster | lof | 3.1 | 3.8 | 29.1 | -26.0 | -25.3 |
| without edits whose window context holds backfilled receipts | iforest | 13.4 | 12.7 | 28.8 | -15.4 | -16.3 |
| without edits whose window context holds backfilled receipts | lof | 4.1 | 3.8 | 28.8 | -24.7 | -25.3 |

### R4. Unseen days 9-14 November against the test days 15-18 November (Q2)

| method | test precision | test verdict | unseen precision | unseen verdict | same |
|---|---|---|---|---|---|
| baseline | 23.3 | - | 28.6 | - | - |
| iforest | 13.1 | below | 16.6 | below | yes |
| lof | 4.8 | below | 4.9 | below | yes |

### R5. Unknown labels counted as not observed (Q1, eta squared of the tag indicator)

| period | unknown share | grouping | definite only (95 %) | unknown as not observed (95 %) | beats the baseline |
|---|---|---|---|---|---|
| validation | 3.6 % | baseline | 0.161 (0.130 to 0.197) | 0.152 (0.124 to 0.184) | - |
| validation | 3.6 % | kmeans | 0.042 (0.032 to 0.053) | 0.041 (0.032 to 0.053) | no / no |
| validation | 3.6 % | ward | 0.047 (0.035 to 0.060) | 0.046 (0.036 to 0.059) | no / no |
| validation | 3.6 % | gmm | 0.020 (0.013 to 0.031) | 0.020 (0.013 to 0.030) | no / no |
| test | 1.2 % | baseline | 0.094 (0.075 to 0.114) | 0.092 (0.073 to 0.112) | - |
| test | 1.2 % | kmeans | 0.042 (0.033 to 0.053) | 0.042 (0.033 to 0.053) | no / no |
| test | 1.2 % | ward | 0.050 (0.039 to 0.063) | 0.050 (0.038 to 0.064) | no / no |
| test | 1.2 % | gmm | 0.030 (0.021 to 0.042) | 0.030 (0.022 to 0.043) | no / no |

### R6. Sensitivities of the joint model (Q3, odds ratios whose interval excludes 1)

| sensitivity | direction kept | interval still excludes 1 | no longer excludes 1 | changes over 25 % | excludes 1 only here |
|---|---|---|---|---|---|
| without the 1 % most-edited pages | 4 of 4 | 4 of 4 | none | none | none |
| `unknown` counted as not observed | 4 of 4 | 4 of 4 | none | none | log_added 0.99 to 0.98 (0.96 to 1.00) |
| one edit per editor (the first definite one) | 4 of 4 | 3 of 4 | hour_sin 0.95 (0.90 to 1.01) | temporary 25.83 to 3.90 | none |
