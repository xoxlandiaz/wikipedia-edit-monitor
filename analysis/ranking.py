"""Daily rankings and their evaluation (approved scope 3, 5; approval, clarification 3).

The budget and the top-ranked edits of a day depend on the eligible scored edits only. Outcomes are joined
afterwards; an `unknown` edit keeps its place and is not replaced by a lower-ranked one.
"""
import hashlib
from itertools import product

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, precision_recall_curve

from . import config

MAX_BUDGET, BUDGET_SHARE = 100, 0.05
TIE_SEED = 20261127


def budget(n):
    """k of a day. The plan counts labelled edits; clarification 3 makes it the eligible scored edits."""
    return min(MAX_BUDGET, int(np.ceil(BUDGET_SHARE * n)))


def tie_key(wiki, rev_ids):
    """Pseudo-random order of equal scores: fixed by seed, wiki and revision, the same for every method."""
    return np.array([int.from_bytes(hashlib.sha256(f"{TIE_SEED}:{wiki}:{r}".encode()).digest()[:8], "big")
                     for r in rev_ids], dtype=np.uint64)


def day_of(event_ts):
    return (np.asarray(event_ts) // config.DAY_S).astype("int64")


def rank(wiki, rev_ids, event_ts, score):
    """Frame of all scored edits with day, k and rank (1 = first) within the day. Reads no outcome."""
    frame = pd.DataFrame({"rev_id": np.asarray(rev_ids), "day": day_of(event_ts), "score": np.asarray(score, float),
                          "key": tie_key(wiki, rev_ids)})
    if not np.isfinite(frame["score"]).all():
        raise ValueError("every eligible edit needs a finite score")
    frame = frame.sort_values(["day", "score", "key"], ascending=[True, False, True], kind="stable")
    frame["rank"] = frame.groupby("day").cumcount() + 1
    frame["k"] = frame.groupby("day")["rank"].transform("size").map(budget)
    return frame.drop(columns="key").reset_index(drop=True)


def daily(ranked, state, reason=None):
    """Per day: precision among the top k, with the treatment of unknown outcomes made explicit.

    `state`: Series rev_id -> outcome. precision: tagged / definite (unknown left out, not replaced);
    low / high: every unknown counted as not observed / as tagged; coverage: definite / k;
    tie_averaged, tie_low, tie_high: precision, low and high with the expected numbers of tagged, definite and
    unknown edits over all orders of equal scores;
    unknown_reasons: why the unknown edits of the top k have no outcome (`reason`: Series rev_id -> text).
    """
    frame = ranked.assign(state=ranked["rev_id"].map(state))
    if frame["state"].isna().any():
        raise ValueError("every scored edit needs a label row")
    rows = []
    for day, d in frame.groupby("day"):
        k = int(d["k"].iloc[0])
        top = d[d["rank"] <= k]
        tagged, unknown = int((top["state"] == "tag_observed").sum()), int((top["state"] == "unknown").sum())
        limit = top["score"].iloc[-1]
        sure, tie = d[d["score"] > limit], d[d["score"] == limit]
        share = (k - len(sure)) / len(tie)
        expected = [float((sure["state"] == s).sum() + share * (tie["state"] == s).sum())
                    for s in ("tag_observed", "tag_not_observed")]
        definite = d[d["state"] != "unknown"]
        why = top.loc[top["state"] == "unknown", "rev_id"]
        rows.append({
            "unknown_reasons": {} if reason is None else {
                r: int(n) for r, n in why.map(reason).fillna("not recorded").value_counts().items()},
            "day": int(day), "eligible": len(d), "k": k, "tagged": tagged, "unknown": unknown,
            "precision": tagged / (k - unknown) if k > unknown else float("nan"),
            "low": tagged / k, "high": (tagged + unknown) / k, "coverage": (k - unknown) / k,
            "tie_averaged": expected[0] / sum(expected) if sum(expected) else float("nan"),
            "tie_low": expected[0] / k, "tie_high": 1 - expected[1] / k,
            "tied_at_limit": len(tie),
            "base_rate": float((definite["state"] == "tag_observed").mean()) if len(definite) else float("nan")})
    return pd.DataFrame(rows)


def pr_auc(ranked, state, unknown_as_not_observed=False):
    """Average precision pooled over the days (equal scores form one step)."""
    s = ranked["rev_id"].map(state)
    use = np.ones(len(s), bool) if unknown_as_not_observed else (s != "unknown").to_numpy()
    return float(average_precision_score((s == "tag_observed").to_numpy()[use], ranked["score"].to_numpy()[use]))


def precision_curve(ranked, state):
    """Mean over the days of the definite-only precision among the first 1, 2, ..., MAX_BUDGET edits.

    A day whose first edits are all unknown is left out of the mean until its first definite edit."""
    frame = ranked[ranked["rank"] <= MAX_BUDGET].assign(state=lambda f: f["rev_id"].map(state))
    tagged = frame.assign(v=frame["state"] == "tag_observed").pivot(index="rank", columns="day", values="v").cumsum()
    definite = frame.assign(v=frame["state"] != "unknown").pivot(index="rank", columns="day", values="v").cumsum()
    share = tagged.astype(float) / definite.astype(float).where(definite > 0)
    return [float(v) for v in share.mean(axis=1)]


def pr_curve(ranked, state, points=200):
    """At most `points` points of the pooled precision-recall curve (definite outcomes), for the figure.

    Evenly spaced in recall, so few of them describe the daily top k; `precision_curve` does that."""
    s = ranked["rev_id"].map(state)
    use = (s != "unknown").to_numpy()
    precision, recall, _ = precision_recall_curve((s == "tag_observed").to_numpy()[use], ranked["score"].to_numpy()[use])
    at = np.unique(np.searchsorted(-recall, -np.linspace(1, 0, points)).clip(0, len(recall) - 1))
    return {"recall": recall[at].tolist(), "precision": precision[at].tolist()}


def block_interval(values):
    """Percentile interval of the mean over ALL resamples of whole days (n^n, no Monte Carlo error).

    With four days there are only 35 different resamples, so the interval is coarse.
    """
    v = np.asarray(values, float)
    if len(v) > 6:
        raise ValueError("exact enumeration is meant for a few days")
    means = v[np.array(list(product(range(len(v)), repeat=len(v))))].mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def compare(days, baseline, column="precision"):
    """Mean of a method over the days and its paired difference to the baseline."""
    if days["day"].tolist() != baseline["day"].tolist():
        raise ValueError("both methods must cover the same days")
    a, b = days[column].to_numpy(float), baseline[column].to_numpy(float)
    lo, hi = block_interval(a - b)
    return {"mean": float(a.mean()), "ci": block_interval(a), "diff": float((a - b).mean()), "diff_ci": (lo, hi),
            "beats_baseline": bool(lo > 0)}


def bounds(days, baseline, low="low", high="high"):
    """Paired differences under the assumptions about unknown outcomes that favour one side entirely."""
    out = {}
    for name, a, b in (("worst_for_method", low, high), ("best_for_method", high, low)):
        diff = days[a].to_numpy(float) - baseline[b].to_numpy(float)
        out[name] = {"diff": float(diff.mean()), "diff_ci": block_interval(diff)}
    return out


def verdict(precision, tie_averaged, *unknown_bounds):
    """Declared before the test: `above` or `below` the baseline only if the fixed and the averaged order of equal
    scores agree; `robust_to_unknown` if this holds whatever the unknown outcomes were, again for both orders."""
    for name, sign, key, edge in (("above", 1, "worst_for_method", 0), ("below", -1, "best_for_method", 1)):
        if all(sign * c["diff_ci"][edge] > 0 for c in (precision, tie_averaged)):
            return {"verdict": name, "robust_to_unknown": all(
                sign * b[key]["diff_ci"][edge] > 0 for b in unknown_bounds)}
    return {"verdict": "no difference shown", "robust_to_unknown": False}
