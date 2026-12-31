#!/bin/bash
# install-music.sh [FILE]: checks the site's music and, with FILE, installs it first. The track is not in Git.
# Download it from https://pixabay.com/music/christmas-christmas-snowball-fight-loop-125954/
set -euo pipefail
sum=550441653beb5afb715ccb706368ddc388ff6a1eff1f671ff7766a547155ff2f
target="$(cd "$(dirname "$0")/../.." && pwd)/frontend/public/audio/christmas-snowball-fight-loop.mp3"
file="${1:-$target}"
[ -f "$file" ] || { echo "The music is missing. Download it, then run: scripts/dev/install-music.sh FILE" >&2; exit 1; }
echo "$sum  $file" | sha256sum --check --status || { echo "This is not the approved track: $file" >&2; exit 1; }
if [ "$#" -gt 0 ]; then mkdir -p "$(dirname "$target")"; install -m 644 "$file" "$target"; fi
echo "Music ready"
