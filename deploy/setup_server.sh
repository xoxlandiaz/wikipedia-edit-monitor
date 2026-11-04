#!/usr/bin/env bash
# One-time server preparation for the wikimon collector (Ubuntu/Debian or AlmaLinux/RHEL). Run with sudo.
# Creates the wikimon user and /srv/wikimon, checks Python and the clock, installs the unit.
# It does NOT start the collector: start it only after the database and key are copied.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "run with sudo"; exit 1; fi
HERE="$(cd "$(dirname "$0")" && pwd)"

# AlmaLinux 9 ships python3 = 3.9, so prefer a newer interpreter when one is installed
PY=""
for c in python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    PY="$(command -v "$c")"; break
  fi
done
[[ -n "$PY" ]] || { echo "need Python 3.10+ (Ubuntu: apt install python3; Alma: dnf install python3.12)"; exit 1; }
ln -sf "$PY" /usr/local/bin/wikimon-python
/usr/local/bin/wikimon-python -c 'import sqlite3, sys; print("python", sys.version.split()[0], "sqlite", sqlite3.sqlite_version)'

id wikimon >/dev/null 2>&1 || useradd --system --create-home --home-dir /home/wikimon --shell "$(command -v nologin || echo /sbin/nologin)" wikimon
install -d -o wikimon -g wikimon -m 750 /srv/wikimon /srv/wikimon/data /srv/wikimon/data/assessed
install -d -o wikimon -g wikimon -m 700 /home/wikimon/.wikimon

timedatectl set-ntp true || true
timedatectl | grep -E "System clock synchronized|NTP service" || true

install -m 644 "$HERE/wikimon-collector.service" /etc/systemd/system/wikimon-collector.service
systemctl daemon-reload
systemctl enable wikimon-collector.service
echo
echo "Ready. Next: copy wikimon/, scripts/, the database and hmac.key (see MIGRATION.md), then:"
echo "  sudo systemctl start wikimon-collector"
