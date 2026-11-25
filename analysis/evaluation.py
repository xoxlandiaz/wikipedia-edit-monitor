"""Q1 evaluation: variance in the edit-level tag indicator explained by editor-day groups."""
import numpy as np
from sklearn.metrics import normalized_mutual_info_score

BOOTSTRAP = 1000
SEED = 20261125


def eta_squared(group, y):
    """Between-group share of the total sum of squares of the 0/1 indicator y."""
    n = np.bincount(group)
    s = np.bincount(group, weights=y)
    return _eta(n[None, :], s[None, :])[0]


def _eta(n, s):
    """n, s: (draws, groups) sizes and sums of y."""
    total_n, total_s = n.sum(1), s.sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        between = np.where(n > 0, s ** 2 / np.where(n > 0, n, 1), 0).sum(1) - total_s ** 2 / total_n
        total = total_s - total_s ** 2 / total_n
        return np.where(total > 0, between / total, np.nan)


def nmi(group, y):
    return float(normalized_mutual_info_score(y, group))


def bootstrap_eta(groups, y, editor_codes, draws=BOOTSTRAP, seed=SEED):
    """Editor-clustered bootstrap. `groups`: {name: group codes}; same resamples for every grouping.

    Returns {name: eta² of each draw}, so that differences are paired.
    """
    n_editors = int(editor_codes.max()) + 1
    cells = {}
    for name, g in groups.items():
        k = int(g.max()) + 1
        flat = editor_codes.astype(np.int64) * k + g
        used, inverse = np.unique(flat, return_inverse=True)
        cells[name] = (k, used // k, used % k, np.bincount(inverse), np.bincount(inverse, weights=y))
    rng = np.random.default_rng(seed)
    out = {name: np.empty(draws) for name in groups}
    for b in range(draws):
        w = np.bincount(rng.integers(0, n_editors, n_editors), minlength=n_editors)
        for name, (k, e, g, n, s) in cells.items():
            out[name][b] = _eta(np.bincount(g, weights=w[e] * n, minlength=k)[None, :],
                                np.bincount(g, weights=w[e] * s, minlength=k)[None, :])[0]
    return out


def interval(values):
    return tuple(float(v) for v in np.nanpercentile(values, [2.5, 97.5]))
