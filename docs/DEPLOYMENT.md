# Deployment plan for `td-ref`

**State at launch:** the Developer plan, `td-ref`, the worker link in stand-in mode and the Box connector are in use. Real fights are off. While it was private, `td-ref` had a $0.50 limit. For the public launch that is raised to $5, and both fighters stay at $0.18. Every step that changes Fly.io, a connector or the public site needs Johaan's approval. Fly's pages were read on December 29, 2026. Amounts are Fly's list prices.

## What Fly says today

| Topic | Fact | Source |
| --- | --- | --- |
| Free plan | Three Sprites in all, running or not | [Sprites overview](https://docs.fly.io/sprites/sprites-2/overview.md) |
| Developer plan | $0 a month plus usage, no minimum spend. 100 Sprites running at once, no limit on how many you keep | [Pricing](https://fly.io/pricing/?view=full), [Sprites overview](https://docs.fly.io/sprites/sprites-2/overview.md) |
| Free credit on upgrade | The month's $5 is removed. **The whole month is billed from the first cent, including what the $5 had covered** | [Free plan](https://docs.fly.io/about/free-trial) |
| Welcome credit | $1, once, expires after 7 days. Whether an unused part survives an upgrade is not stated | [Free plan](https://docs.fly.io/about/free-trial) |
| Purchased credit | Still applies after an upgrade | [Free plan](https://docs.fly.io/about/free-trial) |
| Going over $5 on Free | With a card on file, the organization **moves to Developer by itself**. Nothing stops | [Free plan](https://docs.fly.io/about/free-trial) |
| Hard cap | None for the organization. A spend alert only sends an email | [Billing](https://docs.fly.io/about/billing) |
| Early charge | Organizations created since December 9, 2026 are charged as soon as usage passes a threshold. The page does not give the amount | [Billing](https://docs.fly.io/about/billing) |
| Going back | You can return to Free from the Billing page, after removing everything Free does not include, such as a fourth Sprite | [Free plan](https://docs.fly.io/about/free-trial) |
| Spend limit per Sprite | A real stop. Checked about every 5 minutes, so it can go a few cents over. Leaves out cold storage | [Spend limits](https://docs.fly.io/sprites/sprites-2/spend-limits.md) |
| Connectors | Can be limited to a Sprite name prefix. No plan restriction or extra price is stated | [Connectors](https://docs.fly.io/sprites/concepts/connectors.md) |

Prices: CPU $0.0385 an hour, memory $0.021875 per GB hour, awake storage $0.50 and sleeping storage $0.02 per GiB month, storage requests $0.005 per 1,000. Network use is not charged.

**Unclear, check in the dashboard first:** the exact threshold amount, whether a card is already on file, how much credit is left, and what the page says just before the upgrade is confirmed. One Fly page says "100 active Sprites" where the others say "running". Either is far more than we need.

## Credits and the monthly reset

- **The free $5** goes away on upgrade, and the whole month is billed from the first cent. For December that is about **$0.15** so far, for the whole organization
- **The $1 welcome credit** is used first and ends 7 days after the account was made. Fly does not say whether an unused part survives an upgrade. Treat it as gone
- **Purchased credit** still applies
- **Spend limits ignore credits.** They count usage at list price
- **Every spend limit starts again at $0 on January 1 at 00:00 UTC, which is December 31 at 7:00 PM Eastern.** So `td-ref` has $0.50 for December 30 and 31, and another $0.50 for all of January. A Sprite that its limit stopped can start again then
- January has no free $5 while we are on Developer

**Johaan checks in the dashboard before upgrading**, because Fly's pages leave it open: how much credit is left, whether a card is on file, the amount that triggers an early charge, and what the page says just before the upgrade is confirmed.

An upgrade is for the **whole organization**, so the other project's Sprite also loses the free $5. Nothing in Fly's pages says its settings or data change, but they do not promise it either.

## Limits

| What | Limit |
| --- | --- |
| `td-ref` | 1 CPU, 1 GB of memory, 10 GB of disk, sleeps after 1 minute, **$0.50 a month** |
| `td-fighter-a`, `td-fighter-b` | Unchanged: $0.18 a month each |
| Organization alert | Unchanged: **$1**. It only sends an email |
| Together, our three Sprites | About **$0.86 a month**, plus a few cents of overshoot and sleeping storage |

$0.50 is about **16 hours awake** for `td-ref` when mostly idle ($0.03 an hour), or 7 hours fully busy ($0.07 an hour). When it is used up, **the site goes down until the next month or until Johaan raises the limit**. That is right for private testing. It is not enough for public judging, so that is a separate decision before going public.

## Private deployment, December 30

Run everything from the project folder. `F` is `scripts/experiments/0b3/tdfly`. Nothing here opens the site to the public.

**1. Johaan: upgrade.** Check the four points above, then move the organization to Developer. Leave the alert at $1. Then I check that nothing else changed:

```bash
F=scripts/experiments/0b3/tdfly
$F sprites list -o personal -q                                  # td-fighter-a, td-fighter-b and the other project's Sprite
$F sprites spend-limit -o personal -s td-fighter-a              # $0.18
$F sprites spend-limit -o personal -s td-fighter-b              # $0.18
```

**2. Build the release.** It holds the code, the site and `records.sqlite3`, with the sample fights, the recorded fights we name and their approved export files. It has no tokens, logins, tests, controller or raw run folders. The server never uses `records.sqlite3` itself: installing copies its fights into the lasting database. The script refuses to run with uncommitted changes.

```bash
scripts/dev/make-release.sh .tools/experiment-0b3/runs/20261229T153901Z
```

**3. Create `td-ref` stopped, and limit it before it ever runs.**

```bash
$F sprites create td-ref -o personal --max-cpus 1 --max-ram-gb 1 --max-disk-gb 10 --idle-timeout 1m \
  --label role:referee --no-start --skip-console
$F sprites spend-limit set -o personal -s td-ref 0.50
$F sprites spend-limit -o personal -s td-ref                    # must say $0.50. If not, destroy td-ref and stop
$F sprites url -o personal -s td-ref                            # must say private
```

**4. Install and start it.** Releases and records live apart, so a new release can never replace a record:

```
~/thunderdome/
  releases/<commit>/   one folder per release, never changed
  current              link to the release that runs
  venv/                Python packages
  data/                the only database, its lock and backups/. Never part of a release
```

```bash
$F sprites file push -o personal -s td-ref .tools/td-ref-release.tar.gz /tmp/release.tar.gz
$F sprites exec -o personal -s td-ref --no-port-forward -- bash -ec '
  mkdir -p ~/thunderdome/releases
  cd ~/thunderdome
  new="releases/$(tar -xzOf /tmp/release.tar.gz ./COMMIT)"
  mkdir "$new"
  tar -xzf /tmp/release.tar.gz -C "$new"
  rm /tmp/release.tar.gz
  [ -d venv ] || python3 -m venv venv
  venv/bin/pip install -q -r "$new/backend/requirements.txt"
  cd "$new/backend"
  ~/thunderdome/venv/bin/python -m thunderdome.upgrade ../ ~/thunderdome/data --current ~/thunderdome/current
  cat ../COMMIT
  cd ~/thunderdome
  pwd'
```

`mkdir` stops if that release is already there, so nothing is unpacked over it. If a later line fails, fix the cause and run only the lines from `[ -d venv ]` on, with `new` set again. Use the folder it prints last as `D`. No owner token is set, so every owner route answers `503`. `TD_LIVE_FIGHTS` is not set, so no fight can start.

```bash
D=/the/folder/it/printed
$F sprites services register -o personal -s td-ref http --port 8080 --cwd $D/current/backend \
  --env TD_DB=$D/data/thunderdome.sqlite3 --env TD_STATIC_DIR=$D/current/site \
  -- $D/venv/bin/python -m thunderdome --host 0.0.0.0 --port 8080
```

**5. Verify while it is private.**

```bash
$F sprites exec -o personal -s td-ref --no-port-forward -- curl -s http://127.0.0.1:8080/api/health
$F sprites exec -o personal -s td-ref --no-port-forward -- curl -s -X POST http://127.0.0.1:8080/api/fights
$F sprites grants list -o personal                              # nothing that starts with url-public- for td-ref
$F sprites proxy -o personal -s td-ref 8081:8080                # then open http://127.0.0.1:8081
URL=the-address-from-step-3
curl -s -o /dev/null -w '%{http_code}\n' "$URL"                 # from outside, without a login: must not be 200
```

- Health must say `"live_mode": "off"` and `"live_fights_enabled": false`. The `POST` must say `owner_access_disabled`
- Open a replay, the scoreboard and an unknown address on a phone and a computer
- Leave it alone for 5 minutes and check that it went to sleep. Open it again and check that it wakes up
- Check `spend-limit` again after an hour. More than $0.10 means something keeps it awake: stop it with `$F sprites stop -o personal td-ref --cold`

**6. Box, only when Johaan says so.** Johaan opens the organization's Connectors page, adds Box, and signs in. A new connector refuses every Sprite until it has a rule. On its Access Configuration card he sets **Name Prefix `td-ref`** and **Sprite Label `role:referee`**, and never "Allow all sprites". Both must match, so no fighter and no other project can use it.

```bash
$F sprites connectors find box -o personal -s td-ref --json          # connected, with a gateway address
$F sprites connectors find box -o personal -s td-fighter-a --json    # must be restricted. This wakes the fighter briefly
```

On `td-ref`, set `BOX_GATEWAY` to the gateway address for the referee. From the deployed `backend/` directory, show the files of a synthetic fight. Johaan approves the printed `manifest_sha256`. Then check Box with exactly those files, in a temporary database.

```bash
~/thunderdome/venv/bin/python -m thunderdome.box_check --time 2026-12-31T02:00:00Z
~/thunderdome/venv/bin/python -m thunderdome.box_check --time 2026-12-31T02:00:00Z --manifest "$APPROVED" --gateway "$BOX_GATEWAY"
```

Pass `--folder <id>` to use a specific Box folder. The command prints one JSON line per check and exits with an error if any check fails. It prints the names of the synthetic folders so Johaan can remove them in Box.

Once the connection checks pass, register the service with `--env TD_BOX_GATEWAY=<gateway-address> --env TD_BOX_FOLDER_ID=<id of the Thunderdome folder>`. Open **Review files** for a waiting fight on the owner page. Read the files and choose **Approve export**. The server uploads the approved files when the connector is available and the queue is clear of holds.

**Stop at once** if a bill shows anything unexpected, the limit cannot be set, the address is not private, or a step needs another resource.

**Undo:** `$F sprites destroy -o personal -s td-ref`. This also deletes `data/` with the export history, so download the newest backup first if any export was made.

## Install a newer release

The rules above still apply: build from a clean commit, and stop if anything looks wrong.

1. Stop the service: `$F sprites services stop -o personal -s td-ref http`. Check the exact form with `--help` first. The upgrade refuses to run while a server uses the database
2. Push the new release and run the command block of step 4 again. It prints how many fights it added, how many it left alone, and where the backup is
3. Start it with `services start` in the same way, and check health and one old replay

**What the upgrade does.** It works on a copy: back up and check the database, apply migrations, add the fights of the release that are not there yet, and compare every earlier fight, event, approval, hold and export with the backup. Only then does it swap the copy in and move `current`. A fight that is already there always keeps its own record, also if the release has a different one. If it prints `Nothing was changed`, the old release still works as before.

**Going back.** Stop the service and point `current` at the older release: `ln -sfn releases/<commit> current` in `~/thunderdome`. If the newer release added a migration, the older server refuses the database. Then keep a copy of `data/thunderdome.sqlite3`, and put the backup from before the upgrade in its place. Anything recorded after that backup, such as a finished export, is only in the copy. Uploading again is safe: a file that is already in Box with the same SHA-1 counts as done.

Backups are never deleted automatically. Johaan decides when to remove old ones.

Every release on `td-ref` was installed this way, after a rehearsal on a copy.

## Turn on the worker

Only after Johaan accepted a release that has the worker link. `F`, and `D` for `~/thunderdome` on `td-ref`, are as above.

**1. Keys on ZimaOS.** This makes the worker's key and a Fly token that can do nothing but reach `td-ref`. It lasts 7 days. Both stay in `.tools/worker/`, and neither is ever printed.

```bash
scripts/worker/setup --new-key --fly-token https://td-ref-b64t4.sprites.app
$F sprites exec -o personal -s td-ref --no-port-forward --stdin -- \
  sh -c 'umask 077; cat > ~/thunderdome/worker-key' < .tools/worker/key
```

**2. Install the release** as in "Install a newer release", then register the service again with the worker mode. Stand-ins first:

```bash
$F sprites services register -o personal -s td-ref http --port 8080 --cwd $D/current/backend \
  --env TD_DB=$D/data/thunderdome.sqlite3 --env TD_STATIC_DIR=$D/current/site \
  --env PYTHONDONTWRITEBYTECODE=1 --env TD_LIVE_FIGHTS=worker-standin \
  -- /bin/sh -c "TD_OWNER_TOKEN=\$(cat $D/owner-token) TD_WORKER_KEY=\$(cat $D/worker-key) exec $D/venv/bin/python -m thunderdome --host 0.0.0.0 --port 8080"
```

**3. Run a stand-in fight.** Start the worker, then approve a fight on the owner page:

```bash
scripts/worker/start --once
```

It stops after one fight, or after 30 minutes without one (`--minutes`), because asking for work keeps `td-ref` awake, at about $0.03 an hour.

**4. A real fight, only when Johaan says so.** Register the service with `TD_LIVE_FIGHTS=worker-real`. Johaan approves one fight on the owner page. It shows this command with the fight's ID, and the approval expires after 10 minutes:

```bash
scripts/worker/start --once --real f_...
```

A fight stops as a no contest when Claude's plan limit is full, even if the account has paid usage turned on. If Johaan approves paid Claude usage for this fight, write its ID without `f_` to `.tools/experiment-0b3/claude-paid-usage` before starting the worker. It counts for that fight only, and the fight still stops unless Claude clearly says that paid usage is allowed and in use.

**If the worker stops with an open job**, start it again in the same way. It goes on and never starts the same fight twice. A file `.tools/worker/job-....failed.json` says that the referee refused a report: look at it, and check the fighters by hand.

**Turn it off:** register the service without `TD_LIVE_FIGHTS`, and revoke the token `td-worker` in Fly's dashboard.

## Before anything is public

- Johaan approved a `td-ref` limit of **$5** for the public launch, to be set at launch: `$F sprites spend-limit set -o personal -s td-ref 5`. That covers about 70 hours fully busy or 165 hours mostly idle. Both fighters stay at $0.18
- Johaan makes the address public himself: `$F sprites config update -o personal td-ref --url-auth public`
- The `tabsplit` bug is a **demonstration only**. Its hidden tests are in this repository, so once the repository is public it can never be a blind test. The server refuses to run or import it as an official fight. Keep hidden tests for real fights outside the repository
- The fighters need new checkpoints with the shared test runner and `td-clock`. See `scripts/experiments/0b3/README.md`
- Johaan confirms the corrected scoring and foul rules in `API.md`

**If Johaan prefers not to upgrade:** finish all fights, then replace one fighter with `td-ref`. It is free, but ends two-tool fights and deletes that fighter's checkpoints.

After judging: download the exports, destroy `td-ref`, and go back to Free if it is still wanted.
