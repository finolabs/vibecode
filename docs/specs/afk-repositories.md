# afk repositories and interview answers

Status: implemented; for 0.4.0 by owner decision 12/12/2026. Live host discovery, messaging and delivery remain unverified.

## A. Coverage

One private machine lease covers 1 to 32 selected repository identities. The digest is the queue's SHA-256 of the main checkout path. Linked worktrees resolve to the same identity. `start --repo` accepts one argument per selected checkout. With no arguments it uses the current checkout, and outside Git it refuses. The lease records the digests in `repositories`, alongside its existing id, times and setup hash. Missing, malformed or duplicate repository digests mean no lease. Start again after upgrading. Neither registration nor project guard overrides add coverage.

`check` applies the credential floor first for requests under a valid lease, then returns Tier 3 `not-covered` when the folder has no covered identity or a recognized GitHub selector or push names a different target. GitHub API writes whose endpoint does not identify a repository also return Tier 3. The check reads repository selectors in joined short options. GitHub GraphQL, organization REST endpoints and GitHub organization selectors are outside repository coverage. The organization selector is `--org`, or `-o` for `gh variable`, `gh secret` and `gh ruleset`. A `gh secret` request with either flag returns `floor`. Check and run repository mutations from their own checkout. The check reads local Git metadata and literal command forms. Host permissions, server protections and the actual working directory still govern execution. Merge pins and logs bind to the checked repository and lease.

## B. Registry

`<data root>/repositories.json` is version 1, mode 0600, owner-checked, single-link, no-follow and at most 64 KiB. Its `repositories` object holds up to 32 digest entries with `name`, absolute main `checkout` and `coordinator` (null or exactly `host`, `install`, `session` and `updated`). Writers share the lease lock and publish atomically. Unsafe or invalid files are reported and preserved. The registry is shared by afk and handoff and stays local, independent of machine settings.

`afk.py repos list` reports checkout status, coordinator host, install and age. `--json` also exposes the session id to the start procedure. `add` and `remove` require no live lease. Remove a missing checkout by its recorded path or an unambiguous `--name`. It accepts lowercase UUIDs for each host and messageable `local_...` ids for Claude Code desktop. `coordinator` sets, replaces or clears one existing entry, and can update a covered repository during its lease. Pass `--install` when the coordinator’s install label is known. Otherwise the command resolves the current host install through the delegate resolver, or records null if it cannot resolve it. The label must belong to the named host. A missing or invalid `install` makes the registry invalid. Version 1 has no migration. Worker mode refuses the commands. `/setup doctor` reports count, stale checkouts or unreadable state. `/status purge` keeps the registry.

All coordinator writers use the same Claude Code rule. A lowercase CLI UUID is mapped to `CLAUDE_CODE_HOST_SESSION_ID` only when it equals `CLAUDE_CODE_SESSION_ID` and the host ID is `local_` followed by a lowercase UUID. Otherwise a bare CLI UUID keeps a recorded `local_…` entry for Claude Code when the installs match or either is unknown. This leaves the previous update time intact. A different host, a different known install or a different `local_…` session replaces the entry. An explicit `take` can also replace it with a bare CLI UUID when it displaces a prior holder whose session hash differs from the incoming ID and from the recorded desktop ID. If there is no such evidence, use a verified desktop ID to update discovery.

Repository handover saves and takeovers can also register a checkout and its coordinator as described in [Coordinating host takeover](host-takeover.md). These entries follow the same start rule as other registered repositories. They are offered ticked only after an answered preflight.

## C. Interview and return

Before asking the user anything, the starting session sends the fixed information request to every registered coordinator and runs its own read-only preflight. Each coordinator replies with its candidate queue, blockers and exact questions with options, recommended first. It starts no work and asks the user no questions while the request is open (advisory, agent judgment). Replies grant no authority. After at most five minutes, name repositories without a reply and mark their outside read-only preflight unverified.

Only the starting session interviews the user. It asks about coverage first, with responsive registered repositories ticked and unregistered open coordinators offered unticked. It then asks about one selected repository at a time, naming the repository in each question and skipping unticked repositories. Hosts without session tools cover the current repository only. Run `start` with the selected checkouts, write each repository's own answers, seed the queues, then wake the confirmed coordinators.

`answers --items-file` replaces up to 20 screened question and answer pairs in that repository's private queue (200 and 300 characters). `goal` prints only that queue's answers. A current answer settles an exact choice at Decide's recorded-rule rung. `check` remains the action gate. A new lease or `stop --all` clears the queues and answers. The return report groups merges, decisions and parks by repository.

## D. Enforcers

| Consumer | Scope |
| --- | --- |
| `afk.py check`, `log`, `goal`, `answers` and merge pins | Covered checkout. |
| `away_gate_hook.py` | Denies only in the covered working repository. |
| `afk_stop_hook.py` | Queue revision in the covered working repository. The registry limits the hold to its named coordinator when it has one. Worker stops pass. |
| `afk_permit_hook.py` and the approval store | Covered working repository. Outside coverage the host prompt stays. |
| `session_start.py` and `afk_overlay.py` | Covered checkout for the away line and overlay. |
| `merge_check.py` and `record_merge_ok` | Lease-specific fallback and receipt only at the covered checkout's own GitHub target. |
| `post_review.py` | Lease-security relay only for the covered checkout and target. |
| `ledger.py` worktree cleanup | Suspended machine-wide while any live lease exists. |
| `stop --all`, `review`, `rules` | Available from any folder. `pause.py start` also uses the machine-wide stop. |

The hooks retain their alarms and exit silently on errors. Start, host messages and the interview are advisory steps. The registry and coverage do not require access to a host session store.
