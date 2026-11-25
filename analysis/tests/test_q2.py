"""Q2 parts: design matrix, detectors, rankings."""
import math

import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.neighbors import LocalOutlierFactor

from analysis import build, config, detectors, features, lagged, q2, q2_design, ranking, split

DAY = 86400


def frame(n=200, seed=0, **over):
    rng = np.random.default_rng(seed)
    out = pd.DataFrame({
        "rev_id": np.arange(1, n + 1), "event_ts": split.VALIDATION.start + np.sort(rng.random(n)) * 4 * DAY,
        "size_delta": rng.integers(-500, 500, n), "size_rel": rng.uniform(-1, 1, n), "is_new": rng.integers(0, 2, n),
        "is_minor": rng.integers(0, 2, n), "empty_comment": rng.integers(0, 2, n), "hour_utc": rng.uniform(0, 24, n),
        "editor_category": rng.choice(["permanent", "temporary", "pending", "unknown"], n),
        "edits_24h": rng.integers(0, 50, n), "edits_7d": rng.integers(0, 300, n), "pages_7d": rng.integers(0, 90, n),
        "prev_cluster": rng.choice(["0", "1", "no_history"], n), "prior_tag_share": rng.uniform(0, 1, n),
        "win_1": rng.integers(0, 900, n).astype(float), "win_2": 5.0, "win_3": rng.integers(0, 900, n).astype(float),
        "win_4": rng.integers(0, 900, n).astype(float), "win_dev": rng.normal(size=n)})
    return out.assign(**over)


# --- design matrix ----------------------------------------------------------------------------

def test_design_values():
    train = frame()
    one = train.iloc[[0]].assign(size_delta=-99, size_rel=-0.5, hour_utc=6.0, edits_24h=3, edits_7d=7, pages_7d=1,
                                 prior_tag_share=np.nan, win_1=9.0, win_dev=0.25, is_new=1, is_minor=0,
                                 empty_comment=1, editor_category="unknown", prev_cluster="no_history")
    r = q2_design.raw(one).iloc[0]
    assert r["size_log"] == pytest.approx(-math.log(100)) and r["size_rel"] == -0.5
    assert (r["hour_sin"], r["hour_cos"]) == (pytest.approx(1), pytest.approx(0, abs=1e-12))
    assert r[["log_edits_24h", "log_edits_7d", "log_pages_7d", "log_win_1"]].tolist() == pytest.approx(
        [math.log(4), math.log(8), math.log(2), math.log(10)])
    assert (r["prior_tag_share"], r["win_dev"]) == (0, 0.25)
    d = q2_design.Design.fit(train, 2)
    z = dict(zip(d.names(), d.transform(one)[0], strict=True))
    assert len(d.names()) == 13 + 4 + 4 + 3
    assert [z[c] for c in q2_design.BINARY] == [1, 0, 1, 1]
    assert [z[f"category_{c}"] for c in q2_design.CATEGORIES] == [0, 0, 0, 1]
    assert [z[f"cluster_{c}"] for c in ("0", "1", "no_history")] == [0, 0, 1]
    x = q2_design.raw(train)["size_rel"]
    assert z["size_rel"] == pytest.approx((-0.5 - x.mean()) / x.std(ddof=0))


def test_numeric_columns_are_standardised_and_constants_do_not_fail():
    d = q2_design.Design.fit(frame(), 2)
    z = d.transform(frame())[:, :13]
    ok = [i for i, c in enumerate(q2_design.NUMERIC) if c != "log_win_2"]        # win_2 is constant
    assert np.allclose(z[:, ok].mean(0), 0) and np.allclose(z[:, ok].std(0), 1)
    assert np.allclose(z[:, q2_design.NUMERIC.index("log_win_2")], 0)


def test_missing_windows_take_the_training_median():
    train = frame(win_dev=np.r_[np.nan, np.arange(198.0), 10 ** 4])      # mean and median differ
    d = q2_design.Design.fit(train, 2)
    z = d.transform(train)[:, q2_design.NUMERIC.index("win_dev")]
    x = np.r_[99.0, np.arange(198.0), 10 ** 4]
    assert z[0] == pytest.approx((99 - x.mean()) / x.std())


def test_a_row_does_not_depend_on_the_other_rows_of_its_frame():
    d, new = q2_design.Design.fit(frame(), 2), frame(50, seed=5, win_dev=np.nan)
    assert np.allclose(d.transform(new)[[7]], d.transform(new.iloc[[7]]))


def test_unknown_cluster_value_is_refused_and_the_cluster_can_be_left_out():
    d = q2_design.Design.fit(frame(), 2)
    with pytest.raises(ValueError, match="prev_cluster"):
        d.transform(frame(prev_cluster="2"))
    with pytest.raises(ValueError, match="prev_cluster"):
        d.transform(frame(prev_cluster=None))
    without = q2_design.Design.fit(frame(), 2, use_cluster=False)
    assert without.transform(frame()).shape[1] == len(without.names()) == 21


def test_only_declared_features_enter_and_no_outcome():
    train = frame()
    noise = train.assign(win_late=9, prior_labelled=3, receipt_lag_s=4.0, history_7d_complete=0, prev_cluster_age=5)
    d = q2_design.Design.fit(train, 2)
    assert np.array_equal(d.transform(train), d.transform(noise))
    source = {"size_delta", "hour_utc", "edits_24h", "edits_7d", "pages_7d", "editor_category", "prev_cluster"}
    assert source | {"size_rel", "is_new", "is_minor", "empty_comment", "prior_tag_share", "win_dev", "win_1",
                     "win_2", "win_3", "win_4"} == set(features.FEATURES)


def test_load_is_bound_to_wiki_and_part(builder, tmp_path):
    for wiki in config.WIKIS:
        builder.editor("a", wiki=wiki)
    for i, (wiki, at) in enumerate([("enwiki", split.TRAIN.start + 5), ("enwiki", split.VALIDATION.start + 9),
                                    ("enwiki", split.VALIDATION.start + 7), ("ruwiki", split.VALIDATION.start + 5),
                                    ("enwiki", split.TEST.start + 5)]):
        builder.edit(i + 1, at, wiki=wiki, page=i + 1)
    path = build.build(builder.open(), tmp_path / "f.sqlite", ("train", "validation", "test"), None,
                       report=lambda _: None)
    got = q2_design.load(path, "enwiki", "validation")
    assert got["rev_id"].tolist() == [3, 2] and got["win_dev"].dtype == float


# --- detectors --------------------------------------------------------------------------------

def test_baseline_counts_its_signs():
    calm = dict(editor_category="permanent", edits_7d=11, size_rel=-0.1, empty_comment=0, prior_tag_share=0.05)
    rule = detectors.Threshold(max_edits_7d=10, min_removed=0.2, min_tag_share=0.1)

    def score(**over):
        return rule.score(frame(1, **(calm | over)))[0]
    assert score() == 0
    for over in (dict(editor_category="temporary"), dict(editor_category="pending"), dict(edits_7d=10),
                 dict(size_rel=-0.2), dict(empty_comment=1), dict(prior_tag_share=0.1)):
        assert score(**over) == 1
    assert score(prior_tag_share=np.nan) == 0 and score(size_rel=0.9) == 0
    assert score(editor_category="temporary", edits_7d=0, size_rel=-1, empty_comment=1, prior_tag_share=1) == 5


def test_detectors_match_scikit_learn_with_high_scores_for_anomalies():
    train, new = frame(400), frame(60, seed=3)
    extreme = {c: 10.0 ** 6 for c in ("size_delta", "edits_24h", "edits_7d", "pages_7d", "win_1", "win_2", "win_3",
                                      "win_4", "win_dev")}
    new = new.astype({c: float for c in extreme})
    new.loc[0, list(extreme)] = list(extreme.values())
    z = q2_design.Design.fit(train, 2)
    x, y = z.transform(train), z.transform(new)
    got = detectors.fit("iforest", dict(max_samples=64, max_features=0.5), train, "ruwiki", 2).score(new)
    ref = IsolationForest(n_estimators=300, max_samples=64, max_features=0.5, random_state=detectors.SEED).fit(x)
    assert np.allclose(got, -ref.score_samples(y))        # uniform toy data: edges are not outliers for a forest
    got = detectors.fit("lof", dict(n_neighbors=15), train, "ruwiki", 2).score(new)
    ref = LocalOutlierFactor(15, novelty=True).fit(x)
    assert np.allclose(got, -ref.score_samples(y)) and got.argmax() == 0


def test_the_cluster_can_be_left_out_of_a_detector():
    for method, params in (("iforest", dict(max_samples=64, max_features=1.0)), ("lof", dict(n_neighbors=5))):
        assert "cluster_0" not in detectors.fit(method, params, frame(), "ruwiki", 2, use_cluster=False).design.names()
        assert "cluster_0" in detectors.fit(method, params, frame(), "ruwiki", 2).design.names()


def test_forest_seed_matters():
    p = dict(max_samples=64, max_features=1.0)
    a, b = (detectors.fit("iforest", p, frame(), "ruwiki", 2, seed=s).score(frame()) for s in (1, 2))
    assert not np.array_equal(a, b)


def test_pending_is_its_own_category():
    d = q2_design.Design.fit(frame(), 2)
    z = dict(zip(d.names(), d.transform(frame(1, editor_category="pending"))[0], strict=True))
    assert (z["category_pending"], z["category_permanent"], z["category_other"]) == (1, 0, 0)


def test_lof_uses_a_fixed_english_subsample_and_all_russian_rows(monkeypatch):
    monkeypatch.setattr(detectors, "LOF_SAMPLE", {"enwiki": 50})
    train, p = frame(300), dict(n_neighbors=5)
    en, en2 = (detectors.fit("lof", p, train, "enwiki", 2) for _ in range(2))
    ru = detectors.fit("lof", p, train, "ruwiki", 2)
    assert (en.model.n_samples_fit_, ru.model.n_samples_fit_) == (50, 300)
    assert np.array_equal(en.score(train), en2.score(train))
    other = detectors.fit("lof", p, train, "enwiki", 2, seed=1)
    assert not np.array_equal(en.score(train), other.score(train))
    assert np.allclose(en.design.mean, ru.design.mean)      # scaling uses all training rows
    assert detectors.fit("iforest", dict(max_samples=10 ** 6, max_features=1.0), train, "enwiki", 2).model.max_samples_ == 300


def test_grids_are_the_documented_ones():
    assert detectors.GRID == {
        "baseline": [dict(max_edits_7d=a, min_removed=r, min_tag_share=c)
                     for a in (0, 2, 10) for r in (0.05, 0.2, 0.5) for c in (0.02, 0.1, 0.3)],
        "iforest": [dict(max_samples=s, max_features=f) for s in (256, 1024, 4096) for f in (0.5, 1.0)],
        "lof": [dict(n_neighbors=n) for n in (20, 50, 100)]}
    assert (detectors.SEED, ranking.TIE_SEED, detectors.IF_TREES) == (20261126, 20261127, 300)
    assert q2.ROBUST_SEEDS == (20261126, 20261127, 20261128, 20261129, 20261130)
    assert detectors.LOF_SAMPLE == {"enwiki": 20_000}
    assert (ranking.MAX_BUDGET, ranking.BUDGET_SHARE) == (100, 0.05)


# --- rankings ---------------------------------------------------------------------------------

@pytest.mark.parametrize("n, k", [(1, 1), (20, 1), (21, 2), (1981, 100), (1980, 99), (90000, 100)])
def test_budget(n, k):
    assert ranking.budget(n) == k


def ranked_example():
    """One day of 60 edits (k = 3): scores 9, 8, 8, 8, 1, 1, ..."""
    rev = np.arange(101, 161)
    return rev, ranking.rank("enwiki", rev, np.full(60, 10.0 * DAY), np.r_[9.0, 8, 8, 8, np.ones(56)])


def states(rev, **special):
    s = pd.Series("tag_not_observed", index=rev)
    for k, v in special.items():
        s[int(k[1:])] = v
    return s


def test_rank_orders_by_score_then_by_the_fixed_key():
    rev, r = ranked_example()
    key = dict(zip(rev.tolist(), ranking.tie_key("enwiki", rev)))
    assert r["rev_id"].tolist() == [101] + sorted([102, 103, 104], key=key.get) + sorted(range(105, 161), key=key.get)
    assert r["rank"].tolist() == list(range(1, 61)) and set(r["k"]) == {3}
    shuffled = np.random.default_rng(0).permutation(60)
    again = ranking.rank("enwiki", rev[shuffled], np.full(60, 10.0 * DAY), np.r_[9.0, 8, 8, 8, np.ones(56)][shuffled])
    pd.testing.assert_frame_equal(r, again)
    assert not np.array_equal(ranking.tie_key("enwiki", rev), ranking.tie_key("ruwiki", rev))


def test_days_are_ranked_separately_by_event_day():
    r = ranking.rank("enwiki", [1, 2, 3], [DAY - 1.0, DAY * 1.0, DAY + 5.0], [1.0, 5.0, 7.0])
    assert r[["rev_id", "day", "rank"]].values.tolist() == [[1, 0, 1], [3, 1, 1], [2, 1, 2]]


def test_scores_must_be_finite():
    with pytest.raises(ValueError, match="finite"):
        ranking.rank("enwiki", [1, 2], [0.0, 0.0], [1.0, np.nan])


def test_unknown_keeps_its_place_and_is_not_replaced():
    rev, r = ranked_example()
    top = r["rev_id"].tolist()[:4]
    s = states(rev, **{f"r{top[0]}": "tag_observed", f"r{top[1]}": "unknown", f"r{top[3]}": "tag_observed"})
    d = ranking.daily(r, s).iloc[0]
    # top 3: tagged, unknown, not observed; the fourth (tagged) does not move up
    assert (d["k"], d["tagged"], d["unknown"], d["eligible"]) == (3, 1, 1, 60)
    assert (d["precision"], d["low"], d["high"], d["coverage"]) == pytest.approx((1 / 2, 1 / 3, 2 / 3, 2 / 3))
    assert d["base_rate"] == pytest.approx(2 / 59) and d["tied_at_limit"] == 3


def test_tie_averaged_precision_is_the_mean_over_orders():
    rev, r = ranked_example()
    s = states(rev, r101="tag_observed", r102="tag_observed")
    # 101 is sure; two of 102, 103, 104 enter: expected tagged 1 + 2/3, all definite
    assert ranking.daily(r, s).iloc[0]["tie_averaged"] == pytest.approx((1 + 2 / 3) / 3)
    s = states(rev, r101="tag_observed", r102="tag_observed", r103="unknown")
    assert ranking.daily(r, s).iloc[0]["tie_averaged"] == pytest.approx((1 + 2 / 3) / (1 + 4 / 3))


def test_a_day_without_definite_outcomes_in_the_top_is_visible():
    rev, r = ranked_example()
    d = ranking.daily(r, pd.Series("unknown", index=rev)).iloc[0]
    assert math.isnan(d["precision"]) and math.isnan(d["base_rate"]) and d["coverage"] == 0


def test_every_scored_edit_needs_a_label_row():
    rev, r = ranked_example()
    with pytest.raises(ValueError, match="label row"):
        ranking.daily(r, states(rev[:-1]))


def test_pr_auc_uses_definite_outcomes_only():
    rev, r = ranked_example()
    s = states(rev, r101="unknown", r102="tag_observed", r150="tag_observed")
    y = (s == "tag_observed").reindex(r["rev_id"]).to_numpy()
    keep = (s != "unknown").reindex(r["rev_id"]).to_numpy()
    assert ranking.pr_auc(r, s) == pytest.approx(average_precision_score(y[keep], r["score"][keep]))
    assert ranking.pr_auc(r, s, True) == pytest.approx(average_precision_score(y, r["score"]))
    assert ranking.pr_auc(r, s) != pytest.approx(ranking.pr_auc(r, s, True))


def test_block_interval_enumerates_all_day_resamples():
    v = np.array([0.1, 0.4, 0.2, 0.9])
    means = [v[[a, b, c, d]].mean() for a in range(4) for b in range(4) for c in range(4) for d in range(4)]
    assert ranking.block_interval(v) == pytest.approx(tuple(np.percentile(means, [2.5, 97.5])))
    with pytest.raises(ValueError, match="few days"):
        ranking.block_interval(np.zeros(9))


def test_comparison_is_paired_by_day():
    def days(p):
        return pd.DataFrame({"day": [1, 2, 3, 4], "precision": p})
    base = days([0.1, 0.5, 0.2, 0.6])
    better = ranking.compare(days([0.2, 0.6, 0.3, 0.7]), base)      # +0.1 every day, less than the day spread
    assert better["diff"] == pytest.approx(0.1) and better["diff_ci"] == pytest.approx((0.1, 0.1))
    assert better["beats_baseline"] and better["mean"] == pytest.approx(0.45)
    assert not ranking.compare(days([0.9, 0.4, 0.1, 0.5]), base)["beats_baseline"]
    assert not ranking.compare(base, base)["beats_baseline"]
    with pytest.raises(ValueError, match="same days"):
        ranking.compare(days([0, 0, 0, 0]).assign(day=[1, 2, 3, 5]), base)


def test_comparison_interval_belongs_to_the_method():
    days = pd.DataFrame({"day": [1, 2, 3, 4], "precision": [0.2, 0.3, 0.9, 0.4]})
    base = days.assign(precision=[0.0, 0.1, 0.0, 0.1])
    assert ranking.compare(days, base)["ci"] == pytest.approx(ranking.block_interval(days["precision"]))


def test_unknown_reasons_are_those_of_the_top():
    rev, r = ranked_example()
    top = r["rev_id"].tolist()
    s = states(rev, **{f"r{top[i]}": "unknown" for i in (0, 1, 30)})
    reason = pd.Series("request_failed", index=rev)
    reason[top[0]] = "revision_not_found"
    d = ranking.daily(r, s, reason).iloc[0]
    assert d["unknown_reasons"] == {"revision_not_found": 1, "request_failed": 1}
    assert ranking.daily(r, s).iloc[0]["unknown_reasons"] == {}
    reason[top[1]] = None                                       # the reasons always add up to the unknown edits
    assert ranking.daily(r, s, reason).iloc[0]["unknown_reasons"] == {"revision_not_found": 1, "not recorded": 1}


def test_precision_curve_is_the_daily_mean_of_definite_precision():
    rev = np.arange(1, 241)
    ts = np.repeat([5.0, DAY + 5.0], 120)
    r = ranking.rank("enwiki", rev, ts, np.r_[np.arange(120)[::-1], np.arange(120)[::-1]].astype(float))
    s = states(rev, r1="tag_observed", r121="unknown", r122="tag_observed", r3="unknown", r123="tag_observed")
    c = ranking.precision_curve(r, s)
    assert len(c) == 100
    # day 1: tagged, not, unknown; day 2: unknown, tagged, tagged
    assert c[:3] == pytest.approx([1.0, (0.5 + 1) / 2, (0.5 + 1) / 2])


def test_pr_curve_points_lie_on_the_full_curve():
    rng = np.random.default_rng(0)
    rev, score = np.arange(1, 2001), rng.random(2000)
    r = ranking.rank("enwiki", rev, np.full(2000, 5.0), score)
    s = pd.Series(np.where(rng.random(2000) < score / 3, "tag_observed", "tag_not_observed"), index=rev)
    s[5] = "unknown"
    got = ranking.pr_curve(r, s)
    keep = s[r["rev_id"]] != "unknown"
    p, q, _ = precision_recall_curve((s[r["rev_id"]] == "tag_observed").to_numpy()[keep], r["score"].to_numpy()[keep])
    full = {(round(a, 12), round(b, 12)) for a, b in zip(q, p)}
    assert {(round(a, 12), round(b, 12)) for a, b in zip(got["recall"], got["precision"])} <= full
    assert got["recall"][-1] < 0.02
    assert 150 < len(got["recall"]) <= 200 and got["recall"][0] == 1 and got["recall"] == sorted(got["recall"], reverse=True)


def test_unknown_bounds_favour_one_side_entirely():
    a = pd.DataFrame({"low": [0.1, 0.2], "high": [0.3, 0.6]})
    b = pd.DataFrame({"low": [0.2, 0.3], "high": [0.4, 0.5]})
    out = ranking.bounds(a, b)
    assert out["worst_for_method"]["diff"] == pytest.approx(-0.3) and out["best_for_method"]["diff"] == pytest.approx(0.2)
    assert out["best_for_method"]["diff_ci"] == pytest.approx(ranking.block_interval([0.1, 0.3]))
    names = {"low": "tie_low", "high": "tie_high"}
    assert ranking.bounds(a.rename(columns=names), b.rename(columns=names), "tie_low", "tie_high") == out


@pytest.mark.parametrize("precision, averaged, worst, best, expected", [
    ((.1, .2), (.1, .2), (.05, .1), (.2, .3), ("above", True)),
    ((.1, .2), (.1, .2), (-.05, .1), (.2, .3), ("above", False)),
    ((.1, .2), (-.1, .2), (.05, .1), (.2, .3), ("no difference shown", False)),
    ((-.1, .2), (.1, .2), (.05, .1), (.2, .3), ("no difference shown", False)),
    ((-.2, -.1), (-.2, -.1), (-.5, -.4), (-.3, -.1), ("below", True)),
    ((-.2, -.1), (-.2, -.1), (-.5, -.4), (-.3, .1), ("below", False)),
    ((-.2, -.1), (-.2, .1), (-.5, -.4), (-.3, -.1), ("no difference shown", False)),
    ((0, .1), (0, .1), (0, .1), (0, .1), ("no difference shown", False)),
])
def test_verdict_rule(precision, averaged, worst, best, expected):
    these = {"worst_for_method": {"diff_ci": worst}, "best_for_method": {"diff_ci": best}}
    got = ranking.verdict({"diff_ci": precision}, {"diff_ci": averaged}, these, these)
    assert (got["verdict"], got["robust_to_unknown"]) == expected
    crossing = {"worst_for_method": {"diff_ci": (-1, 1)}, "best_for_method": {"diff_ci": (-1, 1)}}
    for pair in ((these, crossing), (crossing, these)):         # robust only if both orders of equal scores are
        got = ranking.verdict({"diff_ci": precision}, {"diff_ci": averaged}, *pair)
        assert (got["verdict"], got["robust_to_unknown"]) == (expected[0], False)


def test_tie_averaged_bounds_are_the_means_over_orders():
    rev, r = ranked_example()                   # place 1 is sure, places 2-3 are two of three tied edits
    s = states(rev, r101="tag_observed", r102="unknown", r103="tag_observed")
    d = ranking.daily(r, s).iloc[0]
    assert d["tie_low"] == pytest.approx((1 + 2 / 3) / 3)
    assert d["tie_high"] == pytest.approx((1 + 2 / 3 + 2 / 3) / 3)
    untied = ranking.rank("enwiki", rev, np.full(60, 10.0 * DAY), np.arange(60.0))
    u = ranking.daily(untied, states(rev, r160="unknown", r159="tag_observed")).iloc[0]
    assert (u["tie_low"], u["tie_high"]) == pytest.approx((1 / 3, 2 / 3))
    assert (u["low"], u["high"]) == pytest.approx((1 / 3, 2 / 3))


def test_no_history_is_a_cluster_level():
    assert q2_design.Design.fit(frame(), 2).clusters == ("0", "1", lagged.NO_HISTORY)
