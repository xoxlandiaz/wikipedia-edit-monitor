import numpy as np
import pandas as pd
import pytest

from analysis import clustering as cl
from analysis import editor_days, evaluation, q1, split


def blobs(n=300, seed=0):
    rng = np.random.default_rng(seed)
    centers = np.array([[0, 0, 0], [8, 0, 0], [0, 8, 8]])
    truth = rng.integers(0, 3, n)
    return centers[truth] + rng.normal(0, 0.5, (n, 3)), truth


def test_editor_day_features(builder):
    t = split.TRAIN.start + 1000
    builder.editor("a")
    builder.editor("robot", groups_bot=1)
    builder.edit(1, t, page=1, len_old=100, len_new=110, minor=1)
    builder.edit(2, t + 600, page=1, len_old=110, len_new=80, comment_empty=1)
    builder.edit(3, t + 700, page=2, len_old=None, len_new=500, edit_type="new", old_rev_id=None)
    builder.edit(4, t + 86400, page=3)                       # next day: another editor-day
    builder.edit(5, t, editor_id="robot", page=4)            # bot group: not a human editor-day
    builder.edit(6, t + 5, page=5, bot_flag=1)               # bot flag: not counted
    days = editor_days.editor_days(editor_days.load_edits(builder.open(), "enwiki", "train"))
    assert list(days["edits"]) == [3, 1]
    d = days.iloc[0]
    assert d["page_spread"] == pytest.approx(2 / 3)
    assert d["log_size"] == pytest.approx(np.log1p(30))      # median of 10, 30, 500
    assert (d["removal_share"], d["new_share"], d["minor_share"], d["empty_share"]) == pytest.approx(
        (1 / 3,) * 4)
    assert not {"category", "bot_flag", "state"} & set(editor_days.FEATURES)


@pytest.mark.parametrize("setting", [("kmeans", 3, None), ("ward", 3, None), ("gmm", 3, "diag")])
def test_methods_recover_and_assign_unseen_points(setting):
    from sklearn.metrics import adjusted_rand_score
    x, _ = blobs(seed=1)
    model = cl.fit_many(x, [setting], 0)[setting]
    unseen, truth = blobs(seed=2)
    assert adjusted_rand_score(truth, model.assign(unseen)) == 1
    # assignment of a point does not depend on the other points
    assert model.assign(unseen[:1])[0] == model.assign(unseen)[0]


def test_ward_uses_nearest_centroid_of_the_fitted_clusters():
    z = np.array([[0.0], [0.2], [10.0], [10.4], [30.0], [30.2]])
    m = cl.fit_ward(z, [3])[3]
    assert sorted(m.centers.ravel()) == pytest.approx([0.1, 10.2, 30.1])
    order = [int(np.argmin(abs(m.centers.ravel() - v))) for v in (4.0, 6.0, 29.0)]
    assert list(m.assign(np.array([[4.0], [6.0], [29.0]]))) == order


def test_bootstrap_ari_is_high_for_clear_clusters_and_low_for_noise():
    x, _ = blobs(400)
    codes = np.arange(400) // 2
    s = ("kmeans", 3, None)
    reference, _ = blobs(200, seed=5)
    assert cl.bootstrap_ari(x, codes, reference, [s], n_models=4, jobs=1)[s][0] == 1
    noise = np.random.default_rng(0).normal(size=(400, 6))
    s = ("kmeans", 8, None)
    assert cl.bootstrap_ari(noise, codes, noise[:200], [s], n_models=4, jobs=1)[s][0] < 0.7


def test_resampling_keeps_whole_editors():
    codes = np.array([0, 1, 0, 2, 1, 0])
    rows = cl.resample_editors(codes, np.random.default_rng(3))
    drawn = pd.Series(codes[rows]).value_counts()
    sizes = pd.Series(codes).value_counts()
    assert all(drawn[e] % sizes[e] == 0 for e in drawn.index)


def test_choice_rule():
    def row(method, k, ari, sil):
        return dict(method=method, k=k, covariance=None, ari=ari, silhouette=sil)
    table = [row("kmeans", 3, .9, .3), row("kmeans", 4, .8, .5), row("kmeans", 5, .4, .9),
             row("ward", 3, .5, .2), row("ward", 4, .6, .1), row("gmm", 3, .7, .1), row("gmm", 4, .7, .1)]
    chosen = cl.choose(table)
    assert chosen["kmeans"]["k"] == 4      # best silhouette among the stable ones, not overall
    assert chosen["ward"]["k"] == 4        # none is stable: the most stable one
    assert chosen["gmm"]["k"] == 3         # tie: fewer clusters


def test_eta_squared_matches_the_definition():
    rng = np.random.default_rng(0)
    g, y = rng.integers(0, 4, 500), rng.integers(0, 2, 500).astype(float)
    between = sum((g == k).sum() * (y[g == k].mean() - y.mean()) ** 2 for k in range(4))
    assert evaluation.eta_squared(g, y) == pytest.approx(between / ((y - y.mean()) ** 2).sum())
    assert evaluation.eta_squared(y.astype(int), y) == pytest.approx(1)
    assert evaluation.eta_squared(np.zeros(500, int), y) == pytest.approx(0)


def test_bootstrap_is_paired_and_clustered_by_editor():
    rng = np.random.default_rng(1)
    g, y = rng.integers(0, 3, 600), rng.integers(0, 2, 600).astype(float)
    draws = evaluation.bootstrap_eta({"a": g, "same": g.copy()}, y, np.arange(600) // 3, draws=50)
    assert np.array_equal(draws["a"], draws["same"])
    # one value per editor: duplicating every edit of an editor must not narrow the interval
    wide = evaluation.bootstrap_eta({"a": g}, y, np.arange(600), draws=200)["a"].std()
    repeat = evaluation.bootstrap_eta({"a": np.repeat(g, 5)}, np.repeat(y, 5), np.repeat(np.arange(600), 5),
                                      draws=200)["a"].std()
    assert repeat == pytest.approx(wide) and wide > 0


def test_unknown_labels_are_excluded_and_counted_in_the_sensitivity_run():
    frame = pd.DataFrame({"editor_id": list("aabbcc"), "g_baseline": [0, 0, 1, 1, 0, 1],
                          "state": ["tag_observed", "unknown", "tag_not_observed", "tag_not_observed",
                                    "tag_observed", "unknown"]})
    main = q1.evaluate(frame, ["baseline"])
    sens = q1.evaluate(frame, ["baseline"], unknown_as_not_observed=True)
    assert (main["edits"], sens["edits"], main["tagged"], sens["tagged"]) == (4, 6, 2, 2)
    assert main["unknown_share"] == pytest.approx(1 / 3)
    assert main["groups"]["baseline"]["eta2"] == pytest.approx(1)
    assert not main["groups"]["baseline"]["beats_baseline"]


def test_choice_of_settings_never_reads_labels(monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("labels read while choosing settings")
    monkeypatch.setattr(q1.labels, "read_labels", forbidden)
    real = cl.bootstrap_ari
    monkeypatch.setattr(cl, "bootstrap_ari", lambda *a, **k: real(*a, **{**k, "n_models": 2, "jobs": 1}))
    monkeypatch.setattr(cl, "settings", lambda: [("kmeans", 3, None), ("ward", 3, None),
                                                 ("gmm", 3, "diag")])
    rng = np.random.default_rng(0)
    days = pd.DataFrame(rng.normal(size=(120, len(q1.X))), columns=q1.X).assign(
        editor_id=[f"e{i // 2}" for i in range(120)])
    table, chosen, models = q1.select("enwiki", days, days, jobs=1, report=lambda _: None)
    assert set(chosen) == set(models) == {"kmeans", "ward", "gmm"} and len(table) == 3


def test_bootstrap_interval_matches_an_explicit_resample_of_editors():
    """One draw, recomputed by physically repeating the rows of the drawn editors."""
    rng = np.random.default_rng(4)
    codes = rng.integers(0, 40, 300)
    codes = np.unique(codes, return_inverse=True)[1]
    g, y = rng.integers(0, 3, 300), rng.integers(0, 2, 300).astype(float)
    draw = evaluation.bootstrap_eta({"a": g}, y, codes, draws=1, seed=9)["a"][0]
    n = codes.max() + 1
    rows = np.concatenate([np.flatnonzero(codes == e) for e in np.random.default_rng(9).integers(0, n, n)])
    assert draw == pytest.approx(evaluation.eta_squared(g[rows], y[rows]))


def test_bootstrap_models_are_fitted_on_resampled_editors(monkeypatch):
    seen = []
    monkeypatch.setattr(cl, "fit_many", lambda x, *a: seen.append(x[:, 0].copy()) or {})
    x, codes = np.arange(60.0)[:, None], np.arange(60) // 3
    for seed in (1, 2):
        cl._bootstrap_assignments(x, codes, x, [], seed, None)
    assert not np.array_equal(seen[0], seen[1])
    for rows in seen:
        assert len(set(rows)) < 60                              # drawn with replacement
        assert (np.bincount((rows // 3).astype(int)) % 3 == 0).all()      # whole editors


def test_russian_ward_is_fitted_in_full_and_english_on_the_fixed_subsample(monkeypatch):
    assert cl.WARD_SAMPLE == {"enwiki": 10_000}
    sizes = []
    monkeypatch.setattr(cl, "fit_ward", lambda z, ks: sizes.append(len(z)) or {})
    x = np.random.default_rng(0).normal(size=(50, 2))
    for sample in (None, 20):
        cl.fit_many(x, [("ward", 3, None)], 0, sample)
    assert sizes == [50, 20]
