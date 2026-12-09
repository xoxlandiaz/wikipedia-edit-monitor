"""The quick check of the main supervised test refuses rankings that do not follow their scores or budget."""
import json
import sqlite3
from contextlib import closing

import pytest

from analysis import ranking, verify_supervised_live as v


def scores_file(path, rows):
    with closing(sqlite3.connect(path)) as c, c:
        c.execute("CREATE TABLE scores (wiki TEXT, method TEXT, rev_id INTEGER, t_r REAL, day INTEGER, score REAL, "
                  "rank INTEGER, k INTEGER)")
        c.executemany("INSERT INTO scores VALUES (?, ?, ?, 0, ?, ?, ?, ?)", rows)
    return path


def day_rows(scores, k=None):
    k = ranking.budget(len(scores)) if k is None else k
    return [("enwiki", "baseline", 100 + i, 20790, s, i + 1, k) for i, s in enumerate(scores)]


def test_rankings_are_rebuilt_in_rank_order(tmp_path):
    ranked = v.stored_rankings(scores_file(tmp_path / "s.sqlite", day_rows([0.9, 0.5, 0.5, 0.1])[::-1]))
    frame = ranked["enwiki"]["baseline"]
    assert list(frame["rank"]) == [1, 2, 3, 4] and list(frame["rev_id"]) == [100, 101, 102, 103]
    assert list(frame.columns) == ["rev_id", "day", "score", "rank", "k"]


@pytest.mark.parametrize("rows, message", [
    (day_rows([0.5, 0.9, 0.1]), "do not follow the scores"),
    (day_rows([0.9, 0.5, 0.1], k=2), "not the budget"),
    (day_rows([0.9, 0.5, 0.1])[:1] + day_rows([0.9, 0.5, 0.1])[2:], "do not follow the scores"),
])
def test_a_ranking_that_does_not_follow_its_scores_or_budget_is_refused(tmp_path, rows, message):
    with pytest.raises(v.Mismatch, match=message):
        v.stored_rankings(scores_file(tmp_path / "s.sqlite", rows))


def test_comparison_treats_equal_nan_as_equal_and_any_changed_number_as_different():
    stored = json.loads(json.dumps({"mean": float("nan"), "days": [0.5, 0.25]}))
    assert v.canonical({"days": [0.5, 0.25], "mean": float("nan")}) == v.canonical(stored)
    assert v.canonical({"days": [0.5, 0.26], "mean": float("nan")}) != v.canonical(stored)


def test_a_models_file_not_named_in_the_freeze_record_is_refused_before_it_is_loaded(tmp_path):
    (tmp_path / v.MODELS).write_bytes(b"not the frozen models")    # would fail to unpickle if it were loaded
    with pytest.raises(v.Mismatch, match="not the file named"):
        v.frozen_scores(tmp_path, tmp_path / "s.sqlite")
