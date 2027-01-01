#!/usr/bin/env bash
# OPTIONAL. Installs night sleep (see night-sleepd.py). Run once:
#     sudo ./scripts/install-night-sleep.sh
# Times come from .env: TZ, SLEEP_AT (default 23:00), WAKE_AT (default 07:30).
# These are starting values: the Settings on the page (port 8797) replace them. Replaces the older timer-based version.
# Undo:  sudo systemctl disable --now night-sleep.service
set -eu
[[ $EUID == 0 ]] || { echo "run with sudo"; exit 1; }
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
[[ -f $ROOT/.env ]] || { echo "Create $ROOT/.env first (cp .env.example .env)"; exit 1; }

# Check the RTC alarm works on this motherboard (sets and clears a test alarm, does not sleep).
rtcwake -m no -s 3600 >/dev/null || { echo "This machine can't set a wake-up alarm, not installing."; exit 1; }
rtcwake -m disable >/dev/null
echo "RTC wake alarm: OK"

systemctl disable --now night-sleep.timer night-sleep-boot.service 2>/dev/null || true   # older version
rm -f /etc/systemd/system/night-sleep.timer /etc/systemd/system/night-sleep-boot.service

cat > /etc/systemd/system/night-sleep.service <<U
[Unit]
Description=Night sleep scheduler (warn, suspend, RTC wake; controlled from port 8797)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 -B $ROOT/scripts/night-sleepd.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload
systemctl enable night-sleep.service
systemctl restart night-sleep.service
sleep 4
systemctl --no-pager --lines=5 status night-sleep.service | head -12
echo
echo "Now start the control page (as your normal user):  docker compose --profile night-sleep up -d"
