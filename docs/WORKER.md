# Worker link between `td-ref` and ZimaOS

`td-ref` is the referee. It owns the job queue, approvals, the fight lifecycle, scoring, rulings, records and replays. ZimaOS is the worker. It only runs `run-fight.sh` for a job it was given and sends back what happened. All connections go out from ZimaOS. Nothing listens there.

| Lives only on ZimaOS and the fighters | Lives on `td-ref` |
| --- | --- |
| Fly logins that control the fighters, the AI logins, the source of the hidden tests | Owner token, worker key, records, private logs and patches of each fight, the names of the hidden tests |

## Modes

`TD_LIVE_FIGHTS` on the referee has two more values. Neither starts a program on `td-ref`.

| Value | `live_mode` | Fights | The worker runs |
| --- | --- | --- | --- |
| `worker-standin` | `standin` | `sample` | `run-fight.sh --stand-in`, on the real fighters, without AI |
| `worker-real` | `real` | `experiment` | `run-fight.sh --approved-by-johaan` |

`TD_WORKER_KEY` holds the worker's key: at least 32 characters and different from `TD_OWNER_TOKEN`. In a worker mode the server refuses to start without it. `limit_ms` must be a whole number of seconds. Tabsplit stand-in scripts are those of `STANDINS` except `setup_failure`. Other benchmarks accept `good` and `wrong`.

## Keys

- **Owner:** `X-Thunderdome-Owner: <token>` or, as before, `Authorization: Bearer <token>`. If the first is present, only it counts. Fly's private address uses `Authorization` for itself, so the page sends the first
- **Worker:** `X-Thunderdome-Worker: <key>`. It opens only `/api/worker/*`. The owner token does not open those, and the worker key opens nothing else. Missing or wrong: `401 unauthorized`. No worker mode: `503 worker_disabled`
- **Fly:** the worker also sends `Authorization: Bearer <fly token>`, from a token that can only reach `td-ref` (`--sprite td-ref=proxy`)

Both comparisons take constant time. No key is ever logged, put in a URL, or passed to a program the worker starts.

## One approval, one run

`POST /api/fights/{id}/start` is Johaan's approval. In one transaction it sets `stage: preparing` and creates a **job**. A job is for one fight and is used once.

`queued` → `claimed` → `reported` → `closed`, or `queued` → `expired`, or `queued` → `closed` when it is cancelled first.

- `job_id` is `j_` plus 32 hex characters. A job's `job_id`, `fight_id`, `spec`, `spec_sha256`, `approved_at` and `expires_at` never change, and jobs are never deleted. The database enforces both with triggers
- `spec` is `{"version": 1, "job_id", "fight_id", "mode": "standin"|"real", "limit_ms", "standin": {"a","b"}|null, "bug_id", "materials_sha256"}`. `spec_sha256` is the SHA-256 of `json.dumps(spec, sort_keys=True, separators=(",", ":"))`
- `materials_sha256` names the bug, the original project and the hidden tests. The worker resolves the job’s bug locally and refuses unknown, incomplete or changed materials. The referee checks the bug and digest in the recording against the approved job. Older recordings without a bug ID use `b_tabsplit`
- An approval that nobody picks up in **10 minutes** expires. The job becomes `expired`, and the fight goes back to `pending` with `stage: null`. Nothing ran, so it is not a no contest. Starting it again is a new approval with a new job
- At most one job is `queued`, `claimed` or `reported`, because at most one fight is active
- All times are wall clock (`time.time()`), because `td-ref` can sleep

A real fight has a second lock on ZimaOS: the worker runs only stand-ins unless Johaan started it with `--real FIGHT_ID`, and then it runs that one fight once. So nobody who breaks into `td-ref` can spend an AI subscription.

## Worker API

JSON unless stated. Every body is strict, unknown fields are refused. Every answer has `Cache-Control: no-store`. Errors have the usual shape.

**`POST /api/worker/claim`** `{"claim_key": "<64 hex>", "accept": ["standin"] | ["real"] | both, "real_fight_id": "f_..."|null}` → `200 {"job": null}` or `200 {"job": {"job_id", "spec", "spec_sha256", "approved_at", "expires_at", "lease_seconds": 60}}`

- The worker makes a new random `claim_key` for each job and saves it before asking. The server stores only its SHA-256. The same key gets the same job again, also after a lost answer, for as long as that job is not closed. Another key gets `null` while a job is claimed
- A real job is handed out only if `accept` has `real` and `real_fight_id` is its fight
- Cancelled and expired jobs are never handed out

All other calls send the header `X-Thunderdome-Claim: <claim_key>`. An unknown job or a wrong claim key is `404 not_found`. A job that is over is `410 job_over`, and then the worker stops its controller.

**`POST /api/worker/jobs/{job_id}/heartbeat`** `{"stage": "preparing"|"fighting"|"grading"|null, "unsafe": false}` → `200 {"action": "continue"|"stop"}`. Every 5 seconds. `unsafe: true` says that the worker found token-like text and did not send it: the fight becomes `unsafe_output` with a hold. `stop` means cancel, timeout or unsafe output. The worker sends `SIGTERM`, lets the controller clean both fighters, and still reports the end. If the worker dies while it does this, its next start asks again, and the launcher passes only one request on to the controller.

**`PUT /api/worker/jobs/{job_id}/files/{name}?offset=N`** raw bytes, at most 256 KB → `200 {"size": total}`

- Names: `meta.json`, `result.json`, and for each corner `events-{c}.jsonl`, `start-{c}.json`, `time-{c}.json`, `models-{c}.json`, `version-{c}.txt`, `patch-{c}.diff`, `grade-{c}.json`. Nothing else: not `stderr`, grader logs, clock files or hidden tests
- Files only grow. `offset` equal to the size adds the bytes. Bytes that are already there and are the same are fine (a repeat). Anything else is `409 wrong_offset` with `size` in `error`. So a file can never be changed. An empty chunk after the start asks how much arrived, and that also works after unsafe output
- Limits: 32 MB for each event log, 8 MB for each other file. More is `413 too_large`
- The server checks the bytes together with the end of what it has before it writes them. A hit is `422 unsafe_output`: the bytes are not saved, the fight gets a hold and stops

**`POST /api/worker/jobs/{job_id}/finish`** `{"exit_code": int|null, "cleaned": bool, "unsafe": bool, "files": {name: {"size", "sha256"}}}` → `200 {"accepted": true}`. After every file is sent. The server hashes its own copies. A difference or a missing or extra file is `409 files_differ`. After this the job is `reported`, its file list is saved and never changes, and uploads are `409 job_reported`. The same report again gets the same answer, a different one is `409 job_reported`. `exit_code` is `null` when the worker cannot know how the controller ended, and that counts as a failure of our setup.

## Scoring

The referee copies nothing from the worker's opinion. It reads the uploaded files with the same code as a local run (`LiveEvents`, `RecordedRun`, `decide`), so the fouls, manual review gate, score and publication rules are the same. A fight that the worker did not report as `cleaned` ends as `cleanup_failed`, also a stand-in one, and whatever else went wrong. Only `timed_out` outranks it, as in `API.md`. Token-like text that turns up after a timeout still gets the fight a hold and stops its uploads, but the fight stays `timed_out`. Files are in `runs/<fight without f_>/` beside the database, mode 0700 and 0600, outside every release.

The built-in materials still live under `scripts/experiments/0b3/`. Extra benchmarks are in `benchmarks/<bug_id>/` in the private referee release, with hidden test names, modules and case counts in `hidden.json`. Only the worker holds hidden test source. The server registers valid benchmark bugs at startup and logs a refusal if an existing bug ID has different text. See [BENCHMARKS.md](BENCHMARKS.md).

## When something breaks

| What | Then |
| --- | --- |
| An answer is lost | The worker repeats the call. Every call is safe to repeat |
| ZimaOS loses its connection | The fight goes on. The worker keeps trying and then sends the rest. The owner page shows when it was last heard from |
| Not heard from for 10 minutes | The referee asks to stop. After 5 more minutes it ends the fight as `cleanup_failed`, because nobody confirmed that the fighters are clean. A worker that comes back gets `410` and stops |
| The worker program dies | Its next start reads `.tools/worker/job.json`, finds the controller by process ID and start time, and goes on. It never starts a controller twice for one job. If the controller died too, it reports `exit_code: null` |
| `td-ref` restarts | Jobs and files are on disk. The server reads the files again, checks that the saved events are exactly the start of what they give, and goes on. If not, it ends the fight as `referee_restarted`, or as `cleanup_failed` while nobody confirmed that the fighters are clean |
| Asked to stop, but the worker never reports the end | After 5 minutes the fight ends as `cleanup_failed`, or as `timed_out` if that was the reason. A hold on exports stays in any case |
| A fight outlives its limit plus 15 minutes from the claim | `timed_out`, as for a local fight |
| Two workers | Only one gets the job. A lock on ZimaOS allows one worker, and the lock of `run-fight.sh` one controller |

## Owner view

`OwnerOptions` has a field `worker`, `null` when the server has no worker mode:

`{"connected": bool, "last_seen_at": string|null, "job": null | {"job_id", "fight_id", "state": "queued"|"claimed"|"reported", "approved_at", "expires_at", "claimed_at": string|null}}`. `connected` means heard from in the last 30 seconds. `job` is the open job. The contract version is 7.
