## Grade

Kind: `implement`, `review`, `advise` or `committee`.

Difficulty:

- **easy**: one file or seam, a known pattern, about 20 minutes of work.
- **medium**: several files in one seam, new tests, consumers known.
- **hard**: cross-cutting change, concurrency, security or permissions, migrations, subtle bugs, or a medium task that already failed once.
- **very hard**: novel design, high ambiguity, many interacting parts, complex UI (many interacting states or a whole flow built from a design), or work that keeps needing judgement drawn from the coordinator's own context.
- **ultra hard**: very hard work where a wrong result is costly or hard to undo (production data, a migration, a security boundary), or very hard work that a `high` run already fell short on.

### Decision matrix

The grade fixes the rest of the plan; later sections say how to carry it out.

| Grade | Tier | Effort | Budget | Runs as | Accepted by |
| --- | --- | --- | --- | --- | --- |
| easy | fast | `medium` | 20 minutes | headless run | the coordinator |
| medium | strong | `medium` | 30–45 minutes | headless run | the coordinator |
| hard | frontier, or strong for implementation with clear acceptance tests | `medium` | 60–90 minutes; split a task that needs more | headless run | the coordinator, reading the receipt the delegate's `verify_claim.py` run wrote |
| very hard | frontier | `high` | 90 minutes per headless sub-run | a session, not a headless run | the coordinator, reading the receipt the delegate's `verify_claim.py` run wrote |
| ultra hard | frontier | `high`, then `xhigh` and `max` only after the level below fell short | 90 minutes per headless sub-run | a session, not a headless run | the coordinator, reading the receipt the delegate's `verify_claim.py` run wrote |

**Model and effort fit the work** (owner decision, 30/11/2026, narrowing the effort default of 04/11/2026): every delegated or spawned agent, implementation and review, of every family, gets a model and an effort chosen for this dispatch from its kind, grade and type, to spend no more tokens than the work needs; neither is inherited from the coordinator's session or left at a high default, and every command form passes both explicitly. The cell for each kind, family and level is in `models.md` "Matrix" (owner decision, 01/12/2026). Main implementation of hard code may take the frontier tier at `medium` (a matrix line that pins a frontier model for it stays valid); mechanical edits, re-posts and docs reviews take a cheaper model at `low` or `medium`; `high` effort is for very complex work or complex UI only, and `xhigh` and `max` run only after a `high` run fell short. A frontier model or an effort above `medium` needs its reason in the dispatch line and the ledger label, for example "very hard: novel scheduler design → frontier, high". Enforcer: `route_pick.py` prints the model, the effort and where each came from, `route_task.py` the tier and effort, and both mark an escalation (`reason-required`, `reason=required`); passing them is advisory (agent judgment), and the plugin's agent files set `effort: medium` (host).

A run that fell short at its level is retried one level up; the host config may set its own effort preference; `models.md` maps each level to every agent's own scale. A review, an advice or a committee seat takes the tier of the work it covers, at least strong (Route, step 1), and its budget from "Budget and liveness".
