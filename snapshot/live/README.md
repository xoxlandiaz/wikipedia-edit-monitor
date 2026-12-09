# Main test of the supervised models: data and stored rankings

The files read by the main test of the supervised models (issue #25, `docs/supervised_results.md`), committed so that
the test can be checked without its five hours of feature building:

- `live.sqlite`: the copy of the live application's own database that the test read, taken on 9 December 2026 after
  every outcome of 3-6 December was final (1,670,636 edits collected from 25 November). Byte-identical to the copy:
  SHA256 `ae08263b...d994863`, as recorded by the test.
- `supervised_live_scores.sqlite`: the replayed receipt-time features, scores, daily ranks and budgets of every
  method, written before any outcome was read (SHA256 recorded in `supervised_live_ranking.json`).
- `supervised_live_ranking.json`: the record written with the rankings, before any outcome was read: hashes of the
  top lists, of both files, and of the source files.
- `supervised_live.json`: the result of the test.
- `supervised_models.joblib`: the frozen supervised models; their SHA256 is in `docs/supervised_freeze_record.md`
  (committed on 1 December, before the test days).

```
make verify-live-test       # 15-40 s; needs about 1.6 GB free for the restored files in data/live_check
```

`python -m analysis.verify_supervised_live` checks both files against the recorded hashes, scores the stored features
again with the frozen supervised models, rebuilds every top list from the stored ranks and checks their recorded
hashes, evaluates them against the outcomes in the copy with the test's own code, and compares every number with
`supervised_live.json` and with the results file published earlier (`app/history_files/supervised.json`). It does not
rebuild the features (five hours).

What it cannot show: the ranking record and the scores file were first committed with this data, so "rankings before
outcomes" rests on the test's own refusal rules, not on git history. What ties the result to earlier commits: the
frozen models, the copy's SHA256 (in `docs/supervised_results.md` before this data), the published results file, and
the scores the live application stored at receipt inside the copy, which equal the replayed baseline, Isolation Forest
and LOF scores.

Privacy is as in `snapshot/README.md`: user names are replaced by a keyed hash before storage (the live database has its
own key, not in the repository); no article text or edit summaries; pseudonymised, not anonymous. The application's
sign-in files are not in the database. Compression: `xz -8 -T0`, then `split -b 90m`. Restore one file by hand:
`python3 snapshot/restore.py --source snapshot/live --name live.sqlite --out data/live_check/live.sqlite`.
