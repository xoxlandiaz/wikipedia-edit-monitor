"""Q1 clustering: fitting, assignment of unseen editor-days, and label-free choice of settings."""
import warnings
from dataclasses import dataclass
from itertools import combinations

import numpy as np
from joblib import Parallel, delayed
from scipy.cluster.hierarchy import fcluster, linkage
from sklearn.cluster import KMeans
from sklearn.exceptions import ConvergenceWarning
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler

SEED = 20261124
K_RANGE = range(3, 9)
COVARIANCES = ("full", "tied", "diag", "spherical")
WARD_SAMPLE = {"enwiki": 10_000}   # fixed random training subsample; Russian is fitted in full (plan, 5)
REFERENCE_SAMPLE = 10_000   # fixed validation editor-days for ARI and silhouette (all of them if fewer)
BOOTSTRAP_MODELS = 20       # training resamples (editors with replacement): 190 pairs per setting
ARI_TARGET = 0.7
KMEANS_INIT = 10
GMM_REG = 1e-3              # single-edit days are point masses; keeps component covariances regular
GMM_MAX_ITER = 200


def settings():
    """Every candidate (method, k, covariance)."""
    return ([("kmeans", k, None) for k in K_RANGE] + [("ward", k, None) for k in K_RANGE]
            + [("gmm", k, c) for c in COVARIANCES for k in K_RANGE])


@dataclass
class Centroids:
    """Nearest-centroid assignment (K-means and Ward)."""
    centers: np.ndarray
    converged: bool = True

    def assign(self, z):
        d = (z ** 2).sum(1)[:, None] - 2 * z @ self.centers.T + (self.centers ** 2).sum(1)
        return d.argmin(1)


@dataclass
class Mixture:
    model: GaussianMixture
    converged: bool

    def assign(self, z):
        return self.model.predict(z)


@dataclass
class Scaled:
    """A model together with the scaler fitted on the same training data."""
    scaler: StandardScaler
    model: object

    def assign(self, x):
        return self.model.assign(self.scaler.transform(x))


def fit_ward(z, ks):
    """One tree for all cluster counts; new points go to the nearest cluster centroid."""
    tree = linkage(z, method="ward")
    out = {}
    for k in ks:
        member = fcluster(tree, k, criterion="maxclust")
        out[k] = Centroids(np.stack([z[member == c].mean(0) for c in np.unique(member)]))
    return out


def fit_many(x, wanted, seed, ward_sample=None):
    """Fit the wanted settings on training rows x; returns {setting: Scaled}."""
    scaler = StandardScaler().fit(x)
    z, out = scaler.transform(x), {}
    ward_ks = [k for m, k, _ in wanted if m == "ward"]
    if ward_ks:
        pick = np.random.default_rng(seed).permutation(len(z))[:ward_sample]
        out.update({("ward", k, None): m for k, m in fit_ward(z[pick], ward_ks).items()})
    for method, k, cov in wanted:
        if method == "kmeans":
            out[method, k, cov] = Centroids(
                KMeans(k, n_init=KMEANS_INIT, random_state=seed).fit(z).cluster_centers_)
        elif method == "gmm":
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", ConvergenceWarning)     # recorded in `converged`
                g = GaussianMixture(k, covariance_type=cov, reg_covar=GMM_REG, max_iter=GMM_MAX_ITER,
                                    random_state=seed).fit(z)
            out[method, k, cov] = Mixture(g, bool(g.converged_))
    return {s: Scaled(scaler, m) for s, m in out.items()}


def resample_editors(editor_codes, rng):
    """Row indices of a bootstrap resample of whole editors."""
    order = np.argsort(editor_codes, kind="stable")
    counts = np.bincount(editor_codes)
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    drawn = rng.integers(0, len(counts), len(counts))
    return np.concatenate([order[starts[e]:starts[e] + counts[e]] for e in drawn])


def _bootstrap_assignments(x, editor_codes, reference, wanted, seed, ward_sample):
    rows = resample_editors(editor_codes, np.random.default_rng(seed))
    models = fit_many(x[rows], wanted, seed, ward_sample)
    return {s: m.assign(reference).astype(np.int8) for s, m in models.items()}


def bootstrap_ari(x, editor_codes, reference, wanted, ward_sample=None, n_models=BOOTSTRAP_MODELS,
                  jobs=-1):
    """{setting: (median, 5th, 95th percentile)} of ARI over pairs of bootstrap models."""
    runs = Parallel(n_jobs=jobs)(
        delayed(_bootstrap_assignments)(x, editor_codes, reference, wanted, SEED + 1 + b, ward_sample)
        for b in range(n_models))
    out = {}
    for s in wanted:
        ari = [adjusted_rand_score(a[s], b[s]) for a, b in combinations(runs, 2)]
        out[s] = tuple(np.percentile(ari, [50, 5, 95]))
    return out


def choose(table):
    """Per method: best silhouette among settings with median ARI >= target, else the most stable one.

    `table` rows: dicts with method, k, covariance, ari, silhouette. Uses no labels.
    """
    chosen = {}
    for method in ("kmeans", "ward", "gmm"):
        rows = [r for r in table if r["method"] == method]
        stable = [r for r in rows if r["ari"] >= ARI_TARGET]
        key = (lambda r: (r["silhouette"], -r["k"])) if stable else (lambda r: (r["ari"], -r["k"]))
        chosen[method] = max(stable or rows, key=key)
    return chosen


def reference_rows(n, size=REFERENCE_SAMPLE):
    return np.sort(np.random.default_rng(SEED).permutation(n)[:size])


def silhouette(z, member):
    return float(silhouette_score(z, member)) if len(np.unique(member)) > 1 else -1.0
