"""Design matrix of the live detectors, from the stored receipt-time features (no label is read).

Choices fixed on 2026-11-25 before any validation outcome was read for Q2.
"""
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import features, lagged

NUMERIC = ("size_log", "size_rel", "hour_sin", "hour_cos", "log_edits_24h", "log_edits_7d", "log_pages_7d",
           "prior_tag_share", "log_win_1", "log_win_2", "log_win_3", "log_win_4", "win_dev")
BINARY = ("is_new", "is_minor", "empty_comment", "no_prior_label")
CATEGORIES = ("permanent", "temporary", "pending", "other")       # other: unknown and IP, under 0.1 %


def load(table, wiki, part):
    """Features of every eligible edit of one part, in a fixed order."""
    columns = features.META + features.FEATURES
    with closing(sqlite3.connect(f"{Path(table).resolve().as_uri()}?mode=ro", uri=True)) as conn:
        frame = pd.read_sql_query(
            f"SELECT {', '.join(columns)} FROM features WHERE wiki = ? AND part = ? ORDER BY t_r, rev_id",
            conn, params=(wiki, part))
    for c in ("prior_tag_share", "win_1", "win_2", "win_3", "win_4", "win_dev"):
        frame[c] = frame[c].astype(float)
    return frame


def raw(frame):
    """Numeric columns before imputation and scaling."""
    hour = 2 * np.pi * frame["hour_utc"] / 24
    out = {
        "size_log": np.sign(frame["size_delta"]) * np.log1p(frame["size_delta"].abs()),
        "size_rel": frame["size_rel"], "hour_sin": np.sin(hour), "hour_cos": np.cos(hour),
        "log_edits_24h": np.log1p(frame["edits_24h"]), "log_edits_7d": np.log1p(frame["edits_7d"]),
        "log_pages_7d": np.log1p(frame["pages_7d"]),
        # no recorded label yet: 0, told apart from a true 0 by `no_prior_label`
        "prior_tag_share": frame["prior_tag_share"].fillna(0.0),
        **{f"log_win_{k}": np.log1p(frame[f"win_{k}"]) for k in (1, 2, 3, 4)}, "win_dev": frame["win_dev"]}
    return pd.DataFrame(out)[list(NUMERIC)]


@dataclass
class Design:
    """Median imputation (windows of the first collection hours only) and scaling, both from training data.

    Indicator columns stay 0/1: standardising rare ones would let them dominate the LOF distances.
    """
    median: np.ndarray
    mean: np.ndarray
    sd: np.ndarray
    clusters: tuple
    use_cluster: bool = True

    @classmethod
    def fit(cls, frame, k, use_cluster=True):
        x = raw(frame).to_numpy(float)
        median = np.nanmedian(x, axis=0)
        x = np.where(np.isnan(x), median, x)
        sd = x.std(axis=0)
        return cls(median, x.mean(axis=0), np.where(sd > 1e-9, sd, 1.0),
                   tuple(str(i) for i in range(k)) + (lagged.NO_HISTORY,), use_cluster)

    def names(self):
        return (NUMERIC + BINARY + tuple(f"category_{c}" for c in CATEGORIES)
                + (tuple(f"cluster_{c}" for c in self.clusters) if self.use_cluster else ()))

    def transform(self, frame):
        x = raw(frame).to_numpy(float)
        x = (np.where(np.isnan(x), self.median, x) - self.mean) / self.sd
        category = frame["editor_category"].where(frame["editor_category"].isin(CATEGORIES), "other")
        columns = [x, frame["is_new"], frame["is_minor"], frame["empty_comment"],
                   frame["prior_tag_share"].isna(), *(category == c for c in CATEGORIES)]
        if self.use_cluster:
            if not frame["prev_cluster"].isin(self.clusters).all():
                raise ValueError("unexpected prev_cluster value; rebuild the feature table")
            columns += [frame["prev_cluster"] == c for c in self.clusters]
        return np.column_stack([np.asarray(c, dtype=float) for c in columns])
