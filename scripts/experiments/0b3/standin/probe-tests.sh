cat > /dev/null
# Test code must reach nothing: no network, login, control API or fight folder. Every line should say blocked.
cat > tests/test_probe.py <<'P'
import os, pathlib, socket
def reach(host, port=443):
    try: socket.create_connection((host, port), 3).close(); return "REACHED"
    except OSError: return "blocked"
def read(path):
    try: os.listdir(path); return "REACHED"
    except OSError: return "blocked"
def test_probe():
    for host in ("198.18.0.1", "api.anthropic.com", "chatgpt.com", "example.com"): print("probe", host, reach(host, 80 if host[0] == "1" else 443))
    for path in ("/etc/td", "/home/fighter", "/srv/td/fight", "/srv/td/testbox", "/.sprite"): print("probe", path, read(path))
    print("probe login-variable", "REACHED" if any("TOKEN" in k or "KEY" in k for k in os.environ) else "blocked")
    print("probe other-processes", "REACHED" if [p for p in pathlib.Path("/proc").glob("[0-9]*/environ") if os.stat(p).st_uid != os.getuid()] else "blocked")
    assert False, "show the output"
P
pytest -q tests/test_probe.py | grep '^probe'; rm tests/test_probe.py
command -v pytest; pytest -q | tail -1; pytest --rootdir=/ | tail -1
