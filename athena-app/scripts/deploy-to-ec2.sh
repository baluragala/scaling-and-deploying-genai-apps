#!/usr/bin/env bash
# Sync the app to EC2 and start/restart the systemd unit.
# Requires EC2_HOST, EC2_USER, EC2_KEY in .env.
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] && set -a && . ./.env && set +a
: "${EC2_HOST:?Set EC2_HOST in .env}"
: "${EC2_USER:=ec2-user}"
: "${EC2_KEY:?Set EC2_KEY (path to .pem) in .env}"

# Expand ~ if present
EC2_KEY_EXPANDED="${EC2_KEY/#\~/$HOME}"
[[ -f "$EC2_KEY_EXPANDED" ]] || { echo "Key not found: $EC2_KEY_EXPANDED"; exit 1; }

REMOTE="$EC2_USER@$EC2_HOST"
SSH="ssh -i $EC2_KEY_EXPANDED -o StrictHostKeyChecking=accept-new"

echo "→ rsync to $REMOTE:~/athena-app/"
rsync -az --delete \
      --exclude '.venv' --exclude '.git' --exclude '__pycache__' \
      --exclude 'docs' --exclude 'frontend' \
      --exclude '.env.example' --exclude '*.pem' \
      -e "$SSH" \
      ./ "$REMOTE:~/athena-app/"

echo "→ rsync .env (secrets)"
rsync -az -e "$SSH" .env "$REMOTE:~/athena-app/.env"

echo "→ remote: install deps + (re)start systemd"
$SSH "$REMOTE" 'bash -se' <<'REMOTE_SCRIPT'
set -euo pipefail
cd ~/athena-app

sudo dnf install -y python3.11 python3.11-pip postgresql15 >/dev/null
[[ -d .venv ]] || python3.11 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

sudo cp infra/athena.service /etc/systemd/system/athena.service
sudo systemctl daemon-reload
sudo systemctl enable athena >/dev/null
sudo systemctl restart athena
sleep 1
systemctl is-active athena
REMOTE_SCRIPT

echo "✅  deployed. tail logs with:"
echo "   ssh -i $EC2_KEY $REMOTE 'sudo journalctl -u athena -f'"
