# Rework rounds

Detail behind `SKILL.md` "Findings". Read it when a review round ends with blocking findings; the enforcer named there applies here unchanged.

Each distinct head with an unedited first-line `fnl-review` marker carrying `verdict=REWORK` from an author with write access counts as one round. At the `Rework limit` under `## Reviews` of the host config (default 2), `review_route.py --pr <n> --repo <owner/name>` prints `round cap: <count>/<limit>` and exits 1. Continue with `--owner-scope delta` or `--owner-scope bar` once the owner's decision is recorded. The route line includes `scope=delta` or `scope=bar`.

After the last, stop and give the owner each remaining blocking finding with its evidence, to fix further, accept as risk or change direction.

During a live `afk` lease, this hand-off goes through `afk` "Decide" instead of waiting for the owner.
