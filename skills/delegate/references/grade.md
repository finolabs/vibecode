## Grade

Kind: `implement`, `review`, `advise` or `committee`.

Difficulty:

- **easy**: one file or seam, a known pattern, about 20 minutes of work.
- **medium**: several files in one seam, new tests, consumers known.
- **hard**: cross-cutting change, concurrency, security or permissions, migrations, subtle bugs, or a medium task that already failed once.
- **very hard**: novel design, high ambiguity, many interacting parts, complex UI (many interacting states or a whole flow built from a design), or work that keeps needing judgement drawn from the coordinator's own context.
- **ultra hard**: very hard work where a wrong result is costly or hard to undo (production data, a migration, a security boundary), or very hard work whose first run already fell short.

The grade is the level `route_pick.py pick --level` and `decision_matrix.py resolve --level` take: 1 easy, 2 medium, 3 hard, 4 very hard, 5 ultra hard.

### Decision matrix

The grade fixes the budget and the run form; the resolver fixes the model and the effort. Later sections say how to carry it out.

| Grade | Budget | Runs as | Accepted by |
| --- | --- | --- | --- |
| easy | 20 minutes | headless run | the coordinator |
| medium | 30–45 minutes | headless run | the coordinator |
| hard | 60–90 minutes; split a task that needs more | headless run | the coordinator, reading the receipt the delegate's `verify_claim.py` run wrote |
| very hard | 90 minutes per headless sub-run | headless sub-runs; a session only in a case [Keep or hand off](route.md#keep-or-hand-off) lists | the coordinator, reading the receipt the delegate's `verify_claim.py` run wrote |
| ultra hard | 90 minutes per headless sub-run | headless sub-runs; a session only in a case [Keep or hand off](route.md#keep-or-hand-off) lists | the coordinator, reading the receipt the delegate's `verify_claim.py` run wrote |

**Model and effort fit the work** (owner decision, 30/11/2026, narrowing the effort default of 04/11/2026): every delegated or spawned agent, implementation and review, of every family, gets the model and the effort that `route_pick.py pick` (or `decision_matrix.py resolve`) prints for its row and level, so it spends no more tokens than the work needs; neither is inherited from the coordinator's session, and every command form passes both explicitly. A line marked `reason-required` needs its reason in the dispatch line and the ledger label, for example "<grade>: <why> → <model>, <effort>". Enforcer: the resolver prints the model, the effort and why, `route_task.py` the tier and effort of the resolved line, and both mark an escalation (`reason-required`, `reason=required`); passing them is advisory (agent judgment), and the plugin's agent files set their own effort in their frontmatter (host).

A run that fell short is retried through the resolver's next step (`route_pick.py pick --retry`, or `decision_matrix.py resolve --retry-from` in a confirmed matrix). A review, an advice or a committee seat takes the level of the work it covers (Route, step 1), and its budget from "Budget and liveness".
