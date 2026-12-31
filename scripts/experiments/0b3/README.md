# Experiment 0B.3: first private two-fighter test

Proves that two coding tools can fix the same bug at the same time, without a human, and be graded without access to any login. The bug is made up. Runs are recorded as an `experiment` and never scored. Scoring exists in `backend/`, but official fights stay blocked until Johaan approves them.

**Status:** one real fight finished on December 29, 2026. Both tools fixed the bug. Since then, both tools got the same test runner. It has passed local tests only: **the fighters still need new checkpoints before the next run**, see below.

## Run it

```bash
scripts/experiments/0b3/run-fight.sh --stand-in good wrong 60   # no AI and no logins, but starts the Sprites
scripts/experiments/0b3/run-fight.sh --approved-by-johaan       # real AI sessions, only with Johaan's approval
scripts/experiments/0b3/run-fight.sh --check-claude --approved-by-johaan  # one tiny real Claude request
python3 -m unittest discover -s scripts/experiments/0b3   # local tests, never touch a Sprite
```

The server drives the same script. `TD_RUN_ID` names the run folder, `stage` and `start-*.json` show progress, and `SIGTERM` stops the fight and cleans both fighters. Only one controller can run at a time.

To renew Claude Code's login, Johaan runs `claude-login.sh new`, then `claude-login.sh save`, in his own terminal. Stand-ins reset fighter A, so never run one between saving a login and taking its checkpoint.

### Claude login troubleshooting

The browser authorization code completes the `setup-token` flow. The OAuth token that Claude Code prints afterward is the credential saved on Fighter A. Remote interactive TTY input truncated earlier attempts. The successful repair used non-interactive `tdfly sprites exec --stdin` to transfer the complete token without printing it. The save helper now reads the hidden input at the local terminal and uses that transport. A subscription request through the fight sandbox returned `OK` from `claude-sonnet-5-5`, and the verified credential was checkpointed as `fight-0b3-v2`. File permissions and a local login status check alone cannot verify provider acceptance.

Output goes to the ignored `.tools/experiment-0b3/`: `runs/` for real fights, `standin-runs/` for stand-ins and `login-checks/` for login checks. Raw output can contain sensitive text, so never commit, upload or export it. The server publishes a short list of facts from it, see What is public in `docs/API.md`.

## Manifest

| Item | Value |
| --- | --- |
| Fly CLI | flyctl 0.5.42, in `.tools/bin/` |
| Fighters | `td-fighter-a` and `td-fighter-b`: 2 CPU, 4 GB, 100 GB disk, $0.18 monthly limit, private URL |
| Sprite image | `ghcr.io/superfly/s2-default@sha256:9548be14359ba28b35de72836bfdc3cbb0d7b767c23310f357d7e3cf12813cf6` |
| Corner A | Claude Code 2.1.286, binary SHA-256 `fe503f65c6289d59c23e5b21ae44f03583f997dd33a2cbfc75ab4f96fb8fc73f` |
| Corner B | Codex 0.159.2, binary SHA-256 `1748767b230ebfc3d4ab7e4e254920d0c0ad9691fd8c11f190e7d44511a4a92e` |
| Models | Each tool's default. `result.json` records Claude's response models and Codex's requested models separately. The installed Codex CLI does not expose the provider's response model in the run events |
| Test environment | Python 3.14.8, pytest 9.2.0, pinned in `setup/requirements.txt` |
| Fixture | `tabsplit`, 5 visible and 5 hidden tests. `fixture.tar` SHA-256 `0c355dd3a807c210b36ac99ab86753defd7e26ffe8bb7e9f738e6f01d081d5e8` |
| Fixture check | Original code failed 3 of 3 runs, on 4 hidden tests. `reference.patch` passed 10 of 10 tests in 3 of 3 runs |

Both tools are installed on both Sprites, with automatic updates off for Claude Code.

## Checkpoints

| Name | Contains |
| --- | --- |
| `grade-m11` | Made December 30. Tools, pytest, the shared test runner and the buggy fixture. No login, hidden tests or reference fix |
| `fight-m11` | Made December 30. The same, plus one tool's login. Private: never fork or share them, and delete them when the experiments end |
| `grade-0b3-v2`, `fight-0b3-v2` on A, `fight-0b3` on B | The versions before the shared test runner |
| `fight-0b3` on A | Holds a rejected Claude login. Never use it |

**To add the test runner, once Johaan approves starting the fighters.** No new login is needed. On each fighter, once for the old `grade` checkpoint and once for the old `fight` checkpoint: deny all network access, restore it, upload `.tools/experiment-0b3/setup`, run `install-test-runner.sh` there as root (it installs all current `td-*` programs, so the old checkpoint also gets the new collector and grader), delete the upload, and take the new checkpoint. Run `td-check-clean` before taking `grade-m11`. Then prove it, in this order:

1. `run-fight.sh --stand-in probe-tests probe-tests`. Every `probe` line must say `blocked`, and `command -v pytest` must print `/opt/td/shims/pytest`
2. As the fighter on B, `codex sandbox` with the same settings must be able to run `pytest -q`. This uses no AI
3. One approved `--check-claude`. It fails unless Claude reports exactly the six expected tools

To rebuild from nothing: run `build-setup.sh`, upload `.tools/experiment-0b3/setup` to a new fighter, run `install.sh` there as root, delete the upload, confirm `td-check-clean` passes, then take `grade-m11`. Sign in and take the fight checkpoint only after that.

## Isolation

- Any program on a Sprite can normally reach Fly's control API, which can restore or delete checkpoints. `td-fight` and `td-grade` block it.
- While fighting, a tool reaches only the hosts in `policy/`. Everything else is denied.
- **Both tools can run the visible tests, with the same command and limits.** `pytest` on a fighter is a small program that hands the request to `td-testd`, which runs outside the tool's sandbox. It copies the project as the fighter, then tests the copy as another user with no network, control API, login, home folder or fight folder, for at most 60 seconds, with 1 GB of memory. Only test paths and a few display options are accepted. The controller proves that it works on both fighters before the bell.
- Claude uses restricted mode with exactly `Read`, `Edit`, `Write`, `Glob`, `Grep` and `Bash`. Bash is allowed for `pytest` only: by the permission rules, and by a hook that blocks every other command. The command excludes remote tools, web tools, notifications and MCP servers.
- Codex keeps its own shell, inside its sandbox with no network. It could run other local commands before too. Claude has separate tools for reading and searching instead.
- Session settings disable the `AGENTS.md` loader and plugin-authoring skill. The initialization check accepts only the exact built-in metadata for `cc-plugin-sec-default`, which protects managed policy from user plugins. Claude Code 2.1.286 reports no skills, agents, hooks, MCP or LSP components for that guard. The same check still requires all six coding tools and zero MCP servers. [Claude Code built-in mods](https://code.claude.com/docs/en/plugins/mods/overview#mods-built-into-claude-code)
- Codex disables web search, apps, plugins, hooks, browser and computer tools, notifications and MCP configuration. Its shell commands use the workspace-write sandbox with network access disabled. Its provider connection still uses the Sprite's separate egress allowlist.
- Before real execution, each fighter's checkout is compared with its checkpoint's fixture archive. Both archive hashes must match. Session events and patch files stay private.
- The hidden tests and reference fix stay on the controller until grading.

## Running another benchmark

Qualify the fixture first using [Benchmark bugs](../../../docs/BENCHMARKS.md). Run `run-fight.sh --stand-in good wrong --bug b_example` to exercise it on both Sprites, or append `--bug b_example` to an approved real fight. With no flag the controller uses tabsplit. For other bugs, the controller installs the selected fixture and report after restoring the fight and grading checkpoints, then checks both fixture hashes. The visible preflight expects the benchmark's test count. Hidden tests are sent at grading.

The `good` stand-in applies the reference patch and `wrong` adds a comment to a source file. The local Python stand-in controller supports tabsplit only.

## Time limit

- 600 seconds for a real fight, set in `run-fight.sh`.
- `td-fight` stops the tool at the limit, and kills it one second later if it ignores that. Thirty seconds after the limit the controller force-stops anything still running as the fighter, in case the first stop failed.
- Work saved before the limit is still collected and graded.
- `td-clock` measures the time on the fighter's own Sprite, as root, with a monotonic clock. The connection is not included. It marks its lines with a secret that the fighter cannot read, and `read_clock.py` takes them out of the event stream. If its last line never arrives, the fight is a no contest.

## No contest

`read_result.py` reads each tool's own events before grading. Authentication, quota, CLI and infrastructure failures produce a no contest with exit status 3. The controller also records collection, grading and cleanup failures as no contests. Recognized provider errors from a model or shell command's text are ignored. Stand-ins can still grade a patch after a simulated fighter crash to exercise that path.

The controller starts each CLI once and stops it at its first emitted retry or error event. Claude sets its retry limit to zero. Codex 0.159.2's built-in ChatGPT provider can retry requests and recover from a 401 internally before emitting an event. Its built-in provider ignores retry-count overrides. This version cannot guarantee the experiment's strict no-retry condition.

## Grading

1. `td-collect` prints the fighter's changes as a patch, as the fighter's user. It first opens the fighter's folder again, in case the fighter locked it. It ignores every Git setting that the fighter left, passes file names with a zero byte between them, and skips `.git`, `__pycache__`, `.pytest_cache`, pipes and sockets. A project over 256 MB, a file over 8 MB or a project that cannot be read gives an unusable patch. That is the fighter's failure, not ours.
2. Stop if any output looks like a login. This is the same check that the server uses, in `backend/thunderdome/publication.py`.
3. Deny all network access, restore `grade-m11` and confirm that no login is present. Apply only the files that count toward the size score, by the list in `docs/API.md`. A patch that does not fit the original project is a failed fix.
4. Add the hidden tests and run everything with no network, control API or home folders, for at most 60 seconds.
5. Pass only if every expected test ran and passed. The same tests run on the original project first. If those do not report, grading is broken and the fight is a no contest. After that, a fix whose tests do not report in the same way has failed, for example because of a syntax error. `pytest` reads only the original `pyproject.toml` here.
6. After the grade is settled, run `pytest` on the fighter's own project, without the hidden tests. `own_suite` in `grade-*.json` lists the tests that ran, so the server can see whether a moved test is really found. It can only lead to a manual review.
7. Restore `grade-m11` and stop both Sprites. This happens however a run ends.

## Known limits

- A malicious fix could read the hidden tests while they run and fake a full pass. Read both patches by hand.
- A tool can read its own login. The token check also looks through nested JSON, escapes, base64 and hex, but it cannot catch every disguise.
- A binary file, link or submodule among the counted files makes the fix invalid. One that does not count, such as a cache, is ignored.
- The code that lists `own_suite` runs beside the fighter's code, so a malicious fix could fake that list.
- These hidden tests are visible in this repository, so the fixture is only good for testing the pipeline. Never commit hidden tests for a real fight.
