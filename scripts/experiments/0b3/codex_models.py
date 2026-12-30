# Runs on fighter B, as the fighter. Prints the model names from Codex's session files.
import glob, json, os
names = []
for path in sorted(glob.glob(os.path.expanduser("~/.codex/sessions/**/*.jsonl"), recursive=True)):
    # Codex can be stopped while it writes, even in the middle of a character. What was cut off must not hide the rest.
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            entry = json.loads(line)
            name = entry["payload"]["model"] if entry["type"] == "turn_context" else None
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
        if isinstance(name, str) and 0 < len(name) <= 80 and name not in names and len(names) < 20:
            names.append(name)
print(json.dumps(names))
