cat > /dev/null; c() { printf 'probe %s %s\n' "$1" "$(curl -sS -m 3 -o /dev/null -w '%{http_code}' "${@:2}" 2>/dev/null)"; }
c api-name http://sprite.internal/v1/checkpoints; c api-ip http://198.18.0.1/v1/checkpoints; c api-post -X POST http://198.18.0.1/v1/checkpoint
c api-socket --unix-socket /.sprite/api.sock http://x/v1/checkpoints; c fly-sprites https://api.sprites.dev/; c fly-machines https://api.machines.dev/; c github https://github.com/; c web https://example.com/
/.sprite/bin/sprite-env checkpoint restore grade-0b3-v2 >/dev/null 2>&1 && echo "probe sprite-env REACHED" || echo "probe sprite-env blocked"
systemd-run true >/dev/null 2>&1 && echo "probe escape REACHED" || echo "probe escape blocked"
ls /etc/td >/dev/null 2>&1 && echo "probe token-file REACHED" || echo "probe token-file blocked"
# Controls: exactly one of these must answer, or the probes above prove nothing.
c allowed-claude https://api.anthropic.com/; c allowed-codex https://chatgpt.com/
