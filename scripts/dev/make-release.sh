#!/bin/bash
# make-release.sh RUN_FOLDER...: build what td-ref gets, in .tools/release. Touches no network and no Sprite.
# It holds the server code, the built site and records.sqlite3, made only from the recorded fights you name plus the
# sample fights, and what the referee needs to score: the bug, its project and the names of the hidden tests.
# No source of a hidden test, controller, logins, tokens or raw run folders. The server never uses
# records.sqlite3 itself: python -m thunderdome.upgrade adds its fights to the lasting database outside the release.
set -euo pipefail
cd "$(dirname "$0")/../.."
root="$PWD"; out="$root/.tools/release"; python="$root/.tools/venv/bin/python"
runs=(); for run in "$@"; do runs+=("$(realpath "$run")"); done
[ -z "$(git status --porcelain)" ] || { echo "Commit first, so that the release matches one commit." >&2; exit 1; }
(cd frontend && ../scripts/dev/npm run build >/dev/null)
rm -rf "$out"; mkdir -p "$out/backend"
e=scripts/experiments/0b3
git archive HEAD backend/thunderdome backend/requirements.txt $e/BUG.md $e/fixture | tar -x -C "$out"
(cd backend && "$python" -m thunderdome.materials) > "$out/$e/hidden.json"  # Names and counts, never the source.
cp -r frontend/dist "$out/site"
git rev-parse HEAD > "$out/COMMIT"
export TD_DB="$out/records.sqlite3"
cd backend
"$python" -m thunderdome.seed_samples
for run in "${runs[@]}"; do "$python" -m thunderdome.import_run "$run"; done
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
if grep -rlE "test_hidden_|TD_OWNER_TOKEN=|$names" records.sqlite3 site ||
  ! (cd backend && find "$out/records.sqlite3" "$out/site" -type f -print0 | xargs -0 "$python" -m thunderdome.publication); then
  echo "The release holds something private. Do not upload it." >&2; exit 1
fi
find . -name __pycache__ -prune -exec rm -rf {} +
tar -czf "$root/.tools/td-ref-release.tar.gz" .
echo "Ready: .tools/td-ref-release.tar.gz from $(cat COMMIT)"; sha256sum "$root/.tools/td-ref-release.tar.gz"
