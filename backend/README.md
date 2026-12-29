# Thunderdome backend

From the checkout root, run `scripts/dev/python-setup.sh`. From `backend/`, run:

```sh
../.tools/venv/bin/python -m uvicorn --factory thunderdome.app:create_app --host 127.0.0.1 --port 8000
TMPDIR="$PWD/../.tools" ../.tools/venv/bin/python -m pytest -q
```

Set `TD_DB` to override the default `.tools/thunderdome.sqlite3`.
Set `TD_OWNER_TOKEN` to a token of at least 32 characters to enable owner requests.
Set `TD_STATIC_DIR` to a built frontend directory to serve the site from the API process.
Live fights are off by default. Set `TD_LIVE_FIGHTS=standin` to run the bundled
tabsplit scripts and grade them with the project Python environment. Set
`TD_LIVE_FIGHTS=real` on Johaan's machine to use the 0B.3 controller for tabsplit
experiments. Use the owner options endpoint for the available fighters and limits.
A SQLite database allows one live fight at a time. The public site runs with live
fights off.

Live steps appear in the event stream as each tool reports them. The replay
retains the streamed events and adds the final steps and result. Cancel through
the API and wait for the fight to end while the controller cleans up. The server
also stops its controller during shutdown and checks for a surviving controller
when it next starts.

Import local recordings from `backend/` using the same `TD_DB`:

```sh
../.tools/venv/bin/python -m thunderdome.seed_samples
../.tools/venv/bin/python -m thunderdome.import_run ../contracts/examples/run-standin
```

Real tabsplit recordings are experiments. The importer rejects `--official` because
the tabsplit hidden tests are in the repository. It checks report consistency
against the fixture. The report format carries no independent proof of how the
reported test outcomes were obtained.

To look at the site without running a server, build the frontend, then make one
self-contained HTML file from the public API responses of a database:

```sh
../.tools/venv/bin/python ../scripts/dev/make-preview.py ../.tools/thunderdome.sqlite3
```

Open `.tools/preview/thunderdome-preview.html` in any browser. It is read only,
works offline and makes no network requests.
