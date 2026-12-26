# Default means fast, cheap and autonomous

Status: accepted; in 0.4.4 (owner decision, 26/12/2026: setup has two modes only, Default and Advanced, and Default itself must give speed, low cost and the most autonomy; no third mode).

## What the two modes are

- **Default**: one screen, one yes, for a user who wants agents to do as much as possible.
- **Advanced**: every setting and grant one by one.

A user who does not want a grant of Default says no to the screen and picks it in Advanced. The screen names every grant it gives, what it lets an agent do and how to turn it off.

## Part A: autonomy

Default now also turns on, where it can work:

| Grant | Condition |
|---|---|
| Auto-merge into the default branch | a second model family that can review is set up. It merges only on `AUTO-MERGE OK`: the required reviews, tests and hosted checks at that exact head |
| Review posting by each family | that family is set up |
| Same-family security fallback | auto-merge is on. Applies only when every other family is shown out of quota |
| afk permissions, native rules and excerpts | supported host. Work without the user still starts only when the user types `/afk start` |

These always ask the user, in both modes: entering or changing secrets, spending money, publishing a release, a version tag, making a repository public, deleting what cannot be recovered, and what the product should do. Usage metrics stay a question of their own.

A repository keeps its own stricter rules, and a host's own permission prompts stay in force.

## Part B: speed

- Machine limits follow the machine. For n cores: load limit `n x 5/3`, light load `n`, light slots `n / 3`, from 2 to 6. A machine with 15 cores keeps 25 and 15 and gets 5 slots. A value the user saved wins.
- Parallel runs keep today's size by physical memory.
- One run per machine applies only to a gateway install recorded as serving a model on this machine. Other gateway installs follow the normal slots.
- Before the first dispatch of a unit the coordinator lists which tasks can run at the same time and starts them together, up to the free slots (advisory). Measured since 12/12/2026: 42% of the hours with any run open had only one.

## Part C: cost

Default keeps the cheap models at levels 1 and 2, one test and review pass per version, the quota reading and Token saver. Model rows change only on evidence from the ledger.

## Existing users

Nothing turns on by an upgrade. `update` says in one line that Default gives more and names `/setup`. A user who runs Default again sees only the difference. A removed grant stays removed until a new yes.

## Rule text for `CLAUDE.md`

In "One yes for the Default setup", replace "The yes never covers what the screen does not list, nor usage metrics, the same-family security fallback, review posting, afk or auto-merge into the default branch." with:

> The same yes covers auto-merge into the default branch, review posting, the same-family security fallback and the afk permissions when the screen lists them, each with what it allows and how to turn it off (owner decision, 26/12/2026). The yes never covers what the screen does not list, nor usage metrics. An afk lease still starts only when the user types it.

In "Auto-merge", "with its own consent question and a shown preview" gains "or with the one yes of the Default setup".

In "Same-family security fallback", "asked in `setup` with its own neutral question and a preview" gains "or with the one yes of the Default setup".

`PRIVACY.md`, the help pages, `setup-default.md`, `features/auto-merge.md` and the grants table in `core.md` follow.

## Acceptance criteria

1. Setup offers exactly Default and Advanced.
2. On a machine with two families, one yes to Default leaves auto-merge, posting, fallback and afk permissions on, and the screen named each.
3. On a machine with one family, auto-merge and fallback stay off and the screen says why.
4. A no changes nothing. An upgrade changes nothing.
5. Limits for 4, 8, 15 and 64 cores match Part B. A saved value wins.
6. Two runs of a remote gateway install can be open. One recorded as local gets one.

## Build

Two units on `dev/v0.4.4`: Parts A and C (setup, text, rules), then Part B (limits, slots). Level 4. Code and security review in the version pass.
