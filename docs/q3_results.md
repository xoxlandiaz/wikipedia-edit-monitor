# Q3: edit characteristics and the revert tag (23 October - 18 November 2026)

Protocol committed in `2f3f34e`, code in `51150f8`, both before the first run.

## Summary

* **Account type has by far the largest association.** Temporary accounts have about 11 times (English) and 26 times
  (Russian) the odds of the tag of permanent accounts, other characteristics being equal. With one edit per editor it is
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
* **Hour of the day**: small on both wikis (shares between 5.5 and 6.6 %, and between 2.4 and 3.5 %).
* **Editor level** (each editor counted once, "any tag", so activity is mixed in): temporary accounts have a tagged edit
  more often (35.6 against 23.3 % on English, 34.5 against 21.1 % on Russian). Differences of size are small, apart from
  the signed size on Russian, which is a weak effect (rank-biserial -0.12 and -0.11).
* **New pages are never tagged** (0 of 50,586 with a definite outcome). The tag cannot describe page creations, see below.

Statements about more or less "often tagged" are about the tag, not about the quality of the edits or the editors.

## Differences from the protocol

* `new page` cannot be estimated at the edit level: no new page is tagged, so its odds ratio has no finite estimate. Such
  edits stay in the models with the reference group. Added after the first run: the same models without new pages.
  The results hardly change. At the editor level the `new` row compares editors who mostly create pages; their low tagged share is the
  same property of the tag.
* Category `other` has 62 editors on English and 2 on Russian. Its Russian column is not estimated, and the chi-square test
  of the Russian category table has an expected count of 0.6. Added after the first run: the test without that group.
* No other setting was changed. The first run gave the same numbers for everything the protocol names.
* The logit is not linear in the two size terms (see the assumption checks).

Figures: `docs/figures/q3_odds.png`, `docs/figures/q3_hour.png`. Commands: `python -m analysis.q3`,
`python -m analysis.figures`.

Rules: `docs/q3_protocol.md`, committed before any number was computed. Human edits with a definite outcome; outcome: tag observed at the first successful check between 48 and 54 hours. On Russian Wikipedia it is a lower bound of reverts. Associations, not causes. Read by effect size; `small` is the protocol's limit.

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

`temporary`, `other`: against permanent accounts. `log_removed`, `log_added`: per unit of ln(1 + bytes), about 2.7 times as many bytes. `hour`: pair of sine and cosine, tested together.
Not estimated (no variation, or only one outcome in the group): new; such edits stay in the model with the reference.

### Editor level: numeric (each editor counted once)

| characteristic | median tagged | median not tagged | effect | p (Holm) | reading |
|---|---|---|---|---|---|
| size_delta | 12 | 7 | rank-biserial -0.006 | 0.024 | small |
| abs_size | 35 | 27 | rank-biserial +0.085 | 2.2e-206 | small |
| size_rel | 0.000346 | 0.00031 | rank-biserial -0.024 | 2.8e-17 | small |
| abs_size by category | permanent 38; temporary 24; other 110 |  | epsilon squared +0.013 | < 1e-300 | small |

### Editor level: categories (share of editors with at least one tagged edit)

| characteristic | group | editors | tagged share (95 %) | difference (95 %) | Cramer's V | p (Holm) | reading |
|---|---|---|---|---|---|---|---|
| category | permanent | 86,665 | 23.29 % (22.99-23.59) | - | 0.133 | < 1e-300 |  |
|  | temporary | 118,417 | 35.63 % (35.36-35.90) | +12.34 (+11.94 to +12.73) | | | |
|  | other | 62 | 30.65 % (19.23-42.63) | +7.36 (-4.16 to +19.35) | | | |
| empty | no | 170,900 | 28.83 % (28.59-29.05) | - | 0.077 | 5.3e-268 | small |
|  | yes | 34,244 | 38.36 % (37.83-38.87) | +9.53 (+8.95 to +10.09) | | | |
| minor | no | 173,919 | 32.24 % (32.01-32.47) | - | 0.094 | < 1e-300 | small |
|  | yes | 31,225 | 20.24 % (19.82-20.71) | -12.00 (-12.49 to -11.51) | | | |
| new | no | 204,676 | 30.47 % (30.27-30.68) | - | 0.025 | 1.3e-29 | small |
|  | yes | 468 | 6.41 % (4.23-8.66) | -24.06 (-26.26 to -21.83) | | | |

### Hour of the day (UTC)

Lowest 5.45 % at 23 h (5.02-5.91), highest 6.62 % at 14 h (6.26-7.02).

### Sensitivity (joint model, odds ratios)

| characteristic | main | without busiest pages | unknown as not observed | one edit per editor | without new pages (added later) |
|---|---|---|---|---|---|
| temporary | 11.242 | 12.153 | 11.237 | 3.936 | 10.966 |
| other | 1.620 | 1.003 | 1.626 | 2.364 | 1.606 |
| empty | 1.303 | 1.273 | 1.303 | 1.565 | 1.288 |
| minor | 1.440 | 1.406 | 1.443 | 1.527 | 1.409 |
| log_removed | 1.153 | 1.137 | 1.153 | 1.130 | 1.154 |
| log_added | 1.091 | 1.097 | 1.091 | 1.089 | 1.098 |
| hour_sin | 0.954 | 0.943 | 0.946 | 0.899 | 0.954 |
| hour_cos | 0.991 | 0.979 | 0.994 | 1.041 | 0.992 |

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
| hour_sin | 0.891 (0.829-0.956) | 0.898 | 0.0081 (jointly) | small |
| hour_cos | 0.935 (0.869-1.004) | 0.965 |  | small |

`temporary`, `other`: against permanent accounts. `log_removed`, `log_added`: per unit of ln(1 + bytes), about 2.7 times as many bytes. `hour`: pair of sine and cosine, tested together.
Not estimated (no variation, or only one outcome in the group): other, new; such edits stay in the model with the reference.

### Editor level: numeric (each editor counted once)

| characteristic | median tagged | median not tagged | effect | p (Holm) | reading |
|---|---|---|---|---|---|
| size_delta | 14 | 22 | rank-biserial -0.116 | 1e-26 |  |
| abs_size | 55 | 53 | rank-biserial +0.025 | 0.02 | small |
| size_rel | 0.000393 | 0.000748 | rank-biserial -0.109 | 1.1e-23 |  |
| abs_size by category | permanent 68; temporary 42 |  | epsilon squared +0.015 | 1.1e-45 | small |

### Editor level: categories (share of editors with at least one tagged edit)

| characteristic | group | editors | tagged share (95 %) | difference (95 %) | Cramer's V | p (Holm) | reading |
|---|---|---|---|---|---|---|---|
| category | permanent | 5,682 | 21.12 % (20.10-22.13) | - | 0.145 | 3.4e-64 |  |
|  | temporary | 8,259 | 34.54 % (33.57-35.60) | +13.42 (+11.91 to +14.98) | | | |
|  | other | 2 | 0.00 % (0.00-0.00) | -21.12 (-22.12 to -20.08) | | | |
| empty | no | 11,546 | 28.90 % (28.12-29.69) | - | 0.008 | 0.34 | small |
|  | yes | 2,397 | 29.87 % (28.21-31.68) | +0.97 (-0.97 to +2.95) | | | |
| minor | no | 12,504 | 29.85 % (29.07-30.65) | - | 0.051 | 4.9e-09 | small |
|  | yes | 1,439 | 22.31 % (20.31-24.52) | -7.54 (-9.86 to -5.24) | | | |
| new | no | 13,701 | 29.56 % (28.87-30.34) | - | 0.081 | 2e-21 | small |
|  | yes | 242 | 1.24 % (0.00-2.79) | -28.32 (-29.76 to -26.61) | | | |

### Hour of the day (UTC)

Lowest 2.39 % at 07 h (1.93-2.93), highest 3.54 % at 16 h (2.96-4.23).

### Sensitivity (joint model, odds ratios)

| characteristic | main | without busiest pages | unknown as not observed | one edit per editor | without new pages (added later) |
|---|---|---|---|---|---|
| temporary | 25.827 | 26.536 | 25.134 | 3.904 | 25.220 |
| empty | 0.931 | 0.954 | 0.942 | 1.086 | 0.894 |
| minor | 1.457 | 1.447 | 1.452 | 1.747 | 1.406 |
| log_removed | 1.133 | 1.142 | 1.126 | 1.151 | 1.142 |
| log_added | 0.993 | 1.003 | 0.980 | 1.000 | 1.017 |
| hour_sin | 0.891 | 0.902 | 0.889 | 0.954 | 0.889 |
| hour_cos | 0.935 | 0.927 | 0.941 | 0.955 | 0.934 |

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
