# Host config

## Machine rules

Prose the reader ignores.

## Delegation mode

auto

## Routing

off

## Auto gate

on

## Agents on this machine

Coordinator: Claude Code

| Agent | Present | Version | Allowed models (confirmed by user) | Checked |
| --- | --- | --- | --- | --- |
| Claude Code | yes | 1.0 | any | 2026-12-01 |
| Codex | no | 0.1 | any | 2026-12-01 |

## Coordinators and reach

| Coordinator | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| Claude Code | yes | No (blocked) | no |

## Review posting

- claude: yes (checked 2026-12-01)
- codex: no (checked 2026-12-01)

## Reviews

- Rework limit: 3
- Fix-now cap: 7
- Same-family security fallback: yes (2026-12-01)
- Auto-merge: on (2026-12-01)

## Heavy jobs

- Load limit: 12.5
- Memory minimum GB: 8
- Memory window seconds: 900
- Swap-out limit MB per second: 0
- Wait cap minutes: 720
- Max job minutes: 1
- Heavy-job gate: on
- Heavy command: make test
- Load guard: on
- Load guard limit: 6
- Load guard minutes: 2

## Agent snapshot

- Snapshot: on

## Project progress

- Project progress: off

## Compaction stop

- Enabled: yes
- Limit bytes: 400000

## Setup features

- quota: declined
- autopilot: declined

## Instruction check

- Instruction check: on (2026-12-01)

## Heavy jobs

- Load limit: 12.5
- Memory minimum GB: 8
- Memory window seconds: 900
- Swap-out limit MB per second: 0
- Wait cap minutes: 720
- Max job minutes: 1
- Heavy-job gate: on
- Heavy command: make test
- Load guard: on
- Load guard limit: 6
- Load guard minutes: 2
