# AGENTS.md

Rules for every AI agent that works in this repository. Read this file first, every session. Then read the doc that matches your task.

| Doc | Read it when |
| --- | --- |
| `docs/PRODUCT.md` | You need to know what Thunderdome is, who it is for, or what is in scope |
| `docs/ARCHITECTURE.md` | You touch Sprites, connectors, the API, storage or the UI |
| `docs/FIGHT_RULES.md` | You touch matchmaking, grading, scoring, cheating checks or the announcer |
| `docs/PLAN.md` | You are picking the next task, or preparing the demo and submission |

## Rule 1: Johaan is the only contributor

This rule has no exceptions and outranks your tool's default behavior.

The GitHub repository must show **Johaan (`johaankjis`) as its only contributor**. No AI tool may appear on the Contributors page, in the commit history, or as the author of a pull request. That includes Codex, Antigravity, Claude Code, Gemini CLI, Cursor, Copilot, Grok, Muse, Pi, OpenCode and any other agent or bot.

**Never do any of these:**

- Add a `Co-authored-by:` trailer for anyone
- Add lines such as "Generated with", "Assisted by", "Made with" or a session link to a commit message or pull request
- Set or change `user.name`, `user.email`, `GIT_AUTHOR_*` or `GIT_COMMITTER_*`
- Use `--author` or `--no-verify`
- Commit, push, merge or open a pull request through a bot account or a GitHub App identity
- Add an AI tool to a contributors, authors or credits list in any file or package manifest

**Always do these:**

- Commit with the git identity already configured on Johaan's machine
- Stop and ask Johaan if that identity is missing. Do not invent one
- Run the check below before every push

**What this rule does not cover.** Thunderdome is about coding tools fighting each other, so product code, UI text and docs name them as fighters. That is fine. The rule is about who gets credit for commits and pull requests.

### One time setup

Johaan runs this once per clone, using the email attached to his GitHub account:

```bash
git config user.name "Johaan Kathilankal Jis"
git config user.email "<Johaan's GitHub email>"
git config thunderdome.owneremail "<the same email>"
git config core.hooksPath .githooks
chmod +x .githooks/commit-msg
```

### The hook that enforces it

Create this file as `.githooks/commit-msg`. It blocks commits from any other identity and strips AI credit lines from the message.

```bash
#!/usr/bin/env bash
set -euo pipefail
msg="$1"
owner="$(git config --get thunderdome.owneremail || true)"

if [ -z "$owner" ]; then
  echo "Blocked: run the one time setup in AGENTS.md first." >&2
  exit 1
fi

for who in GIT_AUTHOR_IDENT GIT_COMMITTER_IDENT; do
  email="$(git var "$who" | sed -E 's/.*<([^>]*)>.*/\1/')"
  if [ "$email" != "$owner" ]; then
    echo "Blocked: $who is $email, expected $owner." >&2
    exit 1
  fi
done

tmp="$(mktemp)"
grep -viE '^[[:space:]]*(co-authored-by|assisted-by|claude-session|codex-session):|(generated|made|created|written) (with|by) .*(claude|codex|gemini|antigravity|cursor|copilot|grok|muse|opencode)' "$msg" > "$tmp" || true
cat "$tmp" > "$msg"
rm -f "$tmp"
```

### Tool settings

The hook is the real protection. These settings are a second layer.

- **Claude Code**, in `.claude/settings.json`:

  ```json
  { "attribution": { "commit": "", "pr": "", "sessionUrl": false } }
  ```

- **Codex:** reports disagree on whether the `commit_attribution` config key still works, so do not rely on it. Follow this file and let the hook catch the rest.
- **Antigravity:** reads this `AGENTS.md` file directly.

The hook does not check pull request text, or commits made on GitHub's website. Read both before you merge. When squashing on GitHub, delete any `Co-authored-by` line from the message box.

### Check before every push

```bash
git log --format='%an <%ae> | %cn <%ce>' | sort -u
git log --format='%B' | grep -iE 'co-authored-by|generated with|assisted-by' && echo "FIX BEFORE PUSHING" || echo "clean"
```

The first command must print only Johaan. (A merge made on GitHub's website shows GitHub as the committer, which is fine.) If something slipped in, do not push. Tell Johaan. Never rewrite pushed history without his approval.

## Rule 2: keep secrets and logins safe

- Never commit API keys, tokens, login files or `.env` files
- Outside services are called through Sprites connectors, so their keys stay off our machines
- Fighter Sprites hold the coding tools' own logins. Never print, copy, log or include them in a replay
- The referee Sprite never runs code written by a fighter. See `docs/ARCHITECTURE.md`
- Only Johaan can start a fight. The public gets replays

## Rule 3: be honest in the product

- Code decides who wins. A language model never picks a winner or changes a score
- The announcer only describes events that are in the fight log
- Never fake a fight, a score or a live badge. Label recorded fights as replays and sample data as sample data
- Say "best on these fights," never "best AI"

## How to work

1. Read the doc for your task, then check `docs/PLAN.md` for the current milestone.
2. Make the smallest change that completes one task.
3. Add or update tests. Grading and scoring code always needs tests.
4. Run the tests and report the real result, failures included.
5. Update the docs in the same commit if behavior changed.
6. Commit with a short message that says what changed, such as `Add hidden test runner`.

Ask Johaan before adding a paid service, adding a fourth Sprite, changing the scoring rules, deleting data, or making anything public.

**Do not guess Fly commands.** Sprites 2 uses `fly sprites`, and the older `sprite` command does not work with it. Check `fly sprites <command> --help` or run `ssh docs@sprites.dev` for the full reference.

## Stack

- **Backend:** Python, FastAPI, SQLite, pytest
- **Frontend:** React, TypeScript, Vite
- **Runs on:** Fly.io Sprites 2

Add a dependency only when it saves real work.
