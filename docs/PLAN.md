# Plan

**Feature freeze since December 31.** Only defects that would stop the demo or the submission are fixed. GitHub import, Pinecone, the announcer and pull requests are dropped from this version.

**Event:** Fly.io Hack-mas, December 26, 2026 to January 1, 2027

**Deadline:** Friday, January 1 at 11:59 PM Pacific, which is Saturday, January 2 at 2:59 AM Eastern

**Our own deadline:** Friday, January 1 at 8:00 PM Eastern

Mark tasks done with `[x]`. If a day slips, cut from the bottom of that day's list, never from testing the main flow.

## Monday, December 28: prove the risky parts

- [x] Create the repository and set up the commit hook from `AGENTS.md`
- [ ] Make a test commit and confirm only Johaan appears
- [x] Set up the Fly account on Sprites 2 and check the compute credit left
- [x] Sign in to two coding tools on two Sprites
- [x] Run each tool once without a human, on a tiny bug
- [x] Control both fighters, from ZimaOS instead of the referee: run, restore, copy files
- [ ] Make one real call each to the GitHub, Box and Pinecone connectors

**Done when:** one command starts both tools and brings back two patches. If a tool cannot run without a human, swap it for another one today.

## Tuesday, December 29: a complete fight

- [x] Import one past bug and check it against the bug rules
- [x] Block GitHub and web access from the fighters
- [x] Grade with hidden tests
- [x] Scoring and foul checks, with tests
- [x] Save fights and events
- [x] Upload each finished fight to Box, once Johaan approves its files. The first official fight was uploaded and checked on December 31

**Done when:** a fight runs from start to decision with nobody touching it.

## Wednesday, December 30: make it watchable

- [x] Live fight screen
- [x] Decision screen
- [x] Replays
- [x] Scoreboard
- [ ] Store each finished fight in Pinecone
- [ ] Add more bugs and start running fights overnight

**Done when:** a stranger can open a replay and understand who won and why.

## Thursday, December 31: give it a personality

- [ ] Announcer lines, the truth filter and audio
- [ ] Recommendation for a new bug, using similar fights from Pinecone
- [ ] Pull request with the winning fix, if the identity check passes
- [ ] Reach 10 finished fights
- [ ] Test on a phone and in a private browser window

**Feature freeze at midnight.**

## Friday, January 1: ship

- [x] Write the README, including limits and the number of fights
- [x] Search the repository and its history for secrets
- [ ] Run the contributor check from `AGENTS.md`
- [ ] Open the GitHub Contributors section and confirm only Johaan is there
- [ ] Record the demo
- [ ] Make the repository and demo public
- [ ] Post on X, Bluesky, LinkedIn or Reddit and tag @flydotio
- [ ] Submit the form

## Minimum version

If time runs out, ship this: two tools, five real bugs, hidden tests, honest scores, replays, a scoreboard, and the GitHub and Box connectors. Pinecone recommendations are the first thing to add back. No voice, no pull requests.

## Hackathon requirements

- [ ] Built between December 26 and January 1
- [ ] Runs on a Fly.io Sprite
- [ ] Uses at least one Sprites connector
- [ ] Public GitHub repository
- [ ] Public demo link
- [ ] Public post that tags @flydotio

[Hackathon page](https://fly.io/hackmas/) · [Submission form](https://docs.google.com/forms/d/e/1FAIpQLSfyfa0GMCBakU0rt54H54aFKYaVroS7R0yL96fNtbItREuRxg/viewform)

**Form fields:** name, email, Fly.io email if different, agent name, one or two sentences about it, connectors used, code link, demo link, post link, anything else for the judges.

## Prize strategy

One clean build, aimed at three prizes.

| Prize | Priority | What earns it |
| --- | --- | --- |
| Grand Prize ($2,500) or Second Place ($1,500) | **Main target** | A complete, honest fight between Fly's preinstalled tools |
| Box ($1,500) | **Target** | A full, readable record of every fight in Box |
| Pinecone (AirPods Pro 3) | **Target** | Similar past fights decide who should take a new bug |
| Deepgram (Startup Program) | Bonus | The spoken announcer |
| WorkOS (M5Stack StopWatch) | Only if time | Real owner login |
| Ugliest Sweater ($1,000) | Not this build | Would need its own separate entry |

- Each partner needs a visible moment in the demo and a short section in the README
- Never add a connector only to chase a prize. If it does no real work, leave it out
- Fly has not published judging criteria or partner requirements, so do not claim we qualify for anything
- Partner challenges are announced daily. Check @flydotio each morning
- Multiple entries are allowed. Do not start a second one until this one is submitted

## Demo video, about 75 seconds

| Time | What we show |
| --- | --- |
| 0 to 8s | "I pay for several AI coding tools. I had no idea which one was worth it." |
| 8 to 18s | A real bug from Johaan's own project |
| 18 to 45s | The bell rings and both tools race, with the announcer |
| 45 to 58s | Hidden tests run and the decision appears |
| 58 to 70s | The Box record, a new bug matched to similar fights in Pinecone, then the scoreboard |
| 70 to 75s | "This is the one I'm keeping." |

Speed up slow parts and say so on screen. Use a real fight and a real result, even if it is not the result we hoped for.

## Risks

| Risk | Plan |
| --- | --- |
| A tool cannot sign in or run unattended | Find out Monday and swap it |
| A tool's terms do not allow this use | Check Monday and swap it |
| Usage limits run out | Small bugs, 10 minute limit, spread fights out |
| Fly credit runs out | Let Sprites sleep and check spending daily |
| Every fight has the same winner | Use different bug types, and report it honestly if it stays that way |
| Sprites act differently than expected | Keep notes in the decisions table in `ARCHITECTURE.md` |

## Questions for Johaan

- [ ] Which two tools fight first?
- [ ] Which repositories can we use bugs from, and may their code appear in public replays?
- [ ] What is the final name?
