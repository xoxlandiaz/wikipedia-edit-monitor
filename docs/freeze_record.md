# Freeze record of Q1 and Q2

Written after the freeze and before any outcome of the test days (15-18 November 2026) was read. The files themselves
are in the git-ignored `data/analysis/`; these hashes identify them.

| | |
|---|---|
| Q2 frozen at | 2026-11-25T19:32:48.698810+00:00 |
| Draft made at | 2026-11-25T19:32:19.866032+00:00 |
| Settings final from (last validation label used) | 2026-11-08T00:00:39.230937+00:00 |
| Test starts | 2026-11-15T00:00:00+00:00 |
| Commit with the frozen code | `fcc3493548bbe009208f551c4717648f3ef93d97` |
| SHA256 `q2.json` | `92480729e7517b08dcba43c90590fe86313989605a1dab9911a32471c109ac60` |
| SHA256 `q2_models.joblib` | `f8aab154203905fe0ff454a1ead7241a4c632f9b8c33e7e05b045bebd01eb87a` |
| SHA256 `q1.json` | `977ca31838317f049c5ae9523856faf8b0f096fa63ed5968713ce2169365945c` |
| SHA256 `q1_models.joblib` | `bd0f6438078b427ebe0b3d1e4ce086589e9c485f3c319204a0fe6cbc1fbd0f88` |
| SHA256 `lagged_models.joblib` | `786dd99a0b80395cbd3c9653fba14ddcd65d6b0a82f79687c0ffafab7659d7c9` |
| Dataset SHA256 | `822e5eeefae4966bc392885878684c839562431f2cf4fceeca8795f5bf6497d1` |
| Content SHA256 of the train and validation features | `a2ac8d9744239047be22d2888d5bdcec6f39a9ae5741606bd2e2211340c851bc` |
| SHA256 of the frozen source hashes (sorted JSON) | `8320afc1f0a86688d301b480ab4d816b92ccffafe371fb489978d65b21082f0e` |
| Versions | {'python': '3.15.2', 'numpy': '2.5.5', 'pandas': '3.1.1', 'scipy': '1.18.1', 'sklearn': '1.9.1'} |

Chosen settings (highest validation PR-AUC per wiki and method; unchanged from the draft of 2026-11-25 12:44 UTC, which
differed only in one wording change of `q2.py`):

* enwiki: baseline {'max_edits_7d': 2, 'min_removed': 0.05, 'min_tag_share': 0.3}; iforest {'max_samples': 256, 'max_features': 1.0}; lof {'n_neighbors': 20}
* ruwiki: baseline {'max_edits_7d': 2, 'min_removed': 0.2, 'min_tag_share': 0.3}; iforest {'max_samples': 256, 'max_features': 1.0}; lof {'n_neighbors': 100}
