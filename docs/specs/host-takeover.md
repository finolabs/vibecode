# Coordinating host takeover

Status: implemented; for 0.4.0 with save-all requests, survey and selective takeover (owner decision 12/12/2026). Live host verification is pending.

## Owner decision (12/12/2026)

When a coordinating host runs out of quota, the user can open Claude Code, Codex or Antigravity in the repository and ask it to take over. The coordinator saves a handover after each milestone (an accepted run, a merge or a settled decision) and at the low-quota warning, while it can still write. The user can also ask every coordinator to save in one turn, or survey every known repository from a fresh host and pick which to take over.

## Behavior

- A repository handover is discoverable across sessions, hosts and linked worktrees for seven days. Session reads keep their 24-hour limit. Repository state stores hashes of the repository identity and session ID, the host and timestamps. It uses the existing private handover storage, lock and atomic writes. Eviction favors the newest handover of every repository within the existing cap.
- The user-directed takeover checks the saved handover against git, pull requests and the open ledger, then records the new coordinator. The repository and ledger take precedence. A recovered host checks the holder before writing. It can save its own session handover without displacing the repository's latest state while another session holds it.
- The existing session-start hook can advise that another session coordinates this repository. The holder is an advisory record (agent judgment). The hook exits successfully and stays silent on errors.
- Ledger start warns when the coordinator family's cached quota has a pool below its quota threshold or a live rate-limit marker. Ledger start still proceeds. The check uses cached data only.
- Delegated runs can survive the handover. The new coordinator checks their artifacts before dispatching again and routes using its own family. Completion notices go to the old session.
- Afk and handoff use the single private [repository registry](afk-repositories.md#b-registry). A repository `write --repo` or `take` records the main checkout and coordinator when the registry can be safely updated. A registry refusal leaves the save or takeover intact. A displaced session's session-only save leaves discovery unchanged. Registration supplies no away coverage. The registry records the host, install label (or null), discovery session ID and update time. On Claude Code desktop the registry can use the messageable ID while the holder and handover use the original ID. The same ID passed to `take` must be passed to `holder` and subsequent saves. The [registry rules](afk-repositories.md#b-registry) explain when a bare CLI UUID preserves the last desktop entry.

### Save all coordinators

The user's own `/handoff all` makes one fixed information and save request per reachable coordinator, using the registry and open sessions verified through the host's tools. Send every request first, then save the sending session's own handover. Each coordinator finishes or stops at a safe point, starts no new dispatch, pull request, merge or review, and names running delegates in the handover. It saves the repository handover before using `tidy` to write back decisions and lessons. Its reply gives saved or not, open runs and next action in one line. A request grants no approval or permission. The test pause marker is left alone.

At five minutes the sender reports one line per repository with a script-verified save time, absence of a verified reply, or an unreachable recipient and the paste request. The recipient resumes on a direct user instruction. If the user lifts the stop through the sender, the second fixed message requires the recipient's holder check to return `mine`. Every message consumes a turn. Milestone saves protect the work if quota runs out before the broadcast.

### Survey and take over

`/handoff takeover all` starts with a read-only survey from any folder. `handover_state.py survey [--json]` reads only local evidence for registered checkouts. It shows the last registered coordinator’s host and install, the holder host and hashed session, handover timestamp and age, later local commits and ledger records, open dispatch IDs, and dirty or unpushed worktree counts. It prints no handover text, task labels or linked worktree paths. Git has a five-second budget per repository and bounds on worktrees, output and commit counts. It uses local refs, commit timestamps and no hooks or network. Dirtiness is unknown where a clean filter is configured, and submodule dirtiness is outside the survey. Worktree inspection checks up to 64 worktrees for dirty and unpushed state, counting further worktrees as unknown while preserving their identity for open runs, and an unreadable worktree list marks open runs and later ledger records unknown. Invalid or capped evidence is unknown. An unreadable repository leaves the other rows available.

The replacement adds verified unregistered coordinators from the host's session list and checks pull request activity with authorized `gh` reads. It ranks rows by loss or blockers and waits for the user's selection. One session per repository is recommended for multiple selections (advisory). Only selected repositories use the existing takeover procedure. When a handover is missing or older than later activity, the new coordinator reconstructs and saves it before work from Git, pull requests, ledger, final run reports and local notes. Every inferred line is marked. Unrecorded decisions and approvals remain questions for the user. The old transcript store is outside the evidence. The takeover is temporary and the old host follows the same checks when the user hands it back.

## Acceptance criteria

1. A second session on another host finds the latest handover without the first session ID, takes over and sees `mine`. The first sees `other`, and a late save cannot replace the new host's latest state.
2. A linked worktree and its main checkout use the same repository record. Private storage with unsafe permissions fails closed, and session-only handovers retain their existing behavior.
3. The hook prints one advisory for a different holder and keeps the existing worker output. Worker sessions cannot write handovers or record a takeover.
4. Ledger start prints one handover command on stderr at the cached quota threshold or a live limit marker. A missing cache produces no warning and no probe.
5. The handoff skill explains how to check the evidence, confirm an active predecessor is stopped, take over and resume the first unfinished step.
6. Save all sends once per reachable coordinator before the sender saves. Recipients save before writeback, stop new work and leave delegates running. The five-minute report uses script evidence, offers paste text for unreachable hosts and defines holder-checked resume.
7. A survey distinguishes fresh, old and missing saves, records a different holder, flags open runs and dirty or unpushed worktrees, isolates broken or capped repositories and keeps handover text private. Worker mode refuses the survey. A registry failure does not block saves or takeovers, and automatic registration grants no lease.
8. A fresh host surveys before the user selects repositories. It saves a missing or stale handover with marked inferences and questions before starting work, and describes how the previous host takes back coordination.

## Out of scope

Automatic switching, new hooks, background jobs, locks on branch writes, network calls by the scripts, transcript reads, access grants, approval transfer and changes to away lease coverage.
