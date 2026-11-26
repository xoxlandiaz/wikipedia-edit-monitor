"""Bot profile: marking, accounts and hours are counted per wiki, bots never mixed with humans, no identifier read."""
import json
from pathlib import Path

import numpy as np
import pytest

from analysis import bots, db, explore, figures, split
from analysis.tests.conftest import Builder

T0 = split.TRAIN.start + 3600 * 5          # 05 UTC of the first training day


@pytest.fixture(autouse=True)
def close_connections(monkeypatch):
    opened, real = [], Builder.open
    monkeypatch.setattr(Builder, "open", lambda self: opened.append(real(self)) or opened[-1])
    yield
    for conn in opened:
        conn.close()


def small(builder):
    """A human, a bot with flag and group, a bot account editing without the flag, a flagged edit outside the group."""
    builder.editor("h", "permanent")
    builder.editor("b", "permanent", groups_bot=1)
    builder.editor("g", "permanent", groups_bot=1)
    builder.editor("f", "permanent")
    rows = [  # rev, editor, seconds after T0, bot_flag, state, extra
        (1, "h", 0, 0, "tag_observed", {"comment_empty": 1}),
        (2, "h", 60, 0, "tag_not_observed", {"len_new": 50}),
        (3, "h", 120, 0, "unknown", {}),
        (4, "b", 3600, 1, "tag_not_observed", {"minor": 1}),
        (5, "b", 3660, 1, "tag_not_observed", {"minor": 1, "edit_type": "new", "len_old": None}),
        (6, "b", 3720, 1, "unknown", {}),
        (7, "g", 3780, 0, "tag_observed", {"len_new": 100}),
        (8, "f", 7200, 1, "tag_not_observed", {}),
        (9, "b", 7260, 1, "tag_not_observed", {}),
    ]
    for rev, who, dt, flag, state, extra in rows:
        builder.edit(rev, T0 + dt + 3600 if rev == 9 else T0 + dt, who, bot_flag=flag, event=T0 + dt, **extra)
        builder.label(rev, T0 + dt + 172900, state, reason="revision_not_found" if state == "unknown" else None)
    builder.editor("r", "permanent", groups_bot=1, wiki="ruwiki")
    builder.edit(1, T0, "r", wiki="ruwiki", bot_flag=1)
    builder.label(1, T0 + 172900, "tag_not_observed", wiki="ruwiki")
    return builder.open()


def test_marking_splits_flag_and_group_and_keeps_humans_apart(builder):
    m = bots.marking(small(builder), "enwiki")
    rows = {r["marking"]: r for r in m["rows"]}
    assert m["edits"] == 9 and [r["marking"] for r in m["rows"]] == list(bots.MARKINGS)
    assert [rows[k]["edits"] for k in bots.MARKINGS] == [4, 1, 1, 3]
    assert [rows[k]["accounts"] for k in bots.MARKINGS] == [1, 1, 1, 1]
    human = rows["human"]
    assert (human["tagged"], human["definite"], human["unknown"]) == (1, 2, 1) and human["tagged_share"] == 0.5
    assert human["empty_share"] == pytest.approx(1 / 3) and human["removals_share"] == pytest.approx(1 / 3)
    both = rows["flag and group"]
    assert both["minor_share"] == 0.5 and both["new_pages_share"] == 0.25 and both["late_share"] == 0.25
    assert both["unknown_share"] == 0.25 and both["tagged_share"] == 0
    assert rows["group only"]["no_change_share"] == 1 and rows["group only"]["tagged_share"] == 1
    assert both["existing"] == 3 and both["removals_share"] == 0                    # the new page has no old length


def test_all_bots_together_weight_each_marking_by_its_edits(builder):
    m = bots.marking(small(builder), "enwiki")
    b = bots.together(m["rows"], bots.MARKINGS[:3])
    assert (b["edits"], b["tagged"], b["definite"], b["unknown"]) == (6, 1, 5, 1)
    assert b["tagged_share"] == 0.2 and b["minor_share"] == pytest.approx(2 / 6) and b["share"] == pytest.approx(6 / 9)


def test_accounts_are_counted_without_identifiers_most_active_first(builder):
    conn = small(builder)
    a = bots.accounts(conn, "enwiki")
    assert a["counts"] == [4, 1, 1] and a["accounts"] == 3 and a["half"] == 1
    assert a["top1_share"] == pytest.approx(4 / 6) and a["top5_share"] == 1
    assert a["flagged_share"] == pytest.approx(5 / 6) and a["unflagged_accounts"] == 1
    assert (a["unflagged_also_flagged"], a["unflagged_edits"], a["unflagged_tagged"]) == (0, 1, 1)
    assert a["unflagged_top"] == {"unflagged": 1, "unflagged_tagged": 1}
    columns = explore.query(conn, "bot_accounts", wiki="enwiki", start=explore.START, end=explore.END).columns
    assert "editor_id" not in columns
    assert list(columns) == ["edits", "flagged", "tagged", "definite", "unflagged", "unflagged_tagged"]
    assert bots.accounts(conn, "dewiki") == {"accounts": 0}


def test_top_five_and_half_count_the_most_active_accounts(builder):
    rev = 0
    for n, edits in enumerate((7, 6, 5, 4, 3, 2, 1)):
        builder.editor(f"b{n}", "permanent", groups_bot=1)
        for _ in range(edits):
            rev += 1
            builder.edit(rev, T0 + rev, f"b{n}", bot_flag=1)
            builder.label(rev, T0 + rev + 172900, "tag_not_observed")
    a = bots.accounts(builder.open(), "enwiki")
    assert a["counts"] == [7, 6, 5, 4, 3, 2, 1] and a["median"] == 4
    assert a["top5_share"] == pytest.approx(25 / 28) and a["half"] == 3       # 7 + 6 = 13 < 14 <= 18


def test_accounts_with_both_flagged_and_unflagged_edits(builder):
    builder.editor("m", "permanent", groups_bot=1)
    for rev, flag, state in ((1, 1, "tag_not_observed"), (2, 0, "tag_observed"), (3, 0, "tag_not_observed")):
        builder.edit(rev, T0 + rev, "m", bot_flag=flag)
        builder.label(rev, T0 + rev + 172900, state)
    a = bots.accounts(builder.open(), "enwiki")
    assert (a["unflagged_accounts"], a["unflagged_also_flagged"], a["unflagged_edits"], a["unflagged_tagged"]) == (1, 1, 2, 1)


def test_unresolved_group_counts_as_human_inside_the_period_and_late_is_strict(builder):
    builder.editor("u", "unknown", groups_bot=None)
    for rev, event, delay, extra in ((1, T0, 600, {"len_new": 50}), (2, T0 + 10, 601, {"edit_type": "new", "len_old": None}),
                                     (3, explore.START - 1, 0, {}), (4, explore.END, 0, {})):
        builder.edit(rev, event + delay, "u", event=event, **extra)
        builder.label(rev, event + delay + 172900, "tag_not_observed")
    conn = builder.open()
    human = {r["marking"]: r for r in bots.marking(conn, "enwiki")["rows"]}["human"]
    assert (human["edits"], human["existing"]) == (2, 1)
    assert human["removals_share"] == 1 and human["late_share"] == 0.5 and human["new_pages_share"] == 0.5
    h = bots.hours(conn, "enwiki")
    assert sum(h["human"]) == 2 and sum(h["bot"]) == 0 and bots.accounts(conn, "enwiki") == {"accounts": 0}


def test_median_day_shows_a_typical_day_and_one_day_runs_are_measured(builder):
    """The median is over all 27 days, days without bot edits included."""
    builder.editor("b", "permanent", groups_bot=1)
    times = [explore.START + d * 86400 + 3 * 3600 for d in range(20)]          # 03 h on 20 days
    times += [explore.START + d * 86400 + 3600 for d in range(13)]             # 01 h on 13 days: median 0
    times += [explore.START + 3 * 86400 + 7200 + i for i in range(10)]         # a one-day run of 10 edits at 02 h
    for rev, t in enumerate(times, 1):
        builder.edit(rev, t, "b", bot_flag=1, event=t)
    h = bots.hours(builder.open(), "enwiki")
    assert (h["bot"][1], h["bot"][2], h["bot"][3]) == (13, 10, 20)
    assert (h["bot_median_day"][1], h["bot_median_day"][2], h["bot_median_day"][3]) == (0, 0, 1) and sum(h["bot_median_day"]) == 1
    assert h["bot_largest_day_share"][1] == pytest.approx(1 / 13) and h["bot_largest_day_share"][2] == 1
    assert bots.peak(h["bot_median_day"])[:2] == (3, 1.0) and bots.peak(h["bot"])[:2] == (3, 20 / 43)


def test_hours_use_the_time_of_the_edit_and_split_bots_from_humans(builder):
    h = bots.hours(small(builder), "enwiki")
    assert (h["human"][5], h["bot"][6], h["bot"][7], h["bot"][8]) == (3, 4, 2, 0)   # rev 9 edited at 07, received at 08
    assert sum(h["human"]) == 3 and sum(h["bot"]) == 6 and len(h["bot"]) == 24


def test_profile_keeps_the_wikis_apart_and_the_report_and_figure_are_drawn(builder, tmp_path):
    conn = small(builder)
    record = {"period": [explore.START, explore.END], "late_s": 600,
              "wikis": {w: bots.profile(conn, w) for w in ("enwiki", "ruwiki")}}
    assert record["wikis"]["ruwiki"]["marking"]["edits"] == 1 and record["wikis"]["ruwiki"]["accounts"]["accounts"] == 1
    assert record["wikis"]["enwiki"]["marking"]["bots"]["accounts"] == 3
    text = bots.markdown(record)
    assert text.count("## enwiki") == 1 and "| human | 0 | - |" in text.split("## ruwiki")[1]
    assert "| all bots | 6 | 66.7 % | 3 | 20.00 % |" in text and "27 complete days (23 Oct 2026 - 18 Nov 2026)" in text
    assert [p.name for p in figures.draw({"bots": record}, tmp_path)] == ["bots.png"]


ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(not (ROOT / "data/analysis/bots.json").exists(), reason="needs the generated profile")
def test_committed_page_equals_the_generated_profile_and_its_numbers():
    record = json.loads((ROOT / "data/analysis/bots.json").read_text(encoding="utf-8"))
    assert record["source_sha256"] == db.sha256(ROOT / "analysis/bots.py"), "bots.json is stale: rerun analysis.bots"
    assert record["queries_sha256"] == {f"{n}.sql": db.sha256(explore.QUERIES / f"{n}.sql") for n in bots.QUERIES}
    generated = bots.markdown(record).split("\n")
    page = (ROOT / "docs/bots.md").read_text(encoding="utf-8")
    lines = page.split("\n")
    assert lines[lines.index("## enwiki"):] == generated[generated.index("## enwiki"):]
    head = "\n".join(lines[:lines.index("## enwiki")])
    en, ru = (record["wikis"][w] for w in ("enwiki", "ruwiki"))
    numbers = []                                            # every number written by hand, from the record
    for w in (en, ru):
        m, a, h = w["marking"], w["accounts"], w["hours"]
        rows = {r["marking"]: r for r in m["rows"]}
        b, human, group = m["bots"], rows["human"], rows["group only"]
        numbers += [bots.pct(b["share"]), f"{b['edits']:,}", f"by {b['accounts']}", bots.pct(a["top1_share"]),
                    bots.pct(b["minor_share"]), bots.pct(human["minor_share"]), bots.pct(b["new_pages_share"], 2),
                    bots.pct(human["new_pages_share"], 2), bots.pct(b["removals_share"]), bots.pct(human["removals_share"]),
                    bots.pct(b["tagged_share"], 2), bots.pct(human["tagged_share"], 2), bots.pct(b["unknown_share"], 2),
                    f"{group['edits']:,}", bots.pct(group["tagged_share"], 2), bots.pct(b["late_share"], 2),
                    bots.pct(human["late_share"], 2)]
        med = np.asarray(h["bot_median_day"]) / sum(h["bot_median_day"])
        numbers += [bots.pct(med.max()), f"{100 * med.min():.1f}"]
    numbers += [f"{en['accounts']['unflagged_accounts']} English and {ru['accounts']['unflagged_accounts']} Russian",
                f"only {en['accounts']['unflagged_also_flagged']} and {ru['accounts']['unflagged_also_flagged']}",
                f"at\n  most {100 * max(en['hours']['bot_largest_day_share']):.1f} %",
                "({} and {} edits)".format(*(w["marking"]["rows"][1]["edits"] for w in (en, ru))),
                "({} of the {:,}\n  and {} of the {:,} tagged".format(*(v for w in (en, ru) for v in (
                    w["accounts"]["unflagged_top"]["unflagged_tagged"], w["accounts"]["unflagged_tagged"])))]
    en_med = np.asarray(en["hours"]["bot_median_day"]) / sum(en["hours"]["bot_median_day"])
    numbers.append(f"21 h ({bots.pct(en_med[21])})")
    # 1,018 / 7 (Limits), the run dates and the daily ranges are not in this record: checked by hand.
    peaks = [i for i, v in enumerate(ru["hours"]["bot"]) if v / sum(ru["hours"]["bot"]) > 0.06]
    assert peaks == [0, 4, 12, 14, 23] and "00, 04, 12, 14 and 23 h" in head
    shares = [ru["hours"]["bot_largest_day_share"][i] for i in peaks]
    numbers.append(f"{100 * min(shares):.0f}-{100 * max(shares):.0f} %")
    assert (en["accounts"]["half"], ru["accounts"]["half"]) == (2, 1) and "two accounts on English and one on Russian" in head
    missing = [n for n in numbers if n not in head]
    assert not missing
