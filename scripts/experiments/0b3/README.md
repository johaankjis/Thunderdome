# Experiment 0B.3: first private two-fighter test

Proves that two coding tools can fix the same bug at the same time, without a human, and be graded without access to any login. The bug is made up. This is an experiment, not a scored fight: `docs/FIGHT_RULES.md` scoring is not built yet.

**Status:** stand-in tests passed on December 28, 2026. No real AI fight has been run.

## Run it

```bash
scripts/experiments/0b3/run-fight.sh --stand-in good wrong 60   # no AI, but starts the Sprites
scripts/experiments/0b3/run-fight.sh --approved-by-johaan       # real AI sessions, only with Johaan's approval
```

Output goes to the ignored `.tools/experiment-0b3/`: `runs/` for real fights and `standin-runs/` for stand-ins. Raw output can contain sensitive text, so never commit it.

## Manifest

| Item | Value |
| --- | --- |
| Fly CLI | flyctl 0.5.42, in `.tools/bin/` |
| Fighters | `td-fighter-a` and `td-fighter-b`: 2 CPU, 4 GB, 100 GB disk, $0.18 monthly limit, private URL |
| Sprite image | `ghcr.io/superfly/s2-default@sha256:9548be14359ba28b35de72836bfdc3cbb0d7b767c23310f357d7e3cf12813cf6` |
| Corner A | Claude Code 2.1.286, binary SHA-256 `fe503f65c6289d59c23e5b21ae44f03583f997dd33a2cbfc75ab4f96fb8fc73f` |
| Corner B | Codex 0.159.2, binary SHA-256 `1748767b230ebfc3d4ab7e4e254920d0c0ad9691fd8c11f190e7d44511a4a92e` |
| Models | Each tool's default. Not known until the first real run |
| Test environment | Python 3.14.8, pytest 9.2.0, pinned in `setup/requirements.txt` |
| Fixture | `tabsplit`, 5 visible and 5 hidden tests. `fixture.tar` SHA-256 `0c355dd3a807c210b36ac99ab86753defd7e26ffe8bb7e9f738e6f01d081d5e8` |
| Fixture check | Original code failed 3 of 3 runs, on 4 hidden tests. `reference.patch` passed 10 of 10 tests in 3 of 3 runs |

Both tools are installed on both Sprites, with automatic updates off for Claude Code.

## Checkpoints

| Name | Contains |
| --- | --- |
| `grade-0b3-v2` | Tools, pytest and the buggy fixture. No login, hidden tests or reference fix |
| `fight-0b3` | The same, plus one tool's login. Private: never fork or share it, and delete it when the experiments end |

To rebuild `grade-0b3-v2`: run `build-setup.sh`, upload `.tools/experiment-0b3/setup` to a new fighter, run `install.sh` there as root, delete the upload, confirm `td-check-clean` passes, then take the checkpoint. Sign in and take `fight-0b3` only after that.

## Isolation

- Any program on a Sprite can normally reach Fly's control API, which can restore or delete checkpoints. `td-fight` and `td-grade` block it.
- While fighting, a tool reaches only the hosts in `policy/`. Everything else is denied.
- Provider web search is turned off in each tool's admin settings. Confirm this in the first real log.
- The hidden tests and reference fix stay on the controller until grading.

## Time limit

- 600 seconds for a real fight, set in `run-fight.sh`.
- `td-fight` stops the tool at the limit. One second later the controller force-stops anything still running as the fighter.
- Work saved before the limit is still collected and graded.
- Times are measured at the controller and include about half a second of connection overhead.

## Grading

1. Collect the fix as a text patch. Stop if any output looks like a login token.
2. Deny all network access, restore `grade-0b3-v2` and confirm that no login is present.
3. Apply the patch to the original code, ignoring changes to `tests/`, `pyproject.toml` and `conftest.py`.
4. Add the hidden tests and run everything with no network, control API or home folders, for at most 60 seconds.
5. Pass only if every expected test ran and passed. A missing or strange report is a failure.
6. Restore `grade-0b3-v2` and stop both Sprites.

## Known limits

- A malicious fix could read the hidden tests while they run and fake a full pass. Read both patches by hand.
- A tool can read its own login. The token check catches plain text, not disguised text.
- A new binary file makes the patch fail.
- These hidden tests are visible in this repository, so the fixture is only good for testing the pipeline. Never commit hidden tests for a real fight.
