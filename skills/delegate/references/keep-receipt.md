# Keep receipt

`scripts/record.py keep` is `SKILL.md` "Keep or hand off" for tasks you keep. It writes nothing to the ledger: it prints one line, and with usage metrics on the hook stores the count, the reason and who settled it as a `kept` event, under the same consent, retention and purge as other events. When the auto gate is enabled, the command also writes `decision=keep` and a timestamp to its local repository decision file, independently of usage metrics. The script preserves any prior denial; a failed decision write never changes the receipt output or exit code.

Before it prints, the command answers the routing query in process with the same code as `route_pick.py pick` (cached quota only, no network): `--level` (required, 1 to 5) and `--kind` (a `route_pick.py` kind, default `implement`) describe the kept work, and `--coordinator <family>` names your family when the host config does not. When the top usable candidate is your own family, or there is none, any reason is accepted. When it is another family, only `needs-context`, `never-delegated` and `user-choice` with `--route-by user` are; any other reason prints `record: keep refused: the route picks <agent> <model>; ...` on standard error, exits 2 and writes no gate decision. An accepted keep prints `keep route: <agent> <model>` (or `keep route: none`) before the unchanged receipt line. If routing fails, the receipt and gate decision are written as before, with one warning on standard error.

`--tasks` is how many tasks you kept for this reason, and `--reason` is one of:

- `needs-context`: finishing needs this conversation's context.
- `brief-costs-more`: writing and checking the brief would cost more than the work.
- `hard-grade`: graded hard or above, which load sharing leaves on its route, and the route landed here.
- `no-delegate`: no delegate is reachable, allowed by the project rules, left with quota, or permitted by project rules or the user to receive these files.
- `never-delegated`: the work is on the "Never delegated" list.
- `user-choice`: the user said to keep it, declined the offer, set the delegation mode to `manual`, or is away with a `suggest` offer pending, with `--route-by user`.

`--route-by` says who settled it, as on `start`: `judge` means a validated configured-judge response informed the decision; `table` means the coordinator used the rules or conservative fallback. It does not prove whether a judge was asked.
