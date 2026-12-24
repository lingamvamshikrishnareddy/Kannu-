#!/usr/bin/env bash
# Installs the Pehrio connector on Linux as a systemd service. Run: sudo ./install.sh
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Run this with sudo."; exit 1; }

PY=""
for p in python3.13 python3.12 python3.11 python3; do
  if command -v "$p" >/dev/null && "$p" -c 'import sys, venv; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 13))' 2>/dev/null; then
    PY=$p; break
  fi
done
[ -n "$PY" ] || { echo "Python 3.11, 3.12 or 3.13 with venv is needed (Debian/Ubuntu: apt install python3 python3-venv)."; exit 1; }

APP=/opt/pehrio-connector
export PEHRIO_HOME=/var/lib/pehrio
id pehrio >/dev/null 2>&1 || useradd --system --home-dir "$PEHRIO_HOME" --shell /usr/sbin/nologin pehrio
install -d -o pehrio -g pehrio -m 700 "$PEHRIO_HOME"
systemctl stop pehrio-connector 2>/dev/null || true

echo "Installing (this downloads about 400 MB the first time)..."
"$PY" -m venv "$APP"
"$APP/bin/pip" install --quiet --upgrade pip
"$APP/bin/pip" install --quiet .
as_pehrio() { runuser -u pehrio -- env PEHRIO_HOME="$PEHRIO_HOME" "$APP/bin/pehrio-connector" "$@"; }
as_pehrio models
if [ ! -f "$PEHRIO_HOME/credentials.json" ] || [ $# -gt 0 ]; then as_pehrio pair "$@"; fi

cat > /etc/systemd/system/pehrio-connector.service <<UNIT
[Unit]
Description=Pehrio connector
Wants=network-online.target
After=network-online.target

[Service]
User=pehrio
Environment=PEHRIO_HOME=$PEHRIO_HOME
ExecStart=$APP/bin/pehrio-connector run
Restart=always
RestartSec=15
RestartPreventExitStatus=3
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=$PEHRIO_HOME

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now pehrio-connector
echo "Done. The connector is running and starts with this computer."
echo "Log: journalctl -u pehrio-connector -f"
