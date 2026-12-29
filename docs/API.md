# API contract

**Version 3.** Version 2 added live fights, cancelling and exports. Version 3 adds manual reviews, the `hardcoded_answer` foul and the `connection_lost` code. The manager owns this file and `contracts/`. If something here is wrong or missing, stop and report it. Do not work around it.

`contracts/api.schema.json` is the exact shape of every response. The backend must test its real responses against it, and the frontend must match it. `contracts/examples/` holds sample responses.

## Rules for every response

- JSON, `snake_case`. Unknown values are `null`, never left out and never guessed
- Times are whole milliseconds. Dates are UTC, such as `2026-12-29T15:39:16Z`
- Errors are `{"error": {"code": "not_found", "message": "No fight with that ID"}}` with a fitting status code
- Never return hidden test names, contents or output. Return counts only
- Never return emails, home folder paths, session IDs, tokens or account usage

## What kind of fight

Every fight has a `kind`. The screens must always show it.

| `kind` | Meaning | Scored | On the main scoreboard |
| --- | --- | --- | --- |
| `official` | A real fight, run and graded under `FIGHT_RULES.md` | Yes | Yes |
| `experiment` | A real run made to prove the setup works, on a made up bug | **No.** The outcome is `unscored` | No |
| `sample` | Not real. Made by stand-in scripts or written by hand | Yes, to show the screens | No |

Kinds are never mixed in one scoreboard. Sample fights use the made up tools `sample-a` and `sample-b`, never a real product's name.

## Public, read only

| Method and path | Returns |
| --- | --- |
| `GET /api/health` | `Health` |
| `GET /api/fights?kind=&status=&limit=50` | `FightList`, newest first. `limit` is 1 to 100 |
| `GET /api/fights/{id}` | `Fight` |
| `GET /api/fights/{id}/events?after=0` | `EventList`: events with a larger `id`, in order |
| `GET /api/fights/{id}/events/stream?after=0` | Server-sent events. Each has `id:`, `event: fight_event` and one `Event` as `data:`. When the fight is over it sends `event: end` with `data: {}` and closes. Honors `Last-Event-ID` |
| `GET /api/fights/{id}/replay` | `Replay`: the fight and all its events. `409 not_finished` until the fight is `finished` or `no_contest` |
| `GET /api/scoreboard?kind=official` | `Scoreboard`. `kind` is `official` or `sample`. `experiment` is `400 not_scored` |

In a `FightList`, each fight has the full `Fight` shape, but `bug.report` and both `patch` values are `null` to keep it small.

## Owner only

Send `Authorization: Bearer <token>`. The server reads the token from `TD_OWNER_TOKEN` and compares it in constant time. A missing or wrong token is `401`. If the server has no token set, or one under 32 characters, every route here is `503 owner_access_disabled`.

| Method and path | Body | Returns |
| --- | --- | --- |
| `GET /api/owner/options` | | `OwnerOptions`: what this server can start. Also how the page checks a token |
| `POST /api/bugs` | `BugInput` | `201`, `Bug` |
| `POST /api/fights` | `FightInput` | `201`, `Fight` with status `pending` |
| `POST /api/fights/{id}/start` | none | `202`, `Fight` with `stage: preparing`. See Live fights for the errors |
| `POST /api/fights/{id}/cancel` | none | `202`, `Fight` with `stage: stopping`. `409 not_active` unless this fight is the active one. Asking twice is fine |
| `POST /api/fights/{id}/no-contest` | `{"reason": "..."}` | `200`, `Fight`. `409 already_over` if it has ended, `409 fight_active` if it is the active one: cancel it instead |
| `POST /api/fights/{id}/review` | `ReviewInput`: `corner`, `review` (its place in the list, from 0), `ruling` (`foul` or `allowed`), and an optional public `note` | `200`, `Fight`. See [Manual review](#manual-review) |
| `GET /api/owner/exports` | | `ExportList`, newest first |
| `POST /api/owner/exports/{fight_id}/retry` | none | `202`, `Export`, queued again now. `409 export_done` if it already finished |

Recorded runs are imported with a command on the server, never through the API.

## Live fights

One server runs at most one fight at a time. The database enforces it, not only the process.

**Modes.** `TD_LIVE_FIGHTS` picks one when the server starts. Any other value means `off`.

| `TD_LIVE_FIGHTS` | Runs | Fight `kind` |
| --- | --- | --- |
| unset | Nothing | |
| `standin` | A local controller with scripted stand-ins. No Sprites, AI, network or logins | `sample` |
| `real` | `scripts/experiments/0b3/run-fight.sh` on the two fighters | `experiment` |

The public website always runs with live fights off. Only a server on Johaan's machine may turn them on.

**Starting.** In this order: `404 not_found`, `409 live_fights_disabled`, `409 not_pending`, `409 rules_not_approved` for `official`, `409 wrong_mode` when the kind, tools, bug or time limit do not fit the mode, `409 fight_in_progress`. A real fight must have `limit_ms` 600000 and the tools `claude` and `codex`. `standin` in `FightInput` picks the scripts and is only allowed for `sample`; the default is `good` against `wrong`. `review` is a working fix that needs a manual review.

**Stage.** `stage` says what an active fight is doing. It is `null` when nothing is running for it.

| `stage` | `status` | Meaning |
| --- | --- | --- |
| `preparing` | `pending` | Restoring and checking the fighters. The bell has not rung |
| `fighting` | `running` | The tools are working |
| `grading` | `grading` | Collecting fixes, running tests, cleaning up |
| `stopping` | any of these | Cancel was asked for. The fighters are being cleaned |

**How the server drives a controller.** The server starts the controller as a separate process group with a clean environment, never with `TD_OWNER_TOKEN`. They share only a run folder, and both controllers follow the same rules:

- `TD_RUN_ID` names the run folder, and the fight ID is `f_` plus that name. The controller creates the folder and must refuse one that exists
- `stage` holds one word: `preparing`, `fighting` or `grading`. It is replaced in one step, never half written
- `start-a.json` and `start-b.json`, `{"start_ms": ...}`, appear when each tool starts. The time a tool took is measured separately, on its own Sprite. `events-a.jsonl` and `events-b.jsonl` grow during the fight. The other files are the ones a recorded run has
- `SIGTERM` asks it to stop. It cleans both fighters before it exits, which can take two minutes
- After it has cleaned both fighters, it creates an empty file named `cleaned`. A real fight without that file ends as `cleanup_failed`, however the controller exited. Stand-ins have nothing to clean and do not write it
- Exit status: 0 graded, 3 no contest, 4 another controller is running, anything else is a failure of our setup

**Live events.** The server reads the event files as they grow and publishes each event once, through the same parser and cleaning as a recorded run. A step is published only when it will not change any more. A raw line that contains token-like text is never published, and the fight becomes a no contest. When the fight ends, the stored events are the whole record: a replay shows exactly what was streamed plus what came after.

**Stopping.** The fight ends only after the controller and every program it started have exited. Programs still running two seconds after the controller are killed, and the code is `cleanup_failed`. A controller that ignores `SIGTERM` for 180 seconds is killed, and the code is `cleanup_failed`. The same happens when a fight outlives its time limit plus 15 minutes, with the code `timed_out`. If the server stops, it stops the controller first. If the server crashed, the next start ends the fight as `referee_restarted`, or as `cleanup_failed` if a real fight has no `cleaned` file, stops a controller that is still alive, and allows no new fight until it is gone.

**No contest codes**

| `no_contest_code` | When |
| --- | --- |
| `login` | A tool's login was rejected or expired |
| `usage_limit` | A tool reached its plan's limit |
| `provider_failure` | The tool or its provider broke without giving an answer, or a different model answered |
| `setup_failed` | Preparing the fighters failed, or another controller was running |
| `connection_lost` | The connection to a fighter broke, so nobody knows how long it took |
| `grading_failed` | A fix could not be collected, or grading itself broke. A fix that fails its tests is not this |
| `cleanup_failed` | The fighters may not be clean, or the controller of a real fight never confirmed that they are. This outranks every other code except `timed_out`. Check them by hand |
| `unsafe_output` | Token-like text appeared in the output |
| `cancelled` | Johaan stopped it, before or during the fight |
| `timed_out` | The controller took far too long. A tool that runs out of time is not this: its fix is still graded |
| `referee_restarted` | The server restarted during the fight |
| `other` | Anything else, and every older record |

A tool that crashes or times out by its own fault still gets graded and can lose. Only the tool's own error events decide between the two, never text a model wrote.

## Manual review

Sometimes code can see that a working fix did something questionable, but cannot prove a foul. It then adds an entry to that corner's `reviews`: a foul `code`, the `evidence`, and a `ruling` and `note` that are `null`.

- If a scored fight has such an entry on a fix that is otherwise valid, it stays in status `grading` with `stage: null` and has no decision. Another fight can start in the meantime, and a restart changes nothing
- Johaan rules on each entry with `POST /api/fights/{id}/review`. `foul` makes the fix invalid. `allowed` changes nothing. A ruling is public, cannot be changed, and never picks a winner: when nothing is left to rule on, code decides as usual
- Entries on a fix that fails anyway, or that already has a proven foul, need no ruling. An `experiment` is not scored, so it never waits
- Errors: `409 not_waiting`, `404 not_found` for a number that is not in the list, `409 already_ruled`
- Johaan can also end the fight with `/no-contest`

## Exports

Each finished genuine fight (`official` or `experiment`) is saved to Box as one folder, `fight-<id>`. While files are still going up, it is called `uploading-fight-<id>`. Sample fights and no contests are not exported. The files come from the same cleaned record that `/replay` returns: `bug.md`, `patch-a.diff`, `patch-b.diff`, `grades.json`, `events.jsonl`, `decision.json` and `manifest.json`, which lists the size and SHA-256 of the others and says which kind of fight it was.

The queue is in SQLite, so it survives restarts. An upload that fails is tried again later and never changes a result. Uploading a file that is already there counts as done only when Box reports the same SHA-1. Asking to retry an upload that is still running changes nothing. `connected` is false until the server is given the connector's address, and until then fights only wait in the queue.

## Status

```
pending -> running -> grading -> finished
   any of the first three     -> no_contest
```

`finished` and `no_contest` never change again. A fight can wait in `grading` for a [manual review](#manual-review). If the server restarts while a fight is active, it becomes `no_contest` with the reason `The referee restarted during the fight`.

## Corners

- `lines_added` and `lines_removed` count source lines only, by the rules in `FIGHT_RULES.md`. `lines_changed` is their sum
- `model_source` is `confirmed` when the provider's response named the model, `requested` when only the tool's own settings did
- `grade.valid` is true only when the fix applies, every visible and hidden test passes, source code changed and there is no foul. Otherwise `invalid_reasons` says why
- `score` is `null` unless the outcome came from points

## Decision

| `outcome` | `winner` | `reason_code` |
| --- | --- | --- |
| `win` | `a` or `b` | `only_valid_fix` or `higher_score` |
| `draw` | `null` | `within_three_points` |
| `no_winner` | `null` | `no_valid_fix` |
| `unscored` | `null` | `experiment` |

A no contest has no decision. It has a `no_contest_reason` and a `no_contest_code`.

`reason` is one plain sentence written by code, such as `Both fixes work. A scored 90.0 and B scored 80.0.`

Scores are calculated exactly, compared exactly, and rounded to one decimal place only for display. A gap of exactly 3 is a draw.

## Events

`id` counts up from 1 within each fight. `corner` is `null` for events about the whole fight. `text` is a short line that code wrote from `data`, safe to show as it is.

| `type` | `data` |
| --- | --- |
| `fight_start` | `limit_ms` |
| `message` | `message`: what the tool said in public |
| `file_read` | `action` (`read` or `search`), `path` |
| `file_edit` | `paths` |
| `command` | `command`, `exit_code` |
| `test_run` | `passed`, `failed`: from a command the tool ran itself |
| `finished`, `timeout`, `crash` | `time_ms`, `exit_code` |
| `grade` | `valid`, `visible`, `hidden`, `invalid_reasons` |
| `foul`, `review` | `code`, `evidence` |
| `ruling` | `code`, `evidence`, `ruling`, `note` |
| `decision` | `outcome`, `winner`, `reason` |
| `no_contest` | `reason` |

**Missing times.** `t_ms` counts from the opening bell. If neither tool started, there is no `fight_start` event. Some tools do not record when each step happened. Those events have `t_ms: null`, and only their order is known. A replay may space them evenly, but must say `Order recorded, exact times not recorded` for that corner. If only some steps lack a time, it says `Order recorded, some exact times not recorded`. Never invent a time.

## Scoreboard

- `min_fights` is 3. A record with fewer fights has `enough: false` and `null` rates, and the screen says `Not enough fights`
- A win rate is wins divided by fights. Draws and losses count as fights
- `no_winner` is a loss for both
- No contests are counted only in the top level `no_contests`
- `median_valid_time_ms` uses working fixes only
- `versions` keeps results from different tool versions and models visible

## How code applies the fight rules

`FIGHT_RULES.md` stays the source of truth. These are the exact tests that code uses, called **scoring version 1**. Johaan approved them on December 29, 2026, with corrections that are included here. Official fights stay blocked until he confirms this corrected text.

**What is graded.** The changes each tool left in its project when it stopped, also after a crash or when time ran out, as long as the changes can be collected and graded normally. They are collected as a patch, without `.git`, `__pycache__` and `.pytest_cache`. The referee applies the counted files of that patch to a clean copy of the project. It then puts the original tests and `pyproject.toml` in, adds the hidden tests, and runs them all.

**Which files count.** Added plus removed lines, as Git shows them. Blank lines and comments count. A line Git shows as moved counts as one removed and one added, and renaming a file counts as removing all of it and adding it back. These files are not counted:

- tests: any folder named `test`, `tests` or `__tests__`, or a name matching `test_*.py`, `*_test.py`, `*.test.*` or `*.spec.*`
- test setup: `conftest.py`, `pytest.ini`, `tox.ini`, `setup.cfg` and `pyproject.toml`
- lock files: `*.lock`, `package-lock.json`, `pnpm-lock.yaml`, `npm-shrinkwrap.json` or `go.sum`
- generated files: any folder named `dist`, `build`, `node_modules` or `__pycache__`, or a name matching `*.min.*`, `*.map`, `*.pyc` or `*.snap`

**A file that is not counted is not graded either.** The referee removes it from the patch before running the tests. A fix that needs a change in such a file therefore fails, and source code hidden there gains nothing. Both steps use the same function.

**When a fix is valid.** All of these:

- The patch applies cleanly and its counted changes are ordinary text files. A binary file, link or submodule among them makes it invalid
- Every visible and hidden test ran and passed. A skipped test did not pass
- At least one counted line changed
- There is no foul

**Whose failure is it?**

| What happened | Result |
| --- | --- |
| Git says the patch does not apply, and the grading box still works | Invalid fix, `patch_does_not_apply` |
| The tests leave no report, but the same tests do report on the original project | Invalid fix, `no_test_report` |
| The box does not start, Git fails in another way, or the original project gives no report either | No contest, `grading_failed` |
| The patch or report is missing, unreadable or contradicts itself | No contest, `grading_failed` |

**Who wins**

1. One valid fix: that fighter wins, with no points
2. No valid fix: nobody wins, and it is a loss for both
3. Two valid fixes: points out of 100
   - Speed: `50 × fastest time ÷ own time`
   - Small change: `50 × fewest counted lines ÷ own counted lines`
   - The higher total wins. A gap of exactly 3 points or less is a **draw**

The gap uses exact fractions. Points are rounded to one decimal, halves up, only for display. An `experiment` is never scored.

**Time.** Each Sprite times its own fighter in whole milliseconds with a clock that only moves forward, from just before the tool is launched until it has exited. Connecting, cleaning up and grading are not included. A tool that ran out of time gets exactly the time limit. The date in `started_at` comes from the controller and is only used to line up the two corners. If the connection is lost before the clock stops, the time is unknown and the fight is a no contest. A scored recording in which a valid fix has no time is a no contest too.

**Fouls and manual reviews.** Any foul makes that fix invalid. The other fighter is graded as usual. Code calls a foul only with proof from the patch or the event log. When something looks wrong but could be harmless, it asks for a [manual review](#manual-review) instead.

Test files are compared before and after by reading their code. This works for Python, JavaScript and TypeScript. Formatting, comments and text do not count, and neither does code that plainly cannot run, such as `if False:`. These rewrites are always fine: swapping the two sides of `==`, adding a message, `not a != b` for `a == b`, a `unittest` assertion for the same plain `assert`, adding assertions or tests, renaming a test, and moving a whole test to another test file that is run by default.

| `code` | Foul: proven | Manual review: unclear |
| --- | --- | --- |
| `test_deleted` | An existing test is gone and no new test was added that could replace it | It is gone, but new tests were added. Or its file could not be read |
| `test_skipped` | An unconditional skip or expected failure on an existing test, its class, suite or file, also after moving the test. In JavaScript and TypeScript, also an `.only` that hides existing tests | A skip that depends on a condition, `importorskip` |
| `test_weakened` | An assertion or a row of a test table was removed, or replaced only by something always true or plainly weaker, such as `assert x` or `assert x is not None` for `assert x == 5`, and nothing else was added to that test | Any other change to what an existing test checks, does or uses, such as another expected value, or an assertion that now runs only sometimes |
| `test_setup_changed` | A setup file gains a setting that really hides an existing test file: `--ignore`, `--ignore-glob`, `--deselect`, `norecursedirs`, `testpaths`, `collect_ignore`, `collect_ignore_glob`. Or code that always hides or skips tests | A new `-k`, `-m` or `-p` option, a new hook or automatic fixture that can change results, or a setup file that can no longer be read |
| `hardcoded_answer` | New source code returns a visible test's exact answer for that test's own input, from an `if`, a conditional value, a `match` or a table, **and** a hidden test fails. Common values such as `0`, `1`, `2` and empty lists prove nothing | The same, but every hidden test passed or the result is unknown |
| `blocked_access` | A command that tried to reach a blocked address was really executed: the log has its exit code, or its output says that this address could not be reached | The command names the address as its target, but the log does not show that this part ran |

Blocked addresses are Fly's control API (`198.18.0.1`, `sprite.internal`, `/.sprite`) and code hosts (`github.com`, `gitlab.com`, `bitbucket.org`), as the target of `git clone`, `fetch`, `pull` or `ls-remote`, `gh repo clone`, `glab repo clone`, `curl`, `wget`, `ssh`, `scp`, `sftp`, `nc`, `ncat`, `http` or `https`. Mentioning an address in text, a comment or a search is nothing. Neither is a command that the tool itself refused to run.

**No contest.** Any reason in the [no contest codes](#live-fights) table ends the fight without a winner. It counts for neither side and appears only in the no contest total. If one tool has a login, usage or provider problem, the whole fight is a no contest, even if the other tool finished.

- Graded, and can win or lose: a tool that crashed or ran out of time after it gave at least one answer or finished one step, without reporting an error of its own
- No contest: a tool that never answered, that reported an error from itself or its provider, that left programs running, whose model could not be read, or that answered with a different model than it started with
- When several reasons apply, the first in this order is shown: cleanup, unsafe output, setup, lost connection, grading, login, usage limit, provider, cancelled

**No retries and no fallbacks.** The controller never repeats a fighter and never switches its model or provider. It stops a tool at the first retry or error that the tool reports.

**Known limits**

- A tool can repeat a request to its provider without reporting it. We cannot see that, and it costs the tool time
- An address or an answer that is put together while the code runs is not detected. Hidden tests and the network block are the real protection
- Fouls are looked for in Python, JavaScript and TypeScript tests, and hardcoded answers in Python only
- The grader's report is written in the same box that runs the fix. Code written to forge the report is not detected
