#!/bin/bash
# make-release.sh [--bug ID]... RUN_FOLDER...: build what td-ref gets, in .tools/release. Touches no network and no Sprite.
# It holds the server code, the built site and records.sqlite3, made only from the recorded fights you name plus the
# sample fights, and what the referee needs to score: the bug, its project and the names of the hidden tests.
# No source of a hidden test, controller, logins, tokens or raw run folders. The server never uses
# records.sqlite3 itself: python -m thunderdome.upgrade adds its fights to the lasting database outside the release.
set -euo pipefail
if [[ -n "${TD_BENCHMARKS:-}" && "$TD_BENCHMARKS" != /* ]]; then
  export TD_BENCHMARKS="$PWD/$TD_BENCHMARKS"
fi
cd "$(dirname "$0")/../.."
root="$PWD"; out="$root/.tools/release"; python="$root/.tools/venv/bin/python"
runs=(); bugs=()
while [ "$#" -gt 0 ]; do
  if [ "$1" = --bug ]; then
    [ "$#" -ge 2 ] || { echo "Missing benchmark ID." >&2; exit 2; }
    bugs+=("$2"); shift 2
  else
    runs+=("$(realpath "$1")"); shift
  fi
done
[ "${#bugs[@]}" -eq 0 ] || umask 077
[ -z "$(git status --porcelain)" ] || { echo "Commit first, so that the release matches one commit." >&2; exit 1; }
scripts/dev/install-music.sh >/dev/null
(cd frontend && ../scripts/dev/npm run build >/dev/null)
rm -rf "$out"; mkdir -p "$out/backend"
e=scripts/experiments/0b3
git archive HEAD backend/thunderdome backend/requirements.txt $e/BUG.md $e/fixture | tar -x -C "$out"
(cd backend && "$python" -m thunderdome.materials) > "$out/$e/hidden.json"  # Names and counts, never the source.
extra_names=()
for bug in "${bugs[@]}"; do
  names_for_bug="$(cd backend && "$python" -m thunderdome.materials release "$bug" "$out/benchmarks/$bug")"
  extra_names+=("$names_for_bug")
done
cp -r frontend/dist "$out/site"
git rev-parse HEAD > "$out/COMMIT"
export TD_DB="$out/records.sqlite3"
cd backend
"$python" -m thunderdome.seed_samples
for run in "${runs[@]}"; do TD_BENCHMARKS="$out/benchmarks" "$python" -m thunderdome.import_run "$run"; done
"$python" - "$TD_DB" <<'P'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
db.execute("PRAGMA journal_mode = DELETE")  # One file, safe to copy.
print("Fights:", *(f"{kind}/{status}={count}" for kind, status, count in
                   db.execute("SELECT kind, status, COUNT(*) FROM fights GROUP BY kind, status")))
P
cd "$out"
names="$(cd "$root/scripts/experiments/0b3/hidden" && cat test_*.py | grep -oE '^def test_[a-z_0-9]+' | cut -c5- | paste -sd'|')"
[ -n "$names" ] || { echo "Could not read the names of the hidden tests." >&2; exit 1; }
leak_status=0
grep -rlE -f <(printf '%s\n' "test_hidden_|TD_OWNER_TOKEN=|$names" "${extra_names[@]}") records.sqlite3 site || leak_status=$?
if [ "$leak_status" -ne 1 ] ||
  ! (cd backend && find "$out/records.sqlite3" "$out/site" -type f -print0 | xargs -0 "$python" -m thunderdome.publication); then
  echo "The release holds something private. Do not upload it." >&2; exit 1
fi
find . -name __pycache__ -prune -exec rm -rf {} +
archive="$root/.tools/td-ref-release.tar.gz"
if [ "${#bugs[@]}" -eq 0 ]; then
  tar -czf "$archive" .
else
  temporary="$(mktemp "$archive.XXXXXXXX")"
  trap 'rm -f -- "$temporary"' EXIT
  tar -czf "$temporary" . && mv -f -- "$temporary" "$archive"
fi
echo "Ready: .tools/td-ref-release.tar.gz from $(cat COMMIT)"; sha256sum "$root/.tools/td-ref-release.tar.gz"
