# Architecture

Facts about Fly.io here were checked on December 28, 2026. Items marked **TEST FIRST** are assumptions. Prove them before building on them.

## The three Sprites

Fly's Free plan allows three Sprites in total, running or not. We use all three.

| Sprite | Job | Connectors | Outbound network |
| --- | --- | --- | --- |
| `td-ref` | Referee: API, website, database, scoring | Yes | Connector gateway and Fly API |
| `td-fighter-a` | Runs one coding tool, then grades its fix | **None** | Only what that tool needs to reach its model |
| `td-fighter-b` | Same as above | **None** | Same as above |

```
Browser ──> td-ref (FastAPI, React, SQLite)
              ├── connector gateway ──> GitHub, Deepgram, others
              ├── td-fighter-a (tool 1)
              └── td-fighter-b (tool 2)
```

**Not true yet:** the third slot is used by another project, so `td-ref` does not exist. Fights are controlled from Johaan's machine.

**Smaller job for `td-ref`:** recorded runs are imported as cleaned files, so the public site never needs to control a fighter. `td-ref` can be only the website, the database and the connectors, while Johaan's machine keeps running fights. This also keeps any token that controls fighters away from the public site.

**Ways to get the slot.** Each needs Johaan's decision:

| Option | Cost | Catch |
| --- | --- | --- |
| Move to Fly's Developer plan (recommended) | $0 a month plus usage | Usage is billed. Confirm the Sprite limit first, because Fly's pages disagree |
| Finish all fights, then replace one fighter with `td-ref` | None | No more two fighter fights afterward, and that fighter's checkpoints are deleted |
| Free the slot used by the other project | None | That project loses its Sprite |

Prices, limits, risks and the order of steps are in `docs/DEPLOYMENT.md`.

**Where live fights run.** The same server program runs in two places. On Johaan's machine it can start fights, because the Fly login is there. On `td-ref` live fights are off, and it only shows cleaned replays. The server starts the controller script as a separate process and shares only a run folder with it. The rules for that are in `docs/API.md`.

There is no spare Sprite for a template. Each fighter keeps two checkpoints:

| Checkpoint | Contains | Restore it |
| --- | --- | --- |
| `grade` | Tools, dependencies and the original code. **No login** and no hidden tests | Before and after grading |
| `fight` | The same, plus that tool's login. Private: never fork or share it | Before every fight |

Take `grade` before signing in, and `fight` after. Install the dependencies for every planned bug before taking `grade`, because adding them later means signing in again.

## Security rules

1. **The referee never runs fighter code.** It has the connectors, and any code on a Sprite can use the connectors that Sprite was granted. Treat a fix as text on `td-ref`.
2. **Fighters get no connectors.** Limit every connector to the name prefix `td-ref`. Never use "Allow all sprites." Forks copy labels, so do not rely on labels here.
3. **Fighters cannot reach GitHub or web search.** Otherwise they could find the real fix. Allow only the hosts the tool needs, and deny everything else. Web search can run on the model provider's servers, where our network rules cannot see it, so turn it off in each tool's admin settings too.
4. **Each fighter holds only its own tool's login.** Sign in after the Sprites are separated, then take the `fight` checkpoint.
5. **The public cannot start fights.** Starting, approving and deleting require Johaan's login.
6. **Clean replays before saving.** Remove tokens, emails, home folder paths and login output.
7. **Fighter code cannot reach Fly's control API.** By default, any program on a Sprite can use that API, even without admin rights, to restore or delete checkpoints. Run every tool and every test in a sandbox that blocks `/.sprite/api.sock` and `198.18.0.1`, as an unprivileged user.
8. **No login is present while grading.** Deny all network access, restore `grade`, and check that no login exists before running a fix.

## One fight, step by step

1. `td-ref` loads the bug and creates a fight record.
2. Both fighters restore their `fight` checkpoint.
3. Both receive the same code archive and bug report. The archive has no `.git` folder and no hidden tests.
4. Dependencies are installed ahead of time, so install speed does not affect the result.
5. Both tools start together with the same time limit. Force stop anything still running at the limit, because a program can ignore a normal stop signal.
6. Output streams back to the referee. The raw log stays private. Only listed facts from it are published as events, see [Private evidence and public records](#private-evidence-and-public-records).
7. When a fighter finishes or runs out of time, `td-ref` collects its fix as a patch.
8. **Grading happens on the fighter's own Sprite, after its tool has stopped:** deny all network access, restore `grade`, confirm no login is present, unpack the original code, apply the patch, add the hidden tests, run everything, return the results.
9. Restore `grade` again, so the hidden tests are gone.
10. `td-ref` calculates the score, writes the decision and updates the records.

Grading output comes from a machine that ran untrusted code. Use a machine readable test report and check that the expected tests actually ran. When the report is missing or strange, `API.md` says whether that is the fighter's failure or ours: the same tests run on the original project first.

**Known grading limits**

- The fix runs in the same process as the hidden tests, so a malicious fix could read them and fake a full pass. **Solve this before scoring real fights.** Until then, a person reads every patch.
- A tool can read its own login. The output check also looks through nested JSON, escapes, base64 and hex, but no check finds every disguise.
- A fix with a binary file among its counted files is invalid. A binary file elsewhere is left out.
- Hidden tests for real fights must never be committed to this repository.

A working example is in `scripts/experiments/0b3/`.

## Running the tools

| Tool | Command to start from |
| --- | --- |
| Claude Code | `claude -p "<prompt>" --output-format stream-json` |
| Codex | `codex exec --json --sandbox workspace-write "<prompt>"` |
| Gemini CLI | `gemini -p "<prompt>" --output-format stream-json` |

**TEST FIRST:** the exact flags, each tool's sign in on a Sprite with no browser, and whether it can edit files and run commands without stopping to ask. Check `--help` for the installed version. Also confirm that each plan's terms allow automated use, and how that usage is billed.

The 0B.3 controller uses Claude Code's restricted mode with local file tools, plus `pytest` through a runner that both tools share. It disables remote and connector tools in the model session, while the Sprite policy separately limits provider network access. Codex uses its workspace-write command sandbox with no network, disables web search and external integrations, and connects to the provider through the Sprite policy. See the [experiment manifest](../scripts/experiments/0b3/README.md) for the pinned versions and their retry and model-reporting limits.

Write one adapter per tool with the same interface:

```python
class Fighter(Protocol):
    name: str
    def version(self) -> str: ...
    def start(self, prompt: str, workdir: str, time_limit_s: int) -> Iterator[Event]: ...
    def stop(self) -> None: ...
```

Save the tool version and model name with every fight.

## Sprites commands

```bash
fly sprites create -o <org> --skip-console <name>
fly sprites fork <name> --name <new-name>
fly sprites exec --help
fly sprites checkpoint create --help
fly sprites checkpoint restore --help
fly sprites file push --help
```

- Sprites 2 needs `flyctl` 0.5.34 or newer
- A restore or fork brings back files, not running programs. Restart services afterward
- A fork copies the disk, settings, labels and network policy
- Creating a checkpoint from inside a Sprite works from a shell or service, but fails with a 409 error through HTTP exec
- An idle Sprite can sleep. Hold it awake during a fight, for example with `sprite-env keep-awake --for 30m`

**TEST FIRST: how the referee controls the fighters.** Try these in order:

1. A scoped Fly token on `td-ref` that can control only the two fighters. Store it outside the repository and never on a fighter.
2. A small runner service on each fighter, reached over the Sprites internal network with a service grant to `td-ref` only.

Record the choice in the decisions table below.

## Connectors

Connector calls need no key. On Sprites 2 the address looks like this:

```
http://sprite.internal/v1/gateway/<provider>/<connection_id>/<path>
```

Run `sprite-env connectors find <provider>` inside `td-ref` to get the exact address. A new connector does nothing until it has an access policy.

| Connector | Use | Priority |
| --- | --- | --- |
| GitHub | Read bugs and past fixes, open approved pull requests | Must have |
| Deepgram | Announcer voice with `POST /v1/speak` | Should have |
| A model provider | Write announcer lines | Should have |
| Box | Save the full record of every fight | Must have |
| Pinecone | Find similar past fights | Must have |
| WorkOS | Owner login | If time |

**First connector: Box.** Saving each finished fight is real work, needs no change to the fight flow, and only handles files that were already approved. GitHub import comes second.

1. Johaan connects Box in the Fly dashboard with read and write access, and limits it to the name prefix `td-ref`. Do not use "Allow all sprites"
2. On `td-ref`, find the address with `fly sprites connectors find box --json`. Calls only work from inside a Sprite, so this cannot be tested from Johaan's machine
3. The backend uploads only files that were approved when the fight finished, never a raw run folder. See Exports in `API.md`
4. Save upload status beside the fight. A failed upload is retried later and never changes a result

The connector catalog reportedly allows creating folders and uploading files up to 50 MiB, but not deleting or sharing. **TEST FIRST.**

- **Deepgram** has no live streaming through the connector. Create each audio clip from a finished line and save it.
- **GitHub:** Fly documents web API calls, not `git push`. **TEST FIRST** whether the API route can create a branch, commit and pull request.
- **Box** is the archive, and SQLite stays the source of truth. After each fight, upload one folder named `fight-<id>` with the approved files that `manifest.json` lists. A patch that was not published is not in it. **TEST FIRST** which actions the connector allows.
- **Pinecone** is the memory. Store one record per finished fight: the bug report as the searchable text, with bug type, language, fight ID, winner and tools as metadata. Never store hidden tests, patches or logins. **TEST FIRST** whether the connector can create embeddings, or whether we need another model for that.
- **If Box or Pinecone is down,** the fight still finishes. Queue the upload, retry later, and recommend by bug type in the meantime.
- **Commit identity:** a pull request created through the connector must show Johaan as author and committer, with no co-author. If it shows anything else, save the winning fix as a patch and let Johaan commit it himself. See Rule 1 in `AGENTS.md`.

## Data

SQLite, in one database that stays when a new release is installed. On `td-ref` it is in `~/thunderdome/data`, outside every release folder. A server locks its database, so two servers or a server and an upgrade can never use it together. A server refuses a database from a newer release.

| Table | Holds |
| --- | --- |
| `bugs` | Repository, commit before the fix, bug report, hidden tests, bug type |
| `fights` | Bug, status, start and end time, winner, reason |
| `corners` | One per fighter per fight: tool, version, model, patch, grade, score |
| `events` | Numbered, timestamped fight log |
| `exports` | Upload state of each fight |
| `export_files` | The exact approved files of each fight, with their SHA-256. They cannot be changed |
| `export_holds` | Fights that stop all exports until Johaan has checked them |
| `fight_patches` | The SHA-256 of each patch that was graded. It cannot be changed |
| `rulings` | Every ruling: when, on what, about which patch. They cannot be changed |
| `calls` | Announcer line, the event it describes, audio file |

Calculate records from finished fights. Never store a win count that could drift from the fights behind it.

### Private evidence and public records

| | Private evidence | Public record |
| --- | --- | --- |
| **What** | Raw logs, messages, commands, error output, original patches, reports | Listed fields per event, exact patches that passed the check, grades, scores |
| **Where** | The run folder on Johaan's machine | SQLite, the website, Box |
| **Used for** | Grading, fouls, manual review | Everything that visitors see |

- `publication.py` is the only place that decides what is public, and `storage.py` refuses an event in any other form
- When code is unsure, it publishes a general fact instead, or withholds the patch. It never changes a patch
- Token-like text stops publishing for both fighters and puts every export on hold, before the server reads on
- Scanning is a safety net, not a proof. See What is public in `API.md`

### Who judges what

Three parts share the judging, and none can do the work of another.

| Part | Decides | Cannot |
| --- | --- | --- |
| The grading box | Whether the tests pass, with the original tests put back | See or use the fighter's tests |
| Code on the referee | Which files are graded, the fouls it can prove, the points and the winner | Call an unclear change harmless or a foul |
| Johaan | Whether a fix with other changes may count | Change a grade, a score or a winner, or lift a hold by ruling |

`graded()` in `patches.py` is the only rule for which files count. The grader and the manual review both use it. `inspection.py` looks for fouls in a process of its own, with limits on time and memory and without any login, because a fighter can write a file that is slow to read. If that process fails, Johaan is asked. The raw patch stays in the run folder, so a fight can only be ruled on where that folder is.

### Upgrades

`python -m thunderdome.upgrade RELEASE DATA --current LINK` installs a release. It backs up the database, applies migrations to a copy, adds only the fights that are not there yet, compares every earlier row, and swaps the copy in only when nothing was lost. If it stops before that, nothing has changed. The steps are in `DEPLOYMENT.md`.

## API and events

`docs/API.md` is the contract, and `contracts/api.schema.json` is its exact shape. The live view and the replay use the same events and the same screen component. Requests to start a fight, change a record or open a pull request need Johaan's login.

## Folder layout

```
AGENTS.md
CLAUDE.md
README.md
.githooks/commit-msg
docs/
contracts/      API schema and sample responses
backend/
  thunderdome/
    api/          routes
    fighters/     one adapter per tool
    arena/        Sprite control and fight steps
    referee/      grading, scoring, fouls
    announcer/    lines and audio
    records/      scoreboard and recommendations
  tests/
frontend/
scripts/          project-only tool setup, and the 0B.3 experiment
```

## When things go wrong

| Problem | What to do |
| --- | --- |
| One tool crashes | It loses if the tool was at fault. Call it a no contest if our setup was at fault |
| A login expires | No contest. Tell Johaan which tool |
| Usage limit reached | No contest. Never count it as a loss |
| Restore fails | Stop the fight. Never start from a dirty Sprite |
| Referee restarts mid fight | Mark the fight as no contest, then clean both fighters |
| Deepgram is down | Show captions without audio |

## Decisions

| Date | Decision | Why |
| --- | --- | --- |
| Dec 28 | Three Sprites, two fighters | Free plan limit |
| Dec 28 | Grade on fighter Sprites | Keeps untrusted code away from connectors |
| Dec 28 | Replay past bugs | Gives us a known right answer |
| Dec 28 | Box and Pinecone are must have | They do real work and match partner prizes |
| Dec 28 | Separate `grade` and `fight` checkpoints | Untrusted code never runs next to a login |
| Dec 28 | Block Fly's control API for fighters and tests | It can restore or delete checkpoints |
| Dec 28 | Johaan's machine controls the first experiment | The Free plan has no slot for `td-ref` yet |
| Dec 29 | Freeze the API contract before building both sides | Two workers build at the same time |
| Dec 29 | Fights are started from Johaan's machine, never from the public site | The public site holds no way to control a fighter |
| Dec 29 | Both tools run the visible tests through one shared runner | Codex could run tests and Claude could not, which was unfair |
| Dec 29 | Label every fight `official`, `experiment` or `sample` | Setup tests and made up data must never look like real results |
