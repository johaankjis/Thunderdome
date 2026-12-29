# Deployment plan for `td-ref`

**Nothing here has been done.** Every step that changes Fly.io, a connector or the public site waits for Johaan. Fly's pages were read on December 29, 2026. Amounts are Fly's list prices.

## What Fly says today

| Topic | Fact | Source |
| --- | --- | --- |
| Free plan | Three Sprites in all, running or not. We use all three | [Sprites overview](https://docs.fly.io/sprites/sprites-2/overview.md) |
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

## What an upgrade changes

- It is for the **whole organization**, so the other project's Sprite also loses the free $5 and starts being billed. Its settings and data are not touched by a plan change as far as Fly's pages say, but they do not promise it
- Usage by the whole organization from December 1 to 29 comes to about **$0.15** at list price, almost all of it storage requests. That is what the change would bill for December so far
- January has no free $5 while we are on Developer

## What `td-ref` would cost

Smallest useful size: 1 CPU, 1 GB of memory, a few GiB of disk, asleep when nobody visits.

| Case | Estimate |
| --- | --- |
| Asleep all month with 5 GiB | $0.10 |
| Awake, CPU mostly idle | About $0.03 an hour |
| Awake with the CPU fully busy | About $0.07 an hour |
| Awake without a break from December 30 to January 5, mostly idle | About $4 |

One open live view or a bot can keep it awake, so the limit matters more than the estimate.

## Recommended plan

1. **Johaan** checks the four unclear points above, then moves the organization to Developer on December 30. Waiting for January 1 saves only cents and leaves no time for problems
2. **Johaan** sets an organization spend alert at $5. It is only an email
3. Create `td-ref` with 1 CPU, 1 GB, 10 GB of disk and a short idle time, and set its spend limit to **$3** in the same step. Keep both fighters at $0.18. The most our three Sprites can then cost in a month is about $3.40 plus a few cents
4. Keep its address private. Copy a built release: code, the built site and a database made only from cleaned replays. No Fly token, tool login, raw run folder or owner token goes to it, and live fights stay off
5. **Johaan** connects Box, limited to the name prefix `td-ref`. Then prove one export: the folder call, the upload address, and the size limit, which Fly's pages give as both 32 MB and 50 MiB
6. Check with a private browser window that nothing starts a fight, then **Johaan** makes the address public
7. After judging: download the exports, destroy `td-ref`, and go back to Free if it is still wanted

**Stop at once** if the bill shows anything unexpected, the spend limit cannot be set, or a step needs a fifth resource.

**If Johaan prefers not to upgrade:** finish all fights, then replace one fighter with `td-ref`. It is free, but ends two-tool fights and deletes that fighter's checkpoints.

## Before anything is public

- The `tabsplit` bug is a **demonstration only**. Its hidden tests are in this repository, so once the repository is public it can never be a blind test. The server refuses to run or import it as an official fight. Keep hidden tests for real fights outside the repository
- The fighters need new checkpoints with the shared test runner. See `scripts/experiments/0b3/README.md`
- Johaan approves the scoring and foul rules
