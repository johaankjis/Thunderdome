# Runs on fighter B, as the fighter. Prints the model names from Codex's session files.
import glob, json, os
names = []
for path in sorted(glob.glob(os.path.expanduser("~/.codex/sessions/**/*.jsonl"), recursive=True)):
    for line in open(path):
        try:
            entry = json.loads(line)
            name = entry["payload"]["model"] if entry["type"] == "turn_context" else None
        except (ValueError, KeyError, TypeError):
            continue  # A line that was cut off when time ran out must not hide the others.
        if name and name not in names:
            names.append(name)
print(json.dumps(names))
