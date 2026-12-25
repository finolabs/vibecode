# Route around recorded quota outcomes

Status: implemented; for 0.4.1; owner decision 15/12/2026; live routing unverified.

The owner requested this change on 15/12/2026. It applies to delegation and review routing.

1. Use the local ledger. The latest finish with outcome `quota` applies to its install.
   For Antigravity it applies only to the model pool used by that run. Other installs
   of the same family stay eligible. Join the finish time to the start's install
   and use the observed model when available, or the model from the start.
2. Use the earliest cached reset after the finish for an exhausted or limiting
   group of that install or pool. Keep the install out while that reset is ahead.
   Without a usable reset, use five hours from the finish. Once the wait expires,
   consider the install again. If quota is still exhausted, the next run can record
   a new `quota` outcome.
3. End the wait early when a successful reading of the install, measured after the
   quota finish, shows the applicable quota at or above the floor. A later finish
   of `accepted` or `rejected` also clears the wait for that install and pool,
   judged at the time the run ended when the ledger has its `ended` line. A run accepted
   or rejected with `--ended-on-quota` counts as a `quota` outcome instead: it clears
   nothing and starts the same wait.
4. Both route commands report the drop, for example
   `drop antigravity: out of quota until <UTC time> (recorded run)`. Use the next
   candidate in the existing order. Keep the matrix, roles and quota settings as
   configured and omit advice to reorder them.
5. If every candidate is dropped, use the existing no-candidate-with-quota result.
   Report the earliest retry time among the quota drops.
6. Recorded outcomes steer routing only. The merge check retains its existing
   requirements for same-family security fallback evidence.
7. Leave out a ledger record that cannot be read or joined, and keep the others. An id
   that was started twice counts as its first start. If the ledger is missing, unreadable
   or above 16 MiB, omit the recorded-run filter. The filter never adds a routing error.
