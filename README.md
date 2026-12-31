# Thunderdome: Ugly Sweater Showdown

**Two AI coding tools. One real bug. Hidden tests decide who wins.**

Thunderdome is a referee agent that lives on a [Fly.io Sprite](https://fly.io/sprites/). It sends Claude Code and Codex the same bug at the same moment, each on its own Sprite. It then grades both fixes with tests that neither tool has seen, and replays the fight as a Christmas boxing match.

I pay for more than one coding tool and wanted to know which one is better on my own bugs, not on somebody else's benchmark.

![Claude Code, dressed as Santa, wins an official fight against Codex, a reindeer in an ugly sweater](docs/images/ring.png)

**Demo:** https://td-ref-b64t4.sprites.app (replays and scoreboard, with sound)

Built for [Fly.io Hack-mas 2026](https://fly.io/hackmas/), December 26, 2026 to January 1, 2027.

## How a fight works

1. **Pick a bug.** It comes from the history of one of my own projects, so there is a known fix and tests that prove it.
2. **Approve it.** I approve each real fight. From there the agent runs alone, and asks me only when a tool also changed files that are not graded, such as tests.
3. **Fight.** Both tools get the same code and the same bug report, with 10 minutes on the clock. They have no Git history, no web search and no GitHub.
4. **Grade.** Each tool is stopped and its Sprite is restored to a clean state with no login and no network. Then the hidden tests run on its fix.
5. **Decide.** Plain, tested code picks the winner. No language model ever scores a fight.
6. **Remember.** The replay and scoreboard update. After I approve the files, the record goes to Box.

**Scoring:** a fix must pass every original test and every hidden test, without a foul. If only one fix is valid, it wins. If both are, speed is worth 50 points and a small change is worth 50. Within 3 points is a draw. The full rules are in [FIGHT_RULES.md](docs/FIGHT_RULES.md).

## What you see is what happened

- The sparring is only for show. A move with a tag, such as `EDIT` or `25 TESTS PASSED`, is a recorded event
- The two tools log differently. Claude Code names each search, read and edit, with a time. Codex mostly runs shell commands and records no times, so its steps are marked "Order only". Fewer lines do not mean less work
- Every fight is labeled `official`, `experiment` or `sample`, and recorded fights are labeled as replays

## Results so far

| Fight | Result |
| --- | --- |
| Deletions go missing in mixed diff hunks | **Claude Code won on points, 95.1 to 81.3.** Both fixes passed all 6 hidden tests. Claude Code took 34.6 seconds and changed 61 lines. Codex took 55.3 seconds and changed 55 lines. Both had also added tests, which I ruled were allowed |
| Spoken amounts can become part of a recipient name | **Claude Code won.** It passed all 12 hidden tests in 30.6 seconds. It had also added tests, which I ruled were allowed. Codex passed 11 of 12 in 39.6 seconds, so its fix was not valid |
| Spoken amounts, an earlier attempt | No contest. Claude Code hit a usage limit, which counts for nobody |

That is **two scored fights**, which is far too few to say which tool is better. The scoreboard shows "Not enough fights" until there are three.

## How it is built

```mermaid
flowchart LR
  V[Viewer's browser] --> R
  J[Johaan approves a fight] --> R
  subgraph Fly.io Sprites
    R["td-ref: the referee<br/>API, website, scoring, records"]
    A["td-fighter-a<br/>Claude Code"]
    C["td-fighter-b<br/>Codex"]
  end
  R -- "Sprites connector" --> X[(Box)]
  Z["ZimaOS home server<br/>the worker"] -- "collects an approved job,<br/>returns evidence" --> R
  Z -- "starts, stops, restores" --> A
  Z -- "starts, stops, restores" --> C
```

- **Three Sprites.** The referee sleeps when nobody is watching. Checkpoints give every fight the same clean start, and network rules let each fighter reach only its own model provider
- **ZimaOS, my home server.** It holds the keys that control the fighters and only makes outgoing connections. Someone who broke into the public referee still could not start a fight or read an AI login
- **Box, through a Sprites connector.** It is the archive for fight records. The referee has no Box key, fighters cannot use the connector, and nothing is uploaded until I approve the exact files. The first official fight is there: five files, each checked against its SHA-256 after the upload

**Stack:** Python, FastAPI, SQLite, React, TypeScript and Vite. [ARCHITECTURE.md](docs/ARCHITECTURE.md) has the details.

## Try it on your machine

You need Linux, Python 3.11 or newer, and Node.js 22.12 or newer with npm. Everything installs inside this folder.

```bash
scripts/dev/python-setup.sh
scripts/dev/npm --prefix frontend ci
scripts/dev/npm --prefix frontend run build
cd backend
../.tools/venv/bin/python -m thunderdome.seed_samples
TD_STATIC_DIR=../frontend/dist ../.tools/venv/bin/python -m thunderdome
```

Open http://127.0.0.1:8000. You get three made-up fights, marked as sample data. Real fights are off, and need your own Sprites and tool logins.

The music is not in this repository. To hear it, download [the track from Pixabay](https://pixabay.com/music/christmas-christmas-snowball-fight-loop-125954/), run `scripts/dev/install-music.sh FILE` and build again.

**Tests:**

```bash
cd backend && ../.tools/venv/bin/python -m pytest -q
cd ../frontend && ../scripts/dev/npm test
```

## Limits

- Two scored fights are a demonstration, not a benchmark
- Claude Code has always fought in corner A and Codex in corner B, so a difference between their Sprites would not cancel out
- The tools run different models with their own settings. A result is about that version on that bug
- The bugs come from my own projects, and some of those are public. A tool may have seen a fix in training
- A fix runs in the same process as the hidden tests, so a malicious fix could try to fake a pass. I read the changes that code cannot judge
- A patch that might contain private text is withheld, even when that is a false alarm
- Importing bugs from GitHub, finding similar fights and a spoken announcer were planned but are not built

## License and credits

The original code and artwork are under the [MIT license](LICENSE). Third-party items keep their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md):

- Music: [Christmas Snowball Fight Loop](https://pixabay.com/music/christmas-christmas-snowball-fight-loop-125954/) from Pixabay, under the Pixabay Content License
- Font: [Jersey 15](https://fonts.google.com/specimen/Jersey+15), under the SIL Open Font License

Claude Code and Codex are products of Anthropic and OpenAI. This project is not affiliated with or endorsed by either company.
