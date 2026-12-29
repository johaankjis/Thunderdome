#!/bin/bash
# One private experiment fight: A = Claude Code, B = Codex.
#   run-fight.sh --approved-by-johaan               real fight, uses AI subscriptions
#   run-fight.sh --check-claude --approved-by-johaan one tiny real Claude request from A's fight checkpoint
#   run-fight.sh --stand-in SCRIPT_A SCRIPT_B [SEC]  no AI and no logins: runs standin/SCRIPT.sh instead
# Exits 3 for a no contest.
set -uo pipefail
cd "$(dirname "$0")" || exit 2
mode=real; runs=runs; limit=600; prompt=BUG.md; grade_ck=grade-0b3-v2
fixture_sha=0c355dd3a807c210b36ac99ab86753defd7e26ffe8bb7e9f738e6f01d081d5e8
case "${1:-}" in
  --approved-by-johaan) [ "$#" = 1 ] || exit 2 ;;
  --check-claude) [ "$#" = 2 ] && [ "$2" = --approved-by-johaan ] || exit 2
    mode=check; runs=login-checks; limit=60 ;;
  --stand-in)
    [[ "$#" = 3 || "$#" = 4 ]] && [[ "$2" =~ ^[a-z-]+$ && "$3" =~ ^[a-z-]+$ ]] || exit 2
    mode=standin; runs=standin-runs; limit="${4:-60}"
    [[ "$limit" =~ ^[1-9][0-9]{0,2}$ ]] && ((limit <= 600)) || exit 2
    sa="$(cat "standin/$2.sh")" && sb="$(cat "standin/$3.sh")" || exit 2 ;;
  *) echo "This starts two AI sessions. Pass --approved-by-johaan to run it."; exit 2 ;;
esac; here="$PWD"; f="$here/tdfly"; store="$(cd ../../.. && pwd)/.tools/experiment-0b3"; umask 077
out="$store/$runs/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$store/$runs" && mkdir "$out" || exit 2
printf '{"mode":"%s","limit_s":%s}\n' "$mode" "$limit" > "$out/meta.json"
on() { local n=$1; shift; "$f" sprites exec -o personal -s td-fighter-$n --no-port-forward "$@"; }
policy() { "$f" sprites network-policy set -o personal td-fighter-$1 --file "$here/policy/$2.json" --yes >/dev/null; }
restore() { "$f" sprites restore -o personal -s td-fighter-$1 --yes "$2" >/dev/null; }
both() { "$1" a & local p=$!; "$1" b & local q=$!; wait $p; local r=$?; wait $q && [ $r = 0 ]; }
# Restore only the fighters involved in this run, then stop them.
reset() {
  local ok=0; policy $1 deny-all || ok=1
  restore $1 $grade_ck || ok=1
  "$f" sprites stop -o personal td-fighter-$1 --cold >/dev/null 2>&1 || ok=1; return $ok
}
no_contest() {
  python3 read_result.py "$out" --no-contest "$1"
  echo "Saved in $out"
  exit 3
}
cleanup() {
  local rc=$?
  if [ "$mode" = check ]; then reset a; else both reset; fi
  if [ "$?" != 0 ]; then
    echo "WARNING: cleanup failed. Check fighters by hand" >&2
    python3 read_result.py "$out" --no-contest "cleanup failed"
    exit 3
  fi
  exit "$rc"
}
trap cleanup EXIT
trap 'no_contest "controller interrupted"' INT TERM

prepare() {
  local host=claude ck=fight-0b3-v2; [ $1 = b ] && { host=codex; ck=fight-0b3; }
  policy "$1" deny-all || return 1
  if [ "$mode" = standin ]; then
    restore "$1" "$grade_ck" && on "$1" --no-stdin -- sudo /opt/td/bin/td-check-clean >/dev/null &&
      policy "$1" "$host"
    return
  fi
  local login=/etc/td/claude.env tool=claude
  if [ "$1" = b ]; then login=/home/fighter/.codex/auth.json; tool=codex; fi
  restore "$1" "$ck" &&
    on "$1" --no-stdin -- sudo bash -c '
      set -e
      test -s "$1"
      case "$(stat -c %a "$1")" in 400|600) ;; *) exit 1 ;; esac
      baseline=$(mktemp -d)
      trap "rm -rf -- $baseline" EXIT
      tar -xf /opt/td/fixture.tar -C "$baseline"
      diff -qr --no-dereference "$baseline" /srv/td/fight/project >&2
      sha256sum /opt/td/fixture.tar | cut -d " " -f1
    ' preflight "$login" > "$out/fixture-$1.sha256" &&
    [ "$(cat "$out/fixture-$1.sha256")" = "$fixture_sha" ] &&
    on "$1" --no-stdin -- sudo /opt/td/bin/td-fight 20 "$tool" --version > "$out/version-$1.txt" &&
    policy "$1" "$host"
}
fight() {
  local cmd=(python3 -I -c "$(cat watch_cli.py)" claude env
    -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL
    CLAUDE_CODE_MAX_RETRIES=0 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 CLAUDE_CODE_DISABLE_ARTIFACT=1
    claude -p --output-format stream-json --verbose --no-session-persistence
    --restricted --permission-mode acceptEdits --tools Read,Edit,Write,Glob,Grep
    --disallowedTools 'mcp__*' RemoteTrigger DesignSync PushNotification WebSearch WebFetch
    --strict-mcp-config --mcp-config '{"mcpServers":{}}'
    --settings '{"enabledPlugins":{"cc-plugin-agents-md@builtin":false,"cc-plugin-plugin-authoring@builtin":false}}')
  if [ "$1" = b ]; then
    cmd=(python3 -I -c "$(cat watch_cli.py)" codex env -u OPENAI_API_KEY -u CODEX_API_KEY -u OPENAI_BASE_URL
      codex exec --json --skip-git-repo-check --strict-config --ignore-user-config --sandbox workspace-write
      -c 'forced_login_method="chatgpt"' -c 'approval_policy="never"'
      -c 'sandbox_workspace_write.network_access=false' -c 'web_search="disabled"'
      -c 'mcp_servers={}' -c 'notify=[]' --disable apps --disable plugins
      --disable remote_plugin --disable hooks --disable multi_agent
      --disable browser_use --disable browser_use_external --disable computer_use -)
  fi
  if [ $mode = standin ]; then cmd=(bash -c "$sa"); [ $1 = b ] && cmd=(bash -c "$sb"); fi
  cmd=("${cmd[@]//\$/\$\$}")  # systemd-run would otherwise replace ${...} itself
  local t=$(date +%s%3N)
  # Hard stop: a program that ignores the normal stop signal gets no extra time.
  ( sleep $((limit + 1)); on $1 --no-stdin -- sudo pkill -KILL -u fighter ) >/dev/null 2>&1 & local w=$!
  on $1 --stdin -- sudo /opt/td/bin/td-fight $limit "${cmd[@]}" < "$prompt" > "$out/events-$1.jsonl" 2> "$out/stderr-$1.txt"
  local rc=$? ms=$(($(date +%s%3N) - t)) late=false; [ $rc -ne 0 ] && [ $ms -ge $((limit * 1000)) ] && late=true
  pkill -P $w 2>/dev/null; kill $w 2>/dev/null
  local left; left=$(on $1 --no-stdin -- bash -c 'pgrep -cu fighter || true')
  # Codex names its model only in its session file. Read it as the fighter, and copy only the names.
  [ "$1" = b ] && on b --no-stdin -- sudo /opt/td/bin/td-fight 20 python3 -I -c "$(cat codex_models.py)" > "$out/models-b.json"
  echo "{\"start_ms\":$t,\"exit\":$rc,\"ms\":$ms,\"timed_out\":$late,\"leftover_processes\":${left:-null}}" > "$out/time-$1.json"
}
collect() {
  on $1 --no-stdin -- sudo /opt/td/bin/td-fight 30 bash -c 'cd /srv/td/fight && rm -rf d && mkdir -p d/a d/b && tar -xf /opt/td/fixture.tar -C d/a && cp -rP project/. d/b/ && find d/b \( -name __pycache__ -o -name .pytest_cache -o -name .git \) -prune -exec rm -rf {} + ; cd d && git diff --no-index --no-prefix a b; [ $? -le 1 ]' > "$out/patch-$1.diff"
}
scan() {
  local files
  shopt -s nullglob
  files=("$out"/events-*.jsonl "$out"/stderr-*.txt "$out"/patch-*.diff "$out"/models-*.json)
  shopt -u nullglob
  grep -lE 'sk-ant-[[:alnum:]_-]{15}|eyJ[A-Za-z0-9_-]{30}|"(refresh_token|access_token)"[[:space:]]*:' "${files[@]}"
  case $? in
    0) no_contest "token-like text in restricted run artifacts" ;;
    1) return 0 ;;
    *) no_contest "could not scan run artifacts" ;;
  esac
}
grade() {
  policy $1 deny-all && restore $1 $grade_ck && on $1 --no-stdin -- sudo /opt/td/bin/td-check-clean >/dev/null || return 1
  mkdir -p "$out/in-$1/hidden"; cp hidden/test_*.py "$out/in-$1/hidden/"; cp "$out/patch-$1.diff" "$out/in-$1/fix.patch"
  "$f" sprites file push -o personal -s td-fighter-$1 -r "$out/in-$1" /tmp/in >/dev/null || return 1
  local rc=0
  on $1 --no-stdin -- sudo /opt/td/bin/td-grade /tmp/in/fix.patch /tmp/in/hidden > "$out/grade-$1.json" 2> "$out/grade-$1.log" || rc=$?
  python3 -c 'import json,sys; sys.exit((int(sys.argv[2]), json.load(open(sys.argv[1]))["grade"]) not in {(0, "pass"), (1, "fail")})' "$out/grade-$1.json" "$rc"
}

if [ $mode = check ]; then
  echo "Reply with only the word OK." > "$out/prompt.txt"; prompt="$out/prompt.txt"
  prepare a || no_contest "Claude verification setup failed"
  fight a; scan
  python3 read_result.py "$out" --check-claude || no_contest "Claude restriction verification failed"
  echo "Saved in $out"; exit 0
fi
both prepare || no_contest "setup failed"
if [ "$mode" = real ]; then
  cmp -s "$out/fixture-a.sha256" "$out/fixture-b.sha256" || no_contest "starting fixtures differ"
fi
both fight; scan
python3 read_result.py "$out"; case $? in 0) ;; 3) echo "Ungraded. Saved in $out"; exit 3 ;; *) no_contest "could not read the result" ;; esac
both collect || no_contest "could not collect a patch"
scan
both grade || no_contest "grading did not finish cleanly"
for n in a b; do echo "$n $(cat "$out/time-$n.json") $(cat "$out/grade-$n.json" 2>/dev/null)"; done
echo "Saved in $out"
