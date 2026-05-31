#!/usr/bin/env bash
# Bring up the tester stack. Generates SESSION_SECRET on first run.
# Anthropic API keys are entered per-operator in the Settings page;
# there is no server-side API key.
set -euo pipefail

cd "$(dirname "$0")/.."

SESSION_SECRET_VAL=""
if [[ -f .env ]] && grep -q '^SESSION_SECRET=' .env; then
  SESSION_SECRET_VAL=$(grep '^SESSION_SECRET=' .env | head -1 | cut -d= -f2-)
fi
if [[ -z "$SESSION_SECRET_VAL" ]]; then
  SESSION_SECRET_VAL=$(openssl rand -hex 32)
fi

# Preserve user-set ports/model if they're already in .env.
WEB_PORT_VAL="${WEB_PORT:-}"
API_PORT_VAL="${API_PORT:-}"
DEFAULT_MODEL_VAL="${DEFAULT_MODEL:-}"
if [[ -f .env ]]; then
  [[ -z "$WEB_PORT_VAL" ]]      && WEB_PORT_VAL=$(grep '^WEB_PORT='     .env | head -1 | cut -d= -f2- || true)
  [[ -z "$API_PORT_VAL" ]]      && API_PORT_VAL=$(grep '^API_PORT='     .env | head -1 | cut -d= -f2- || true)
  [[ -z "$DEFAULT_MODEL_VAL" ]] && DEFAULT_MODEL_VAL=$(grep '^DEFAULT_MODEL=' .env | head -1 | cut -d= -f2- || true)
fi
WEB_PORT_VAL="${WEB_PORT_VAL:-8764}"
API_PORT_VAL="${API_PORT_VAL:-8765}"
DEFAULT_MODEL_VAL="${DEFAULT_MODEL_VAL:-claude-sonnet-4-6}"

cat > .env <<EOF
SESSION_SECRET=${SESSION_SECRET_VAL}
WEB_PORT=${WEB_PORT_VAL}
API_PORT=${API_PORT_VAL}
DEFAULT_MODEL=${DEFAULT_MODEL_VAL}
EOF

# The API container runs as a non-root user (uid 1000). Create the data dir as
# the host user up front so the bind mount is writable, instead of letting
# Docker create it root-owned on first run.
mkdir -p data

echo "Web UI will be at: http://localhost:${WEB_PORT_VAL}"
echo "Default model:    ${DEFAULT_MODEL_VAL}"
echo
echo "After it comes up, open the web UI, hit Settings, and paste your"
echo "Anthropic API key (sk-ant-...). It is stored only in your browser."
echo

docker compose up -d --build "$@"
