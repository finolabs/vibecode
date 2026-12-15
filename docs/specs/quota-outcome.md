# Route around recorded quota outcomes

The owner requested this change on 15/12/2026. It applies to delegation and review routing.

1. Use the local ledger. The latest finish with outcome `quota` applies to its install.
   For Antigravity it applies only to the model pool used by that run. Other installs
   of the same family stay eligible. Use the existing install, model and finish time
   fields. Add a field only if the ledger lacks one of those facts.
2. Keep the install out until the cached reset for an exhausted or limiting group
   of that install or pool, if the reset is later than the finish and still ahead.
   Without a usable reset, use five hours from the finish. Once the wait expires,
   consider the install again. If quota is still exhausted, the next run can record
   a new `quota` outcome.
3. End the wait early when a successful reading of the install, measured after the
   quota finish, shows the applicable quota at or above the floor. A later finish
   of `accepted` or `rejected` also clears the wait for that install and pool.
4. Both route commands report the drop, for example
   `drop antigravity: out of quota until <UTC time> (recorded run)`. Use the next
   candidate in the existing order. Keep the matrix, roles and quota settings as
   configured and omit advice to reorder them.
5. If every candidate is dropped, use the existing no-candidate-with-quota result.
   Report the earliest retry time among the quota drops.
6. Recorded outcomes steer routing only. The merge check retains its existing
   requirements for same-family security fallback evidence.
7. If the ledger is missing, damaged or unreadable, route using the other evidence
   as usual. A ledger read failure does not cause a routing error.
