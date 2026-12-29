"""Run the server. Ctrl+C or SIGTERM closes open event streams, then stops an active fight cleanly."""

import argparse

import uvicorn


def main():
    parser = argparse.ArgumentParser(prog="python -m thunderdome")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    # Without a limit, one viewer's open event stream would keep the server from stopping the fight.
    uvicorn.run("thunderdome.app:create_app", factory=True, host=args.host, port=args.port,
                timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
