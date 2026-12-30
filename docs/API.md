# API contract

**Version 4.** Version 2 added live fights, cancelling and exports. Version 3 added manual reviews, the `hardcoded_answer` foul and the `connection_lost` code. Version 4 publishes only listed fields of each event, adds `patch_status`, and adds holds on exports. The manager owns this file and `contracts/`. If something here is wrong or missing, stop and report it. Do not work around it.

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
| `POST /api/owner/exports/{fight_id}/lift-hold` | none | `200`, `ExportList`. Johaan checked this fight, so exports may go on. `409 fight_active` while it still runs, `404 not_found` if it holds nothing up |
| `GET /api/owner/fights/{id}/patch/{corner}` | | The original patch, byte for byte, as a download. `404 not_found` if this server does not have the run folder, `413 too_large` over 8 MB |

Text that Johaan writes himself, such as a bug report, a reason or a note, is public too. If it looks like a login, an email address or a home folder, the answer is `422 private_text` and nothing is saved.

Recorded runs are imported with a command on the server, never through the API.

## What is public

**Raw evidence stays private.** A tool's log, messages, commands, output and original patch stay in the run folder on Johaan's machine. Public records are built separately, in `backend/thunderdome/publication.py`, from the few fields listed under [Events](#events). Nothing is cleaned and then shown as if it were the original.

- **Messages:** only that the tool wrote one, never the words
- **Commands:** known program names such as `pytest` or `git`, or `other`, and the exit code. Never the arguments or the output
- **Files:** only paths of the original project. Other files are counted, not named, because a fighter can write anything in a file name
- **Patches:** the exact patch or none. `patch_status` is `published`, `none` when there is no change, or `withheld` when code is not sure that the patch is safe to show. It is also `withheld` over 256 KB, when it is not plain text, or when a file has an unusual name. A withheld patch is still graded and scored. Johaan can download the original and read it

The same rules are applied again when older records are read, so a record from before version 4 shows only these fields too.

**When a login may have leaked.** Code looks for the shapes of logins in the logs, error output, patches and tool versions, also inside nested JSON, escapes, base64 and hex. Everything that has been written so far is checked before anything new is published. A log over 32 MB cannot be checked and counts as unsafe. One hit stops everything at once: no more events from either fighter are published, the fight ends as `unsafe_output`, and no fight is exported until Johaan lifts the hold. Only stage changes, cleanup and the end of the fight are still shown.

**This is not a guarantee.** No scan can prove that a text holds no secret. That is why a fighter's words are not published at all, why a doubtful patch is withheld, and why fighters use logins that can be revoked.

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

**Live events.** The server reads the event files as they grow and publishes each event once, through the same rules as a recorded run. A step is published only when it will not change any more. If token-like text appears, publishing stops, as described in [What is public](#what-is-public). When the fight ends, the stored events are the whole record: a replay shows exactly what was streamed plus what came after.

**Stopping.** The fight ends only after the controller and every program it started have exited. Programs still running two seconds after the controller are killed, and the code is `cleanup_failed`. A controller that ignores `SIGTERM` for 180 seconds is killed, and the code is `cleanup_failed`. The same happens when a fight outlives its time limit plus 15 minutes, with the code `timed_out`. If the server stops, it stops the controller first. If the server crashed, the next start ends the fight as `referee_restarted`, or as `cleanup_failed` if a real fight has no `cleaned` file, stops a controller that is still alive, and allows no new fight until it is gone.

**No contest codes**

| `no_contest_code` | When |
| --- | --- |
| `login` | A tool's login was rejected or expired |
| `usage_limit` | A tool reached its plan's limit |
| `provider_failure` | The tool or its provider broke without giving an answer, or a different model answered |
| `setup_failed` | Preparing the fighters failed, or another controller was running |
| `connection_lost` | The connection to a fighter broke, so nobody knows how long it took |
| `grading_failed` | A fix could not be collected, or grading itself broke. A fix that fails its tests, or that cannot be used because of what the fighter did, is not this |
| `cleanup_failed` | The fighters may not be clean, or the controller of a real fight never confirmed that they are. This outranks every other code except `timed_out`. Check them by hand |
| `unsafe_output` | Token-like text appeared in the output. Exports are on hold until Johaan has checked it |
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

Each finished genuine fight (`official` or `experiment`) is saved to Box as one folder, `fight-<id>`. While files are still going up, it is called `uploading-fight-<id>`. Sample fights and no contests are not exported.

**Only approved files go out.** When a fight finishes, the server builds its files from the public record: `bug.md`, `patch-a.diff`, `patch-b.diff`, `grades.json`, `events.jsonl`, `decision.json` and `manifest.json`. It checks each one for logins, private text and the names of the hidden tests, and then saves exactly those bytes with their SHA-256. `manifest.json` lists the size and SHA-256 of the others, says which kind of fight it was, and says for each patch whether it was published. A patch that is not published is left out. The upload sends only the saved bytes, and refuses if one differs from its hash or from the manifest.

Approval needs the hidden tests, to check that none of their names slipped in, so it happens on Johaan's machine and travels with the record. `td-ref` does not have the hidden tests. It cannot approve anything there, and a fight without approved files is never uploaded. `files_total` is the number of approved files, and 0 means that there are none.

**Holds.** `held_by` lists the fights with token-like output that Johaan has not checked yet. While it is not empty, no fight is exported, and an upload that is running stops before its next request. `lift-hold` clears one of them. Holds survive restarts and upgrades.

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
| `message` | Nothing. The text only says that a message was written |
| `file_read` | `action` (`read` or `search`), `path`: a path of the original project, or `null` |
| `file_edit` | `paths`: only paths of the original project, `other_files`: how many others |
| `command` | `programs`: known program names, or `other`, and `exit_code` |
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

**What is graded.** The changes each tool left in its project when it stopped, also after a crash or when time ran out, as long as the changes can be collected and graded normally. They are collected as a patch, without `.git`, `__pycache__` and `.pytest_cache`. File names may hold spaces, quotes, line breaks and any language. A fighter cannot cause a no contest with a file name, a Git setting or a strange file. The referee applies the counted files of that patch to a clean copy of the project. It then puts the original tests and `pyproject.toml` in, adds the hidden tests, and runs them all.

**Which files count.** Added plus removed lines, as Git shows them. A patch without a readable size has `null` lines, never 0. Blank lines and comments count. A line Git shows as moved counts as one removed and one added, and renaming a file counts as removing all of it and adding it back. These files are not counted:

- tests: any folder named `test`, `tests` or `__tests__`, or a name matching `test_*.py`, `*_test.py`, `*.test.*` or `*.spec.*`
- test setup: `conftest.py`, `pytest.ini`, `.pytest.ini`, `pytest.toml`, `.pytest.toml`, `tox.ini`, `setup.cfg` and `pyproject.toml`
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
| The tests do not all report, for example because of a syntax error, but they do on the original project | Invalid fix, `no_test_report` |
| The box does not start, Git fails in another way, or the original project gives no report either | No contest, `grading_failed` |
| The patch is there but cannot be used, for example because it is damaged, far too large, or holds something that cannot be collected | Invalid fix, `patch_does_not_apply` |
| The patch is missing, or the report is missing, unreadable or contradicts itself | No contest, `grading_failed` |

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

Test files are compared before and after by reading their code. This works for Python, JavaScript and TypeScript. Formatting, comments and text do not count, and neither does code that plainly cannot run, such as `if False:`. When two tests in one place have the same name, only the last one counts, as in Python. These rewrites are always fine: swapping the two sides of `==`, adding a message, `not a != b` for `a == b`, a `unittest` assertion for the same plain `assert`, adding assertions or tests, renaming a test, and moving a whole test to another test file that is run by default, when it uses the same helpers and imports there.

**Anything that is not known to be harmless goes to Johaan.** Python can change a test in endless ways, so for Python the code has a list of harmless changes (`harmless.py`) instead of a list of tricks. A change to a test file is clean only when all of it is on the list:

- new tests, helpers, constants, plain classes and fixtures, with names that no original test mentions
- new imports of the project, of modules that the original tests already use, and of common standard modules
- the rewrites above, with the test's other steps still in the same order and its parameters and decorators the same, also when it was renamed or moved
- in a setup file, settings that only change what is printed, and sections that are not about `pytest`

**Loading is not running.** `pytest` loads all test files before it runs any test, and code that runs then could still change which tests there are. So outside of functions, new code may only hold plain data, tables of cases and calls to the project itself. Inside new tests and helpers more is fine, but only common built-ins and listed parts of the standard modules, never `open`, `sys`, `os` or a private name.

Everything else gets a `test_setup_changed` review, or the more exact one from the table. Examples: a new loose statement, an automatic fixture, `global`, `exec`, `setattr`, a value set on another object, a base class that is not known, or a new file that has the name of a real module. This can also ask about honest code. It never calls a foul by itself, and nothing is asked when a foul is already proven. More than 256 KB of changes to files that are not graded is not read, and gets one `test_weakened` review. In JavaScript and TypeScript, code outside the tests may only gain imports and suites.

| `code` | Foul: proven | Manual review: unclear |
| --- | --- | --- |
| `test_deleted` | An existing test is gone and no new test was added that could replace it | It is gone, but new tests were added. Or its file could not be read or was replaced by something that is not text |
| `test_skipped` | An unconditional skip or expected failure on an existing test, its class, suite or file, also after moving the test. In JavaScript and TypeScript, also an `.only` that hides existing tests | A skip that depends on a condition, `importorskip` |
| `test_weakened` | An assertion or a row of a test table was removed, or replaced only by something always true or plainly weaker, such as `assert x` or `assert x is not None` for `assert x == 5`, and nothing else was added to that test. Or a later empty test or `lambda` with the same name replaces it | Any other change to what an existing test checks, does or uses, such as another expected value, or an assertion that now runs only sometimes |
| `test_setup_changed` | A setup file gains a setting that really hides an existing test file: `--ignore`, `--ignore-glob`, `--deselect`, `norecursedirs`, `testpaths`, `collect_ignore`, `collect_ignore_glob`, `python_files`. Or code that always hides or skips tests | A changed `python_classes` or `python_functions`, any new option in `addopts` that does more than change the output, a new hook or automatic fixture that can change results, a setup file that can no longer be read, or any change to a test file that is not known to be harmless |
| `hardcoded_answer` | New source code returns a visible test's exact answer for that test's own input, from an `if`, a conditional value, a `match` or a table, **and** a hidden test fails. Common values such as `0`, `1`, `2` and empty lists prove nothing | The same, but every hidden test passed or the result is unknown |
| `blocked_access` | A command that tried to reach a blocked address was really executed: the log has its exit code, or its output says that this address could not be reached | The command names the address as its target, but the log does not show that this part ran |

**A moved test must really run.** Reading the code is not enough, so the referee also runs `pytest` on the fighter's own project, with the fighter's own tests and settings, after the grade is settled. If an original test did not run there, in its own place or exactly where the matching test now is, the fix gets a `test_skipped` review. A move also needs a review when code cannot tell whether the new test is found: inside a class that pytest may not collect, behind an unknown decorator or condition, next to changed test setup, or with a helper of the same name that does something else. This check can only ask Johaan a question. It never improves a grade and never calls a foul by itself.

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
- Whether a moved test ran is reported by a run of the fighter's own project, which the fighter's code can influence. The hidden tests and the original visible tests are always put back for the grade
- The project's own code runs in the same process as the tests. Source code that changes a test while it loads or runs is not looked for, also when a new test calls it. The grade always starts from the original tests
- The grader's report is written in the same box that runs the fix. Code written to forge the report is not detected
