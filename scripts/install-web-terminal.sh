#!/usr/bin/env bash
# OPTIONAL. A terminal in the browser (ttyd + tmux) on your Tailscale address only,
# so you can look after the server from a phone. Run as your normal user, NOT with sudo:
#     sudo apt install -y ttyd tmux && sudo systemctl disable --now ttyd
#     ./scripts/install-web-terminal.sh            # a normal shell
#     ./scripts/install-web-terminal.sh claude     # starts Claude Code, shell when you quit it
# Undo:  systemctl --user disable --now web-terminal
set -eu
[[ $EUID != 0 ]] || { echo "run as your normal user, not with sudo"; exit 1; }
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
START=${1:-}
[[ $START =~ ^[A-Za-z0-9._/-]*$ ]] || { echo "give one command name, e.g. claude"; exit 1; }
for c in ttyd tmux tailscale; do command -v $c >/dev/null || { echo "$c is not installed"; exit 1; }; done
IP=$(tailscale ip -4 | head -1)
[[ -n $IP ]] || { echo "Tailscale has no address yet: sudo tailscale up"; exit 1; }

CONF=$HOME/.config/web-terminal
mkdir -p "$CONF" ~/.config/systemd/user
if [[ ! -f $CONF/env ]]; then       # keep the password when run again
  ( umask 077; echo "TTYD_CRED=$USER:$(python3 -c 'import secrets;print(secrets.token_urlsafe(18))')" > "$CONF/env" )
fi

# Runs in the repo folder, not in ~: see the note in the README about "trust this folder".
cat > "$CONF/start.sh" <<U
#!/bin/bash
cd "$ROOT"
$START
exec bash -l
U
chmod +x "$CONF/start.sh"

cat > ~/.config/systemd/user/web-terminal.service <<U
[Unit]
Description=Web terminal (ttyd + tmux, tailnet only)

[Service]
EnvironmentFile=%h/.config/web-terminal/env
# Bound to the Tailscale address only. Retries until Tailscale is up after a boot.
ExecStart=$(command -v ttyd) -i $IP -p 7681 -W -c \${TTYD_CRED} -t titleFixed=Terminal -t fontSize=15 $(command -v tmux) new -A -s web /bin/bash -l %h/.config/web-terminal/start.sh
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
U
systemctl --user daemon-reload
systemctl --user enable web-terminal.service
systemctl --user restart web-terminal.service
echo "Open http://$IP:7681 on a device in your tailnet."
echo "Login (user:password) is in $CONF/env"
