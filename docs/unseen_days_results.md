# Additional evaluation on unseen days (9-14 November 2026)

Rules: `docs/unseen_days_protocol.md` (committed in `687e98e`, 26 Nov 2026, before the run). Evaluated once at 2026-11-25T19:59:47.949191+00:00. A robustness check decided after the test was read; the test days (`docs/test_results.md`) remain the main result and the two are not pooled. Nothing was changed because of it.

Outcome: tag observed at the first successful check between 48 and 54 hours. Six days are few; the day-block intervals are coarse and too narrow.

| wiki | method | precision@100 (95 %) | minus baseline (95 %) | tie-averaged | PR-AUC | verdict | robust to unknown | test: precision, verdict | same verdict |
|---|---|---|---|---|---|---|---|---|---|
| enwiki | baseline | 0.489 (0.388-0.577) | - | 0.510 | 0.2013 | - | - | 0.557 | - |
| enwiki | iforest | 0.482 (0.429-0.533) | -0.007 (-0.087 to +0.082) | 0.482 | 0.1226 | no difference shown | no | 0.492, no difference shown | yes |
| enwiki | lof | 0.152 (0.097-0.207) | -0.338 (-0.417 to -0.248) | 0.152 | 0.0655 | below | yes | 0.149, below | yes |
| ruwiki | baseline | 0.286 (0.239-0.332) | - | 0.291 | 0.1886 | - | - | 0.233 | - |
| ruwiki | iforest | 0.166 (0.122-0.220) | -0.121 (-0.144 to -0.098) | 0.166 | 0.0879 | below | no | 0.131, below | yes |
| ruwiki | lof | 0.049 (0.019-0.087) | -0.237 (-0.284 to -0.186) | 0.049 | 0.0292 | below | yes | 0.048, below | yes |

| wiki | method | precision@100 of the five seeds | verdicts |
|---|---|---|---|
| enwiki | iforest | 0.482, 0.466, 0.225, 0.431, 0.318 | no difference shown, no difference shown, below, no difference shown, below |
| enwiki | lof | 0.152, 0.101, 0.142, 0.140, 0.179 | below, below, below, below, below |
| ruwiki | iforest | 0.166, 0.134, 0.134, 0.138, 0.130 | below, below, below, below, below |

| wiki | edits | tagged | not observed | unknown |
|---|---|---|---|---|
| enwiki | 517,398 | 31,827 | 484,829 | 742 |
| ruwiki | 50,312 | 1,494 | 48,289 | 529 |

| wiki | day | method | tagged | unknown | precision | base rate |
|---|---|---|---|---|---|---|
| enwiki | 09 Nov | baseline | 51 | 0 | 0.510 | 0.0601 |
| enwiki | 10 Nov | baseline | 59 | 0 | 0.590 | 0.0699 |
| enwiki | 11 Nov | baseline | 39 | 0 | 0.390 | 0.0613 |
| enwiki | 12 Nov | baseline | 54 | 1 | 0.545 | 0.0644 |
| enwiki | 13 Nov | baseline | 62 | 0 | 0.620 | 0.0627 |
| enwiki | 14 Nov | baseline | 28 | 0 | 0.280 | 0.0506 |
| enwiki | 09 Nov | iforest | 55 | 0 | 0.550 | 0.0601 |
| enwiki | 10 Nov | iforest | 56 | 0 | 0.560 | 0.0699 |
| enwiki | 11 Nov | iforest | 43 | 0 | 0.430 | 0.0613 |
| enwiki | 12 Nov | iforest | 37 | 3 | 0.381 | 0.0644 |
| enwiki | 13 Nov | iforest | 52 | 0 | 0.520 | 0.0627 |
| enwiki | 14 Nov | iforest | 45 | 0 | 0.450 | 0.0506 |
| enwiki | 09 Nov | lof | 23 | 0 | 0.230 | 0.0601 |
| enwiki | 10 Nov | lof | 16 | 0 | 0.160 | 0.0699 |
| enwiki | 11 Nov | lof | 6 | 0 | 0.060 | 0.0613 |
| enwiki | 12 Nov | lof | 8 | 0 | 0.080 | 0.0644 |
| enwiki | 13 Nov | lof | 23 | 4 | 0.240 | 0.0627 |
| enwiki | 14 Nov | lof | 14 | 0 | 0.140 | 0.0506 |
| ruwiki | 09 Nov | baseline | 31 | 2 | 0.316 | 0.0281 |
| ruwiki | 10 Nov | baseline | 30 | 4 | 0.312 | 0.0310 |
| ruwiki | 11 Nov | baseline | 20 | 1 | 0.202 | 0.0265 |
| ruwiki | 12 Nov | baseline | 37 | 2 | 0.378 | 0.0399 |
| ruwiki | 13 Nov | baseline | 22 | 0 | 0.220 | 0.0286 |
| ruwiki | 14 Nov | baseline | 29 | 0 | 0.290 | 0.0262 |
| ruwiki | 09 Nov | iforest | 14 | 12 | 0.159 | 0.0281 |
| ruwiki | 10 Nov | iforest | 15 | 17 | 0.181 | 0.0310 |
| ruwiki | 11 Nov | iforest | 7 | 23 | 0.091 | 0.0265 |
| ruwiki | 12 Nov | iforest | 25 | 13 | 0.287 | 0.0399 |
| ruwiki | 13 Nov | iforest | 12 | 13 | 0.138 | 0.0286 |
| ruwiki | 14 Nov | iforest | 12 | 13 | 0.138 | 0.0262 |
| ruwiki | 09 Nov | lof | 4 | 1 | 0.040 | 0.0281 |
| ruwiki | 10 Nov | lof | 0 | 0 | 0.000 | 0.0310 |
| ruwiki | 11 Nov | lof | 6 | 1 | 0.061 | 0.0265 |
| ruwiki | 12 Nov | lof | 13 | 2 | 0.133 | 0.0399 |
| ruwiki | 13 Nov | lof | 5 | 1 | 0.051 | 0.0286 |
| ruwiki | 14 Nov | lof | 1 | 2 | 0.010 | 0.0262 |

## Reading

* All four verdicts agree with the test: LOF is `below` the baseline on both wikis, Isolation Forest is `below` on Russian (not robust to unknown outcomes) and `no difference shown` on English.
* On English the mean precision of Isolation Forest and the baseline is almost equal here (0.482 and 0.489), but two of the five seeds are `below` and PR-AUC is lower (0.123 against 0.201): again not equality.
* The English baseline is lower than on the test days (0.489 against 0.557), the Russian one higher (0.286 against 0.233). Single days of the baseline range from 28 to 62 (English) and from 20 to 37 (Russian) tagged edits in 100: four or six days do not fix a mean precisely.

## Noted afterwards: no new page has the tag

In the whole period the tag was not observed on any page creation (0 of 41,173 definite outcomes on English, 0 of 9,413 on
Russian; `docs/q3_results.md`). A likely reason, not checked for single pages: the tag marks an edit that a later edit
undid, and an unwanted new page is deleted instead. If it is deleted before the label check, its first edit counts as
`unknown`. The table of the training days in the first audit (24 November) already showed 0 tagged new pages (15,656 and
3,617 edits), so this could have been seen before the design of Q2 was fixed; what it means for the rankings was noticed
only after the test and these days were read. Page creations in the daily top lists:

| wiki | method | part | new pages | of them unknown | places |
|---|---|---|---|---|---|
| enwiki | baseline | additional | 0 | 0 | 600 |
| enwiki | baseline | test | 0 | 0 | 400 |
| enwiki | iforest | additional | 53 | 3 | 600 |
| enwiki | iforest | test | 29 | 2 | 400 |
| enwiki | lof | additional | 27 | 0 | 600 |
| enwiki | lof | test | 21 | 2 | 400 |
| ruwiki | baseline | additional | 0 | 0 | 600 |
| ruwiki | baseline | test | 1 | 1 | 400 |
| ruwiki | iforest | additional | 221 | 86 | 600 |
| ruwiki | iforest | test | 165 | 58 | 400 |
| ruwiki | lof | additional | 30 | 1 | 600 |
| ruwiki | lof | test | 17 | 0 | 400 |

Isolation Forest spends many Russian places on new pages (221 of 600 on the additional days, 165 of 400 on the test days), none of which was observed with
the tag: they count as misses or unknown. This is part of the reason for its low Russian precision and covers most of its
unknown outcomes. It is a property of the outcome, not evidence that those pages were good. No ranking is changed because of
it; leaving out new pages would be a new design that needs other test days.

## What was known before

The protocol says that outcomes per day had not been seen. To be exact: `audit.md` of 24 November listed, for every day
of the period, how many edits per wiki were `unknown` (for example 122 on English on 9 November). It held no number of
tagged edits for 9-14 November.
