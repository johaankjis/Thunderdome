# Product

This is the original plan. **Built:** fights, hidden tests, scoring, fouls, live view, replays, scoreboard and the Box connector. **Not built:** GitHub import, Pinecone, recommendations, the announcer and pull requests.

## One sentence

Thunderdome makes AI coding tools fight over your real bugs, so you find out which one deserves your money.

## The problem

Developers pay for several AI coding tools and choose between them on gut feeling. Public benchmarks use other people's code. Nobody can easily answer: which tool is best on **my** projects?

## Who it is for

The first user is Johaan, a student and builder who uses several coding tools and wants to know which to keep. After him, any developer paying for more than one.

## How a fight works

1. **Pick a bug.** Johaan chooses a bug he already fixed in one of his repositories. The real fix and its tests give us a known right answer.
2. **Weigh in.** Two fighters get identical copies of the code from before the fix, plus the same bug report. The git history is removed so nobody can look up the answer.
3. **Fight.** Both tools work at the same time, without help. Viewers watch both live.
4. **Judge.** Each fix is tested against hidden tests the fighters never saw. Code calculates the score.
5. **Announce.** A wrestling style announcer calls the fight using only things that happened.
6. **Remember.** The result updates each fighter's record for that type of bug.
7. **Collect.** For a new, unfixed bug, the winning fix can become a pull request after Johaan approves it.

## Why it is an agent

Thunderdome does more than run races. Over time it learns that one tool wins Python bugs and another wins frontend bugs. When a new bug comes in it can:

- send in the proven winner without a fight
- call a fight when it does not have enough evidence
- explain the choice using the most similar past fights, found through Pinecone

It sleeps between jobs and remembers everything.

## Main features

**Must have**

- Create a fight from a past bug fix
- Run two fighters at once from the same starting point
- Hidden tests, scoring and cheating checks
- Live fight screen with both fighters
- Replay of every finished fight
- Scoreboard by fighter and bug type
- **GitHub connector:** import past bugs
- **Box connector:** save the full record of every fight
- **Pinecone connector:** find similar past fights when a new bug arrives

**Should have**

- Spoken announcer through the Deepgram connector
- "Who should take this bug?" recommendation
- Pull request with the winning fix

**Only if there is time**

- A third fighter, rotating in one match at a time
- WorkOS login, replacing our simple owner login

**Not building**

- Public fight creation
- User accounts or billing
- A general AI benchmark
- Fights with more than two fighters at once

## The screens

1. **Fight:** two live panels side by side, a timer, the event feed and announcer captions
2. **Decision:** the winner, the score breakdown and both code changes
3. **Scoreboard:** records by bug type, always with the number of fights
4. **Replays:** every past fight, open to the public

## Look and feel

Loud, funny fight night energy: ring bells, tale of the tape cards, big type. The numbers stay clear and serious.

All art is original. Do not copy film imagery, characters or real wrestling brands, and do not use the tools' logos as our own art. Plain text names are enough. "Thunderdome" is a working title and also the name of a well known film location, so Johaan may rename it before launch.

## What makes it different

Another entry in the last Fly.io hackathon, Wishbone, had several agent personalities try different approaches while a judge ranked them. We are different in four ways:

- real rival products fight, not personalities of one model
- the bugs come from your own history and have a known answer
- hidden tests decide the result
- the records decide who gets the next job

## Success

The hackathon version works if we can truthfully say: "I ran 10 of my own bugs through it, and here is the tool I am keeping."
