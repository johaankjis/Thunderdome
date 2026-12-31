#!/bin/bash
# One private experiment fight: A = Claude Code, B = Codex.
#   run-fight.sh --approved-by-johaan               real fight, uses AI subscriptions
#   run-fight.sh --check-claude --approved-by-johaan one tiny real Claude request from A's fight checkpoint
#   run-fight.sh --stand-in SCRIPT_A SCRIPT_B [SEC]  no AI and no logins: runs standin/SCRIPT.sh instead
# Add --bug ID at the end to select a benchmark for a real or stand-in fight.
# TD_RUN_ID can name the run folder. Exits 3 for a no contest and 4 if another controller is running.
set -uo pipefail
if [[ -n "${TD_BENCHMARKS:-}" && "$TD_BENCHMARKS" != /* ]]; then
  export TD_BENCHMARKS="$PWD/$TD_BENCHMARKS"
fi
cd "$(dirname "$0")" || exit 2
mode=real; runs=runs; limit=600; prompt=BUG.md; grade_ck=grade-m11; fight_ck=fight-m11
fixture_sha=0c355dd3a807c210b36ac99ab86753defd7e26ffe8bb7e9f738e6f01d081d5e8
bug=b_tabsplit; explicit_bug=0
if [[ "$#" -ge 2 && "${@: -2:1}" = --bug ]]; then
  bug="${@: -1}"; explicit_bug=1
  LC_ALL=C; [[ "$bug" =~ ^b_[a-z0-9][a-z0-9_]{0,61}$ ]] || exit 2
  set -- "${@:1:$#-2}"
fi
case "${1:-}" in
  --approved-by-johaan) [ "$#" = 1 ] || exit 2 ;;
  --check-claude) [ "$explicit_bug" = 0 ] && [ "$#" = 2 ] && [ "$2" = --approved-by-johaan ] || exit 2
    mode=check; runs=login-checks; limit=60 ;;
  --stand-in)
    [[ "$#" = 3 || "$#" = 4 ]] && [[ "$2" =~ ^[a-z-]+$ && "$3" =~ ^[a-z-]+$ ]] || exit 2
    mode=standin; runs=standin-runs; limit="${4:-60}"
    [[ "$limit" =~ ^[1-9][0-9]{0,2}$ ]] && ((limit <= 600)) || exit 2
    script_a="$2"; script_b="$3"
    if [ "$bug" = b_tabsplit ]; then
      sa="$(cat "standin/$2.sh")" && sb="$(cat "standin/$3.sh")" || exit 2
    elif [[ ! "$2" =~ ^(good|wrong)$ || ! "$3" =~ ^(good|wrong)$ ]]; then
      echo "This benchmark only supports good and wrong stand-ins." >&2; exit 2
    fi ;;
  *) echo "This starts two AI sessions. Pass --approved-by-johaan to run it."; exit 2 ;;
esac; here="$PWD"; store="$(cd ../../.. && pwd)/.tools/experiment-0b3"; umask 077
ours() { PYTHONPATH="$here/../../../backend" PYTHONDONTWRITEBYTECODE=1 python3 -m "$@"; }
fixture="$here/fixture"; hidden="$here/hidden"; visible_count=5; staged=
stage_benchmark() {
  local details wrong_path script
  details="$(ours thunderdome.materials stage "$bug" "$staged/$bug")" || return 1
  read -r materials_sha visible_count wrong_path <<< "$details"
  fixture="$staged/$bug/fixture"; hidden="$staged/$bug/hidden"; prompt="$staged/$bug/BUG.md"
  mkdir "$staged/upload" &&
    cp "$prompt" "$staged/upload/BUG.md" &&
    tar --sort=name --mtime='2026-12-28 00:00Z' --owner=0 --group=0 --numeric-owner --mode='u=rwX,go=rX' \
      --exclude=__pycache__ --exclude=.pytest_cache -cf "$staged/upload/fixture.tar" -C "$fixture" . || return 1
  fixture_sha="$(sha256sum "$staged/upload/fixture.tar" | cut -d " " -f1)" &&
    report_sha="$(sha256sum "$staged/upload/BUG.md" | cut -d " " -f1)" || return 1
  if [ "$mode" = standin ]; then
    [ -n "$wrong_path" ] || return 1
    printf -v script 'cat >/dev/null; printf "\n# Stand-in edit\n" >> %q' "$wrong_path"
    sa="$script"; sb="$script"
    script='cat >/dev/null; git apply ../reference.patch'
    [ "$script_a" != good ] || sa="$script"
    [ "$script_b" != good ] || sb="$script"
  fi
  return 0
}
run_id="${TD_RUN_ID:-$(date -u +%Y%m%dT%H%M%SZ)}"; [[ "$run_id" =~ ^[A-Za-z0-9_-]{1,64}$ ]] || exit 2
out="$store/$runs/$run_id"; mkdir -p "$store/$runs" || exit 2
# One controller at a time, however it was started. The lock is not passed on to Fly's tool.
exec 9>"$store/lock"; flock -n 9 || { echo "Another fight controller is running." >&2; exit 4; }
fly() { "$here/tdfly" "$@" 9>&-; }
mkdir "$out" || exit 2
# Paid Claude usage needs Johaan's approval for this one fight. The file holds that fight's ID without f_.
paid=false; watched=claude
if [ "$mode" = real ] && [ "$(cat "$store/claude-paid-usage" 2>/dev/null)" = "$run_id" ]; then
  paid=true; watched=claude-paid
fi
if [ "$bug" = b_tabsplit ]; then
  printf '{"mode":"%s","limit_s":%s,"bug_id":"%s","claude_paid_usage":%s}\n' "$mode" "$limit" "$bug" "$paid" > "$out/meta.json"
else
  staged="$(mktemp -d "$store/benchmark.XXXXXXXX")" || exit 2
  if ! stage_benchmark; then rm -rf -- "$staged"; exit 2; fi
  printf '{"mode":"%s","limit_s":%s,"bug_id":"%s","materials_sha256":"%s","claude_paid_usage":%s}\n' \
    "$mode" "$limit" "$bug" "$materials_sha" "$paid" > "$out/meta.json"
fi
on() { local n=$1; shift; fly sprites exec -o personal -s td-fighter-$n --no-port-forward "$@"; }
policy() { fly sprites network-policy set -o personal td-fighter-$1 --file "$here/policy/$2.json" --yes >/dev/null; }
# A cold Sprite can answer "not running" while it wakes up. Restoring twice gives the same state, so wake it and try once more.
restore_once() { fly sprites restore -o personal -s td-fighter-$1 --yes "$2" >/dev/null; }
restore() { restore_once "$@" || { on "$1" --no-stdin -- true >/dev/null && restore_once "$@"; }; }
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
  [ -z "$staged" ] || rm -rf -- "$staged"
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
  local expected='^5 passed'
  [ "$bug" = b_tabsplit ] || expected="^$visible_count passed in "
  on "$1" --no-stdin -- sudo systemd-run --quiet --collect --unit=td-testd /opt/td/bin/td-testd &&
    on "$1" --no-stdin -- sudo /opt/td/bin/td-fight 90 pytest -q > "$out/tests-$1.txt" &&
    grep -q "$expected" "$out/tests-$1.txt"
}
install_benchmark() {
  local corner="$1" script=
  [ "$bug" != b_tabsplit ] || return 0
  fly sprites file push -o personal -s "td-fighter-$corner" -r "$staged/upload" /tmp/td-benchmark >/dev/null &&
    on "$corner" --no-stdin -- sudo bash -ec '
      install -m 644 /tmp/td-benchmark/fixture.tar /tmp/td-benchmark/BUG.md /opt/td/
      cd /srv/td/fight
      rm -rf -- project
      mkdir -m 755 project
      tar -xf /opt/td/fixture.tar -C project
      install -m 644 /opt/td/BUG.md BUG.md
      chown -R fighter: project BUG.md
      rm -rf -- /tmp/td-benchmark
      test "$(sha256sum /opt/td/BUG.md | cut -d " " -f1)" = "$1"
      sha256sum /opt/td/fixture.tar | cut -d " " -f1
    ' benchmark "$report_sha" > "$out/fixture-$corner.sha256" &&
    [ "$(cat "$out/fixture-$corner.sha256")" = "$fixture_sha" ] || return 1
  if [ "$mode" = standin ] && [ "$2" = fight ]; then
    script="$script_a"; [ "$corner" != b ] || script="$script_b"
    if [ "$script" = good ]; then
      fly sprites file push -o personal -s "td-fighter-$corner" "$staged/$bug/reference.patch" /tmp/td-reference.patch >/dev/null || return 1
      # td-fight uses PrivateTmp, so place the stand-in input alongside its project.
      on "$corner" --no-stdin -- sudo bash -ec '
        install -o fighter -g fighter -m 400 /tmp/td-reference.patch /srv/td/fight/reference.patch
        rm /tmp/td-reference.patch
      ' || return 1
    fi
  fi
}
prepare() {
  local host=claude; [ $1 = b ] && host=codex
  policy "$1" deny-all || return 1
  if [ "$mode" = standin ]; then
    restore "$1" "$grade_ck" && on "$1" --no-stdin -- sudo /opt/td/bin/td-check-clean >/dev/null &&
      install_benchmark "$1" fight && start_tests "$1" &&
      policy "$1" "$host"
    return
  fi
  local login=/etc/td/claude.env tool=claude
  if [ "$1" = b ]; then login=/home/fighter/.codex/auth.json; tool=codex; fi
  restore "$1" "$fight_ck" && install_benchmark "$1" fight &&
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
  local cmd=(python3 -I -c "$(cat watch_cli.py)" "$watched" env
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
  [ "$1" = b ] && on b --no-stdin -- sudo /opt/td/bin/td-fight --at / 20 python3 -I -c "$(cat codex_models.py)" > "$out/models-b.json"
  [ "$timed" = 0 ] || return 1
  python3 -c 'import json,sys; print(json.dumps({**json.load(open(sys.argv[1])), "leftover_processes": json.loads(sys.argv[2])}))' \
    "$out/clock-$1.json" "${left:-null}" > "$out/.time-$1" && mv "$out/.time-$1" "$out/time-$1.json"
}
collect() {
  on $1 --no-stdin -- sudo /opt/td/bin/td-collect > "$out/patch-$1.diff"
}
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
  install_benchmark "$1" grade || return 1
  mkdir -p "$out/in-$1/hidden" && cp "$hidden"/test_*.py "$out/in-$1/hidden/" || return 1
  # Grade only what the size score counts. Everything else is left out, so nothing useful can hide in it.
  # own.patch is the whole fix. It only shows which of the original tests still run in the fighter's own project.
  ours thunderdome.patches "$fixture" "$out/in-$1/own.patch" < "$out/patch-$1.diff" > "$out/in-$1/fix.patch"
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
