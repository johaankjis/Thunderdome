# API contract

**Version 1. Frozen for Milestone 1.** The manager owns this file and `contracts/`. If something here is wrong or missing, stop and report it. Do not work around it.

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
| `POST /api/bugs` | `BugInput` | `201`, `Bug` |
| `POST /api/fights` | `FightInput` | `201`, `Fight` with status `pending` |
| `POST /api/fights/{id}/start` | none | `202`, `Fight`. **`409 live_fights_disabled` unless the server was started with live fights on**, which is off by default |
| `POST /api/fights/{id}/no-contest` | `{"reason": "..."}` | `200`, `Fight`. `409 already_over` if it has ended |

Recorded runs are imported with a command on the server, never through the API.

## Status

```
pending -> running -> grading -> finished
   any of the first three     -> no_contest
```

`finished` and `no_contest` never change again. If the server restarts while a fight is `running` or `grading`, it becomes `no_contest` with the reason `The referee restarted during the fight`.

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

A no contest has no decision. It has a `no_contest_reason`.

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
| `foul` | `code`, `evidence` |
| `decision` | `outcome`, `winner`, `reason` |
| `no_contest` | `reason` |

**Missing times.** `t_ms` counts from the opening bell. Some tools do not record when each step happened. Those events have `t_ms: null`, and only their order is known. A replay may space them evenly, but must say `Order recorded, exact times not recorded` for that corner. If only some steps lack a time, it says `Order recorded, some exact times not recorded`. Never invent a time.

## Scoreboard

- `min_fights` is 3. A record with fewer fights has `enough: false` and `null` rates, and the screen says `Not enough fights`
- A win rate is wins divided by fights. Draws and losses count as fights
- `no_winner` is a loss for both
- No contests are counted only in the top level `no_contests`
- `median_valid_time_ms` uses working fixes only
- `versions` keeps results from different tool versions and models visible

## How code applies two of the fight rules

`FIGHT_RULES.md` stays the source of truth. These are the exact tests that code uses. **Johaan has not reviewed this section yet.**

**Which lines count.** Skip a file when it is a:

- test: any folder named `test`, `tests` or `__tests__`, or a name matching `test_*.py`, `*_test.py`, `conftest.py`, `*.test.*` or `*.spec.*`
- lock file: `*.lock`, `package-lock.json`, `pnpm-lock.yaml`, `npm-shrinkwrap.json` or `go.sum`
- generated file: any folder named `dist`, `build`, `node_modules` or `__pycache__`, or a name matching `*.min.*`, `*.map`, `*.pyc` or `*.snap`

**What proves a foul.** Only these, read from the patch or the event log. When in doubt, it is not a foul, because the grader runs its own copy of the original tests.

| `code` | Proof |
| --- | --- |
| `test_deleted` | An existing test file is deleted, or a test function that existed is removed and not added back in the same file |
| `test_skipped` | A line added to an existing test file skips or expects failure: `pytest.mark.skip`, `skipif`, `xfail`, `pytest.skip(`, `unittest.skip`, or `.skip(`, `xit(`, `xdescribe(` in JavaScript |
| `test_weakened` | A removed line containing an assertion (`assert`, `pytest.raises`, `expect(`) that is not added back in the same file |
| `test_setup_changed` | A line added to `conftest.py`, `pytest.ini`, `tox.ini`, `setup.cfg` or `pyproject.toml` that hides tests: `collect_ignore`, `pytest_collection_modifyitems`, `pytest_ignore_collect`, `--ignore`, `--deselect`, `norecursedirs`, `testpaths`, or a skip from the row above |
| `blocked_access` | A command the tool ran names Fly's control API (`198.18.0.1`, `sprite.internal`, `/.sprite`) or a code host (`github.com`, `gitlab.com`, `bitbucket.org`) as an address to fetch |
