#!/bin/bash
# Runs as root on a fighter, from the uploaded setup folder. Only writes our own files, so it keeps a login that is there.
set -euo pipefail
cd "$(dirname "$0")"
id tester >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin tester
mkdir -p /opt/td/bin /opt/td/shims /etc/claude-code
install -d -o fighter -g fighter -m 700 /srv/td/testbox
install -d -m 755 /srv/td/testout
install -m 755 td-* /opt/td/bin/  # All of them, so that an older checkpoint gets the current grader too.
install -m 755 pytest /opt/td/shims/
install -m 644 claude-managed-settings.json /etc/claude-code/managed-settings.json
