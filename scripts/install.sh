#!/usr/bin/env bash
# Installs the automation: cron jobs, the staggered-start and task manager services, and the daily health check.
# Run as your normal user (NOT with sudo) from inside the repo:
#     ./scripts/install.sh
# Re-running is safe: old entries from this repo are replaced, not duplicated.
set -eu
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
S=$ROOT/scripts
[[ -f $ROOT/.env ]] || { echo "Create $ROOT/.env first (cp .env.example .env)"; exit 1; }
STATE_DIR=$(grep -m1 '^STATE_DIR=' "$ROOT/.env" | cut -d= -f2- | tr -d "\"'")
STATE_DIR=${STATE_DIR:-$HOME/.local/state/media-server}
mkdir -p "$STATE_DIR"/{power,night-sleep,speedtest,outages,spotify}
TZN=$(grep -m1 '^TZ=' "$ROOT/.env" | cut -d= -f2- | tr -d "\"'")
TZN=${TZN:-UTC}
chmod +x "$S"/*.sh "$S"/*.py "$S"/pool-ok

# --- cron ------------------------------------------------------------------
TAG="# media-server"
L=$STATE_DIR
{
  crontab -l 2>/dev/null | grep -v "$TAG" || true
  echo "0 9 * * *    $S/arr-missing-search.sh $TAG: daily search for anything still missing"
  echo "0 * * * *    $S/stuck-torrent-replacer.py >> $L/stuck-torrent-replacer.log 2>&1 $TAG: replace stuck downloads"
  echo "*/10 * * * * $S/arr-interaction-alert.py >> $L/arr-interaction-alert.log 2>&1 $TAG: auto-fix import problems, alert the rest"
  echo "*/10 * * * * $S/unreleased-guard.py >> $L/unreleased-guard.log 2>&1 $TAG: block fakes of movies and episodes that are not out yet"
  echo "15 * * * *   $S/media-sort.py >> $L/media-sort.log 2>&1 $TAG: sort shows into Anime / Cartoons / TV"
  echo "30 * * * *   $S/seerr-cancel-available.py >> $L/seerr-cancel.log 2>&1 $TAG: close requests that are already available"
  if grep -qE '^LIVE_TV_COUNTRY=[^[:space:]#]' "$ROOT/.env"; then
    echo "20 8 * * *   $S/iptv-list.py >> $L/iptv-list.log 2>&1 $TAG: refresh the free Live TV channels"
  fi
} | crontab -
echo "cron jobs installed:"; crontab -l | grep "$TAG"

# --- staggered start (systemd user service) --------------------------------
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/staggered-start.service <<U
[Unit]
Description=Staggered docker startup (Jellyfin first), crash watchdog and media-disk guard

[Service]
Type=simple
ExecStart=$S/staggered-start.sh
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
U

# --- numbers for the CPU and RAM popups on the dashboard (port 8796, read only)
cat > ~/.config/systemd/user/taskman.service <<U
[Unit]
Description=Per-app CPU and RAM numbers for the Homepage dashboard

[Service]
ExecStart=/usr/bin/python3 -B $S/taskman.py
Restart=always
RestartSec=5
Nice=5

[Install]
WantedBy=default.target
U

# --- daily health check (a timer, so it still runs if the server was off at 09:30)
cat > ~/.config/systemd/user/daily-health.service <<U
[Unit]
Description=Daily server and script health check (Discord report)

[Service]
Type=oneshot
ExecStart=$S/daily-health.py
TimeoutStartSec=2h
U
cat > ~/.config/systemd/user/daily-health.timer <<U
[Unit]
Description=Run the daily health check at 09:30

[Timer]
OnCalendar=*-*-* 09:30:00 $TZN
Persistent=true

[Install]
WantedBy=timers.target
U
systemctl --user daemon-reload
systemctl --user enable --now staggered-start.service taskman.service daily-health.timer
systemctl --user restart taskman.service      # pick up changes when re-running
echo
if [[ $(loginctl show-user "$USER" -p Linger --value 2>/dev/null) != yes ]]; then
  echo "IMPORTANT: run this once so the service also starts at boot without you logging in:"
  echo "    sudo loginctl enable-linger $USER"
fi
echo "Done."
