# Supervised models: results

Rules: `docs/supervised_protocol.md`; freeze: `docs/supervised_freeze_record.md`. Outcome: tag observed at the first
successful check between 48 and 54 hours; not vandalism, and on Russian Wikipedia a lower bound of reverts.

## Main test: live edits of 3-6 December 2026

Evaluated once at 2026-12-09T17:52:44Z. The scores, rankings and hashes of the top lists were written at 17:52:39Z,
before any outcome was read (`supervised_live_ranking.json`); the run cannot be repeated (`supervised_live_started.json`).
The copy, the stored scores, the ranking record, the result and the frozen models are in `snapshot/live/`.
`make verify-live-test` (under a minute) scores the stored features again with the frozen models, checks the recorded
hashes and evaluates the stored rankings again; every number equals the result below (limits: `snapshot/live/README.md`).

**Result: no verdict is possible.** Every method gets "no difference shown" on both wikis, and no verdict is robust
to unknown outcomes. The cause is a loss of outcomes, not the models: no top list of 6 December holds a known
outcome, so the mean over the four days is not defined, and the verdict rule of Q2 cannot give `above` or `below`.

### Why almost two fifths of the outcomes are unknown

The server lost its internet access on 7 December at 14:40 UTC after a change to its network configuration, and got
it back on 9 December at about 11:45 UTC. During that time the live collector received no edits and the label queue
could not reach the API. An edit is labelled at the first successful check between 48 and 54 hours after it was made,
so every edit made after about 14:40 UTC on 5 December had its whole window inside the outage and became `unknown`
(`window_missed`). The labels are frozen once written and the window has passed: they cannot be recovered. The share
was estimated from the outage times before the outcomes were read, and the test was run on the registered days
anyway (decision of 9 December), keeping every unknown edit in its place, as the protocol requires.

| wiki | edits | tag observed | tag not observed | unknown (window missed / revision not found) |
|---|---|---|---|---|
| enwiki | 342,620 | 12,817 | 197,751 | 132,052 (38.5%: 131,671 / 381) |
| ruwiki | 33,317 | 595 | 19,843 | 12,879 (38.7%: 12,617 / 262) |

Recorded collector downtime on the test days: 0 s on each day (the outage began after 6 December).

### Results

Daily k = 100 on every day and wiki. "precision@100" is the protocol's main measure, the mean of the daily shares of
known outcomes; it is not defined because 6 December has none. The next columns count every unknown outcome as not
tagged, then as tagged, the same way for every method: they are descriptive bounds, not the test. The worst and best
cases give the unknown outcomes the value that is least and most favourable to the method against the baseline.

| wiki | method | precision@100 | unknown as not tagged (95 %) | minus baseline (95 %) | unknown as tagged (95 %) | minus baseline (95 %) | worst / best case for the method, minus baseline | PR-AUC (unknown left out / as not tagged) | verdict | robust to unknown |
|---|---|---|---|---|---|---|---|---|---|---|
| enwiki | baseline | - | 0.318 (0.113-0.505) | - | 0.690 (0.510-0.890) | - | - | 0.2086 / 0.1362 | - | - |
| enwiki | logistic | - | 0.305 (0.077-0.557) | -0.013 (-0.105 to +0.072) | 0.708 (0.448-0.930) | +0.017 (-0.088 to +0.110) | -0.385 / +0.390 | 0.2899 / 0.1881 | no difference shown | no |
| enwiki | boosting | - | 0.495 (0.180-0.810) | +0.177 (+0.050 to +0.305) | 0.883 (0.805-0.963) | +0.192 (+0.072 to +0.300) | -0.195 / +0.565 | 0.3240 / 0.2106 | no difference shown | no |
| enwiki | iforest | - | 0.230 (0.062-0.393) | -0.088 (-0.160 to -0.020) | 0.583 (0.345-0.867) | -0.108 (-0.173 to -0.035) | -0.460 / +0.265 | 0.1174 / 0.0699 | no difference shown | no |
| enwiki | lof | - | 0.048 (0.000-0.098) | -0.270 (-0.440 to -0.080) | 0.528 (0.095-0.960) | -0.163 (-0.415 to +0.090) | -0.643 / +0.210 | 0.0604 / 0.0338 | no difference shown | no |
| ruwiki | baseline | - | 0.180 (0.050-0.318) | - | 0.580 (0.330-0.850) | - | - | 0.1643 / 0.0985 | - | - |
| ruwiki | logistic | - | 0.233 (0.075-0.390) | +0.052 (+0.012 to +0.095) | 0.608 (0.390-0.860) | +0.027 (-0.005 to +0.060) | -0.348 / +0.427 | 0.2592 / 0.1459 | no difference shown | no |
| ruwiki | boosting | - | 0.205 (0.065-0.345) | +0.025 (-0.068 to +0.128) | 0.593 (0.360-0.853) | +0.012 (-0.068 to +0.110) | -0.375 / +0.412 | 0.2552 / 0.1468 | no difference shown | no |
| ruwiki | iforest | - | 0.057 (0.020-0.085) | -0.122 (-0.242 to -0.020) | 0.510 (0.302-0.843) | -0.070 (-0.195 to +0.055) | -0.522 / +0.330 | 0.0787 / 0.0456 | no difference shown | no |
| ruwiki | lof | - | 0.020 (0.000-0.040) | -0.160 (-0.295 to -0.045) | 0.443 (0.075-0.810) | -0.138 (-0.255 to -0.020) | -0.560 / +0.262 | 0.0299 / 0.0172 | no difference shown | no |

| wiki | day | method | eligible | tagged | unknown | precision (known only) | range over unknown |
|---|---|---|---|---|---|---|---|
| enwiki | 3 Dec | baseline | 84,199 | 56 | 0 | 0.560 | 0.560-0.560 |
| enwiki | 4 Dec | baseline | 85,119 | 45 | 1 | 0.455 | 0.450-0.460 |
| enwiki | 5 Dec | baseline | 81,970 | 26 | 48 | 0.500 | 0.260-0.740 |
| enwiki | 6 Dec | baseline | 91,332 | 0 | 100 | - | 0.000-1.000 |
| enwiki | 3 Dec | logistic | 84,199 | 66 | 0 | 0.660 | 0.660-0.660 |
| enwiki | 4 Dec | logistic | 85,119 | 31 | 0 | 0.310 | 0.310-0.310 |
| enwiki | 5 Dec | logistic | 81,970 | 25 | 61 | 0.641 | 0.250-0.860 |
| enwiki | 6 Dec | logistic | 91,332 | 0 | 100 | - | 0.000-1.000 |
| enwiki | 3 Dec | boosting | 84,199 | 85 | 0 | 0.850 | 0.850-0.850 |
| enwiki | 4 Dec | boosting | 85,119 | 77 | 0 | 0.770 | 0.770-0.770 |
| enwiki | 5 Dec | boosting | 81,970 | 36 | 55 | 0.800 | 0.360-0.910 |
| enwiki | 6 Dec | boosting | 91,332 | 0 | 100 | - | 0.000-1.000 |
| enwiki | 3 Dec | iforest | 84,199 | 45 | 2 | 0.459 | 0.450-0.470 |
| enwiki | 4 Dec | iforest | 85,119 | 25 | 1 | 0.253 | 0.250-0.260 |
| enwiki | 5 Dec | iforest | 81,970 | 22 | 38 | 0.355 | 0.220-0.600 |
| enwiki | 6 Dec | iforest | 91,332 | 0 | 100 | - | 0.000-1.000 |
| enwiki | 3 Dec | lof | 84,199 | 6 | 0 | 0.060 | 0.060-0.060 |
| enwiki | 4 Dec | lof | 85,119 | 13 | 0 | 0.130 | 0.130-0.130 |
| enwiki | 5 Dec | lof | 81,970 | 0 | 92 | 0.000 | 0.000-0.920 |
| enwiki | 6 Dec | lof | 91,332 | 0 | 100 | - | 0.000-1.000 |
| ruwiki | 3 Dec | baseline | 7,974 | 39 | 1 | 0.394 | 0.390-0.400 |
| ruwiki | 4 Dec | baseline | 8,166 | 23 | 3 | 0.237 | 0.230-0.260 |
| ruwiki | 5 Dec | baseline | 8,923 | 10 | 56 | 0.227 | 0.100-0.660 |
| ruwiki | 6 Dec | baseline | 8,254 | 0 | 100 | - | 0.000-1.000 |
| ruwiki | 3 Dec | logistic | 7,974 | 44 | 0 | 0.440 | 0.440-0.440 |
| ruwiki | 4 Dec | logistic | 8,166 | 34 | 0 | 0.340 | 0.340-0.340 |
| ruwiki | 5 Dec | logistic | 8,923 | 15 | 50 | 0.300 | 0.150-0.650 |
| ruwiki | 6 Dec | logistic | 8,254 | 0 | 100 | - | 0.000-1.000 |
| ruwiki | 3 Dec | boosting | 7,974 | 29 | 2 | 0.296 | 0.290-0.310 |
| ruwiki | 4 Dec | boosting | 8,166 | 40 | 1 | 0.404 | 0.400-0.410 |
| ruwiki | 5 Dec | boosting | 8,923 | 13 | 52 | 0.271 | 0.130-0.650 |
| ruwiki | 6 Dec | boosting | 8,254 | 0 | 100 | - | 0.000-1.000 |
| ruwiki | 3 Dec | iforest | 7,974 | 8 | 19 | 0.099 | 0.080-0.270 |
| ruwiki | 4 Dec | iforest | 8,166 | 9 | 28 | 0.125 | 0.090-0.370 |
| ruwiki | 5 Dec | iforest | 8,923 | 6 | 34 | 0.091 | 0.060-0.400 |
| ruwiki | 6 Dec | iforest | 8,254 | 0 | 100 | - | 0.000-1.000 |
| ruwiki | 3 Dec | lof | 7,974 | 3 | 6 | 0.032 | 0.030-0.090 |
| ruwiki | 4 Dec | lof | 8,166 | 5 | 1 | 0.051 | 0.050-0.060 |
| ruwiki | 5 Dec | lof | 8,923 | 0 | 62 | 0.000 | 0.000-0.620 |
| ruwiki | 6 Dec | lof | 8,254 | 0 | 100 | - | 0.000-1.000 |

### Checks

- **Replayed scores.** The baseline, Isolation Forest and LOF scores replayed on the copy are compared with the scores
  the live application stored at receipt (the test compares these three; the supervised scores are not compared):

| wiki | method | model version | stored scores | equal to the replay | largest difference |
|---|---|---|---|---|---|
| enwiki | baseline | `live-enwiki-baseline-4734407440b7` | 342,620 of 342,620 | 342,620 | 0.0e+00 |
| enwiki | iforest | `live-enwiki-iforest-4734407440b7` | 342,620 of 342,620 | 342,620 | 1.1e-16 |
| enwiki | lof | `live-enwiki-lof-4734407440b7` | 342,620 of 342,620 | 342,618 | 2.1e-06 |
| ruwiki | baseline | `live-ruwiki-baseline-4734407440b7` | 33,317 of 33,317 | 33,317 | 0.0e+00 |
| ruwiki | iforest | `live-ruwiki-iforest-4734407440b7` | 33,317 of 33,317 | 33,317 | 1.1e-16 |
| ruwiki | lof | `live-ruwiki-lof-4734407440b7` | 33,317 of 33,317 | 33,317 | 2.4e-15 |

- Every edit of the four days has a label row. Every known outcome was observed at the first check, 48.00-48.01 h
  after the edit on both wikis (minimum, median and maximum within 0.02 h).
- The copy is `live_copy_2026-12-09b.sqlite`, SHA256 `ae08263b06f4be07c474ad3ba3c45dbef67845f0352335febe885ce06d994863`,
  `PRAGMA quick_check` ok, collection start 2026-11-25T19:17:57Z.
  Libraries as at the freeze (Python 3.15.2, numpy 2.5.5, pandas 3.1.1, scipy 1.18.1, scikit-learn 1.9.1).

### Deviations from the protocol

1. **Frozen application files.** Commit `47765ef` (2 December, after the freeze) changed `app/scoring.py` and
   `app/config.py` so that the live application also scores with the supervised models. It did not touch the
   feature rule (`live_features`), but the test refuses any change to a frozen file, and it refused. The test was
   therefore run from a separate checkout of `main` (`8c0a510`) in which these two files were taken from `47765ef^`
   (`728c90f`); all 19 frozen source hashes then matched the freeze record. The record and the check were not changed.
   The replayed scores above agree with the stored ones (all within 1e-9 except 2 English LOF scores, largest
   difference 2.1e-6), which confirms that the features did not change.
2. **Copy.** The server had no `sqlite3` program, so the copy was made with the same online backup through Python's
   `sqlite3.Connection.backup`, from a read-only connection.
3. **Attempts refused before any outcome.** Two runs stopped at the checks, before any ranking or outcome: the first
   on the changed files (point 1), the second because the first copy ended at 7 December 14:41 UTC, during the
   outage, so it could not show that the outcomes were final. The third run, on a copy taken after the network was
   back, is the test.

### Reading

- The main test gives no verdict. This is a limitation of the data, caused by a collection network failure, and is
  reported as such; the days were not replaced.
- Descriptively, on English gradient boosting is above the baseline whichever way the unknown outcomes are counted,
  as long as they are counted the same way for both (+0.18 and +0.19, intervals above zero). On the two days before
  the outage it reaches 0.85 and 0.77 against 0.56 and 0.45. This agrees with the secondary result (0.780), but in
  the worst case for the method the difference is -0.20, so it is not a test result.
- Logistic regression on English, and both supervised models on Russian, are close to the baseline. The point
  estimates of Isolation Forest and LOF stay below it under both counts, as in Q2, though some intervals include zero.
- The recommendation stays: keep the transparent baseline as the default order and treat a supervised model as an
  option until it holds on new days with known outcomes.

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
  question of the main test, which could not answer it (see above).

Figure: `docs/figures/supervised_daily.png` (daily shares of both wikis; 6 December has no point because no outcome in its top lists is known).
The application shows the same numbers on `/results` ("Models trained on the outcome").
