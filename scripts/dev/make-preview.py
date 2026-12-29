"""Write the whole app and its recorded fights into one HTML file that opens in any browser, offline.

    cd backend && ../.tools/venv/bin/python ../scripts/dev/make-preview.py [DATABASE] [OUTPUT]

It holds only what the public API returns. Nothing in it can start a fight. Build the frontend first.
"""
import json
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

DIST = ROOT / "frontend" / "dist"
SHIM = """
(() => {
  const saved = JSON.parse(document.getElementById('saved').textContent);
  const reply = (status, body) => new Response(JSON.stringify(body), {status, headers: {'Content-Type': 'application/json'}});
  window.fetch = async (input) => {
    const url = new URL(String(input), 'http://preview.invalid');
    if (url.pathname === '/api/fights') {
      const fights = saved['/api/fights'].fights.filter((f) => ['kind', 'status'].every((k) => !url.searchParams.get(k) || f[k] === url.searchParams.get(k)));
      return reply(200, {fights: fights.slice(0, Number(url.searchParams.get('limit') || 50))});
    }
    const body = saved[url.pathname === '/api/scoreboard' ? url.pathname + '?kind=' + (url.searchParams.get('kind') || 'official') : url.pathname];
    if (body) return reply(200, body);
    if (url.pathname.startsWith('/api/owner')) return reply(503, {error: {code: 'owner_access_disabled', message: 'This preview file has no server.'}});
    return reply(404, {error: {code: 'not_found', message: 'Not in this preview file.'}});
  };
})();
"""
BANNER = ('<div style="background:#14120f;color:#f4ecd8;padding:8px 16px;font:14px sans-serif;text-align:center">'
          "Offline preview file. Recorded fights only: nothing here is live.</div>")
POLICY = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"


def collect(database):
    from thunderdome.app import create_app
    from thunderdome.storage import Database
    with tempfile.TemporaryDirectory() as folder:
        # Work on a copy, and never enter the app's lifespan, so no worker or recovery can start.
        copy = Path(folder) / "copy.sqlite3"
        with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
        Database(copy).initialize()
        for name in [name for name in os.environ if name.startswith("TD_")]:
            del os.environ[name]
        os.environ["TD_DB"] = str(copy)
        api = TestClient(create_app())
        def get(path):
            response = api.get(path)
            response.raise_for_status()
            return response.json()
        saved = {path: get(path) for path in (
            "/api/health", "/api/fights?limit=100", "/api/scoreboard?kind=official", "/api/scoreboard?kind=sample")}
        saved["/api/fights"] = saved.pop("/api/fights?limit=100")
        for fight in saved["/api/fights"]["fights"]:
            path = f"/api/fights/{fight['id']}"
            if fight["status"] in ("finished", "no_contest"):
                saved[path], saved[f"{path}/replay"] = get(path), get(f"{path}/replay")
        saved["/api/fights"]["fights"] = [f for f in saved["/api/fights"]["fights"] if f"/api/fights/{f['id']}" in saved]
        return saved


def main(database, output):
    page = (DIST / "index.html").read_text()
    script = (DIST / re.search(r'src="/(assets/[^"]+\.js)"', page)[1]).read_text()
    script = re.sub(r"</(script)", r"<\\/\1", script, flags=re.I)
    style = (DIST / re.search(r'href="/(assets/[^"]+\.css)"', page)[1]).read_text()
    saved = json.dumps(collect(database)).replace("<", "\\u003c")
    title = re.search(r"<title>.*?</title>", page)[0]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{POLICY}">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">{title}<style>{style}</style></head><body>{BANNER}'
        f'<div id="root"></div><script id="saved" type="application/json">{saved}</script><script>{SHIM}</script>'
        f'<script type="module">{script}</script></body></html>')
    print(f"{output} ({output.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    args = [Path(arg).resolve() for arg in sys.argv[1:]]
    main(args[0] if args else ROOT / ".tools/m1.sqlite3", args[1] if len(args) > 1 else ROOT / ".tools/preview/thunderdome-preview.html")
