#!/bin/bash
# Runs as root on a fighter, from the uploaded setup folder.
set -euo pipefail
cd "$(dirname "$0")"
if id fighter >/dev/null 2>&1; then userdel -r fighter 2>/dev/null; fi; useradd -m -s /bin/bash fighter
rm -rf /home/fighter/.claude /home/fighter/.codex /home/fighter/.config /home/fighter/.copilot /home/fighter/.cursor /home/fighter/.gemini /home/fighter/.grok /home/fighter/.pi /home/fighter/.gitconfig
chmod 700 /home/fighter
rm -rf /opt/td /srv/td /opt/t.sh /tmp/t.sh /tmp/v
mkdir -p /opt/td/bin /srv/td/fight/project /etc/td /etc/claude-code /etc/codex; chmod 700 /etc/td
install -m 755 td-check-clean td-fight td-grade /opt/td/bin/
install -m 644 claude-managed-settings.json /etc/claude-code/managed-settings.json
install -m 644 codex-requirements.toml /etc/codex/requirements.toml
install -m 644 fixture.tar BUG.md /opt/td/
/usr/local/bin/uv venv -q /opt/td/venv --python /usr/local/share/mise/installs/python/3.14.8/bin/python3.14
VIRTUAL_ENV=/opt/td/venv /usr/local/bin/uv pip install -q --no-cache -r requirements.txt
tar -xf fixture.tar -C /srv/td/fight/project; cp BUG.md /srv/td/fight/; chown -R fighter: /srv/td/fight
