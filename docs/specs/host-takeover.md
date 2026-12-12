# Coordinating host takeover

Status: implemented; for 0.4.0 (owner decision 12/12/2026). Live host verification is pending.

## Owner decision (12/12/2026)

When a coordinating host runs out of quota, the user can open Claude Code, Codex or Antigravity in the repository and ask it to take over. The coordinator saves a handover after each milestone (an accepted run, a merge or a settled decision) and at the low-quota warning, while it can still write.

## Behavior

- A repository handover is discoverable across sessions, hosts and linked worktrees for seven days. Session reads keep their 24-hour limit. Repository state stores hashes of the repository identity and session ID, the host and timestamps. It uses the existing private handover storage, lock and atomic writes. Eviction favors the newest handover of every repository within the existing cap.
- The user-directed takeover checks the saved handover against git, pull requests and the open ledger, then records the new coordinator. The repository and ledger take precedence. A recovered host checks the holder before writing. It can save its own session handover without displacing the repository's latest state while another session holds it.
- The existing session-start hook can advise that another session coordinates this repository. The holder is an advisory record (agent judgment). The hook exits successfully and stays silent on errors.
- Ledger start warns when the coordinator family's cached quota has a pool at or below 10% or a live rate-limit marker. Ledger start still proceeds. The check uses cached data only.
- Delegated runs can survive the handover. The new coordinator checks their artifacts before dispatching again and routes using its own family. Completion notices go to the old session.

## Acceptance criteria

1. A second session on another host finds the latest handover without the first session ID, takes over and sees `mine`. The first sees `other`, and a late save cannot replace the new host's latest state.
2. A linked worktree and its main checkout use the same repository record. Private storage with unsafe permissions fails closed, and session-only handovers retain their existing behavior.
3. The hook prints one advisory for a different holder and keeps the existing worker output. Worker sessions cannot write handovers or record a takeover.
4. Ledger start prints one handover command on stderr at the cached quota threshold or a live limit marker. A missing cache produces no warning and no probe.
5. The handoff skill explains how to check the evidence, confirm an active predecessor is stopped, take over and resume the first unfinished step.

## Out of scope

Automatic switching, background jobs, locks on branch writes, access grants, approval transfer, away leases and the away lease coordinator registry.
