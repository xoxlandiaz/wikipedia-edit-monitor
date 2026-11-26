# Exploration of the collected data and the figures

Written on 2026-11-26, **after** Q1-Q3 and the test were run, so this exploration informed none of their choices. The
exploration done before modelling was the audit of 24 November (`data/analysis/audit.md`: integrity checks, edits per
day, tagged share by account type and edit type for the training days). Nothing here is fitted or tuned. Every number
is per wiki; the wikis are never pooled. Human edits of the 27 complete days (23 Oct - 18 Nov 2026) unless stated.

Made by `python -m analysis.explore` and `python -m analysis.figures` (see `analysis/README.md`). The SQL behind each
table is in `analysis/queries/` (Q-E1 to Q-E9, one question per file). The generated tables follow the summary and are
identical to `data/analysis/explore.md`.

## Summary

* **Collection was complete enough.** The collector restarted 5 times, 17.8 minutes in all; its lowest daily uptime
  was 99.13 % (4 Nov), so the target of 95 % per day held on every day. The 63 "stream data gaps" (12.0 hours) are
  false positives of the gap detector caused by stream lag (checked on a sample on 24 Nov). 1.5 % of English and 1.0 %
  of Russian edits arrived an hour or more after the edit (at most 5.4 hours, on 26-27 Oct, 4 and 6 Nov), when the
  stream was replayed after network losses; this table cannot show whether any edit was never received. Definite labels
  were observed 48.00-50.88 hours after the edit.
* **Unknown labels.** On English two thirds of them (6,996 of 10,522 human edits) come from one day: on 4 Nov 8.5 % of
  human edits have no definite label, because their checks fell into the server's DNS outage of 6 Nov, against a median
  of 0.14 % per day. On Russian about 1 % are unknown every day (median 1.12 %, mostly revisions no longer found), and
  4 Nov adds a peak of 10.6 % (879 of 3,375).
* **Human activity is steady, bot activity is not.** Human edits per day ranged 82-89 thousand (English) and 7.3-9.2
  thousand (Russian); bot edits 14-78 thousand and 1.5-27 thousand. Over the day, English is busiest at 19 UTC (1.26
  times its average hour) and quietest at 07 UTC (0.68); Russian at 12 UTC (1.39) and at 02 UTC (0.32), following the
  Moscow day. Every weekday lies within 3 % (English) and 6 % (Russian) of the average day.
* **Account type is the strongest single signal.** Temporary accounts make 13 % (English) and 9 % (Russian) of human
  edits but 58 % of the editors; 24.8 % and 22.2 % of their definite edits are tagged, against 3.2 % and 1.2 % for
  permanent accounts. In the Pearson matrix the tag correlates with "temporary" at 0.31 and 0.35 and with every other
  characteristic at most 0.04 in absolute value.
* **Work is very concentrated, and activity goes with fewer tags.** 57 % of the editors made one edit; the most active
  1 % made 54 % (English) and 51 % (Russian) of the edits (Gini 0.86 and 0.89). The tagged share falls from 27-29 % for
  editors with one edit to 1.8 % and 0.6 % for editors with 100 or more. With one edit per editor, Q3's odds ratio of
  temporary accounts shrinks from 11.2 to 3.9 (English) and from 25.8 to 3.9 (Russian); the size terms hardly change,
  and those of no summary and the minor flag grow. A plausible reason for the first, not tested: active permanent editors contribute many rarely tagged edits to the
  all-edits model.
* **Size changes have extreme tails** (skewness between -43 and +45), so means mislead; this agrees with the rank tests
  that `docs/q3_protocol.md` fixed before Q3 was run. The middle of the
  distribution hardly differs by label (median +9 and +10 bytes on English); tagged edits remove 1,000 bytes or more
  three to four times as often (3.8 % against 1.2 % on English, 4.8 % against 1.2 % on Russian). Bytes added and bytes
  removed correlate at -0.56 and -0.58 (an edit mostly does one of the two); no other pair of Q3 characteristics
  exceeds 0.35 in absolute value.
* **Q1 clusters are interpretable but do not beat the account type.** K-means separates editor-days by one dominant
  habit (no summaries, minor edits, removals, new pages, many edits, few edits). On the test days their tagged shares
  range 0.4-15.8 % (English) and 0.8-16.1 % (Russian), while the account type alone separates 3.1 % from 25.8 % and
  1.1 % from 17.9 %, which matches the eta-squared result of Q1.
* **Anomaly bursts.** In the hours of the test days, Isolation Forest's daily top 100 bunches up more than the volume of
  edits explains in 2 of 96 hours on English (05 and 10 UTC) and 11 of 96 on Russian, all between 23 and 05 UTC. The
  Russian bursts hold 147 of the 400 edits in its four daily top 100; 13.7 % of their definite edits are tagged, about
  as many as in the rest of its top 100 (12.9 %): there the bursts show when the detector's picks arrive, not a more
  often tagged kind of edit. The two English bursts hold 26 edits, 65 % tagged against 48 % in the rest; 26 edits are
  too few to say more.

## Figures

| File | Shows | Plan, section 9 |
|---|---|---|
| `docs/figures/q1_profiles.png` | feature means of the K-means editor-day clusters (training days) | 1 |
| `docs/figures/q1_shares.png` | tagged share on the test days by account type and by cluster, with editor-bootstrap intervals | 2 |
| `docs/figures/q2_curves.png` | precision@k (k = 1-100) and precision-recall curves on the test days, three methods | 3 |
| `docs/figures/q2_timeline.png` | Isolation Forest's daily top 100 per hour of the test days, with bursts | 4 |
| `docs/figures/q3_hour.png` | tagged share by UTC hour with editor-bootstrap intervals | 5 |
| `docs/figures/collection.png` | edits per day (human, bot), collector restarts, tagged and unknown share per day | 6 |
| `docs/figures/categories.png` | account categories by edits and by editors | 7 (optional) |
| `docs/figures/q3_odds.png` | Q3 odds ratios, all edits and one edit per editor | Q3 |
| `docs/figures/hour_weekday.png` | human edits by weekday and hour | exploration |
| `docs/figures/sizes.png` | size change in bytes, tagged against not tagged | exploration |
| `docs/figures/concentration.png` | Lorenz curves of editors and pages; tagged share by editor activity | exploration |
| `docs/figures/bots.png` | bot and human edits by UTC hour; share of bot edits per bot account (`docs/bots.md`) | bot profile |

Every figure shows each wiki on its own axes. The figures that use test-day outcomes (`q1_shares`, `q2_curves`,
`q2_timeline`) only present the single test evaluation: `q2_curves` is drawn from `q2_test.json`, and for the other two
the code stops unless its numbers equal the stored test results. Bursts are a descriptive marker (an hour whose count in
the day's top 100 has a Poisson upper tail below 0.05 / 96 against the 100 spread like all eligible edits), not a test.

---


## Collection (Q-E1, Q-E2)

| gap kind | count | total | longest |
|---|---|---|---|
| collector_downtime | 5 | 17.8 min | 12.5 min |
| stream_data_gap | 63 | 720.5 min | 209.5 min |

Lowest daily uptime of the collector: 99.13 % on 2026-11-04; every other complete day 99.63 % or more.

## enwiki

### Volume and labels per day (Q-E1)

| | min | median | max |
|---|---|---|---|
| human edits per day | 82,129 | 85,977 | 89,296 |
| bot edits per day | 13,540 | 35,474 | 78,345 |
| late edits (all, bots too) per day | 0 | 0 | 27,655 |
| tagged share of human edits | 5.04 % | 6.05 % | 6.98 % |
| unknown share of human edits | 0.05 % | 0.14 % | 8.52 % (2026-11-04) |

### Account categories (Q-E4)

| category | edits | share | editors | edits per editor | tagged share (definite) |
|---|---|---|---|---|---|
| permanent | 2,013,200 | 86.7 % | 86,870 | 23.2 | 3.16 % |
| temporary | 309,083 | 13.3 % | 118,825 | 2.6 | 24.81 % |
| other | 1,018 | 0.0 % | 62 | 16.4 | 5.03 % |

### Size change in bytes (Q-E5)

| label | edits | median | 5 % | 95 % | mean | skewness | no change | removals |
|---|---|---|---|---|---|---|---|---|
| tag_not_observed | 2,173,069 | +9 | -170 | +735 | +135 | -43.2 | 7.3 % | 28.7 % |
| tag_observed | 139,710 | +10 | -661 | +694 | +7 | 44.9 | 6.0 % | 30.1 % |
| unknown | 10,522 | +17 | -158 | +907 | +243 | 12.4 | 5.2 % | 25.1 % |

### Concentration (Q-E6, Q-E7)

| unit | count | median edits | with one edit | edits by the top 1 % | Gini |
|---|---|---|---|---|---|
| editors | 205,757 | 1 | 56.6 % | 53.8 % | 0.859 |
| pages | 892,364 | 1 | 61.0 % | 19.0 % | 0.520 |

Tagged share of definite edits by the editor's number of edits in the period:

| edits of the editor | editors | edits | tagged share |
|---|---|---|---|
| 1 | 116,459 | 116,459 | 26.93 % |
| 2-9 | 68,173 | 234,557 | 21.05 % |
| 10-99 | 17,436 | 498,981 | 6.58 % |
| 100 or more | 3,689 | 1,473,304 | 1.82 % |

### Receipt delay, all edits of the wiki (Q-E8)

| delay | edits | longest |
|---|---|---|
| under 10 s | 3,263,990 | 0.2 min |
| 10-60 s | 136,095 | 1.0 min |
| 1-10 min | 5,435 | 10.0 min |
| 10-60 min | 8,235 | 59.9 min |
| 1 h or more | 52,520 | 324.4 min |

### Label checks, all edits of the wiki (Q-E9)

| state | reason | edits | age (h): min - mean - max |
|---|---|---|---|
| tag_not_observed | - | 3,304,795 | 48.00 - 48.02 - 50.88 |
| tag_observed | - | 147,454 | 48.00 - 48.02 - 50.88 |
| unknown | request_failed | 10,006 | - |
| unknown | revision_not_found | 4,020 | - |

### Pearson correlations of the Q3 characteristics, 2,312,779 definite edits

| | log_added | log_removed | minor | empty | new | temporary | tagged |
|---|---|---|---|---|---|---|---|
| log_added | +1.00 | -0.56 | -0.17 | -0.02 | +0.16 | -0.03 | -0.00 |
| log_removed | -0.56 | +1.00 | +0.02 | -0.05 | -0.07 | -0.02 | +0.03 |
| minor | -0.17 | +0.02 | +1.00 | -0.04 | -0.06 | -0.18 | -0.04 |
| empty | -0.02 | -0.05 | -0.04 | +1.00 | -0.06 | +0.07 | +0.04 |
| new | +0.16 | -0.07 | -0.06 | -0.06 | +1.00 | -0.05 | -0.03 |
| temporary | -0.03 | -0.02 | -0.18 | +0.07 | -0.05 | +1.00 | +0.31 |
| tagged | -0.00 | +0.03 | -0.04 | +0.04 | -0.03 | +0.31 | +1.00 |

### Anomaly timeline of the test days (iforest)

2 of 96 hours are bursts (Poisson upper tail below 0.05 / 96).

| hour (UTC) | edits | in the top k | expected | tagged | unknown | editors in the top k |
|---|---|---|---|---|---|---|
| 16 Nov 05:00 | 3,318 | 14 | 3.7 | 10 | 0 | 4 |
| 17 Nov 10:00 | 2,754 | 12 | 3.2 | 7 | 0 | 8 |

### Q1 test-day tag share with editor-bootstrap intervals

| grouping | group | edits | tagged share (95 % CI) |
|---|---|---|---|
| baseline | permanent | 303,601 | 3.06 % (2.85 % - 3.29 %) |
| baseline | temporary | 45,373 | 25.84 % (24.46 % - 27.33 %) |
| baseline | unknown | 231 | 0.00 % (0.00 % - 0.00 %) |
| kmeans | 0: few edits | 27,116 | 14.16 % (13.65 % - 14.71 %) |
| kmeans | 1: no summaries | 17,684 | 15.84 % (14.65 % - 17.05 %) |
| kmeans | 2: many edits | 257,903 | 4.28 % (3.91 % - 4.70 %) |
| kmeans | 3: new pages | 3,847 | 0.44 % (0.22 % - 0.80 %) |
| kmeans | 4: minor edits | 27,451 | 5.18 % (4.63 % - 5.79 %) |
| kmeans | 5: removals | 15,204 | 12.56 % (11.82 % - 13.37 %) |

## ruwiki

### Volume and labels per day (Q-E1)

| | min | median | max |
|---|---|---|---|
| human edits per day | 7,313 | 8,267 | 9,186 |
| bot edits per day | 1,481 | 3,233 | 26,519 |
| late edits (all, bots too) per day | 0 | 0 | 2,626 |
| tagged share of human edits | 2.33 % | 3.07 % | 3.95 % |
| unknown share of human edits | 0.73 % | 1.12 % | 10.60 % (2026-11-04) |

### Account categories (Q-E4)

| category | edits | share | editors | edits per editor | tagged share (definite) |
|---|---|---|---|---|---|
| permanent | 201,697 | 91.0 % | 6,045 | 33.4 | 1.21 % |
| temporary | 19,952 | 9.0 % | 8,524 | 2.3 | 22.24 % |
| other | 7 | 0.0 % | 2 | 3.5 | 0.00 % |

### Size change in bytes (Q-E5)

| label | edits | median | 5 % | 95 % | mean | skewness | no change | removals |
|---|---|---|---|---|---|---|---|---|
| tag_not_observed | 211,580 | +28 | -189 | +2455 | +567 | 25.5 | 6.4 % | 25.6 % |
| tag_observed | 6,701 | +11 | -942 | +800 | -180 | -12.6 | 6.8 % | 32.0 % |
| unknown | 3,375 | +66 | -106 | +10427 | +1815 | 5.3 | 2.0 % | 14.9 % |

### Concentration (Q-E6, Q-E7)

| unit | count | median edits | with one edit | edits by the top 1 % | Gini |
|---|---|---|---|---|---|
| editors | 14,571 | 1 | 57.2 % | 51.1 % | 0.885 |
| pages | 94,920 | 1 | 63.0 % | 17.7 % | 0.482 |

Tagged share of definite edits by the editor's number of edits in the period:

| edits of the editor | editors | edits | tagged share |
|---|---|---|---|
| 1 | 8,331 | 8,331 | 29.38 % |
| 2-9 | 4,603 | 15,521 | 16.72 % |
| 10-99 | 1,244 | 39,085 | 2.71 % |
| 100 or more | 393 | 158,719 | 0.56 % |

### Receipt delay, all edits of the wiki (Q-E8)

| delay | edits | longest |
|---|---|---|
| under 10 s | 375,671 | 0.2 min |
| 10-60 s | 7,097 | 1.0 min |
| 1-10 min | 505 | 10.0 min |
| 10-60 min | 982 | 60.0 min |
| 1 h or more | 3,992 | 323.8 min |

### Label checks, all edits of the wiki (Q-E9)

| state | reason | edits | age (h): min - mean - max |
|---|---|---|---|
| tag_not_observed | - | 377,067 | 48.00 - 48.05 - 50.68 |
| tag_observed | - | 7,386 | 48.00 - 48.03 - 50.67 |
| unknown | revision_not_found | 2,850 | - |
| unknown | request_failed | 944 | - |

### Pearson correlations of the Q3 characteristics, 218,281 definite edits

| | log_added | log_removed | minor | empty | new | temporary | tagged |
|---|---|---|---|---|---|---|---|
| log_added | +1.00 | -0.58 | -0.15 | -0.02 | +0.32 | -0.03 | -0.04 |
| log_removed | -0.58 | +1.00 | +0.01 | +0.01 | -0.11 | -0.01 | +0.04 |
| minor | -0.15 | +0.01 | +1.00 | -0.12 | -0.09 | -0.14 | -0.04 |
| empty | -0.02 | +0.01 | -0.12 | +1.00 | -0.11 | -0.03 | -0.02 |
| new | +0.32 | -0.11 | -0.09 | -0.11 | +1.00 | -0.04 | -0.04 |
| temporary | -0.03 | -0.01 | -0.14 | -0.03 | -0.04 | +1.00 | +0.35 |
| tagged | -0.04 | +0.04 | -0.04 | -0.02 | -0.04 | +0.35 | +1.00 |

### Anomaly timeline of the test days (iforest)

11 of 96 hours are bursts (Poisson upper tail below 0.05 / 96).

| hour (UTC) | edits | in the top k | expected | tagged | unknown | editors in the top k |
|---|---|---|---|---|---|---|
| 15 Nov 05:00 | 170 | 9 | 2.1 | 0 | 2 | 7 |
| 15 Nov 23:00 | 201 | 14 | 2.5 | 0 | 0 | 7 |
| 16 Nov 01:00 | 105 | 11 | 1.4 | 4 | 0 | 9 |
| 16 Nov 02:00 | 67 | 7 | 0.9 | 3 | 0 | 6 |
| 16 Nov 03:00 | 115 | 15 | 1.5 | 7 | 0 | 11 |
| 16 Nov 04:00 | 187 | 14 | 2.5 | 0 | 1 | 5 |
| 17 Nov 01:00 | 160 | 15 | 1.9 | 0 | 0 | 4 |
| 17 Nov 23:00 | 166 | 14 | 2.0 | 0 | 0 | 5 |
| 18 Nov 02:00 | 74 | 6 | 1.0 | 0 | 0 | 6 |
| 18 Nov 03:00 | 96 | 30 | 1.2 | 4 | 2 | 22 |
| 18 Nov 04:00 | 170 | 12 | 2.2 | 1 | 3 | 11 |

### Q1 test-day tag share with editor-bootstrap intervals

| grouping | group | edits | tagged share (95 % CI) |
|---|---|---|---|
| baseline | permanent | 28,448 | 1.08 % (0.91 % - 1.28 %) |
| baseline | temporary | 3,017 | 17.93 % (15.34 % - 20.77 %) |
| kmeans | 0: no summaries | 1,917 | 4.38 % (2.98 % - 5.93 %) |
| kmeans | 1: minor edits | 2,342 | 3.20 % (2.10 % - 4.65 %) |
| kmeans | 2: few edits | 2,060 | 10.05 % (8.57 % - 11.59 %) |
| kmeans | 3: removals | 1,025 | 16.10 % (13.15 % - 19.38 %) |
| kmeans | 4: new pages | 374 | 0.80 % (0.00 % - 1.94 %) |
| kmeans | 5: many edits | 23,747 | 1.33 % (1.07 % - 1.66 %) |
