#!/usr/bin/env bash
# Opens the page of the live application to the local network of the server, with sign-in and HTTPS:
#   sudo bash deploy/setup_lan.sh <the server's private IPv4 address in the local network>
# Run it after setup_app.sh and after the password was set. It makes a certificate for that address (kept in
# /srv/wikimon/app/data/live, never in git), writes the address to /etc/wikimon-app.env (read by the service, never in
# git), and lets only the local network reach the port. Safe to run again, also with a new address.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "run with sudo"; exit 1; fi
[[ $# -eq 1 ]] || { echo "usage: sudo bash $0 <private IPv4 address of this server>"; exit 1; }
DEST=/srv/wikimon/app
LIVE="$DEST/data/live"
PORT=8765
PY="$DEST/.venv/bin/python"
[[ -x "$PY" && -d "$LIVE" ]] || { echo "run setup_app.sh first"; exit 1; }
command -v openssl >/dev/null || { echo "openssl is needed (dnf install openssl or apt-get install openssl)"; exit 1; }
# The password first: with a network address and no account the application refuses to start.
if [[ ! -f "$LIVE/login.json" ]]; then
  echo "set the password first, then run this script again:"
  echo "  cd $DEST && sudo -u wikimon .venv/bin/python -m app set-password"
  exit 1
fi

# The application's own rule: a private IPv4 address of a local network (-I: nothing from the current folder).
ADDRESS="$("$PY" -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from app import login
try:
    print(login.check_host(sys.argv[2]))
except login.LoginError as exc:
    sys.exit(str(exc))' "$DEST" "$1")"
read -r IFACE CIDR < <(ip -o -4 addr show | awk -v a="$ADDRESS" '{split($4, p, "/"); if (p[1] == a) {print $2, $4; exit}}') || true
[[ -n "${CIDR:-}" ]] || { echo "$ADDRESS is not an address of this server; see: ip -4 -o addr show"; exit 1; }
NETWORK="$("$PY" -I -c 'import ipaddress, sys; print(ipaddress.ip_interface(sys.argv[1]).network)' "$CIDR")"

# Certificate for this address, 127.0.0.1 and localhost, made in a folder only root can use and then put in place
# (install replaces the target, it never writes through a link the service could have left there).
CERT="$LIVE/tls.crt" KEY="$LIVE/tls.key"
if [[ -f "$CERT" && ! -L "$CERT" && -f "$KEY" && ! -L "$KEY" ]] \
   && openssl x509 -in "$CERT" -noout -ext subjectAltName 2>/dev/null | grep -qF "IP Address:$ADDRESS" \
   && openssl x509 -in "$CERT" -noout -checkend $((30 * 86400)) >/dev/null; then
  echo "certificate for $ADDRESS kept"
else
  WORK="$(mktemp -d)"
  trap 'rm -rf "$WORK"' EXIT
  cat > "$WORK/req.conf" <<EOF
[req]
distinguished_name = dn
prompt = no
x509_extensions = ext
[dn]
CN = Wikipedia Edit Behaviour Monitor
[ext]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = IP:$ADDRESS,IP:127.0.0.1,DNS:localhost
EOF
  ( umask 077 && openssl req -x509 -config "$WORK/req.conf" -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
      -nodes -days 400 -keyout "$WORK/tls.key" -out "$WORK/tls.crt" )
  install -o wikimon -g wikimon -m 600 "$WORK/tls.key" "$KEY"
  install -o wikimon -g wikimon -m 644 "$WORK/tls.crt" "$CERT"
  echo "certificate made for $ADDRESS, 127.0.0.1 and localhost"
fi

printf 'WIKIMON_APP_ARGS=--host %s\n' "$ADDRESS" > /etc/wikimon-app.env.new
install -o root -g root -m 644 /etc/wikimon-app.env.new /etc/wikimon-app.env
rm -f /etc/wikimon-app.env.new

# Only the local network may reach the port; rules of an earlier network for this port are removed.
if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
  ZONE="$(firewall-cmd --get-zone-of-interface="$IFACE" 2>/dev/null || firewall-cmd --get-default-zone)"
  RULE="rule family=\"ipv4\" source address=\"$NETWORK\" port port=\"$PORT\" protocol=\"tcp\" accept"
  for z in $(printf '%s\n' "$ZONE" "$(firewall-cmd --get-default-zone)" | sort -u); do
    while IFS= read -r old; do              # rules of an earlier run for this port: another network or zone
      [[ "$old" == *"port=\"$PORT\""* && "$old" == *"accept"* ]] || continue
      [[ "$z" == "$ZONE" && "$old" == *"address=\"$NETWORK\""* ]] && continue
      firewall-cmd --permanent --zone="$z" --remove-rich-rule="$old" >/dev/null
      echo "firewalld (zone $z): removed the earlier rule: $old"
    done < <(firewall-cmd --permanent --zone="$z" --list-rich-rules)
  done
  firewall-cmd --permanent --zone="$ZONE" --query-rich-rule="$RULE" >/dev/null 2>&1 \
    || firewall-cmd --permanent --zone="$ZONE" --add-rich-rule="$RULE" >/dev/null
  firewall-cmd --reload >/dev/null
  echo "firewalld (zone $ZONE): port $PORT open for $NETWORK only"
elif command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  ufw allow from "$NETWORK" to any port "$PORT" proto tcp >/dev/null
  echo "ufw: port $PORT open for $NETWORK only (remove rules of an earlier network with: ufw status numbered)"
else
  echo "WARNING: no active firewall found; anybody who can reach $ADDRESS can reach the sign-in page"
fi

echo
echo "certificate fingerprint (compare it with the one the browser shows):"
openssl x509 -in "$CERT" -noout -fingerprint -sha256 | sed 's/^/  /'
if systemctl is-active --quiet wikimon-app; then
  systemctl restart wikimon-app
  echo "restarted; open https://$ADDRESS:$PORT/"
else
  echo "Ready: sudo systemctl start wikimon-app, then open https://$ADDRESS:$PORT/"
fi
