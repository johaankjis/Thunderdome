"""Run the server. Ctrl+C or SIGTERM closes open event streams, then stops an active fight cleanly."""

import argparse

import uvicorn

from .storage import database_path
from .upgrade import InUse, only_user


def main():
    parser = argparse.ArgumentParser(prog="python -m thunderdome")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        lock = only_user(database_path())  # Held until the server ends, so that nothing upgrades under it.
    except InUse as error:
        parser.exit(1, f"{error}\n")
    # Without a limit, one viewer's open event stream would keep the server from stopping the fight.
    uvicorn.run("thunderdome.app:create_app", factory=True, host=args.host, port=args.port,
                timeout_graceful_shutdown=2)
    lock.close()


if __name__ == "__main__":
    main()
