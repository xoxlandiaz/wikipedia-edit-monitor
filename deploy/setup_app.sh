#!/usr/bin/env bash
# Installs or updates the live application on the server (Ubuntu/Debian or AlmaLinux/RHEL). Run with sudo from the
# folder that holds the files of deploy/server_files.txt (APP_MIGRATION.md); only those files are installed. Safe to
# run again after an update of the code: it replaces the code and the libraries, never the data in
# /srv/wikimon/app/data.
# On a first install it does NOT start the service; the service starts only once the live database and its key are
# in place (ConditionPathExists in the unit).
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "run with sudo"; exit 1; fi
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST=/srv/wikimon/app
PYTHON_VERSION=3.15.2                      # the models were stored with this Python and the pinned libraries
export UV_PYTHON_INSTALL_DIR=/opt/wikimon-python UV_LINK_MODE=copy

MANIFEST="$SRC/deploy/server_files.txt"
[[ -f "$MANIFEST" ]] || { echo "$MANIFEST is missing: copy the files as APP_MIGRATION.md says"; exit 1; }
FILES=()
while IFS= read -r f || [[ -n "$f" ]]; do
  [[ -z "$f" || "$f" == \#* || "$f" == deploy/* ]] && continue
  [[ "$f" != /* && "$f" != *..* ]] || { echo "unexpected path in the file list: $f"; exit 1; }
  [[ -e "$SRC/$f" ]] || { echo "$SRC/$f is missing: copy the files again (APP_MIGRATION.md, step 0)"; exit 1; }
  FILES+=("$f")
done < "$MANIFEST"
[[ -f "$SRC/app/model_files/live_models.joblib" && -f "$SRC/app/history_files/history.json" ]] \
  || { echo "the model bundle or the history file is missing in $SRC/app"; exit 1; }
UV="$(command -v uv || { [[ -x /usr/local/bin/uv ]] && echo /usr/local/bin/uv; } || true)"   # sudo on Alma leaves /usr/local/bin out of PATH
[[ -n "$UV" ]] || { echo "uv is needed to install Python $PYTHON_VERSION; see APP_MIGRATION.md, step 0"; exit 1; }

# The collection of the assessed dataset is over: its services must stay off, and nothing here touches its data.
for old in wikimon-collector wikimon-drain; do
  if systemctl is-enabled --quiet "$old" 2>/dev/null || systemctl is-active --quiet "$old" 2>/dev/null; then
    echo "$old (assessed dataset) is enabled or running; the collection and the labels are finished, so stop it first:"
    echo "  sudo systemctl disable --now $old"
    exit 1
  fi
done

# Python and the pinned libraries first, in a new environment beside the old one: this needs the network, and the
# running application is not stopped for it. Wheels only, so that a missing one fails at once instead of a long build.
id wikimon >/dev/null 2>&1 || useradd --system --create-home --home-dir /home/wikimon \
  --shell "$(command -v nologin || echo /sbin/nologin)" wikimon
"$UV" python install --no-bin "$PYTHON_VERSION"
chmod -R a+rX "$UV_PYTHON_INSTALL_DIR"
install -d -o root -g wikimon -m 750 "$DEST"
rm -rf "${DEST:?}/.venv.new"
"$UV" venv --python "$PYTHON_VERSION" "$DEST/.venv.new"
"$UV" pip install --only-binary :all: --compile-bytecode --python "$DEST/.venv.new/bin/python" \
  -r "$SRC/deploy/requirements-server.txt"

# An update: the application is stopped before its code is replaced (also while it waits to be restarted).
WAS_RUNNING=0
if [[ -f /etc/systemd/system/wikimon-app.service ]]; then
  if [[ "$(systemctl is-active wikimon-app 2>/dev/null || true)" =~ ^(active|activating|reloading)$ ]]; then
    WAS_RUNNING=1
  fi
  echo "stopping wikimon-app for the update (the collector closes its session; up to 5 minutes)"
  systemctl stop wikimon-app
  trap 'echo "the update failed; wikimon-app is stopped. Fix the cause and run this script again, then: sudo systemctl start wikimon-app"' ERR
fi

install -d -o wikimon -g wikimon -m 700 "$DEST/data" "$DEST/data/live"
[[ "$(stat -c %U /srv/wikimon)" == wikimon ]] || chmod 755 /srv/wikimon   # made just now: the service must pass it

# Code: replaced as a whole by the files of the list; data is left alone. Code and libraries are owned by root
# (the service only reads them).
for d in app analysis wikimon; do rm -rf "${DEST:?}/$d"; done
for f in "${FILES[@]}"; do
  mkdir -p "$DEST/$(dirname "$f")"
  cp -R --preserve=mode,timestamps "$SRC/$f" "$DEST/$f"     # no SELinux label of the home folder
done
find "$DEST/app" "$DEST/analysis" "$DEST/wikimon" -name __pycache__ -type d -prune -exec rm -rf {} +

# The new environment replaces the old one, so that nothing of an earlier version is left.
rm -rf "${DEST:?}/.venv"
mv "$DEST/.venv.new" "$DEST/.venv"
"$DEST/.venv/bin/python" -m compileall -q "$DEST/app" "$DEST/analysis" "$DEST/wikimon"
chown -R root:root "$DEST/app" "$DEST/analysis" "$DEST/wikimon" "$DEST/.venv"
chmod -R u=rwX,go=rX "$DEST/app" "$DEST/analysis" "$DEST/wikimon" "$DEST/.venv"
command -v restorecon >/dev/null && restorecon -R "$UV_PYTHON_INSTALL_DIR" "$DEST" || true

# The bundle (and the supervised file, if present) checks its own hash and the library versions it was built with.
( cd "$DEST" && sudo -u wikimon "$DEST/.venv/bin/python" -c \
  'from app import bundle; b = bundle.load(); print("models", b.info["status"], b.digest, "methods:", *b.methods)' )

timedatectl set-ntp true || true
install -m 644 "$SRC/deploy/wikimon-app.service" /etc/systemd/system/wikimon-app.service
systemctl daemon-reload
systemctl reset-failed wikimon-app 2>/dev/null || true
systemctl enable wikimon-app.service
trap - ERR

echo
df -hP "$DEST" | tail -1 | awk '{print "free disk: " $4 " (the live database grows about 160 MB a day)"}'
free -m | awk '/Mem:/ {print "memory: " $2 " MB in total, " $7 " MB available (the application needs about 500 MB)"}'
if [[ ! -f "$DEST/data/live/live.sqlite" || ! -f "$DEST/data/live/hmac.key" ]]; then
  echo "Ready. Next: copy the live database and its key into $DEST/data/live (APP_MIGRATION.md, step 2)."
  echo "The service is enabled but will not start without them."
elif [[ $WAS_RUNNING == 1 ]]; then
  systemctl start wikimon-app
  echo "Updated and started again: sudo journalctl -u wikimon-app -f"
else
  echo "Ready. The live database is in place: sudo systemctl start wikimon-app"
fi
