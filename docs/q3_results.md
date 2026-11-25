# Q3: edit characteristics and the revert tag (23 October - 18 November 2026)

Protocol committed in `2f3f34e`, code in `51150f8`, both before the first run.

## Summary

* **Account type has by far the largest association.** Temporary accounts have about 11 times (English) and 26 times
  (Russian) the odds of the tag of permanent accounts, at equal values of the other characteristics in the model. With one edit per editor it is
  about 3.9 on both wikis: a large part of the figure comes from active permanent editors, whose many edits are rarely
  tagged. Both figures are reported; the second one describes a typical editor rather than a typical edit.
* **Minor flag.** Alone, minor edits are tagged less often (odds ratio 0.58 and 0.48); within account type and size more
  often (1.44 and 1.46). No edit of a temporary account is marked as minor (21 % and 17 % of those of
  permanent accounts are), so the crude figure mixes account type and flag, and the adjusted one describes permanent accounts.
* **No summary** goes with the tag on English (1.30; 1.57 with one edit per editor), not on Russian (0.93, interval
  includes 1).
* **Removed bytes** go with the tag on both wikis (1.15 and 1.13 per unit of ln), but not in a straight line: the share is
  flat up to a few hundred bytes and roughly doubles in the largest tenth. The odds ratio per unit is small by the
  protocol's limit and hides this step. **Added bytes**: small on English (1.09), none on Russian (0.99).
* **Hour of the day**: small on English (the fitted odds at the highest point of the day are 1.10 times those at the
  lowest; hourly shares 5.5-6.6 %), moderate on Russian (1.31 times; 2.4-3.5 %), where it is no longer visible with one
  edit per editor (1.14, p 0.42). On English one edit per editor gives 1.26, just over the limit. These figures have no
  interval and cannot be under 1, so they tend to be too large.
* **Editor level** (each editor counted once, "any tag", so activity is mixed in): temporary accounts have a tagged edit
  more often (35.6 against 23.3 % on English, 34.5 against 21.1 % on Russian). Differences of size are small, apart from
  the signed size on Russian, which is a weak effect (rank-biserial -0.12 and -0.11).
* **Sensitivities.** One edit per editor changes the size of the account-type association on both wikis (first bullet)
  and the reading of the hour (above); associations whose interval excludes 1 keep their direction. The other checks
  change little on English. On Russian, with `unknown` counted as not observed, the (small) effect of the absolute size changes its sign (+0.025 to -0.023), the signed sizes become a little
  stronger (-0.16 and -0.15), and Cramer's V of new pages passes the limit of "small" (0.081 to 0.137; 10 % of the new
  pages there are `unknown`). So the Russian size effects depend on what happened to the unknown edits.
* **No new page was tagged**: 0 of 41,173 with a definite outcome on English, 0 of 9,413 on Russian. The tag says nothing
  about page creations here, see below.

Statements about more or less "often tagged" are about the tag, not about the quality of the edits or the editors.

## What was known before

The protocol says that no Q3 number had been computed. To be exact: no Q3 analysis had been run, but parts of the outcome
were known. The first audit (24 November) listed, for the human edits of the ten training days, the tagged share by account
type (English 24.57 % of temporary and 2.99 % of permanent accounts, Russian 22.61 and 1.34 %) and by edit type (no tagged new page).
Crude odds ratios from those counts, 10.6 and 21.5, are close to the crude ones below (10.1 and 23.4). So the direction and the size of the
main association were known for 10 of the 27 days when the protocol was written; Q1 and Q2 had also used outcomes
of these days. The analysis describes these data; it is not a confirmation on new ones.

## Differences from the protocol

* `new page` cannot be estimated at the edit level: no new page is tagged, so its odds ratio has no finite estimate. Such
  edits stay in the models with the reference group, and family 3 has six tests instead of seven. Added after the first
  run: the same models without new pages (edit level only); the results hardly change. At the editor level the `new` row compares
  editors who mostly create pages; their low tagged share is the same property of the tag.
* Category `other` has 62 editors on English and 2 on Russian. Its Russian column is not estimated (such edits stay with
  the reference), the Kruskal-Wallis test leaves out groups under five editors (a rule of the code that the protocol does
  not name), and the chi-square test of the Russian category table has an expected count of 0.6. Added after the first run: that test
  without the group.
* The protocol does not say how "small" applies to the pair of hour terms. The first report judged sine and cosine apart and
  called both small. Corrected after the review: the pair is read as one curve by its highest against its lowest odds. This
  changes the reading on Russian from small to not small; no estimate or p-value changes.
* The first committed report left out the repeated editor-level tests, intervals and p-values of the sensitivities and the
  editor-level odds ratios. They were computed in the first run and are printed now.
* Intervals of groups under five editors are not printed.
* No other setting was changed. The first run gave the same numbers for everything the protocol names.
* The logit is not linear in the two size terms (see the assumption checks).

Figures: `docs/figures/q3_odds.png`, `docs/figures/q3_hour.png`. Commands: `python -m analysis.q3`,
`python -m analysis.figures`.

Rules: `docs/q3_protocol.md`, committed before the Q3 analysis was run. Human edits with a definite outcome; outcome: tag observed at the first successful check between 48 and 54 hours. On Russian Wikipedia it is a lower bound of reverts. Associations, not causes. Read by effect size; `small` is the protocol's limit.

## enwiki

2,323,301 human edits, 10,522 of them `unknown` (left out); 2,312,779 definite edits, 139,710 tagged (6.04 %), 205,144 editors, 62,397 of them with at least one tagged edit.

### Edit level: odds of the tag (joint model, clustered by editor)

| characteristic | odds ratio (95 %) | crude odds ratio | p (Holm) | reading |
|---|---|---|---|---|
| temporary | 11.242 (10.497-12.040) | 10.119 | < 1e-300 (jointly) |  |
| other | 1.620 (0.408-6.431) | 1.624 |  |  |
| empty | 1.303 (1.223-1.388) | 1.549 | 7.6e-16 |  |
| minor | 1.440 (1.256-1.652) | 0.576 | 3.7e-07 |  |
| log_removed | 1.153 (1.139-1.168) | 1.065 | 7.1e-110 | small |
| log_added | 1.091 (1.080-1.102) | 0.996 | 6.6e-65 | small |
| hour_sin | 0.954 (0.925-0.985) | 0.966 | 0.013 (jointly) | small |
| hour_cos | 0.991 (0.959-1.024) | 0.958 |  | small |

`temporary`, `other`: against permanent accounts. `log_removed`, `log_added`: per unit of ln(1 + bytes), about 2.7 times as many bytes. `hour`: pair of sine and cosine, tested and read together: the odds at the highest point of the fitted day curve are 1.100 times those at the lowest.
Not estimated (no variation, or only one outcome in the group): new; such edits stay in the model with the reference.

### Editor level: numeric (each editor counted once)

| characteristic | median tagged | median not tagged | effect | p (Holm) | reading |
|---|---|---|---|---|---|
| size_delta | 12 | 7 | rank-biserial -0.006 | 0.024 | small |
| abs_size | 35 | 27 | rank-biserial +0.085 | 2.2e-206 | small |
| size_rel | 0.000346 | 0.00031 | rank-biserial -0.024 | 2.8e-17 | small |
| abs_size by category | permanent 38; temporary 24; other 110 |  | epsilon squared +0.013 | < 1e-300 | small |

### Editor level: categories (share of editors with at least one tagged edit)

| characteristic | group | editors | tagged share (95 %) | difference (95 %) | odds ratio | Cramer's V | p (Holm) | reading |
|---|---|---|---|---|---|---|---|---|
| category | permanent | 86,665 | 23.29 % (22.99-23.59) | - | - | 0.133 | < 1e-300 |  |
|  | temporary | 118,417 | 35.63 % (35.36-35.90) | +12.34 (+11.94 to +12.73) | - | | | |
|  | other | 62 | 30.65 % (19.23-42.63) | +7.36 (-4.16 to +19.35) | - | | | |
| empty | no | 170,900 | 28.83 % (28.59-29.05) | - | - | 0.077 | 5.3e-268 | small |
|  | yes | 34,244 | 38.36 % (37.83-38.87) | +9.53 (+8.95 to +10.09) | 1.536 | | | |
| minor | no | 173,919 | 32.24 % (32.01-32.47) | - | - | 0.094 | < 1e-300 | small |
|  | yes | 31,225 | 20.24 % (19.82-20.71) | -12.00 (-12.49 to -11.51) | 0.533 | | | |
| new | no | 204,676 | 30.47 % (30.27-30.68) | - | - | 0.025 | 1.3e-29 | small |
|  | yes | 468 | 6.41 % (4.23-8.66) | -24.06 (-26.26 to -21.83) | 0.156 | | | |

### Hour of the day (UTC)

Lowest 5.45 % at 23 h (5.02-5.91), highest 6.62 % at 14 h (6.26-7.02).

### Sensitivity (joint model, odds ratios)

| characteristic | main | without busiest pages | unknown as not observed | one edit per editor | without new pages (added later) |
|---|---|---|---|---|---|
| temporary | 11.242 | 12.153 (11.262-13.114), p < 1e-300 | 11.237 (10.493-12.033), p < 1e-300 | 3.936 (3.822-4.052), p < 1e-300 | 10.966 (10.240-11.744), p < 1e-300 |
| other | 1.620 | 1.003 (0.236-4.264), p < 1e-300 | 1.626 (0.408-6.478), p < 1e-300 | 2.364 (1.324-4.221), p < 1e-300 | 1.606 (0.405-6.360), p < 1e-300 |
| empty | 1.303 | 1.273 (1.188-1.363), p 1.8e-11 | 1.303 (1.223-1.388), p 6.5e-16 | 1.565 (1.522-1.609), p 9.6e-223 | 1.288 (1.209-1.372), p 1.1e-14 |
| minor | 1.440 | 1.406 (1.206-1.641), p 2.9e-05 | 1.443 (1.258-1.654), p 3.1e-07 | 1.527 (1.465-1.592), p 1.7e-88 | 1.409 (1.228-1.617), p 2.1e-06 |
| log_removed | 1.153 | 1.137 (1.120-1.154), p 5.5e-66 | 1.153 (1.139-1.168), p 7.5e-110 | 1.130 (1.123-1.138), p < 1e-300 | 1.154 (1.140-1.169), p 2.3e-110 |
| log_added | 1.091 | 1.097 (1.084-1.110), p 5.6e-54 | 1.091 (1.080-1.102), p 1.1e-64 | 1.089 (1.084-1.095), p 3e-246 | 1.098 (1.087-1.109), p 1.4e-72 |
| hour_sin | 0.954 | 0.943 (0.910-0.977), p 0.0039 | 0.946 (0.918-0.976), p 0.0023 | 0.899 (0.886-0.913), p 8.5e-47 | 0.954 (0.925-0.984), p 0.011 |
| hour_cos | 0.991 | 0.979 (0.944-1.016), p 0.0039 | 0.994 (0.962-1.027), p 0.0023 | 1.041 (1.025-1.056), p 8.5e-47 | 0.992 (0.960-1.025), p 0.011 |
| hour, highest against lowest | 1.100 | 1.133 | 1.117 | 1.255 | 1.101 |

p: Holm within the family of that column; for `temporary`, `other` and the hour terms it is the joint test. The last row has no interval and cannot be under 1, so it tends to be too large.

### Sensitivity (editor level)

| characteristic | effect | main | without busiest pages | unknown as not observed |
|---|---|---|---|---|
| size_delta | rank-biserial | -0.006, p 0.024 | -0.011, p 0.00024 | -0.006, p 0.027 |
| abs_size | rank-biserial | +0.085, p 2.2e-206 | +0.080, p 2.7e-160 | +0.085, p 1.2e-205 |
| size_rel | rank-biserial | -0.024, p 2.8e-17 | -0.025, p 4.8e-17 | -0.023, p 6.6e-17 |
| abs_size by category | epsilon squared | +0.013, p < 1e-300 | +0.012, p < 1e-300 | +0.013, p < 1e-300 |
| category | Cramer's V | +0.133, p < 1e-300 | +0.150, p < 1e-300 | +0.132, p < 1e-300 |
| empty | Cramer's V | +0.077 (odds ratio 1.536), p 5.3e-268 | +0.080 (odds ratio 1.567), p 5.7e-265 | +0.077 (odds ratio 1.536), p 7.1e-268 |
| minor | Cramer's V | +0.094 (odds ratio 0.533), p < 1e-300 | +0.094 (odds ratio 0.528), p < 1e-300 | +0.093 (odds ratio 0.534), p < 1e-300 |
| new | Cramer's V | +0.025 (odds ratio 0.156), p 1.3e-29 | +0.027 (odds ratio 0.150), p 1.6e-30 | +0.026 (odds ratio 0.161), p 3.7e-31 |

### Assumption checks

* Skewness of editor medians: size_delta 46.5, abs_size 72.7, size_rel 5.3 (why rank tests).
* Largest variance inflation factor: 1.52 (log_added).
* The 1 % most active editors made 53.8 % of the edits (why the clustering by editor).
* Smallest expected count of a table: 18.9.
* New pages: 41,852 edits, 679 unknown, 0 tagged.
* Edits without a new length (counted as 0 bytes): 0.
* Tagged share along `log_removed` (no bytes, then tenths of the others, upper limit in bytes): 0: 5.9 %, 2: 6.0 %, 4: 4.7 %, 8: 5.8 %, 16: 5.7 %, 26: 5.0 %, 40: 4.3 %, 67: 5.0 %, 145: 5.9 %, 412: 6.9 %, 998,490: 13.7 %.
* Tagged share along `log_added` (no bytes, then tenths of the others, upper limit in bytes): 0: 6.1 %, 4: 5.2 %, 8: 6.6 %, 17: 7.2 %, 29: 6.3 %, 42: 5.8 %, 62: 5.8 %, 114: 7.2 %, 257: 6.9 %, 568: 4.5 %, 998,490: 5.5 %.

## ruwiki

221,656 human edits, 3,375 of them `unknown` (left out); 218,281 definite edits, 6,701 tagged (3.07 %), 13,943 editors, 4,053 of them with at least one tagged edit.

### Edit level: odds of the tag (joint model, clustered by editor)

| characteristic | odds ratio (95 %) | crude odds ratio | p (Holm) | reading |
|---|---|---|---|---|
| temporary | 25.827 (22.331-29.870) | 23.403 | < 1e-300 |  |
| empty | 0.931 (0.803-1.080) | 0.796 | 0.69 | small |
| minor | 1.457 (1.147-1.849) | 0.482 | 0.0081 |  |
| log_removed | 1.133 (1.106-1.160) | 1.109 | 3.4e-24 | small |
| log_added | 0.993 (0.974-1.013) | 0.923 | 0.69 | small |
| hour_sin | 0.891 (0.829-0.956) | 0.898 | 0.0081 (jointly) |  |
| hour_cos | 0.935 (0.869-1.004) | 0.965 |  |  |

`temporary`, `other`: against permanent accounts. `log_removed`, `log_added`: per unit of ln(1 + bytes), about 2.7 times as many bytes. `hour`: pair of sine and cosine, tested and read together: the odds at the highest point of the fitted day curve are 1.308 times those at the lowest.
Not estimated (no variation, or only one outcome in the group): other, new; such edits stay in the model with the reference.

### Editor level: numeric (each editor counted once)

| characteristic | median tagged | median not tagged | effect | p (Holm) | reading |
|---|---|---|---|---|---|
| size_delta | 14 | 22 | rank-biserial -0.116 | 1e-26 |  |
| abs_size | 55 | 53 | rank-biserial +0.025 | 0.02 | small |
| size_rel | 0.000393 | 0.000748 | rank-biserial -0.109 | 1.1e-23 |  |
| abs_size by category | permanent 68; temporary 42 |  | epsilon squared +0.015 | 1.1e-45 | small |

### Editor level: categories (share of editors with at least one tagged edit)

| characteristic | group | editors | tagged share (95 %) | difference (95 %) | odds ratio | Cramer's V | p (Holm) | reading |
|---|---|---|---|---|---|---|---|---|
| category | permanent | 5,682 | 21.12 % (20.10-22.13) | - | - | 0.145 | 3.4e-64 |  |
|  | temporary | 8,259 | 34.54 % (33.57-35.60) | +13.42 (+11.91 to +14.98) | - | | | |
|  | other | 2 | too few | - | - | | | |
| empty | no | 11,546 | 28.90 % (28.12-29.69) | - | - | 0.008 | 0.34 | small |
|  | yes | 2,397 | 29.87 % (28.21-31.68) | +0.97 (-0.97 to +2.95) | 1.048 | | | |
| minor | no | 12,504 | 29.85 % (29.07-30.65) | - | - | 0.051 | 4.9e-09 | small |
|  | yes | 1,439 | 22.31 % (20.31-24.52) | -7.54 (-9.86 to -5.24) | 0.675 | | | |
| new | no | 13,701 | 29.56 % (28.87-30.34) | - | - | 0.081 | 2e-21 | small |
|  | yes | 242 | 1.24 % (0.00-2.79) | -28.32 (-29.76 to -26.61) | 0.030 | | | |

### Hour of the day (UTC)

Lowest 2.39 % at 07 h (1.93-2.93), highest 3.54 % at 16 h (2.96-4.23).

### Sensitivity (joint model, odds ratios)

| characteristic | main | without busiest pages | unknown as not observed | one edit per editor | without new pages (added later) |
|---|---|---|---|---|---|
| temporary | 25.827 | 26.536 (22.705-31.012), p < 1e-300 | 25.134 (21.782-29.002), p < 1e-300 | 3.904 (3.491-4.365), p 2.7e-125 | 25.220 (21.829-29.138), p < 1e-300 |
| empty | 0.931 | 0.954 (0.834-1.090), p 0.98 | 0.942 (0.814-1.090), p 0.42 | 1.086 (0.974-1.211), p 0.42 | 0.894 (0.771-1.037), p 0.24 |
| minor | 1.457 | 1.447 (1.114-1.879), p 0.022 | 1.452 (1.146-1.839), p 0.0081 | 1.747 (1.461-2.088), p 3.7e-09 | 1.406 (1.106-1.787), p 0.016 |
| log_removed | 1.133 | 1.142 (1.113-1.172), p 4.4e-23 | 1.126 (1.100-1.153), p 3.2e-22 | 1.151 (1.126-1.176), p 4.8e-35 | 1.142 (1.115-1.170), p 1.1e-26 |
| log_added | 0.993 | 1.003 (0.981-1.025), p 0.98 | 0.980 (0.961-0.999), p 0.073 | 1.000 (0.982-1.017), p 0.97 | 1.017 (0.996-1.038), p 0.24 |
| hour_sin | 0.891 | 0.902 (0.836-0.974), p 0.026 | 0.889 (0.829-0.954), p 0.0081 | 0.954 (0.899-1.012), p 0.42 | 0.889 (0.828-0.955), p 0.0081 |
| hour_cos | 0.935 | 0.927 (0.860-1.001), p 0.026 | 0.941 (0.876-1.011), p 0.0081 | 0.955 (0.896-1.017), p 0.42 | 0.934 (0.869-1.005), p 0.0081 |
| hour, highest against lowest | 1.308 | 1.291 | 1.302 | 1.142 | 1.312 |

p: Holm within the family of that column; for `temporary`, `other` and the hour terms it is the joint test. The last row has no interval and cannot be under 1, so it tends to be too large.

### Sensitivity (editor level)

| characteristic | effect | main | without busiest pages | unknown as not observed |
|---|---|---|---|---|
| size_delta | rank-biserial | -0.116, p 1e-26 | -0.114, p 1.2e-24 | -0.157, p 1.3e-48 |
| abs_size | rank-biserial | +0.025, p 0.02 | +0.027, p 0.015 | -0.023, p 0.028 |
| size_rel | rank-biserial | -0.109, p 1.1e-23 | -0.110, p 4.1e-23 | -0.152, p 5e-46 |
| abs_size by category | epsilon squared | +0.015, p 1.1e-45 | +0.015, p 1e-44 | +0.019, p 2.3e-60 |
| category | Cramer's V | +0.145, p 3.4e-64 | +0.164, p 4.9e-78 | +0.150, p 3.1e-71 |
| empty | Cramer's V | +0.008 (odds ratio 1.048), p 0.34 | +0.006 (odds ratio 1.037), p 0.47 | +0.016 (odds ratio 1.101), p 0.049 |
| minor | Cramer's V | +0.051 (odds ratio 0.675), p 4.9e-09 | +0.052 (odds ratio 0.667), p 2.9e-09 | +0.044 (odds ratio 0.706), p 3e-07 |
| new | Cramer's V | +0.081 (odds ratio 0.030), p 2e-21 | +0.083 (odds ratio 0.030), p 1.9e-21 | +0.137 (odds ratio 0.064), p 2.6e-61 |

`category`: smallest expected count 0.6, under the 5 of the chi-square test; without the small groups Cramer's V 0.145, p 6e-66 (added later).

### Assumption checks

* Skewness of editor medians: size_delta -13.8, abs_size 19.2, size_rel 4.4 (why rank tests).
* Largest variance inflation factor: 1.57 (log_added).
* The 1 % most active editors made 50.6 % of the edits (why the clustering by editor).
* Smallest expected count of a table: 0.6.
* New pages: 10,477 edits, 1,064 unknown, 0 tagged.
* Edits without a new length (counted as 0 bytes): 0.
* Tagged share along `log_removed` (no bytes, then tenths of the others, upper limit in bytes): 0: 2.8 %, 2: 3.5 %, 6: 3.4 %, 13: 3.3 %, 23: 3.4 %, 38: 2.7 %, 60: 2.8 %, 97: 2.9 %, 189: 3.5 %, 481: 3.9 %, 177,903: 8.6 %.
* Tagged share along `log_added` (no bytes, then tenths of the others, upper limit in bytes): 0: 3.7 %, 5: 3.0 %, 17: 3.8 %, 35: 3.4 %, 56: 2.5 %, 81: 2.8 %, 125: 3.1 %, 237: 3.4 %, 506: 2.5 %, 1,440: 1.8 %, 524,918: 1.4 %.
