"""The server files of the live application agree with the code, and keep it away from the assessed data."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app import collecting, config

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "deploy"
SERVER_ROOT = Path("/srv/wikimon/app")          # config.ROOT on the server
RECORD = json.loads((config.BUNDLE.parent / "live_models.json").read_text())


def listed():
    lines = (DEPLOY / "server_files.txt").read_text().splitlines()
    return [line for line in lines if line and not line.startswith("#")]


def pins(path):
    """name -> version of a requirements file, following its -r includes."""
    out = {}
    for line in Path(path).read_text().splitlines():
        line = line.split("#")[0].strip()
        if line.startswith("-r "):
            out.update(pins(Path(path).parent / line[3:].strip()))
        elif "==" in line:
            name, version = line.split("==")
            out[name.strip().lower()] = version.strip()
    return out


def directives(name="wikimon-app.service"):
    lines = (DEPLOY / name).read_text().splitlines()
    return [tuple(line.split("=", 1)) for line in lines if "=" in line and not line.startswith("#")]


def unit(name="wikimon-app.service"):
    return dict(directives(name))


def script():
    return (DEPLOY / "setup_app.sh").read_text()


def test_the_service_runs_the_application_with_its_own_data_only():
    u = unit()
    assert u["ExecStart"] == "/srv/wikimon/app/.venv/bin/python -m app run --port 8765 $WIKIMON_APP_ARGS"
    assert Path(u["WorkingDirectory"]) == SERVER_ROOT and u["User"] == "wikimon"
    assert u["ProtectSystem"] == "strict" and u["ProtectHome"] == "true" and u["UMask"] == "0077"
    assert Path(u["ReadWritePaths"]) == SERVER_ROOT / config.LIVE_DB.parent.parent.relative_to(config.ROOT)


def test_the_assessed_data_is_hidden_from_the_service():
    hidden = [Path(v.lstrip("-")) for k, v in directives() if k == "InaccessiblePaths"]
    for old in ("wikimon-collector.service", "wikimon-drain.service"):
        assessed = Path(unit(old)["ReadWritePaths"])
        assert assessed in hidden and not Path(unit()["ReadWritePaths"]).is_relative_to(assessed)


def test_the_service_starts_only_with_the_moved_database_and_its_key():
    needed = [Path(v) for k, v in directives() if k == "ConditionPathExists"]
    assert needed == [SERVER_ROOT / config.LIVE_DB.relative_to(config.ROOT),
                      SERVER_ROOT / config.KEY_FILE.relative_to(config.ROOT)]


def test_the_service_lets_the_collector_close_its_session_and_does_not_restart_for_ever():
    u = unit()
    assert u["KillSignal"] == "SIGINT" and int(u["TimeoutStopSec"]) > 2 * (collecting.JOIN_S + 10)
    assert u["Restart"] == "always" and int(u["StartLimitBurst"]) >= 3 and u["StartLimitIntervalSec"]


def test_the_network_address_comes_from_a_server_file_that_the_lan_script_writes():
    assert unit()["EnvironmentFile"] == "-/etc/wikimon-app.env"           # optional: without it, 127.0.0.1 only
    lan = (DEPLOY / "setup_lan.sh").read_text()
    assert "printf 'WIKIMON_APP_ARGS=--host %s\\n'" in lan and " /etc/wikimon-app.env.new /etc/wikimon-app.env" in lan
    assert '"$PY" -I -c' in lan and "basicConstraints = critical,CA:FALSE" in lan
    assert '"$LIVE/login.json"' in lan and Path(config.LOGIN_FILE).parent == config.LIVE_DB.parent
    for name in (config.TLS_CERT, config.TLS_KEY):
        assert f'$LIVE/{name.name}' in lan
    assert "PORT=8765" in lan and "--port 8765" in unit()["ExecStart"]


def test_the_script_installs_the_python_the_models_were_stored_with():
    assert re.search(r"^PYTHON_VERSION=(\S+)", script(), re.M).group(1) == RECORD["versions"]["python"]


def test_the_server_libraries_are_the_ones_the_models_were_stored_with():
    server = pins(DEPLOY / "requirements-server.txt")
    pinned = pins(REPO / "app" / "requirements.txt")
    for name in ("numpy", "pandas", "scipy", "flask", "werkzeug", "joblib", "scikit-learn"):
        assert server[name] == pinned[name], name
    for name in ("numpy", "pandas", "scipy", "sklearn"):
        assert server["scikit-learn" if name == "sklearn" else name] == RECORD["versions"][name]
    assert not {"statsmodels", "matplotlib", "pytest"} & set(server)


def test_the_script_refuses_while_the_assessed_services_are_on():
    assert "for old in wikimon-collector wikimon-drain" in script()
    assert "systemctl enable wikimon-app.service" in script()


def test_the_instructions_use_the_same_port_and_folder():
    text = (DEPLOY / "APP_MIGRATION.md").read_text()
    assert "-L 8765:127.0.0.1:8765" in text and "/srv/wikimon/app/data/live/live.sqlite" in text
    assert "--files-from=deploy/server_files.txt" in text


def test_the_file_list_holds_no_tests_data_secrets_or_hidden_files():
    files = listed()
    shipped = []
    for f in files:
        assert f == f.strip() and "\r" not in f and not f.startswith("/") and ".." not in f, repr(f)
        assert (REPO / f).exists(), f
        assert "tests" not in Path(f).parts and not f.startswith(("data", "snapshot", "docs"))
        assert not f.endswith((".sqlite", ".key", ".db", ".log"))
        inside = [p for p in (REPO / f).rglob("*") if p.is_file() and "__pycache__" not in p.parts] \
            if (REPO / f).is_dir() else [REPO / f]
        shipped += [str(p.relative_to(REPO)) for p in inside]
    assert not [f for f in shipped if Path(f).name.startswith(".")]          # no .DS_Store or other hidden file
    if (REPO / ".git").exists():                                              # nothing that git keeps out (data, keys)
        ignored = subprocess.run(["git", "check-ignore", "--no-index", *shipped], cwd=REPO, capture_output=True, text=True)
        assert ignored.stdout == ""
    folders = [f for f in files if (REPO / f).is_dir()]
    assert not [f for f in files for d in folders if f != d and Path(f).is_relative_to(d)]
    assert len(files) == len(set(files))
    assert "deploy/setup_app.sh" in files and "deploy/wikimon-app.service" in files


def test_the_application_runs_from_the_listed_files_alone(tmp_path):
    for f in listed():
        source, target = REPO / f, tmp_path / f
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(source, target)
    code = """
import json, sys
import app.__main__, app.web, app.collecting, app.scoring, app.live_charts, app.login
from app import bundle, history
b = bundle.load()
history.load()
ours = {n: m.__file__ for n, m in list(sys.modules.items())
        if n.split(".")[0] in ("app", "analysis", "wikimon") and getattr(m, "__file__", None)}
print(json.dumps({"files": ours, "status": b.info["status"],
                  "extra": sorted(m for m in ("statsmodels", "matplotlib", "pytest") if m in sys.modules)}))
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    run = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    seen = json.loads(run.stdout.splitlines()[-1])
    assert {"app", "analysis", "wikimon"} <= set(seen["files"])
    assert all(Path(f).is_relative_to(tmp_path) for f in seen["files"].values())   # the copy, not the repository
    assert seen["status"] == "frozen" and seen["extra"] == []  # no analysis-only library is needed
    helped = subprocess.run([sys.executable, "-m", "app", "--help"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert helped.returncode == 0 and "run" in helped.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_the_scripts_are_valid_bash():
    for name in ("setup_app.sh", "setup_lan.sh"):
        assert subprocess.run(["bash", "-n", str(DEPLOY / name)]).returncode == 0, name
