# Benchmark bugs

Place each benchmark in `.tools/benchmarks/<bug_id>/` on the worker. Git ignores this folder. Set `TD_BENCHMARKS` to use another parent directory. IDs start with `b_` and use lowercase ASCII letters, digits and underscores. `b_tabsplit` is the built-in demonstration.

| File | Contents |
| --- | --- |
| `bug.json` | Exactly `id`, `title`, `type` and `publish_code`. The ID matches the folder name. Types are `python`, `frontend`, `data`, `config` and `other` |
| `BUG.md` | A neutral description of the symptom and expected behavior |
| `fixture/` | The original project, including `pyproject.toml` and a flat `tests/` directory of `test_*.py` files |
| `hidden/` | A flat directory of `test_*.py` files with distinct module and function names |
| `reference.patch` | The known fix as a Git diff. It must apply at the root of `fixture/` and change only graded files |
| `source.json` | Private provenance notes as a JSON object, such as the repository and commit IDs |

Set `publish_code` to `false` unless Johaan has approved showing this fixture's code. A private benchmark withholds patches and project paths in public replays and exports. The title and report are public in either case.

From `backend/`, run the qualifier using the project's Python environment.

```bash
../.tools/venv/bin/python -m thunderdome.benchmarks qualify ../.tools/benchmarks/b_example
```

It prints one JSON report and exits nonzero for a failure. Use it on trusted benchmark code. It runs copied files with a clean environment and a 60-second limit per invocation. It uses `unshare -rn` when available and otherwise blocks Python socket calls and external commands in the pytest process. The report names the method used.

Each phase runs three times from a fresh project copy. The visible suite must pass before the fix. The combined suite must run before the fix, with all visible tests passing and at least one hidden test failing. Every test must pass after the reference patch. Test cases must match the grader's inventory of top-level functions. Use literal lists for `pytest.mark.parametrize`. Imports may use the standard library, pytest and modules in the project. The qualifier checks size, file count, credential-like and personal text, and hidden test names in visible materials. It warns when the report mentions names from the reference patch.

Build the private referee release with `scripts/dev/make-release.sh --bug b_example`. Repeat `--bug` for each benchmark. Each selected benchmark becomes `benchmarks/<bug_id>/` in the release. It carries the fixture, report and metadata, plus the hidden inventory in `hidden.json`. Hidden test source, provenance notes and the reference patch stay on the worker. Use a fresh ID for an updated benchmark so older recordings keep their original materials. See [WORKER.md](WORKER.md) for how the worker and referee compare their copies.
