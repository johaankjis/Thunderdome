#!/bin/bash
# Johaan runs this in his own terminal to give fighter A a new Claude login.
#   claude-login.sh new    sign in through a browser. Claude Code prints a token
#   claude-login.sh save   paste that token. It is never shown, and goes only to fighter A
set -euo pipefail
cd "$(dirname "$0")"
on() { ./tdfly sprites exec -o personal -s td-fighter-a --tty --no-port-forward -- sudo "$@"; }
quiet() { timeout 30 ./tdfly sprites exec -o personal -s td-fighter-a --no-port-forward --no-stdin -- sudo "$@" >/dev/null 2>&1; }
# Fighter A can be asleep, or in Fly's "error" state, where a restore can fail once and then work.
# Start it, restore, and prove it answers with no login on it. All of this happens before asking for the token.
clean_start() {
  local try
  for try in 1 2 3; do
    echo "Preparing fighter A, try $try of 3. This can take a minute."
    timeout 60 ./tdfly sprites start -o personal td-fighter-a >/dev/null 2>&1 || true  # Fails harmlessly if already running.
    if timeout 120 ./tdfly sprites restore -o personal -s td-fighter-a --yes grade-0b3-v2 && quiet /opt/td/bin/td-check-clean; then echo "Fighter A is ready."; return; fi
    sleep 5
  done
  echo "Fighter A did not start cleanly. Nothing was saved. Keep the token and report the preparation error."; exit 1
}
case "${1:-}" in
  new) ./tdfly sprites network-policy set -o personal td-fighter-a --file policy/claude.json --yes; on /opt/td/bin/td-fight 900 claude setup-token ;;
  save)
    # Start from the clean checkpoint, so only the token is added.
    clean_start
    set +x
    token=""
    echo "Paste the whole OAuth token, then press Enter twice. Input is hidden."
    while IFS= read -rs line </dev/tty; do
      line="${line//[[:space:]]/}"
      if [ -z "$line" ] && [ -n "$token" ]; then break; fi
      token+="$line"
    done
    [[ "$token" =~ ^sk-ant-oat01-[A-Za-z0-9_-]+$ && ${#token} -ge 100 ]] ||
      { echo "NOT SAVED: expected the complete OAuth token from setup-token."; exit 1; }
    printf '%s\n' "$token" | ./tdfly sprites exec -o personal -s td-fighter-a --no-port-forward --stdin -- sudo bash -c '
      set -eu
      umask 077
      IFS= read -r token
      [[ "$token" =~ ^sk-ant-oat01-[A-Za-z0-9_-]+$ && ${#token} -ge 100 ]]
      printf "CLAUDE_CODE_OAUTH_TOKEN=%s\n" "$token" > /etc/td/claude.env
      sync
    '
    unset token line
    quiet test -s /etc/td/claude.env && echo "Confirmed: the token is on fighter A." || { echo "NOT CONFIRMED: check fighter A."; exit 1; } ;;
  *) echo "Usage: claude-login.sh new | save"; exit 2 ;;
esac
