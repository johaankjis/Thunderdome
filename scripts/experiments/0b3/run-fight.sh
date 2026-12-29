#!/bin/bash
# One private experiment fight: A = Claude Code, B = Codex.
#   run-fight.sh --approved-by-johaan               real fight, uses AI subscriptions
#   run-fight.sh --check-claude --approved-by-johaan one tiny real Claude request from A's fight checkpoint
#   run-fight.sh --stand-in SCRIPT_A SCRIPT_B [SEC]  no AI and no logins: runs standin/SCRIPT.sh instead
# TD_RUN_ID can name the run folder. Exits 3 for a no contest and 4 if another controller is running.
set -uo pipefail
cd "$(dirname "$0")" || exit 2
mode=real; runs=runs; limit=600; prompt=BUG.md; grade_ck=grade-m11; fight_ck=fight-m11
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
esac; here="$PWD"; store="$(cd ../../.. && pwd)/.tools/experiment-0b3"; umask 077
run_id="${TD_RUN_ID:-$(date -u +%Y%m%dT%H%M%SZ)}"; [[ "$run_id" =~ ^[A-Za-z0-9_-]{1,64}$ ]] || exit 2
out="$store/$runs/$run_id"; mkdir -p "$store/$runs" || exit 2
# One controller at a time, however it was started. The lock is not passed on to Fly's tool.
exec 9>"$store/lock"; flock -n 9 || { echo "Another fight controller is running." >&2; exit 4; }
fly() { "$here/tdfly" "$@" 9>&-; }
mkdir "$out" || exit 2
printf '{"mode":"%s","limit_s":%s}\n' "$mode" "$limit" > "$out/meta.json"
on() { local n=$1; shift; fly sprites exec -o personal -s td-fighter-$n --no-port-forward "$@"; }
policy() { fly sprites network-policy set -o personal td-fighter-$1 --file "$here/policy/$2.json" --yes >/dev/null; }
restore() { fly sprites restore -o personal -s td-fighter-$1 --yes "$2" >/dev/null; }
both() { "$1" a & local p=$!; "$1" b & local q=$!; wait $p; local r=$?; wait $q && [ $r = 0 ]; }
stage() { echo "$1" > "$out/.stage" && mv "$out/.stage" "$out/stage"; }
# Restore only the fighters involved in this run, then stop them.
reset() {
  local ok=0; policy $1 deny-all || ok=1
  restore $1 $grade_ck || ok=1
  fly sprites stop -o personal td-fighter-$1 --cold >/dev/null 2>&1 || ok=1; return $ok
}
no_contest() {
  python3 read_result.py "$out" --no-contest "$1"
  echo "Saved in $out"
  exit 3
}
kill_tree() {
  local child children; children=$(pgrep -P "$1")
  [ "$1" = $$ ] || kill "$1" 2>/dev/null
  for child in $children; do kill_tree "$child"; done
}
cleanup() {
  local rc=$?
  trap '' INT TERM  # A second request to stop must not interrupt the cleaning.
  kill_tree $$      # Otherwise a leftover timer would wake a fighter later.
  if [ "$mode" = check ]; then reset a; else both reset; fi
  if [ "$?" != 0 ]; then
    echo "WARNING: cleanup failed. Check fighters by hand" >&2
    python3 read_result.py "$out" --no-contest "cleanup failed"
    exit 3
  fi
  : > "$out/cleaned"  # The server believes only this file, because a killed controller cannot write it.
  exit "$rc"
}
trap cleanup EXIT
trap 'no_contest "controller interrupted"' INT TERM

# Both fighters get the same test runner. Prove it works, as the fighter, before the bell.
start_tests() {
  on "$1" --no-stdin -- sudo systemd-run --quiet --collect --unit=td-testd /opt/td/bin/td-testd &&
    on "$1" --no-stdin -- sudo /opt/td/bin/td-fight 90 pytest -q > "$out/tests-$1.txt" && grep -q '^5 passed' "$out/tests-$1.txt"
}
prepare() {
  local host=claude; [ $1 = b ] && host=codex
  policy "$1" deny-all || return 1
  if [ "$mode" = standin ]; then
    restore "$1" "$grade_ck" && on "$1" --no-stdin -- sudo /opt/td/bin/td-check-clean >/dev/null &&
      start_tests "$1" &&
      policy "$1" "$host"
    return
  fi
  local login=/etc/td/claude.env tool=claude
  if [ "$1" = b ]; then login=/home/fighter/.codex/auth.json; tool=codex; fi
  restore "$1" "$fight_ck" &&
    start_tests "$1" &&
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
    --restricted --permission-mode acceptEdits --tools Read,Edit,Write,Glob,Grep,Bash
    --allowedTools 'Bash(pytest)' 'Bash(pytest *)'
    --disallowedTools 'mcp__*' RemoteTrigger DesignSync PushNotification WebSearch WebFetch
    --strict-mcp-config --mcp-config '{"mcpServers":{}}'
    --settings '{"enabledPlugins":{"cc-plugin-agents-md@builtin":false,"cc-plugin-plugin-authoring@builtin":false}}')
  if [ "$1" = b ]; then
    cmd=(python3 -I -c "$(cat watch_cli.py)" codex env -u OPENAI_API_KEY -u CODEX_API_KEY -u OPENAI_BASE_URL
      codex exec --json --skip-git-repo-check --strict-config --ignore-user-config --sandbox workspace-write
      -c 'forced_login_method="chatgpt"' -c 'approval_policy="never"'
      -c 'sandbox_workspace_write.network_access=false' -c 'sandbox_workspace_write.writable_roots=["/srv/td/testbox"]'
      -c 'web_search="disabled"'
      -c 'mcp_servers={}' -c 'notify=[]' --disable apps --disable plugins
      --disable remote_plugin --disable hooks --disable multi_agent
      --disable browser_use --disable browser_use_external --disable computer_use -)
  fi
  if [ $mode = standin ]; then cmd=(bash -c "$sa"); [ $1 = b ] && cmd=(bash -c "$sb"); fi
  cmd=("${cmd[@]//\$/\$\$}")  # systemd-run would otherwise replace ${...} itself
  # A backup only. The Sprite itself stops the fighter at the limit, and this must never do so earlier.
  ( sleep $((limit + 30)); on $1 --no-stdin -- sudo pkill -KILL -u fighter ) >/dev/null 2>&1 & local w=$!
  local secret; secret="$(python3 -c 'import secrets; print(secrets.token_hex(16))')"
  { echo "$secret"; cat "$prompt"; } | on $1 --stdin -- sudo /opt/td/bin/td-clock $limit "${cmd[@]}" 2> "$out/stderr-$1.txt" |
    TD_CLOCK_SECRET="$secret" python3 read_clock.py "$out" "$1" > "$out/events-$1.jsonl"
  local timed=${PIPESTATUS[2]}
  pkill -P $w 2>/dev/null; kill $w 2>/dev/null
  on $1 --no-stdin -- sudo systemctl stop td-testd td-test-run >/dev/null 2>&1
  local left; left=$(on $1 --no-stdin -- bash -c 'pgrep -cu fighter || true')
  # Codex names its model only in its session file. Read it as the fighter, and copy only the names.
  [ "$1" = b ] && on b --no-stdin -- sudo /opt/td/bin/td-fight 20 python3 -I -c "$(cat codex_models.py)" > "$out/models-b.json"
  [ "$timed" = 0 ] || return 1
  python3 -c 'import json,sys; print(json.dumps({**json.load(open(sys.argv[1])), "leftover_processes": json.loads(sys.argv[2])}))' \
    "$out/clock-$1.json" "${left:-null}" > "$out/.time-$1" && mv "$out/.time-$1" "$out/time-$1.json"
}
collect() {
  on $1 --no-stdin -- sudo /opt/td/bin/td-fight 60 /opt/td/bin/td-collect > "$out/patch-$1.diff"
}
ours() { PYTHONPATH="$here/../../../backend" PYTHONDONTWRITEBYTECODE=1 python3 -m "$@"; }
scan() {
  local files
  shopt -s nullglob
  files=("$out"/events-*.jsonl "$out"/stderr-*.txt "$out"/patch-*.diff "$out"/models-*.json "$out"/version-*.txt "$out"/tests-*.txt)
  shopt -u nullglob
  ours thunderdome.publication "${files[@]}"  # The same check that the server makes before it publishes anything.
  case $? in
    0) return 0 ;;
    1) no_contest "token-like text in restricted run artifacts" ;;
    *) no_contest "could not scan run artifacts" ;;
  esac
}
grade() {
  policy $1 deny-all && restore $1 $grade_ck && on $1 --no-stdin -- sudo /opt/td/bin/td-check-clean >/dev/null || return 1
  mkdir -p "$out/in-$1/hidden"; cp hidden/test_*.py "$out/in-$1/hidden/"
  # Grade only what the size score counts. Everything else is left out, so nothing useful can hide in it.
  # own.patch is the whole fix. It only shows which of the original tests still run in the fighter's own project.
  ours thunderdome.patches "$here/fixture" "$out/in-$1/own.patch" < "$out/patch-$1.diff" > "$out/in-$1/fix.patch"
  case $? in
    0) ;;
    5) echo '{"grade":"fail","reason":"patch does not apply"}' > "$out/grade-$1.json"; return 0 ;;  # The fighter's fault.
    *) return 1 ;;
  esac
  fly sprites file push -o personal -s td-fighter-$1 -r "$out/in-$1" /tmp/in >/dev/null || return 1
  local rc=0
  on $1 --no-stdin -- sudo /opt/td/bin/td-grade /tmp/in/fix.patch /tmp/in/hidden /tmp/in/own.patch > "$out/grade-$1.json" 2> "$out/grade-$1.log" || rc=$?
  python3 -c 'import json,sys; sys.exit((int(sys.argv[2]), json.load(open(sys.argv[1]))["grade"]) not in {(0, "pass"), (1, "fail")})' "$out/grade-$1.json" "$rc"
}

if [ $mode = check ]; then
  echo "Reply with only the word OK." > "$out/prompt.txt"; prompt="$out/prompt.txt"
  stage preparing; prepare a || no_contest "Claude verification setup failed"
  fight a; scan
  python3 read_result.py "$out" --check-claude || no_contest "Claude restriction verification failed"
  echo "Saved in $out"; exit 0
fi
stage preparing; both prepare || no_contest "setup failed"
if [ "$mode" = real ]; then
  cmp -s "$out/fixture-a.sha256" "$out/fixture-b.sha256" || no_contest "starting fixtures differ"
fi
stage fighting; both fight; fought=$?; stage grading; scan
[ $fought = 0 ] || no_contest "lost the connection to a fighter"
python3 read_result.py "$out"; case $? in 0) ;; 3) echo "Ungraded. Saved in $out"; exit 3 ;; *) no_contest "could not read the result" ;; esac
both collect || no_contest "could not collect a patch"
scan
both grade || no_contest "grading did not finish cleanly"
for n in a b; do echo "$n $(cat "$out/time-$n.json") $(cat "$out/grade-$n.json" 2>/dev/null)"; done
echo "Saved in $out"
