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
    supervised: dict = None             # record of the supervised file, if it was loaded
    supervised_digest: str = None

    @property
    def methods(self):
        """The methods this bundle scores with: the Q2 ones, then the supervised ones if present."""
        return config.METHODS + (config.SUPERVISED if self.supervised else ())

    def version(self, wiki, method):
        digest = self.supervised_digest if method in config.SUPERVISED else self.digest
        return f"live-{wiki}-{method}-{digest}"

    def available_at(self, method):
        """Edits received before this time are never scored with the method."""
        return (self.supervised if method in config.SUPERVISED else self.info)["available_at"]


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


def build_supervised(analysis_dir, target, now=None):
    """The frozen supervised models (analysis.supervised) as a file of their own, next to the Q2 bundle."""
    from analysis import supervised
    out, target = Path(analysis_dir), Path(target)
    if not (out / supervised.RECORD).exists():
        raise BundleError(f"{out / supervised.RECORD} is missing: freeze the supervised models first")
    record = json.loads((out / supervised.RECORD).read_text(encoding="utf-8"))
    if analysis_db.sha256(out / supervised.MODELS) != record["models_file_sha256"]:
        raise BundleError(f"{supervised.MODELS} does not belong to {supervised.RECORD}")
    trained = joblib.load(out / supervised.MODELS)
    built = now or datetime.now(timezone.utc)
    info = {"status": "frozen", "frozen_at": record["frozen_at"], "built_at": built.isoformat(),
            # the models existed from the freeze on; the application can use them once this file exists
            "available_at": max(datetime.fromisoformat(record["available_at"]).timestamp(), built.timestamp()),
            "fitted_at": datetime.fromisoformat(record["drafted_at"]).timestamp(),
            "supervised_models_file_sha256": record["models_file_sha256"],
            "q2_models_file_sha256": record["q2_models_file_sha256"], "versions": q1.versions(),
            "chosen": {w: {m: c["params"] for m, c in record["wikis"][w]["chosen"].items()} for w in config.WIKIS}}
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    joblib.dump({w: {m: trained[w][m] for m in config.SUPERVISED} for w in config.WIKIS}, part, compress=("xz", 3))
    info["sha256"] = analysis_db.sha256(part)
    os.replace(part, target)
    record_path(target).write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return info


def _checked(path):
    """The record of a model file, after its hash and library versions are checked (opening a pickle runs code)."""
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
            raise BundleError(f"{path.name} was built with {name} {built_with.get(name)}, installed is {installed}; "
                              "install app/requirements.txt")
    return info


def load(path=None, supervised=None):
    """The Q2 bundle and, if `supervised` names an existing file (by default, when `path` is not given, the one in
    app/model_files), the supervised models next to it."""
    if path is None and supervised is None:
        supervised = config.SUPERVISED_BUNDLE
    path = Path(path or config.BUNDLE)
    info = _checked(path)
    raw = joblib.load(path)
    for models in raw["models"].values():
        for m in models.values():
            if hasattr(getattr(m, "model", None), "n_jobs"):
                m.model.n_jobs = 1          # a few edits at a time: starting workers costs more than it saves
    loaded = Bundle(raw["models"], raw["lagged"], info, info["sha256"][:12])
    if supervised is not None and Path(supervised).is_file():
        extra = _checked(Path(supervised))
        if extra.get("q2_models_file_sha256") != info.get("q2_models_file_sha256"):
            raise BundleError("the supervised models were compared against other Q2 models than this bundle holds")
        for wiki, models in joblib.load(supervised).items():
            loaded.models[wiki].update(models)
        loaded.supervised, loaded.supervised_digest = extra, extra["sha256"][:12]
    return loaded
