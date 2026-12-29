# Thunderdome backend

From the checkout root, run `scripts/dev/python-setup.sh`. From `backend/`, run:

```sh
../.tools/venv/bin/python -m uvicorn --factory thunderdome.app:create_app --host 127.0.0.1 --port 8000
TMPDIR="$PWD/../.tools" ../.tools/venv/bin/python -m pytest -q
```

Set `TD_DB` to override the default `.tools/thunderdome.sqlite3`.
Set `TD_OWNER_TOKEN` to a token of at least 32 characters to enable owner requests.
Set `TD_STATIC_DIR` to a built frontend directory to serve the site from the API process.
`TD_LIVE_FIGHTS=1` enables the live controller seam, which currently returns HTTP 501.

Import local recordings from `backend/` using the same `TD_DB`:

```sh
../.tools/venv/bin/python -m thunderdome.seed_samples
../.tools/venv/bin/python -m thunderdome.import_run ../contracts/examples/run-standin
```

Real recordings are experiments by default. Use `--official` only for an approved
real recording whose patch and grading provenance have been reviewed. The importer
checks report consistency against the tabsplit fixture. The report format carries
no independent proof of how the reported test outcomes were obtained.
