#!/usr/bin/env bash
# OPTIONAL. Installs night sleep (see night-sleep.sh). Run once:
#     sudo ./scripts/install-night-sleep.sh
# Times come from .env: TZ, SLEEP_AT (default 23:00), WAKE_AT (default 07:30).
# Undo:  sudo systemctl disable --now night-sleep.timer night-sleep-boot.service
set -eu
[[ $EUID == 0 ]] || { echo "run with sudo"; exit 1; }
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
envv() { grep -m1 "^$1=" "$ROOT/.env" 2>/dev/null | cut -d= -f2- | tr -d "\"'"; }
TZN=$(envv TZ); TZN=${TZN:-UTC}
SLEEP_AT=$(envv SLEEP_AT); SLEEP_AT=${SLEEP_AT:-23:00}
WARN_AT=$(date -d "$SLEEP_AT 10 minutes ago" +%H:%M)

cat > /etc/systemd/system/night-sleep.service <<U
[Unit]
Description=Night sleep (warn, suspend, RTC wake)

[Service]
Type=oneshot
ExecStart=$ROOT/scripts/night-sleep.sh
TimeoutStartSec=3h
U
cat > /etc/systemd/system/night-sleep.timer <<U
[Unit]
Description=Night sleep: warn at $WARN_AT, suspend at $SLEEP_AT ($TZN)

[Timer]
OnCalendar=*-*-* $WARN_AT:00 $TZN
Persistent=false

[Install]
WantedBy=timers.target
U
cat > /etc/systemd/system/night-sleep-boot.service <<U
[Unit]
Description=Night sleep after a night-time boot (power came back at night)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
ExecStart=$ROOT/scripts/night-sleep.sh boot

[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload
systemctl enable --now night-sleep.timer
systemctl enable night-sleep-boot.service
# Check the RTC alarm works on this motherboard (sets and clears a test alarm).
rtcwake -m no -s 3600 >/dev/null && echo "RTC wake alarm: OK" && rtcwake -m disable >/dev/null
systemctl list-timers night-sleep.timer --no-pager | head -2
