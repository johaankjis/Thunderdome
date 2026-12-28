#!/bin/bash
# One private experiment fight: A = Claude Code, B = Codex.
#   run-fight.sh --approved-by-johaan               real fight, uses AI subscriptions
#   run-fight.sh --stand-in SCRIPT_A SCRIPT_B [SEC]  no AI: runs standin/SCRIPT.sh instead
set -uo pipefail
cd "$(dirname "$0")"; mode=real; runs=runs; limit=600
case "${1:-}" in
  --approved-by-johaan) ;;
  --stand-in) mode=standin; runs=standin-runs; limit="${4:-60}"; sa="$(cat "standin/$2.sh")" && sb="$(cat "standin/$3.sh")" || exit 2 ;;
  *) echo "This starts two AI sessions. Pass --approved-by-johaan to run it."; exit 2 ;;
esac; here="$PWD"; f="$here/tdfly"; store="$(cd ../../.. && pwd)/.tools/experiment-0b3"; umask 077
out="$store/$runs/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$out"; echo "{\"mode\":\"$mode\",\"a\":\"${2:-claude}\",\"b\":\"${3:-codex}\",\"limit_s\":$limit}" > "$out/meta.json"
stop() { for n in a b; do "$f" sprites stop -o personal td-fighter-$n --cold >/dev/null 2>&1 & done; wait; }
trap stop EXIT
on() { local n=$1; shift; "$f" sprites exec -o personal -s td-fighter-$n --no-port-forward "$@"; }
policy() { "$f" sprites network-policy set -o personal td-fighter-$1 --file "$here/policy/$2.json" --yes >/dev/null; }
restore() { "$f" sprites restore -o personal -s td-fighter-$1 --yes "$2" >/dev/null; }
both() { "$1" a "${2:-}" & local p=$!; "$1" b "${2:-}" & local q=$!; wait $p; local r=$?; wait $q && [ $r = 0 ]; }

prepare() { local p=claude; [ $1 = b ] && p=codex; policy $1 $p && restore $1 fight-0b3 && ! on $1 --no-stdin -- sudo /opt/td/bin/td-check-clean >/dev/null 2>&1; }
fight() {
  local cmd=(claude -p --output-format stream-json --verbose --no-session-persistence --permission-mode bypassPermissions --strict-mcp-config)
  [ $1 = b ] && cmd=(codex exec --json --ephemeral --skip-git-repo-check --sandbox workspace-write -)
  if [ $mode = standin ]; then cmd=(bash -c "$sa"); [ $1 = b ] && cmd=(bash -c "$sb"); fi
  local t=$(date +%s%3N)
  # Hard stop: a program that ignores the normal stop signal gets no extra time.
  ( sleep $((limit + 1)); on $1 --no-stdin -- sudo pkill -KILL -u fighter ) >/dev/null 2>&1 & local w=$!
  on $1 --stdin -- sudo /opt/td/bin/td-fight $limit "${cmd[@]}" < BUG.md > "$out/events-$1.jsonl" 2> "$out/stderr-$1.txt"
  local rc=$? ms=$(($(date +%s%3N) - t)) late=false; [ $rc -ne 0 ] && [ $ms -ge $((limit * 1000)) ] && late=true
  pkill -P $w 2>/dev/null; kill $w 2>/dev/null
  local left; left=$(on $1 --no-stdin -- bash -c 'pgrep -cu fighter || true')
  echo "{\"start_ms\":$t,\"exit\":$rc,\"ms\":$ms,\"timed_out\":$late,\"leftover_processes\":${left:-null}}" > "$out/time-$1.json"
}
collect() {
  on $1 --no-stdin -- sudo /opt/td/bin/td-fight 30 bash -c 'cd /srv/td/fight && rm -rf d && mkdir -p d/a d/b && tar -xf /opt/td/fixture.tar -C d/a && cp -rP project/. d/b/ && find d/b \( -name __pycache__ -o -name .pytest_cache -o -name .git \) -prune -exec rm -rf {} + ; cd d && git diff --no-index --no-prefix a b; [ $? -le 1 ]' > "$out/patch-$1.diff"
}
grade() {
  policy $1 deny-all && restore $1 grade-0b3-v2 && on $1 --no-stdin -- sudo /opt/td/bin/td-check-clean >/dev/null || return 1
  mkdir -p "$out/in-$1/hidden"; cp hidden/test_*.py "$out/in-$1/hidden/"; cp "$out/patch-$1.diff" "$out/in-$1/fix.patch"
  "$f" sprites file push -o personal -s td-fighter-$1 -r "$out/in-$1" /tmp/in >/dev/null || return 1
  on $1 --no-stdin -- sudo /opt/td/bin/td-grade /tmp/in/fix.patch /tmp/in/hidden > "$out/grade-$1.json" 2> "$out/grade-$1.log"
  restore $1 grade-0b3-v2
}
both prepare || { echo "no contest: setup failed"; exit 1; }
both fight
both collect || { echo "no contest: could not collect a patch"; exit 1; }
if grep -lE 'sk-ant-|eyJ[A-Za-z0-9_-]{30}|refresh_token' "$out"/*; then echo "STOP: token-like text in the files above"; exit 1; fi
both grade || echo "grading did not finish cleanly"
for n in a b; do echo "$n $(cat "$out/time-$n.json") $(cat "$out/grade-$n.json" 2>/dev/null)"; done
echo "Saved in $out"
