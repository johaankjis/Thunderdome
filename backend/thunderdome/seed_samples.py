import json

from .redaction import redact
from .storage import ROOT, Database, database_path, sample_corner


def seed(database):
    count = 0
    for path in sorted((ROOT / "contracts" / "examples").glob("replay-*.json")):
        replay = redact(json.loads(path.read_text()))
        fight = replay["fight"]
        fight["kind"] = "sample"
        for key, corner in fight["corners"].items():
            sample = sample_corner(key)
            corner.update({"tool": sample["tool"], "tool_name": sample["tool_name"]})
        count += database.import_replay(fight, replay["events"])
    return count


def main():
    database = Database(database_path())
    database.initialize()
    print(f"Imported {seed(database)} sample fights")


if __name__ == "__main__":
    main()
