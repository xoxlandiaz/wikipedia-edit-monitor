"""Q3 on synthetic edits with known answers."""
import json

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
from scipy import stats
from statsmodels.genmod.cov_struct import Independence
from statsmodels.genmod.generalized_estimating_equations import GEE

from analysis import q3, split

DAY = 86400


def raw(n=3000, editors=300, seed=0):
    """Temporary accounts, missing summaries and removals raise the odds of the tag; minor edits do not matter."""
    rng = np.random.default_rng(seed)
    who = rng.integers(0, editors, n)
    temporary = who % 4 == 0
    empty, minor, new = rng.random(n) < 0.3, rng.random(n) < 0.3, rng.random(n) < 0.1
    old = rng.integers(500, 9000, n)
    size = np.exp(rng.uniform(0, 6, n)).astype(int) * (rng.random(n) < 0.7)
    delta = np.where(rng.random(n) < 0.4, -size, size)
    logit = -3 + 1.5 * temporary + 0.8 * empty + 0.4 * np.log1p(np.maximum(-delta, 0)) + rng.normal(0, 0.8, editors)[who]
    tagged = rng.random(n) < 1 / (1 + np.exp(-logit))
    state = np.where(rng.random(n) < 0.02, "unknown", np.where(tagged, "tag_observed", "tag_not_observed"))
    return pd.DataFrame({
        "rev_id": np.arange(n), "editor_id": [f"e{i}" for i in who], "page_key": rng.integers(0, 400, n),
        "event_ts": split.TRAIN.start + rng.random(n) * 27 * DAY, "new": new.astype(int), "minor": minor.astype(int),
        "empty": empty.astype(int), "len_old": old, "len_new": old + delta, "no_length": 0,
        "category": np.where(temporary, "temporary", "permanent"), "state": state})


@pytest.fixture(scope="module")
def frame():
    return q3.prepare(raw())


def test_period_is_the_27_complete_days():
    assert (q3.START, q3.END) == (split.TRAIN.start, split.TEST.end) and (q3.END - q3.START) / DAY == 27


def test_load_reads_human_edits_of_the_period_with_every_outcome(builder):
    b = builder
    b.editor("a"), b.editor("bot", groups_bot=1), b.editor("late_bot", groups_bot=1, resolved_at=q3.END), b.editor("x", "unknown")
    b.editor("r", wiki="ruwiki")
    at = q3.START + 10
    b.edit(1, at, event=q3.START), b.edit(2, at, bot_flag=1), b.edit(3, at, editor_id="bot"), b.edit(4, at, editor_id="late_bot")
    b.edit(5, at, event=q3.START - 1), b.edit(6, at + 5, event=q3.END - 1, editor_id="x", len_old=None, len_new=None, edit_type="new")
    b.edit(7, at, event=q3.END), b.edit(8, at, wiki="ruwiki", editor_id="r")
    for r in (1, 2, 3, 4, 5, 7):
        b.label(r, at + 180000, "tag_not_observed")
    b.label(6, at + 180000, "unknown", "revision_not_found"), b.label(8, at + 180000, wiki="ruwiki")
    f = q3.load(b.open(), "enwiki")
    assert f["rev_id"].tolist() == [1, 6] and f["category"].tolist() == ["permanent", "other"]
    assert f["no_length"].tolist() == [0, 1] and f["size_delta"].tolist() == [50, 0] and f["new"].tolist() == [0, 1]
    assert q3.definite(f)["rev_id"].tolist() == [1]


def test_load_refuses_an_edit_without_a_label_row(builder):
    builder.editor("a"), builder.edit(1, q3.START + 10)
    with pytest.raises(ValueError, match="label row"):
        q3.load(builder.open(), "enwiki")


def test_sizes_hour_and_category():
    f = q3.prepare(raw(6).assign(len_old=[100, 100, 0, 0, 10, 10], len_new=[50, 150, 40, 0, 10, 0],
                                 event_ts=split.TRAIN.start + 6 * 3600.0, category=["ip", "pending", "unknown", "permanent", "temporary", "ip"]))
    assert f["size_delta"].tolist() == [-50, 50, 40, 0, 0, -10] and f["abs_size"].tolist() == [50, 50, 40, 0, 0, 10]
    assert f["size_rel"].tolist() == pytest.approx([-0.5, 1 / 3, 1, 0, 0, -1])
    assert f["log_removed"].tolist() == pytest.approx([np.log(51), 0, 0, 0, 0, np.log(11)])
    assert f["log_added"].tolist() == pytest.approx([0, np.log(51), np.log(41), 0, 0, 0])
    assert f["category"].tolist() == ["other", "other", "other", "permanent", "temporary", "other"]
    assert f["hour"].unique().tolist() == [6] and f["hour_sin"].iloc[0] == pytest.approx(1)
    assert f["hour_cos"].iloc[0] == pytest.approx(0, abs=1e-9)


def test_each_editor_is_counted_once():
    f = q3.prepare(raw(5).assign(editor_id=["a", "a", "a", "b", "b"], len_old=0, len_new=[1, 2, 30, 4, 6],
                                 empty=[1, 1, 0, 1, 0], minor=[0, 0, 1, 0, 0], new=0, category="permanent",
                                 state=["tag_not_observed", "tag_observed", "tag_not_observed"] + ["tag_not_observed"] * 2))
    p = q3.editors(f)
    assert len(p) == 2 and p["tagged"].tolist() == [1, 0] and p["edits"].tolist() == [3, 2]
    assert p["abs_size"].tolist() == [2, 5] and p["empty"].tolist() == [1, 1] and p["minor"].tolist() == [0, 0]


def test_working_independence_gee_is_what_statsmodels_gives(frame):
    f = q3.definite(frame)
    columns = ["temporary", "empty", "minor", "new", "log_removed", "log_added", "hour_sin", "hour_cos"]
    ours = q3.fit(f, columns)
    gee = GEE(f["tagged"].to_numpy(), sm.add_constant(f[columns].astype(float)), groups=f["editor"].to_numpy(),
              family=sm.families.Binomial(), cov_struct=Independence()).fit(cov_type="robust")
    assert ours.params.to_numpy() == pytest.approx(gee.params.to_numpy(), rel=1e-5)
    assert ours.bse.to_numpy() == pytest.approx(gee.bse.to_numpy(), rel=1e-4)
    assert (ours.bse.to_numpy() != pytest.approx(sm.GLM(f["tagged"], sm.add_constant(f[columns].astype(float)),
            family=sm.families.Binomial()).fit().bse.to_numpy(), rel=0.01))     # clustering matters here


def test_wald_test_of_one_coefficient_is_its_z_test(frame):
    r = q3.fit(q3.definite(frame), ["temporary", "empty"])
    w, df, p = q3.wald(r, ("empty",))
    assert (df, w, p) == (1, pytest.approx(r.tvalues["empty"] ** 2), pytest.approx(r.pvalues["empty"]))
    assert q3.wald(r, ("temporary", "empty"))[1] == 2


def test_edit_level_finds_the_planted_effects_and_not_the_others(frame):
    e = q3.edit_level(q3.definite(frame))
    assert e["converged"] and e["left_out"] == []
    by = {t["characteristic"]: t for t in e["tests"]}
    assert set(by) == set(q3.TERMS)
    assert by["category"]["odds"]["temporary"]["or"] > 2.5 and by["empty"]["odds"]["empty"]["or"] > 1.5
    assert by["log_removed"]["odds"]["log_removed"]["ci"][0] > 1 and by["hour"]["df"] == 2
    lo, hi = by["minor"]["odds"]["minor"]["ci"]
    assert lo < 1 < hi and by["minor"]["p_holm"] > 0.05
    assert by["category"]["odds"].keys() == {"temporary"}           # nobody is `other` here
    assert by["empty"]["crude"]["empty"]["or"] > 1


def test_a_characteristic_that_does_not_vary_is_left_out_and_named(frame):
    f = q3.definite(frame).assign(minor=0)
    assert q3.edit_level(f, crude=False)["left_out"] == ["minor"]
    # separation: every new page is untagged, so its coefficient would run to minus infinity
    assert "new" not in q3.usable(f.assign(new=(f["tagged"] == 0).astype(int) * f["new"]))


def test_rank_tests_and_their_effects():
    yes = pd.DataFrame({"tagged": 1, "size_delta": [5, 6, 7.0], "abs_size": [5, 6, 7.0], "size_rel": [0.1, 0.2, 0.3],
                        "category": "temporary"})
    no = pd.DataFrame({"tagged": 0, "size_delta": [1, 2, 3, 4.0], "abs_size": [1, 2, 3, 8.0], "size_rel": [0.1, 0.2, 0.3, 0.4],
                       "category": "permanent"})
    people = pd.concat([yes, no] * 5, ignore_index=True)
    t = {x["characteristic"]: x for x in q3.editor_numeric(people)}
    assert t["size_delta"]["value"] == pytest.approx(1) and 0 < t["abs_size"]["value"] < 1
    h, _ = stats.kruskal(people.loc[people["category"] == "permanent", "abs_size"],
                         people.loc[people["category"] == "temporary", "abs_size"])
    k = t["abs_size by category"]
    assert (k["statistic"], k["value"]) == (pytest.approx(h), pytest.approx(h / (len(people) - 1)))
    assert "other" not in k["medians"] and all(x["p_holm"] >= x["p"] for x in t.values())


def test_tables_use_fisher_only_for_small_expected_counts():
    n = 200
    people = pd.DataFrame({"tagged": [1, 0] * (n // 2), "category": ["permanent"] * 150 + ["temporary"] * 50,
                           "empty": [1, 1, 0, 0] * (n // 4), "minor": [1] * 4 + [0] * (n - 4), "new": 0})
    t = {x["characteristic"]: x for x in q3.editor_categorical(people, draws=50)}
    assert set(t) == {"category", "empty", "minor"} and t["minor"]["test"] == "Fisher" and t["empty"]["test"] == "chi-square"
    assert t["minor"]["p"] == pytest.approx(stats.fisher_exact(t["minor"]["table"])[1])
    assert t["category"]["groups"] == ["permanent", "temporary"] and t["category"]["table"] == [[75, 75], [25, 25]]
    x2 = stats.chi2_contingency(t["empty"]["table"], correction=False)[0]
    assert t["empty"]["value"] == pytest.approx(np.sqrt(x2 / n))
    s = t["category"]["shares"]["temporary"]
    assert s["share"] == 0.5 and s["ci"][0] < 0.5 < s["ci"][1] and s["editors"] == 50
    assert set(t["category"]["differences"]) == {"temporary - permanent"}


def test_odds_ratio_is_group_with_the_property_against_the_one_without():
    people = pd.DataFrame({"tagged": [1] * 30 + [0] * 70 + [1] * 10 + [0] * 90, "category": "permanent",
                           "empty": [1] * 100 + [0] * 100, "minor": 0, "new": 0})
    t, = q3.editor_categorical(people, draws=20)
    assert t["odds_ratio"] == pytest.approx((30 / 70) / (10 / 90)) and t["differences"]["yes - no"]["value"] == pytest.approx(0.2)


def test_bootstrap_resamples_whole_editors():
    """An editor with many equal edits gives a far wider interval than the same edits by many editors."""
    tagged = np.r_[np.ones(100), np.zeros(100)]
    few = np.repeat(np.arange(20), 10)
    share, boot = q3.share_draws(np.zeros(200, int), np.ones(200), tagged, few, 20, draws=400)
    _, single = q3.share_draws(np.zeros(200, int), np.ones(200), tagged, np.arange(200), 200, draws=400)
    assert share[0] == 0.5 and boot.std() > 2 * single.std()
    again = q3.share_draws(np.zeros(200, int), np.ones(200), tagged, few, 20, draws=400)[1]
    assert (boot == again).all()


def test_hourly_shares(frame):
    f = q3.definite(frame)
    rows = q3.hourly(f, draws=50)
    assert [r["hour"] for r in rows] == list(range(24)) and sum(r["edits"] for r in rows) == len(f)
    h = f[f["hour"] == 5]
    assert rows[5]["share"] == pytest.approx(h["tagged"].mean()) and rows[5]["ci"][0] <= rows[5]["share"] <= rows[5]["ci"][1]


def test_holm_is_within_one_family():
    t = q3.holm([{"p": 0.01}, {"p": 0.04}, {"p": 0.03}])
    assert [x["p_holm"] for x in t] == pytest.approx([0.03, 0.06, 0.06])


def test_sensitivity_samples():
    f = q3.prepare(raw(1000))
    busiest = f["page_key"].value_counts()
    kept = q3.without_busiest_pages(f)
    n = int(np.ceil(0.01 * f["page_key"].nunique()))
    assert f["page_key"].nunique() - kept["page_key"].nunique() == n
    assert kept["page_key"].value_counts().max() <= busiest.iloc[n - 1]
    first = q3.first_edits(f)
    assert len(first) == f["editor"].nunique() and not first["editor"].duplicated().any()
    assert first.set_index("editor")["event_ts"].sort_index().equals(f.groupby("editor")["event_ts"].min())


def test_whole_analysis_and_its_report(frame):
    quiet = []
    r = q3.analyse(frame, draws=30, report=quiet.append)
    assert r["unknown"] == (frame["state"] == "unknown").sum() and r["main"]["edits"] == len(q3.definite(frame))
    s = r["sensitivity"]
    assert s["unknown_as_not_observed"]["edits"] == len(frame)
    assert s["first_edit_per_editor"]["edit_level"]["edits"] == r["main"]["editors"]
    assert set(r["assumptions"]["vif"]) == {"temporary", "empty", "minor", "new", "log_removed", "log_added", "hour_sin", "hour_cos"}
    assert max(r["assumptions"]["vif"].values()) < 3 and 0 < r["assumptions"]["share_of_edits_by_top_1pct_editors"] < 1
    assert sum(x["edits"] for x in r["assumptions"]["linearity"]["log_removed"]) == len(q3.definite(frame))
    text = q3.markdown({"wikis": {"enwiki": r}})
    json.dumps(r, default=float)
    assert "Associations, not causes" in text and "one edit per editor" in text and "between 48 and 54 hours" in text
    o = r["main"]["edit_level"]["tests"][0]["odds"]["temporary"]["or"]
    assert f"| temporary | {o:.3f}" in text and "lower bound of reverts" in " ".join(text.split())


def test_report_marks_joint_tests_and_names_what_was_not_estimated(frame):
    r = q3.analyse(frame, draws=20, report=lambda _: None)
    text = q3.markdown({"wikis": {"ruwiki": r}})
    assert r["main"]["edit_level"]["columns_left_out"] == ["other"] and "Not estimated" in text and ": other;" in text
    sine, cosine = (next(x for x in text.splitlines() if x.startswith(f"| hour_{n} ")) for n in ("sin", "cos"))
    assert "(jointly)" in sine and "(jointly)" not in cosine and cosine.split("|")[4].strip() == ""


def test_small_groups_of_a_category_are_also_tested_without_them():
    people = pd.DataFrame({"tagged": [1, 0] * 101, "category": ["permanent"] * 100 + ["temporary"] * 100 + ["other"] * 2,
                           "empty": [0, 1] * 101, "minor": 0, "new": 0})
    t = q3.editor_categorical(people, draws=20)[0]
    assert t["groups"] == ["permanent", "temporary", "other"] and t["min_expected"] == 1
    x2, p, _, _ = stats.chi2_contingency(t["table"][:2], correction=False)
    assert t["without_small_groups"]["statistic"] == pytest.approx(x2) and t["without_small_groups"]["p"] == pytest.approx(p)
    assert "without_small_groups" not in q3.editor_categorical(people[people["category"] != "other"], draws=20)[0]


def test_new_pages_are_counted_and_left_out_in_the_added_check(frame):
    r = q3.analyse(frame, draws=10, report=lambda _: None)
    f = q3.definite(frame)
    assert r["new_pages"]["edits"] == (frame["new"] == 1).sum() and r["new_pages"]["tagged"] == f.loc[f["new"] == 1, "tagged"].sum()
    e = r["sensitivity"]["without_new_pages"]["edit_level"]
    assert e["edits"] == (f["new"] == 0).sum() and "new" in e["left_out"]


def test_figures_are_drawn_from_the_record_only(frame, tmp_path):
    from analysis import figures
    r = q3.analyse(frame, draws=10, report=lambda _: None)
    made = figures.draw({"q3": {"wikis": {"enwiki": r, "ruwiki": r}}}, tmp_path / "f")
    assert [p.name for p in made] == ["q3_odds.png", "q3_hour.png"] and all(p.stat().st_size > 10000 for p in made)


def test_interval_of_a_difference_lies_around_it():
    people = pd.DataFrame({"tagged": [1] * 60 + [0] * 140 + [1] * 120 + [0] * 80, "category": ["permanent"] * 200 + ["temporary"] * 200,
                           "empty": 0, "minor": 0, "new": 0})
    d = q3.editor_categorical(people, draws=300)[0]["differences"]["temporary - permanent"]
    assert d["value"] == pytest.approx(0.3) and 0 < d["ci"][0] < 0.3 < d["ci"][1]


def edited(record, **odds):
    for t in record["main"]["edit_level"]["tests"]:
        if t["characteristic"] in odds:
            for c, o in t["odds"].items():
                o.update(odds[t["characteristic"]] if len(t["odds"]) == 1 else odds[t["characteristic"]][c])
    return q3.markdown({"wikis": {"enwiki": record}}).split("### Editor level")[0]


def reading(text, name):
    return next(x for x in text.splitlines() if x.startswith(f"| {name} |")).split("|")[-2].strip()


@pytest.mark.parametrize("value, expected", [(0.79, ""), (0.8, "small"), (1.25, "small"), (1.26, "")])
def test_small_is_the_limit_of_the_protocol(frame, value, expected):
    text = edited(q3.analyse(frame, draws=5, report=lambda _: None), empty={"or": value})
    assert reading(text, "empty") == expected


def test_hour_is_read_as_one_curve_not_by_its_two_coefficients(frame):
    record = q3.analyse(frame, draws=5, report=lambda _: None)
    h = 2 * np.pi * np.linspace(0, 1, 2001)
    for b in ((0.115, 0.067), (0.02, -0.03)):
        curve = np.exp(b[0] * np.sin(h) + b[1] * np.cos(h))
        pair = {"hour_sin": {"log_or": b[0], "or": np.exp(b[0])}, "hour_cos": {"log_or": b[1], "or": np.exp(b[1])}}
        assert q3.swing(pair) == pytest.approx(curve.max() / curve.min(), abs=1e-5)
        text = edited(record, hour=pair)
        assert reading(text, "hour_sin") == reading(text, "hour_cos") == ("small" if q3.swing(pair) <= 1.25 else "")


def test_report_repeats_the_tests_of_every_sensitivity(frame):
    r = q3.analyse(frame, draws=5, report=lambda _: None)
    text = q3.markdown({"wikis": {"enwiki": r}})
    part = text.split("### Sensitivity (editor level)")[1].split("###")[0]
    for c in ("size_delta", "abs_size", "size_rel", "abs_size by category", "category", "empty", "minor", "new"):
        cells = next(x for x in part.splitlines() if x.startswith(f"| {c} |")).split("|")[3:6]
        for cell, v in zip(cells, (r["main"], r["sensitivity"]["without_busiest_pages"], r["sensitivity"]["unknown_as_not_observed"]),
                           strict=True):
            t = next((x for x in v["editor_numeric"] + v["editor_categorical"] if x["characteristic"] == c), None)
            assert cell.strip() == "-" if t is None else f"{t['value']:+.3f}" in cell and f"p {q3.p_text(t['p_holm'])}" in cell
            assert t is None or "odds_ratio" not in t or f"odds ratio {t['odds_ratio']:.3f}" in cell
    joint = text.split("### Sensitivity (joint model")[1].split("###")[0]
    o = r["sensitivity"]["first_edit_per_editor"]["edit_level"]["tests"]
    empty = next(t for t in o if t["characteristic"] == "empty")["odds"]["empty"]
    assert f"{empty['or']:.3f} ({empty['ci'][0]:.3f}-{empty['ci'][1]:.3f})" in joint


def test_groups_of_a_few_editors_get_no_interval(frame):
    few = frame.copy()
    few.loc[few["editor"].isin(few["editor"].unique()[:2]), "category"] = "other"
    r = q3.analyse(few, draws=5, report=lambda _: None)
    row = next(x for x in q3.markdown({"wikis": {"ruwiki": r}}).splitlines() if "| other | 2 |" in x)
    assert row.split("|")[4:6] == [" too few ", " - "]
