# Protocol: additional evaluation on unseen days (9-14 November 2026)

Written and committed on 2026-11-26, before any outcome of these days was joined to a ranking.

## Why, and what it is not

The test days (15-18 November) were evaluated once and remain the main result (`docs/test_results.md`). The plan gives
four test days, which is a limited temporal evaluation. The gap between validation and test also holds six complete
days that played no part in fitting or choosing anything. They are used here as one **robustness check of Q2** and as
the historical example shown in the application.

* This check was decided **after** the test results were known. It is therefore secondary: it does not replace, extend
  or get pooled with the test result, and nothing (models, settings, default score) is changed because of it.
* Nothing is refitted: the frozen models (`q2_models.joblib`, SHA256 `f8aab154...eb87a`) are used as they are.

## What was known about these days before

* Totals over the whole collection (edit counts, label states), not outcomes per day, editor or method.
* Labels of these days entered the **features** of test edits (share of an editor's earlier tagged edits), as the
  approved method allows. No such label was joined to a ranking.

## Fixed choices

| | |
|---|---|
| Days | 9, 10, 11, 12, 13, 14 November 2026, complete UTC days of `event_ts` |
| Why from 9 November | the last validation label used for the settings was recorded on 8 November 00:00:39 UTC, so 9 November is the first complete day after the settings were final |
| Edits | every edit eligible at receipt (not known as a bot), as on the test days |
| Models | baseline, Isolation Forest, LOF per wiki with the frozen settings; the other frozen seeds as secondary output |
| Features | the frozen feature code, receipt time, `received_ts` |
| Budget | k = min(100, 5 % of the day's eligible scored edits); the order of equal scores is the fixed one |
| Order of work | features are built; all edits are scored and ranked; hashes of the daily top lists are written; only then the outcomes are read |
| Measures | those of the test: precision@k per day and its mean, paired difference to the baseline with the exact day-block interval, tie-averaged precision, bounds for unknown outcomes, PR-AUC, unknown share of the top lists |
| Verdict | the rule of the test, unchanged |
| Comparison with the test | stated per wiki and method: same verdict or not. No pooled number is computed |
| Runs | once; the result is reported whatever it shows |

## Example shown in the application

The page shows these days and the test days next to each other, marked as `additional` and `test`. It opens on the
first unseen day (9 November), English Wikipedia, the baseline score; a day is not chosen by its result. The lists hold
the daily top k of each method with the outcome of every edit, including unknown ones. No editor name, editor
identifier or comment is included.

Outcome wording: "tag observed at the first successful check between 48 and 54 hours". A tag not observed does not mean
that the edit was never reverted.
