# Runs on fighter B, as the fighter. Prints the model names from Codex's session files.
import glob, json, os
names = []
for path in sorted(glob.glob(os.path.expanduser("~/.codex/sessions/**/*.jsonl"), recursive=True)):
    for line in open(path):
        entry = json.loads(line)
        name = entry.get("payload", {}).get("model") if entry.get("type") == "turn_context" else None
        if name and name not in names:
            names.append(name)
print(json.dumps(names))
