"""Q2 scoring models: the threshold baseline, Isolation Forest and LOF (novelty). Higher score = review first.

No label is read here. Grids and sample sizes were fixed on 2026-11-25 before any validation outcome was
read for Q2.
"""
from dataclasses import dataclass
from itertools import product

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor

from . import q2_design

SEED = 20261126
LOF_SAMPLE = {"enwiki": 20_000}       # fixed random training subsample; Russian is fitted in full (plan, 5)
IF_TREES = 300

GRID = {
    "baseline": [dict(max_edits_7d=a, min_removed=r, min_tag_share=c)
                 for a, r, c in product((0, 2, 10), (0.05, 0.2, 0.5), (0.02, 0.1, 0.3))],
    "iforest": [dict(max_samples=s, max_features=f) for s, f in product((256, 1024, 4096), (0.5, 1.0))],
    "lof": [dict(n_neighbors=n) for n in (20, 50, 100)],
}


@dataclass
class Threshold:
    """Baseline: number of simple warning signs (0-5), all known at t_r.

    1. the account is not known to be permanent; 2. at most `max_edits_7d` edits in the last 7 days;
    3. at least the share `min_removed` of the page is removed; 4. no edit summary;
    5. at least the share `min_tag_share` of the editor's already labelled edits was tagged.
    """
    max_edits_7d: int
    min_removed: float
    min_tag_share: float

    def score(self, frame):
        return ((frame["editor_category"] != "permanent").to_numpy(float)
                + (frame["edits_7d"] <= self.max_edits_7d).to_numpy(float)
                + (frame["size_rel"] <= -self.min_removed).to_numpy(float)
                + (frame["empty_comment"] == 1).to_numpy(float)
                + (frame["prior_tag_share"] >= self.min_tag_share).to_numpy(float))     # missing: no sign


@dataclass
class Detector:
    design: q2_design.Design
    model: object

    def score(self, frame):
        return -self.model.score_samples(self.design.transform(frame))


def fit(method, params, train, wiki, k, seed=SEED, use_cluster=True):
    """Fit one setting on the training edits of a wiki."""
    if method == "baseline":
        return Threshold(**params)
    design = q2_design.Design.fit(train, k, use_cluster)
    x = design.transform(train)
    if method == "iforest":
        size = min(params["max_samples"], len(x))
        model = IsolationForest(n_estimators=IF_TREES, max_samples=size, max_features=params["max_features"],
                                random_state=seed, n_jobs=-1).fit(x)
    else:
        size = LOF_SAMPLE.get(wiki)
        if size is not None:
            x = x[np.sort(np.random.default_rng(seed).permutation(len(x))[:size])]
        model = LocalOutlierFactor(n_neighbors=params["n_neighbors"], novelty=True, n_jobs=-1).fit(x)
    return Detector(design, model)
