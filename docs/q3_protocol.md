# Protocol: Q3, edit characteristics and the revert tag

Written and committed on 2026-11-26, before any Q3 number was computed. The plan fixes the methods (section 6); this
file fixes what the plan leaves open. Q3 describes associations. It predicts nothing and shows no cause.

## Data

| | |
|---|---|
| Period | all 27 complete days, 23 October - 18 November 2026 (UTC, `event_ts`). The plan sets no period for Q3; nothing is tuned here, so no part is held out. Q1 and Q2 already used the outcomes of these days for their own purposes |
| Edits | human edits: no bot flag and the account not in the bot group, with everything known about bots (as in Q1) |
| Wikis | English and Russian apart: own tests, own corrections, never pooled |
| Outcome | tag observed at the first successful check between 48 and 54 hours, against not observed. `unknown` is left out and counted; on Russian Wikipedia the outcome is a lower bound of reverts |
| Category | permanent, temporary, other (unknown, IP, unresolved); retrospective, as known at the end |

## Editor-level summaries (each editor counted once)

An editor is *tagged* if at least one of the editor's definite edits has the tag observed. More edits give more chances
to be tagged, so editor-level findings mix behaviour with activity; they are reported apart from the edit-level ones.

* Numeric characteristics, as the median over the editor's definite edits: `size_delta` (bytes), `abs_size` (its
  absolute value), `size_rel` (change divided by the larger of the two lengths). Test: Mann-Whitney U, tagged against
  not tagged; effect: rank-biserial correlation, positive if tagged editors have larger values. Family 1.
* `abs_size` across the editor categories: Kruskal-Wallis, effect epsilon squared. Part of family 1.
* Categorical characteristics: category; empty summary, minor flag and new page as "in at least half of the editor's
  definite edits". Test: chi-square without continuity correction; Fisher's exact test for a 2 x 2 table with an expected
  count under 5. Effects: Cramer's V and, for 2 x 2 tables, the odds ratio; tagged share per group with a 95 % interval
  from 1,000 bootstrap resamples of editors (seed 20261128), and the difference of the shares. Family 2.

## Edit level

* Logistic regression by GEE with working independence and the sandwich covariance clustered by editor. Working
  independence, because the number of edits per editor is itself informative. Fitted as a logistic GLM with
  cluster-robust covariance without small-sample correction, which is the same estimator; a test compares it with
  `statsmodels` GEE.
* One joint model per wiki: category (reference permanent), empty summary, minor flag, new page,
  `log_removed` = ln(1 + bytes removed), `log_added` = ln(1 + bytes added), sine and cosine of the UTC hour.
  Odds ratios with 95 % intervals. Crude odds ratios from one model per characteristic are shown beside them.
* Wald test per characteristic: category jointly, hour as the pair of terms, the others single. Family 3.
* Tagged share by UTC hour with intervals from 1,000 bootstrap resamples of editors (same seed).
* The bot flag is in the plan's table but not here: Q3 covers human edits, bots are profiled separately.

## Multiplicity and reading

Holm correction within each of the three families, per wiki. With this many edits nearly every p-value is tiny, so
results are read by effect size: an odds ratio between 0.8 and 1.25, a rank-biserial correlation, epsilon squared
or Cramer's V under 0.1 is called small whatever its p-value.

## Sensitivity, always reported (all tests repeated)

1. without the 1 % most-edited pages (by definite human edits of the period): a check, not control for pages;
2. `unknown` counted as not observed;
3. one edit per editor: the editor's first definite edit of the period (edit level only). It removes repetition by the
   same editor and the activity effect of "any tag".

## Assumption checks

Skewness of the sizes (why ranks); expected counts of the tables; variance inflation factors of the joint model;
tagged share by decile of the two size terms (is the logit linear?); share of edits by the 1 % most active editors.
