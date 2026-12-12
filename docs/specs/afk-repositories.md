# afk repositories and interview answers

Status: implemented; for 0.4.0 by owner decision 12/12/2026. Live host discovery, messaging and delivery remain unverified.

## A. Coverage

One private machine lease covers 1 to 32 selected repository identities. The digest is the queue's SHA-256 of the main checkout path. Linked worktrees resolve to the same identity. `start --repo` accepts one argument per selected checkout. With no arguments it uses the current checkout, and outside Git it refuses. The lease records the digests in `repositories`, alongside its existing id, times and setup hash. Missing, malformed or duplicate repository digests mean no lease. Start again after upgrading. Neither registration nor project guard overrides add coverage.

`check` applies the credential floor first for requests under a valid lease, then returns Tier 3 `not-covered` when the folder has no covered identity or a recognized GitHub selector or push names a different target. Check and run repository mutations from their own checkout. The check reads local Git metadata and literal command forms. Host permissions, server protections and the actual working directory still govern execution. Merge pins and logs bind to the checked repository and lease.

## B. Registry

`<data root>/afk.json` is version 1, mode 0600, owner-checked, single-link, no-follow and at most 64 KiB. Its `repositories` object holds up to 32 digest entries with `name`, absolute main `checkout` and `coordinator` (null or `host`, `session` and `updated`). Writers share the lease lock and publish atomically. Unsafe or invalid files are reported and preserved. The registry is local and independent of machine settings.

`afk.py repos list` reports checkout status and coordinator age. `--json` also exposes the session id to the start procedure. `add` and `remove` require no live lease. Remove a missing checkout by its recorded path or an unambiguous `--name`. It accepts lowercase UUIDs for each host and messageable `local_...` ids for Claude Code desktop. `coordinator` sets, replaces or clears one existing entry, and can update a covered repository during its lease. Worker mode refuses the commands. `/setup doctor` reports count, stale checkouts or unreadable state. `/status purge` keeps the registry.

## C. Interview and return

The coordinator reads the registry and reconciles it with the host's open sessions. Registered repositories start ticked and unregistered candidates start unticked. Select the repository set while the user is present. Ask the selected coordinators for their candidate queue, blockers and owner questions before the lease. Wait up to five minutes and mark missing replies unverified after read-only preflight. Interview by repository, then run `start` with the selected checkouts. Seed each selected queue and its answers before waking the confirmed coordinator. Hosts without session tools cover the current repository only.

`answers --items-file` replaces up to 20 screened question and answer pairs in that repository's private queue (200 and 300 characters). `goal` prints only that queue's answers. A current answer settles an exact choice at Decide's recorded-rule rung. `check` remains the action gate. A new lease or `stop --all` clears the queues and answers. The return report groups merges, decisions and parks by repository.

## D. Enforcers

| Consumer | Scope |
| --- | --- |
| `afk.py check`, `log`, `goal`, `answers` and merge pins | Covered checkout. |
| `away_gate_hook.py` | Denies only in the covered working repository. |
| `afk_stop_hook.py` | Queue revision in the covered working repository. Worker stops pass. |
| `afk_permit_hook.py` and the approval store | Covered working repository. Outside coverage the host prompt stays. |
| `session_start.py` and `afk_overlay.py` | Covered checkout for the away line and overlay. |
| `merge_check.py` and `record_merge_ok` | Lease-specific fallback and receipt only at the covered checkout's own GitHub target. |
| `post_review.py` | Lease-security relay only for the covered checkout and target. |
| `ledger.py` worktree cleanup | Suspended machine-wide while any live lease exists. |
| `stop --all`, `review`, `rules` | Available from any folder. `pause.py start` also uses the machine-wide stop. |

The hooks retain their alarms and exit silently on errors. Start, host messages and the interview are advisory steps. The registry and coverage do not require access to a host session store.
