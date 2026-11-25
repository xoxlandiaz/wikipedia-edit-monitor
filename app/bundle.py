"""Model bundle of the live application: the main Q2 models and the lagged-cluster models.

`python -m app build-models` extracts them from `data/analysis`, so the application does not need the full
training run. A small JSON file next to it holds the SHA256, the library versions and whether Q2 was frozen; it is
checked before the models are opened, because opening them runs code (pickle).
"""
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import sklearn

from analysis import db as analysis_db
from analysis import lagged, q1, q2, split

from . import config


class BundleError(Exception):
    pass


@dataclass
class Bundle:
    models: dict        # {wiki: {method: model with .score(frame)}}
    lagged: object      # lagged.Models
    info: dict
    digest: str         # first 12 hex digits of the file hash

    def version(self, wiki, method):
        return f"live-{wiki}-{method}-{self.digest}"


def record_path(path):
    return Path(path).with_suffix(".json")


def build(analysis_dir, target, now=None):
    out, target = Path(analysis_dir), Path(target)
    record_file = out / q2.RECORD if (out / q2.RECORD).exists() else out / q2.DRAFT
    if not record_file.exists():
        raise BundleError(f"no Q2 draft or record in {out}; run `python -m analysis.q2` first")
    record = json.loads(record_file.read_text(encoding="utf-8"))
    q2.check_record(out, record)
    lagged_models, _ = lagged.load(out)
    trained = joblib.load(out / q2.MODELS)
    models = {w: {m: trained[w][m] for m in config.METHODS} for w in config.WIKIS}
    built = now or datetime.now(timezone.utc)
    chosen_with = datetime.fromisoformat(record["available_at"]).timestamp()
    info = {"status": "frozen" if record_file.name == q2.RECORD else "draft",
            "built_at": built.isoformat(),
            "fitted_at": datetime.fromisoformat(record["drafted_at"]).timestamp(),
            # the settings need their validation labels, the application needs the file
            "available_at": max(chosen_with, built.timestamp()),
            "train_end_ts": split.TRAIN.end, "q2_models_file_sha256": record["models_file_sha256"],
            "versions": q1.versions(),
            "chosen": {w: {m: c["params"] for m, c in record["wikis"][w]["chosen"].items()} for w in config.WIKIS}}
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    joblib.dump({"models": models, "lagged": lagged_models}, part, compress=("xz", 3))
    info["sha256"] = analysis_db.sha256(part)
    os.replace(part, target)
    record_path(target).write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return info


def load(path=None):
    path = Path(path or config.BUNDLE)
    for p in (path, record_path(path)):
        if not p.is_file():
            raise BundleError(f"{p} is missing; run `python -m app build-models`")
    try:
        info = json.loads(record_path(path).read_text(encoding="utf-8"))
        expected, built_with = info["sha256"], info["versions"]
    except (ValueError, KeyError, TypeError) as exc:
        raise BundleError(f"{record_path(path)} is damaged") from exc
    if analysis_db.sha256(path) != expected:
        raise BundleError(f"{path} does not match {record_path(path).name}: damaged or incomplete download")
    for name, installed in (("sklearn", sklearn.__version__), ("numpy", np.__version__)):
        if built_with.get(name) != installed:
            raise BundleError(f"the bundle was built with {name} {built_with.get(name)}, installed is {installed}; "
                              "install app/requirements.txt")
    raw = joblib.load(path)
    for models in raw["models"].values():
        for m in models.values():
            if hasattr(getattr(m, "model", None), "n_jobs"):
                m.model.n_jobs = 1          # a few edits at a time: starting workers costs more than it saves
    return Bundle(raw["models"], raw["lagged"], info, expected[:12])
