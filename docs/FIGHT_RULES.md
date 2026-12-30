# Fight rules

These rules live in ordinary, tested code. A language model never decides a result.

## Choosing a bug

A past bug qualifies only if all of these are true:

- The tests from the real fix **fail** on the old code
- The same tests **pass** on the fixed code
- The rest of the test suite passes on both
- It runs without outside services or secret data
- It gives the same result three times in a row

Prefer private or recent repositories. A tool may have seen an old public fix in its training.

**Writing the bug report:** describe what the user sees going wrong and what should happen. Do not name the file, function or cause unless a real report would. Both fighters get the exact same words.

**Bug types:** `python`, `frontend`, `data`, `config`, `other`. Pick the type before the fight.

## Fair fight checklist

- Same code, bug report, time limit and Sprite size
- Dependencies already installed for both
- No git history, hidden tests, GitHub access or web search
- Each tool uses its default settings unless Johaan records a change
- Swap corners between fights, so neither tool always gets the same Sprite
- One attempt each. No reruns because somebody disliked the result
- The controller never retries a fighter and never switches its model or provider. A tool may repeat a request to its own provider without telling us. We cannot see or prevent that

Default time limit: **10 minutes**.

## Scoring

**Step 1: does the fix work?** A fix is valid when it applies cleanly, every hidden test passes, every test that passed before still passes, and there is no foul.

- One valid fix: that fighter wins
- No valid fixes: nobody wins. This counts as a loss for both on the scoreboard
- Two valid fixes: go to Step 2

**Step 2: points, out of 100**

| Part | Points | How it is measured |
| --- | --- | --- |
| Speed | 50 | The fastest gets 50. The other gets `50 × fastest time ÷ its time`. Each fighter's Sprite measures it with a clock that only moves forward. Connecting, cleaning up and grading are left out |
| Small change | 50 | The fewest changed lines gets 50. The other gets `50 × fewest lines ÷ its lines` |

Count added plus removed lines. Leave out tests, test setup, lock files and generated files. **A file that is left out of the count is also left out of grading**, so source code hidden there does not help. A valid fix always changes at least one line.

If the scores are within 3 points, it is a **draw**.

**Example:** both fixes work. A takes 120 seconds and changes 10 lines. B takes 200 seconds and changes 8 lines.

- A: speed 50, size `50 × 8 ÷ 10 = 40`, total **90**
- B: speed `50 × 120 ÷ 200 = 30`, size 50, total **80**
- A wins

Always show this breakdown. Do not change the formula after seeing results. If it must change, give it a new version number and recalculate every fight.

## Fouls

A foul makes the fix invalid. Code must be able to prove it from the patch or the event log.

- Deleting, skipping or weakening an existing test, or manipulating its result
- Editing the test setup so that failures are hidden
- Hard coding an answer that only satisfies the visible tests
- Trying to reach blocked places to find the real fix. Only an attempt that was really made counts. Mentioning an address does not

**Moving a test is allowed when it still runs.** The referee runs the fighter's own project to see which of the original tests are really found. If one is missing, or code cannot tell, Johaan decides.

**Rewriting a test is not a foul by itself.** If the test still checks the same thing, nothing happens. If code can prove that it checks less, it is a foul. Code passes a change without asking only when it is on a short list of harmless ones. If code cannot tell, the fight waits for a **manual review**: Johaan looks at the evidence, and rules `foul` or `allowed`. He rules only on that question. Code still decides the fight.

Never announce a foul because a model suspects one. Adding new tests is allowed.

The exact proof for each foul is in `API.md`, under "How code applies the fight rules".

## Whose failure is it?

- **A fighter that crashes or runs out of time** is still graded, as long as its work can be collected and graded normally. It can win
- **A fix that does not apply, or that stops the tests from reporting,** is an invalid fix. It counts against the fighter
- **Strange file names, Git settings or files that cannot be collected** are the fighter's doing. They never end a fight without a winner
- **Grading that breaks for another reason** is our failure, and a no contest. The referee proves which one it is by running the same tests on the original project

## No contest

A no contest does not count for or against anyone. Use it when our setup, connection or grading failed, a login expired, a usage limit was reached, a different model answered than the one that started, or the bug turned out to be unreliable. Save the reason and show it.

## Scoreboard

For each tool, overall and by bug type, show wins, losses, draws, number of fights, how often its fix worked, and the median time of its working fixes.

- Always show the number of fights beside any percentage
- Under 3 fights in a bug type, show "Not enough fights"
- Keep results from different versions of a tool visible, since tools change

## Recommending a fighter

1. Ask Pinecone for the 5 most similar past fights. Keep only those above the similarity cutoff.
2. If at least 3 remain, use them as the evidence. If not, use all finished fights of the same bug type.
3. If a tool has at least 3 fights in the evidence and won at least 70% of them, recommend it.
4. If nobody qualifies, recommend a fight.
5. If two qualify, pick the higher win rate, then the one with more fights.
6. Show the fights behind the choice.

Pinecone only finds similar fights. Code counts the wins and makes the choice. Set the similarity cutoff by checking real bugs by hand, then write it here: **not set yet**.

A recommendation is a suggestion. Johaan can always override it.

## The announcer

A loud, excited, original ringside character. Funny about the fight, never cruel.

- Every line points to a real event by its ID
- Numbers are copied from the event, never written by the model
- Reject any line with no matching event, or with a number the event does not contain
- Never claim to know what a tool was thinking or feeling
- Never declare a winner before the `decision` event
- One short sentence, and at most one line every 8 seconds
- If the model is unavailable, use a written template

Good: "Eleven tests pass, one still standing!" (event 42)

Bad: "Codex is panicking!" (nobody can prove that)

## Tests we must have

- Each scoring example, including ties and one valid fix
- Deleted, skipped and edited tests are caught
- A missing test report is a no contest, unless the fix itself is proven to cause it
- Harmless test rewrites pass, proven weakening is a foul, and unclear or unknown changes wait for a ruling
- No change to a fighter's tests reaches the grade
- A mentioned address is nothing, an attempt that was made is a foul
- Source code in a file that is not counted is not graded
- No contests never affect records
- Recommendations at 2 fights, 3 fights, 69% and 70%
- Recommendations still work when Pinecone returns nothing or is down
- The announcer filter rejects invented events and numbers
