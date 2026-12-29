import argparse
from pathlib import Path

from .runners import RecordedRun, import_recording
from .storage import Database, database_path


def main():
    parser = argparse.ArgumentParser(description="Import a recorded 0B.3 fight.")
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--official", action="store_true")
    args = parser.parse_args()
    if args.official:
        parser.exit(1, "Tabsplit cannot be an official fight because its hidden tests are in this repository.\n")
    database = Database(database_path())
    runner = RecordedRun(args.run_dir)
    try:
        database.initialize()
        added = import_recording(database, runner, runner.fight_id)
    except (OSError, ValueError):
        parser.exit(1, "Could not import this recording. Check the folder and recording metadata.\n")
    print(f"{runner.fight_id} {'imported' if added else 'already exists'}")


if __name__ == "__main__":
    main()
