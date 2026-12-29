#!/bin/bash
# make-release.sh RUN_FOLDER...: build what td-ref gets, in .tools/release. Touches no network and no Sprite.
# It holds the server code, the built site and a new database made only from the recorded fights you name plus the
# sample fights. No tests, hidden tests, controller, logins, tokens or raw run folders.
set -euo pipefail
cd "$(dirname "$0")/../.."
root="$PWD"; out="$root/.tools/release"; python="$root/.tools/venv/bin/python"
runs=(); for run in "$@"; do runs+=("$(realpath "$run")"); done
[ -z "$(git status --porcelain)" ] || { echo "Commit first, so that the release matches one commit." >&2; exit 1; }
(cd frontend && ../scripts/dev/npm run build >/dev/null)
rm -rf "$out"; mkdir -p "$out/backend" "$out/data"
git archive HEAD backend/thunderdome backend/requirements.txt | tar -x -C "$out"
cp -r frontend/dist "$out/site"
git rev-parse HEAD > "$out/COMMIT"
export TD_DB="$out/data/thunderdome.sqlite3"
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
if grep -rlE 'sk-ant-[[:alnum:]_-]{15}|eyJ[A-Za-z0-9_-]{30}|test_hidden_|TD_OWNER_TOKEN=' data site; then
  echo "The release holds something private. Do not upload it." >&2; exit 1
fi
tar -czf "$root/.tools/td-ref-release.tar.gz" .
echo "Ready: .tools/td-ref-release.tar.gz from $(cat COMMIT)"; sha256sum "$root/.tools/td-ref-release.tar.gz"
