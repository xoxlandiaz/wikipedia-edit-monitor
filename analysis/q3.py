"""Q3: which edit characteristics differ between tagged and not tagged human edits. python -m analysis.q3

Rules fixed in docs/q3_protocol.md before the Q3 analysis was run. Wikis are separate strata. Editor-level findings
(each editor counted once) and edit-level findings (clustered by editor) are kept apart. Associations only.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels
import statsmodels.api as sm
from scipy import sparse, stats
from scipy.stats import chi2
from statsmodels.stats.multitest import multipletests

from . import config, db, q1, q2, split

START, END = split.TRAIN.start, split.TEST.end          # 23 Oct <= event_ts < 19 Nov: 27 complete days
BOOTSTRAP, SEED = 1000, 20261128
NUMERIC = ("size_delta", "abs_size", "size_rel")
HABITS = ("empty", "minor", "new")                      # "in at least half of the editor's definite edits"
CATEGORIES = ("permanent", "temporary", "other")
TERMS = {"category": ("temporary", "other"), "empty": ("empty",), "minor": ("minor",), "new": ("new",),
         "log_removed": ("log_removed",), "log_added": ("log_added",), "hour": ("hour_sin", "hour_cos")}
TOP_PAGES = 0.01
MIN_EXPECTED = 5


def load(conn, wiki):
    """All human edits of the period, with their outcome state."""
    frame = pd.DataFrame(
        map(tuple, conn.execute(
            "SELECT e.rev_id, e.editor_id, e.page_key, e.event_ts, e.edit_type = 'new', e.minor, e.comment_empty, "
            "COALESCE(e.len_old, 0), COALESCE(e.len_new, 0), e.len_new IS NULL, d.category, l.state FROM edits e "
            "JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id "
            "LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id "
            "WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? AND e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0 "
            "ORDER BY e.event_ts, e.rev_id", (wiki, START, END))),
        columns=["rev_id", "editor_id", "page_key", "event_ts", "new", "minor", "empty", "len_old", "len_new",
                 "no_length", "category", "state"])
    if frame["state"].isna().any():
        raise ValueError("every edit needs a label row")
    return prepare(frame)


def prepare(frame):
    frame = frame.assign(editor=pd.factorize(frame["editor_id"])[0],
                         category=frame["category"].where(frame["category"].isin(CATEGORIES[:2]), "other"),
                         tagged=(frame["state"] == "tag_observed").astype(int))
    delta = frame["len_new"] - frame["len_old"]
    angle = 2 * np.pi * (frame["event_ts"] % config.DAY_S) / config.DAY_S
    return frame.assign(
        size_delta=delta, abs_size=delta.abs(), size_rel=delta / np.maximum(np.maximum(frame["len_old"], frame["len_new"]), 1),
        log_removed=np.log1p((-delta).clip(lower=0)), log_added=np.log1p(delta.clip(lower=0)),
        temporary=(frame["category"] == "temporary").astype(int), other=(frame["category"] == "other").astype(int),
        hour=(frame["event_ts"] % config.DAY_S // 3600).astype(int), hour_sin=np.sin(angle), hour_cos=np.cos(angle))


def definite(frame):
    return frame[frame["state"] != "unknown"]


def editors(frame):
    """One row per editor of the given (definite) edits."""
    g = frame.groupby("editor", sort=True)
    out = g[list(NUMERIC)].median()
    out["edits"], out["tagged"], out["category"] = g.size(), g["tagged"].max(), g["category"].first()
    for h in HABITS:
        out[h] = (g[h].mean() >= 0.5).astype(int)
    return out.reset_index()


def holm(tests):
    """Adds the Holm-adjusted p-value to every test of one family."""
    adjusted = multipletests([t["p"] for t in tests], method="holm")[1]
    for t, p in zip(tests, adjusted, strict=True):
        t["p_holm"] = float(p)
    return tests


def editor_numeric(people):
    yes, no = people[people["tagged"] == 1], people[people["tagged"] == 0]
    out = []
    for c in NUMERIC:
        u, p = stats.mannwhitneyu(yes[c], no[c], alternative="two-sided", method="asymptotic")
        out.append({"characteristic": c, "test": "Mann-Whitney U", "statistic": float(u), "p": float(p),
                    "effect": "rank-biserial", "value": float(2 * u / (len(yes) * len(no)) - 1),
                    "median_tagged": float(yes[c].median()), "median_not": float(no[c].median()),
                    "n_tagged": len(yes), "n_not": len(no)})
    groups = [people.loc[people["category"] == c, "abs_size"] for c in CATEGORIES]
    groups = [g for g in groups if len(g) >= MIN_EXPECTED]
    h, p = stats.kruskal(*groups)
    out.append({"characteristic": "abs_size by category", "test": "Kruskal-Wallis", "statistic": float(h), "p": float(p),
                "effect": "epsilon squared", "value": float(h / (sum(map(len, groups)) - 1)),
                "medians": {c: float(people.loc[people["category"] == c, "abs_size"].median()) for c in CATEGORIES
                            if (people["category"] == c).sum() >= MIN_EXPECTED}})
    return holm(out)


def weights(n, draws, seed):
    """How often each of n editors is drawn, one resample at a time."""
    rng = np.random.default_rng(seed)
    for _ in range(draws):
        yield np.bincount(rng.integers(0, n, n), minlength=n)


def share_draws(group, size, hits, unit, units, draws=BOOTSTRAP, seed=SEED):
    """Observed shares per group and their resamples of whole units: (groups,), (draws, groups).

    `group`, `unit`: codes of each row; `size`, `hits`: its number of edits (or 1) and of tagged ones."""
    k = int(group.max()) + 1
    n = sparse.csr_matrix((size, (unit, group)), shape=(units, k))
    s = sparse.csr_matrix((hits, (unit, group)), shape=(units, k))
    n_t, s_t = n.T.tocsr(), s.T.tocsr()
    out = np.empty((draws, k))
    with np.errstate(invalid="ignore", divide="ignore"):
        for b, w in enumerate(weights(units, draws, seed)):
            out[b] = (s_t @ w) / (n_t @ w)
        return np.asarray(s.sum(0)).ravel() / np.asarray(n.sum(0)).ravel(), out


def interval(values):
    return [float(v) for v in np.nanpercentile(values, [2.5, 97.5])]


def editor_categorical(people, draws=BOOTSTRAP):
    out, y = [], people["tagged"].to_numpy()
    for c in ("category", *HABITS):
        names = [x for x in CATEGORIES if (people["category"] == x).any()] if c == "category" else ["no", "yes"]
        code = (people["category"].map({x: i for i, x in enumerate(names)}) if c == "category" else people[c]).to_numpy()
        k = len(names)
        table = np.array([[np.sum((code == i) & (y == v)) for v in (1, 0)] for i in range(k)])
        used = table.sum(1) > 0
        observed, p_names = table[used], [n for n, u in zip(names, used, strict=True) if u]
        row = {"characteristic": c, "groups": p_names, "table": observed.tolist()}
        if len(p_names) < 2:
            continue
        x2, p, _, expected = stats.chi2_contingency(observed, correction=False)
        row |= {"test": "chi-square", "statistic": float(x2), "p": float(p), "min_expected": float(expected.min()),
                "effect": "Cramer's V", "value": float(math.sqrt(x2 / observed.sum() / min(len(p_names) - 1, 1)))}
        if observed.shape == (2, 2):
            # yes against no, or temporary against permanent
            a, b = observed[1], observed[0]
            row["odds_ratio"] = float(a[0] * b[1] / (a[1] * b[0])) if a[1] * b[0] else float("inf")
            if expected.min() < MIN_EXPECTED:
                row |= {"test": "Fisher", "p": float(stats.fisher_exact(observed)[1])}
        if len(p_names) > 2 and expected.min() < MIN_EXPECTED:       # added after the first run, see docs/q3_results.md
            big = observed[expected.min(1) >= MIN_EXPECTED]
            x2, p, _, _ = stats.chi2_contingency(big, correction=False)
            row["without_small_groups"] = {"statistic": float(x2), "p": float(p), "value": float(math.sqrt(x2 / big.sum()))}
        share, boot = share_draws(code, np.ones(len(code)), y, np.arange(len(code)), len(code), draws)
        row["shares"] = {n: {"share": float(share[names.index(n)]), "ci": interval(boot[:, names.index(n)]),
                             "editors": int(table[names.index(n)].sum())} for n in p_names}
        row["differences"] = {f"{n} - {p_names[0]}": {
            "value": float(share[names.index(n)] - share[names.index(p_names[0])]),
            "ci": interval(boot[:, names.index(n)] - boot[:, names.index(p_names[0])])} for n in p_names[1:]}
        out.append(row)
    return holm(out)


def fit(frame, columns):
    """Logistic GEE with working independence and editor-clustered sandwich covariance (see the protocol)."""
    x = sm.add_constant(frame[list(columns)].astype(float), has_constant="add")
    model = sm.GLM(frame["tagged"].to_numpy(), x, family=sm.families.Binomial())
    return model.fit(cov_type="cluster", cov_kwds={"groups": frame["editor"].to_numpy(), "use_correction": False})


def odds(result, column):
    b, se = float(result.params[column]), float(result.bse[column])
    with np.errstate(over="ignore"):
        return {"or": float(np.exp(b)), "ci": [float(np.exp(b - 1.959964 * se)), float(np.exp(b + 1.959964 * se))],
                "log_or": b, "se": se}


def wald(result, columns):
    """Joint Wald test of some coefficients: statistic, degrees of freedom, p-value."""
    b = result.params[list(columns)].to_numpy()
    v = result.cov_params().loc[list(columns), list(columns)].to_numpy()
    w = float(b @ np.linalg.solve(v, b))
    return w, len(columns), float(chi2.sf(w, len(columns)))


def usable(frame):
    """Characteristics whose columns vary and occur with both outcomes; others cannot be estimated."""
    out = {}
    for term, columns in TERMS.items():
        keep = tuple(c for c in columns if frame[c].nunique() > 1 and (
            frame[c].nunique() > 2 or frame.loc[frame[c] == frame[c].max(), "tagged"].nunique() == 2))
        if keep:
            out[term] = keep
    return out


def edit_level(frame, crude=True):
    terms = usable(frame)
    result = fit(frame, [c for cs in terms.values() for c in cs])
    tests = []
    for term, columns in terms.items():
        w, df, p = wald(result, columns)
        row = {"characteristic": term, "test": "Wald", "statistic": w, "df": df, "p": p,
               "odds": {c: odds(result, c) for c in columns}}
        if crude:
            alone = fit(frame, columns)
            row["crude"] = {c: odds(alone, c) for c in columns}
        tests.append(row)
    return {"edits": len(frame), "tagged": int(frame["tagged"].sum()), "editors": int(frame["editor"].nunique()),
            "converged": bool(result.converged), "left_out": sorted(set(TERMS) - set(terms)),
            # rows of a left-out category stay in the model, together with the reference
            "columns_left_out": [c for t, cs in TERMS.items() for c in cs if c not in terms.get(t, ())], "tests": holm(tests)}


def hourly(frame, draws=BOOTSTRAP):
    code = pd.factorize(frame["editor"], sort=True)[0]
    cells = pd.DataFrame({"u": code, "h": frame["hour"], "t": frame["tagged"]}).groupby(["u", "h"])["t"].agg(["size", "sum"])
    u, h = (cells.index.get_level_values(i).to_numpy() for i in (0, 1))
    share, boot = share_draws(h, cells["size"].to_numpy(float), cells["sum"].to_numpy(float), u, int(code.max()) + 1, draws)
    return [{"hour": i, "edits": int((frame["hour"] == i).sum()), "share": float(share[i]), "ci": interval(boot[:, i])}
            for i in range(len(share))]


def without_busiest_pages(frame):
    """Without the 1 % of pages with the most definite human edits (ties by page key)."""
    n = frame.groupby("page_key").size().reset_index(name="n").sort_values(["n", "page_key"], ascending=[False, True])
    drop = set(n["page_key"].head(math.ceil(TOP_PAGES * len(n))))
    return frame[~frame["page_key"].isin(drop)]


def first_edits(frame):
    return frame.sort_values(["event_ts", "rev_id"]).drop_duplicates("editor")


def assumptions(frame, people):
    columns = [c for cs in usable(frame).values() for c in cs]
    vif = np.diag(np.linalg.inv(np.corrcoef(frame[columns].astype(float).to_numpy(), rowvar=False)))
    counts = frame.groupby("editor").size().sort_values(ascending=False)
    out = {"skewness_of_editor_medians": {c: float(stats.skew(people[c])) for c in NUMERIC},
           "vif": dict(zip(columns, map(float, vif), strict=True)),
           "share_of_edits_by_top_1pct_editors": float(counts.head(math.ceil(0.01 * len(counts))).sum() / counts.sum()),
           "linearity": {}}
    for c in ("log_removed", "log_added"):
        positive = frame[frame[c] > 0]
        bins = pd.qcut(positive[c], 10, duplicates="drop")
        g = positive.groupby(bins, observed=True)
        rows = [{"upper_bytes": 0.0, "edits": int((frame[c] == 0).sum()), "share": float(frame.loc[frame[c] == 0, "tagged"].mean())}]
        rows += [{"upper_bytes": float(np.expm1(i.right)), "edits": int(len(d)), "share": float(d["tagged"].mean())} for i, d in g]
        out["linearity"][c] = rows
    return out


def variant(frame, draws, crude=False):
    people = editors(frame)
    return {"edits": len(frame), "editors": len(people), "editors_tagged": int(people["tagged"].sum()),
            "editor_numeric": editor_numeric(people), "editor_categorical": editor_categorical(people, draws),
            "edit_level": edit_level(frame, crude=crude)}


def analyse(frame, draws=BOOTSTRAP, report=print):
    """Everything for one wiki."""
    main_frame = definite(frame)
    out = {"human_edits": len(frame), "unknown": int((frame["state"] == "unknown").sum()),
           "without_new_length": int(frame["no_length"].sum()), "main": variant(main_frame, draws, crude=True)}
    report("  main analysis done")
    out["hourly"] = hourly(main_frame, draws)
    out["assumptions"] = assumptions(main_frame, editors(main_frame))
    out["sensitivity"] = {"without_busiest_pages": variant(without_busiest_pages(main_frame), draws),
                          "unknown_as_not_observed": variant(frame, draws)}
    report("  sensitivity 1 and 2 done")
    # added after the first run: the tag was never observed on a page creation (docs/q3_results.md)
    out["new_pages"] = {"edits": int((frame["new"] == 1).sum()), "unknown": int(((frame["new"] == 1) & (frame["state"] == "unknown")).sum()),
                        "tagged": int(((frame["new"] == 1) & (frame["tagged"] == 1)).sum())}
    out["sensitivity"]["without_new_pages"] = {"edit_level": edit_level(main_frame[main_frame["new"] == 0], crude=False)}
    out["sensitivity"]["first_edit_per_editor"] = {"edit_level": edit_level(first_edits(main_frame), crude=False)}
    return out


def p_text(p):
    return "< 1e-300" if p < 1e-300 else f"{p:.2g}"


def swing(hour_odds):
    """Odds ratio between the highest and the lowest point of the fitted day curve."""
    return math.exp(2 * math.hypot(*(o["log_or"] for o in hour_odds.values())))


def number(x):
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:.3g}"


def markdown(record):
    lines = ["# Q3: edit characteristics and the revert tag (23 October - 18 November 2026)", "",
             "Rules: `docs/q3_protocol.md`, committed before the Q3 analysis was run. Human edits with a definite outcome; "
             "outcome: tag observed at the first successful check between 48 and 54 hours. On Russian Wikipedia it is a lower "
             "bound of reverts. Associations, not causes. Read by effect size; `small` is the protocol's limit.", ""]
    for wiki, r in record["wikis"].items():
        m = r["main"]
        e = m["edit_level"]
        lines += [f"## {wiki}", "",
                  f"{r['human_edits']:,} human edits, {r['unknown']:,} of them `unknown` (left out); {e['edits']:,} definite edits, "
                  f"{e['tagged']:,} tagged ({100 * e['tagged'] / e['edits']:.2f} %), {m['editors']:,} editors, "
                  f"{m['editors_tagged']:,} of them with at least one tagged edit.", "",
                  "### Edit level: odds of the tag (joint model, clustered by editor)", "",
                  "| characteristic | odds ratio (95 %) | crude odds ratio | p (Holm) | reading |", "|---|---|---|---|---|"]
        for t in e["tests"]:
            for i, (c, o) in enumerate(t["odds"].items()):
                size = swing(t["odds"]) if t["characteristic"] == "hour" else o["or"]      # the pair is read together
                small = "small" if 0.8 <= size <= 1.25 else ""
                joint = " (jointly)" if len(t["odds"]) > 1 else ""
                lines.append(f"| {c} | {o['or']:.3f} ({o['ci'][0]:.3f}-{o['ci'][1]:.3f}) | {t['crude'][c]['or']:.3f} | "
                             f"{p_text(t['p_holm']) + joint if not i else ''} | {small} |")
        lines += ["", "`temporary`, `other`: against permanent accounts. `log_removed`, `log_added`: per unit of ln(1 + bytes), "
                  "about 2.7 times as many bytes. `hour`: pair of sine and cosine, tested and read together: the odds at the highest "
                  f"point of the fitted day curve are {swing(next(t['odds'] for t in e['tests'] if t['characteristic'] == 'hour')):.3f} times "
                  "those at the lowest.",
                  f"Not estimated (no variation, or only one outcome in the group): {', '.join(e['columns_left_out']) or 'none'}; "
                  "such edits stay in the model with the reference.", "",
                  "### Editor level: numeric (each editor counted once)", "",
                  "| characteristic | median tagged | median not tagged | effect | p (Holm) | reading |", "|---|---|---|---|---|---|"]
        for t in m["editor_numeric"]:
            small = "small" if abs(t["value"]) < 0.1 else ""
            a, b = (number(t["median_tagged"]), number(t["median_not"])) if "median_tagged" in t else (
                "; ".join(f"{k} {number(v)}" for k, v in t["medians"].items()), "")
            lines.append(f"| {t['characteristic']} | {a} | {b} | {t['effect']} {t['value']:+.3f} | {p_text(t['p_holm'])} | {small} |")
        lines += ["", "### Editor level: categories (share of editors with at least one tagged edit)", "",
                  "| characteristic | group | editors | tagged share (95 %) | difference (95 %) | odds ratio | Cramer's V | p (Holm) | reading |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for t in m["editor_categorical"]:
            for i, (g, s) in enumerate(t["shares"].items()):
                d = t["differences"].get(f"{g} - {t['groups'][0]}")
                few = s["editors"] < MIN_EXPECTED                    # an interval of a handful of editors says nothing
                lines.append(
                    f"| {t['characteristic'] if not i else ''} | {g} | {s['editors']:,} | "
                    + ("too few |" if few else f"{100 * s['share']:.2f} % ({100 * s['ci'][0]:.2f}-{100 * s['ci'][1]:.2f}) |")
                    + (f" {100 * d['value']:+.2f} ({100 * d['ci'][0]:+.2f} to {100 * d['ci'][1]:+.2f}) |" if d and not few else " - |")
                    + (f" {t['odds_ratio']:.3f} |" if "odds_ratio" in t and i == 1 else " - |")
                    + (f" {t['value']:.3f} | {p_text(t['p_holm'])} | {'small' if t['value'] < 0.1 else ''} |" if not i else " | | |"))
        lo, hi = min(r["hourly"], key=lambda h: h["share"]), max(r["hourly"], key=lambda h: h["share"])
        lines += ["", "### Hour of the day (UTC)", "",
                  f"Lowest {100 * lo['share']:.2f} % at {lo['hour']:02d} h ({100 * lo['ci'][0]:.2f}-{100 * lo['ci'][1]:.2f}), highest "
                  f"{100 * hi['share']:.2f} % at {hi['hour']:02d} h ({100 * hi['ci'][0]:.2f}-{100 * hi['ci'][1]:.2f}).", "",
                  "### Sensitivity (joint model, odds ratios)", "",
                  "| characteristic | main | without busiest pages | unknown as not observed | one edit per editor | without new pages (added later) |",
                  "|---|---|---|---|---|---|"]
        others = [r["sensitivity"][n]["edit_level"] for n in ("without_busiest_pages", "unknown_as_not_observed",
                                                              "first_edit_per_editor", "without_new_pages")]
        for t in e["tests"]:
            for c, o in t["odds"].items():
                found = [next((x for x in other["tests"] if c in x["odds"]), None) for other in others]
                lines.append(f"| {c} | {o['or']:.3f} | " + " | ".join(
                    "-" if x is None else f"{x['odds'][c]['or']:.3f} ({x['odds'][c]['ci'][0]:.3f}-{x['odds'][c]['ci'][1]:.3f}), "
                    f"p {p_text(x['p_holm'])}" for x in found) + " |")
        curves = [swing(next(t["odds"] for t in x["tests"] if t["characteristic"] == "hour")) for x in (e, *others)]
        lines += ["| hour, highest against lowest | " + " | ".join(f"{v:.3f}" for v in curves) + " |", "",
                  "p: Holm within the family of that column; for `temporary`, `other` and the hour terms it is the joint test. The last "
                  "row has no interval and cannot be under 1, so it tends to be too large.", "",
                  "### Sensitivity (editor level)", "",
                  "| characteristic | effect | main | without busiest pages | unknown as not observed |", "|---|---|---|---|---|"]
        for kind in ("editor_numeric", "editor_categorical"):
            for t in m[kind]:
                cells = [next((x for x in v[kind] if x["characteristic"] == t["characteristic"]), None)
                         for v in (m, r["sensitivity"]["without_busiest_pages"], r["sensitivity"]["unknown_as_not_observed"])]
                lines.append(f"| {t['characteristic']} | {t['effect']} | " + " | ".join(
                    "-" if x is None else f"{x['value']:+.3f}"
                    + (f" (odds ratio {x['odds_ratio']:.3f})" if "odds_ratio" in x else "") + f", p {p_text(x['p_holm'])}"
                    for x in cells) + " |")
        for t in m["editor_categorical"]:
            if "without_small_groups" in t:
                v = t["without_small_groups"]
                lines += ["", f"`{t['characteristic']}`: smallest expected count {t['min_expected']:.1f}, under the {MIN_EXPECTED} of the "
                          f"chi-square test; without the small groups Cramer's V {v['value']:.3f}, p {p_text(v['p'])} (added later)."]
        a = r["assumptions"]
        lines += ["", "### Assumption checks", "",
                  f"* Skewness of editor medians: {', '.join(f'{c} {v:.1f}' for c, v in a['skewness_of_editor_medians'].items())} "
                  "(why rank tests).",
                  f"* Largest variance inflation factor: {max(a['vif'].values()):.2f} ({max(a['vif'], key=a['vif'].get)}).",
                  f"* The 1 % most active editors made {100 * a['share_of_edits_by_top_1pct_editors']:.1f} % of the edits "
                  "(why the clustering by editor).",
                  f"* Smallest expected count of a table: {min(t['min_expected'] for t in m['editor_categorical']):.1f}.",
                  f"* New pages: {r['new_pages']['edits']:,} edits, {r['new_pages']['unknown']:,} unknown, {r['new_pages']['tagged']:,} tagged.",
                  f"* Edits without a new length (counted as 0 bytes): {r['without_new_length']:,}."]
        for c, rows in a["linearity"].items():
            lines.append(f"* Tagged share along `{c}` (no bytes, then tenths of the others, upper limit in bytes): "
                         + ", ".join(f"{number(x['upper_bytes'])}: {100 * x['share']:.1f} %" for x in rows) + ".")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.q3")
    parser.add_argument("--db", help=f"assessed database (default: ${config.DB_ENV})")
    parser.add_argument("--out", default=config.OUTPUT_DIR)
    args = parser.parse_args(argv)
    path = db.resolve_path(args.db)
    dataset = db.verify(path)
    conn, out = db.open_readonly(path), Path(args.out)
    record = {"made_at": q2.now(), "dataset_sha256": dataset,
              "versions": {**q1.versions(), "statsmodels": statsmodels.__version__}, "period": [START, END],
              "bootstrap": BOOTSTRAP, "seed": SEED, "source_sha256": db.sha256(__file__), "wikis": {}}
    for wiki in config.WIKIS:
        print(wiki, flush=True)
        record["wikis"][wiki] = analyse(load(conn, wiki), report=lambda t: print(t, flush=True))
    out.mkdir(parents=True, exist_ok=True)
    (out / "q3.json").write_text(json.dumps(record, indent=1, default=float), encoding="utf-8")
    (out / "q3.md").write_text(markdown(record), encoding="utf-8")
    print(out / "q3.md")


if __name__ == "__main__":
    main()
