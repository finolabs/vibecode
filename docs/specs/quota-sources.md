# Quota sources: readings close to real time

Status: draft; spec only (no code); owner decision 15/12/2026: draft the rule text for approval; for 0.4.1; every host fact below is unverified until its check runs.

## Why

The coordinator routes on quota readings that are up to 15 minutes old, and each reading runs a program. Two hosts already hand out the same numbers for free: Claude Code gives `rate_limits` to the status line command, and Codex writes `rate_limits` into its session files. 0.4.0 keeps only the fix for a Claude usage reply with no session line. This spec adds the two passive sources, a shorter probe floor when quota is low, an honest display after a failed read, and a rule for readings that belong to another account than the one a run spends.

## Decisions proposed

1. **Three sources.** Per install (family and the user's label): the `/usage` probe of today (`probe`), the Claude Code status line input (`statusline`), and Codex session files (`session`). Each group (such as `session`, `week-all`, `week-model` or `codex`, by window) is taken from the newest valid reading that holds it. A group missing from a newer reading keeps its older value while that stays fresh. Each group carries its own `measured` and `source`.
2. **Valid.** A reading is valid only when every field passes the checks in part A, `measured` is not in the future, and every reset passes today's bound (after `measured`, at most `measured` + window + 15 minutes). Otherwise the source yields no reading. A partly valid input yields nothing, never a partial group.
3. **Fresh.** Unchanged from 19/11/2026: a group is fresh until its reset, within that bound. A passed reset makes it unverified.
4. **Probe floor.** `read` runs the probe only when the install's newest valid reading of any source is older than the floor: 5 minutes when any fresh group of the install has under 20% left, else 15 minutes. A lower `--max-age-minutes` is raised to the floor. Failure, shape and `no-limits` backoffs stay as today.
5. **A failed read.** After a failed or backed-off read, status prints each cached group as `<name> <window>: unknown (last <n>% at <HH:MM>)`. Routing treats the install as unverified: not out, not ok, and it excludes nothing. Today's `reset passed` form stays for an expired group.
6. **Account.** A reading belongs to an install, never to an account; the plugin stores no account identity, email, plan name or hash of one. Part C says when a run may spend a reading.
7. **Failure rule.** Any failed check, doubt about a shape, a lock that cannot be taken or a write that fails means no reading from that source. The plugin never stores a value it did not read whole.
8. **Evidence.** Only `probe` readings count as evidence for the same-family security fallback. A delegated run can write its family's session folder under the shared sandbox, so `session` readings are routing hints only; `statusline` readings follow the same rule for simplicity.

## A. What each source reads

### A1. Claude Code status line (`statusline`)

- Where: inside the existing recorder, `context_snapshot.py record`, on the same stdin JSON (64 KiB cap, read once). No new process, file read or network call.
- When: only while the quota probe is on in the canonical machine settings and the status line command carries `--quota-label <label>` for a label the `quota_probe` area records. Setup writes that argument into the status line command of each listed config folder; the manual recipe shows it.
- Fields: `rate_limits.five_hour.used_percentage`, `rate_limits.five_hour.resets_at`, `rate_limits.seven_day.used_percentage`, `rate_limits.seven_day.resets_at`. Nothing else under `rate_limits`. Each window may be absent on its own; an absent window gives no group. A percentage is a number from 0 to 100; `resets_at` is an integer of epoch seconds (unverified, U1); any other type is a shape failure for the whole input.
- Mapping: `five_hour` to group `session`, window `5h`; `seven_day` to `week-all`, window `weekly`. `measured` is the recorder's own clock.
- Writes: at most once per 60 seconds per label, and sooner only when a percentage or reset changed.
- Never read: `session_id` beyond today's hash, the transcript, the working folder, the model name, cost fields, any other key.

### A2. Codex session files (`session`)

- Where: in `quota_probe.py read` and `status`, before deciding to run the probe. No hook reads them for quota.
- Folder: `<home>/sessions` for each Codex home the `quota_probe` area records, and `~/.codex/sessions` for the default install. The folder and each date folder must be owned by the user, not symlinks, not group- or world-writable.
- Files: only the date folders of today and yesterday (layout `YYYY/MM/DD`, unverified, U5); at most the 3 newest `rollout-*.jsonl` files modified in the last 5 hours; each a regular file, not a symlink, owned by the user, one link, resolved inside the folder. Open no-follow, read at most the last 256 KiB, as the compaction nudge does.
- Fields: from the latest line whose `payload.type` is `token_count` and whose `payload.rate_limits` is an object: `primary` and `secondary`, each with `used_percent`, `window_minutes` and `resets_at` (unverified, U4), plus the line's top-level `timestamp` as `measured`. The window mapping is today's Codex parser (300 to `5h`, 10080 to `weekly`, else `unknown`). Nothing else is kept: no `info`, message, path or id.
- Never read: any other line's content, `config.toml`, `auth.json`, history or log files.

### A3. The probe (`probe`)

Unchanged: same commands, checks and limits. It now runs only past the floor of decision 4.

### A4. What is stored

`state/quota/quota.json` keeps today's fields and moves `measured` and `source` onto each group; `source` is one of `probe`, `statusline`, `session`. `backoff.json` gains one error class, `mismatch` (part C). No raw input, account, path, plan, credit or token field is stored. Files stay 0600 in a 0700 folder, locked, written atomically with no-follow and owner checks.

## B. Hosts

| Host | Sources | No source when |
| --- | --- | --- |
| Claude Code | `statusline`, `probe` | no status line configured; `claude -p` and the desktop app if they run no status line (U2); before the first answer of a session (U3) |
| Codex | `session`, `probe` | `codex exec --ephemeral` runs (no file, U6); a session older than 5 hours |
| Antigravity | `probe` only | no known passive source (U7) |

## C. Account and plan mismatch

- A run spends a reading only when `delegate_env.py` starts it with the same install (the same config folder or Codex home) and none of these variable names is present in its environment: `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `OPENAI_API_KEY`, `CODEX_API_KEY` (names only, presence checked, values never read). Otherwise the run's quota is `unknown`, and routing says so.
- Login drift: when two fresh readings of one install from different sources hold the same group with resets more than 10 minutes apart, neither is used for routing (the install is unverified, which excludes nothing) and the install records error class `mismatch`. A user who switched account in one folder shows up this way. The next valid `probe` reading clears it.
- A `no-limits` probe result (API billing) makes `statusline` and `session` readings of that install unverified until the next probe, because they may describe a plan the run does not spend.

## D. Unverified host facts

| # | Fact | Cheapest check |
| --- | --- | --- |
| U1 | Status line `rate_limits` field names, units (percent 0 to 100, `resets_at` in epoch seconds) and presence only on subscription plans | Read the Claude Code status line documentation; then one session with a status line that writes only key names and value types to a private file |
| U2 | Whether the status line runs in the desktop app and in `claude -p` | A status line command that touches a private marker file; one desktop session and one `claude -p` call |
| U3 | Whether `rate_limits` is absent or null before the first answer | The same marker command, printing only key presence on the first render |
| U4 | Codex `token_count` `rate_limits` shape on the installed version (`used_percent`, `window_minutes`, `resets_at` against `resets_in_seconds`) | Print the key names, never values, of the newest `token_count` line of one local session file |
| U5 | Session folder layout and whether date folders use local time or UTC | List one week of folder names under a test home |
| U6 | `codex exec --ephemeral` writes no session file | One ephemeral run in a test home, then list the folder |
| U7 | Antigravity exposes quota in its status line input or local files | Print key names of one Antigravity status line payload |
| U8 | Status line values follow the config folder's login, not another session's | Two installs with two accounts; compare each reset with that install's `/usage` |

## E. Open decisions

1. Per group or per install for "newest wins"? Recommend per group (decision 1), so a status line without `week-model` does not hide the probe's model pool.
2. Do feeds need their own consent key? Recommend no: they run under the quota probe opt-in, and setup's preview names them; `FNL_QUOTA_FEEDS=off` stops both.
3. May `session` and `statusline` readings ever count as fallback evidence? Recommend never (decision 8).
4. Mismatch tolerance of 10 minutes? Recommend 10, then tighten after U8.
5. Ship if U2 shows no status line in `claude -p`? Recommend yes: the coordinator's own session feeds it, and the probe covers the rest.

## F. Units for the code (after the rule merges)

| Unit | Files | Test modules |
| --- | --- | --- |
| 1. Per-group `measured` and `source`, `unknown` display, floor 5 or 15 | `quota_probe.py` and its copies, `route_pick.py` copies | `tests.test_quota_probe`, `tests.test_quota_on_demand` |
| 2. Status line feed and `--quota-label` | `context_snapshot.py`, `statusline_setup.py` | `tests.test_context_snapshot`, `tests.test_statusline_setup` |
| 3. Codex session feed | `quota_probe.py` | `tests.test_quota_probe` |
| 4. Run spending and `mismatch` | `delegate_env.py`, `quota_probe.py` | `tests.test_quota_on_demand`, `tests.test_route_pick` |
| 5. Fallback evidence takes `probe` only | `merge_check.py` | `tests.test_merge_check_fallback` |
| 6. The docs that the Versions section of `CLAUDE.md` lists | README, help, `check.md`, `PRIVACY.md` | `tests.test_spec_status` |

## G. Draft rule text (draft, not yet approved)

### G1. `CLAUDE.md`, quota probe exception

Replace the opening line of the exception with:

> - Scoped exception to the network rule above (owner decision, 05/11/2026; this text governs, and `docs/specs/release-0.1.8.md` package 13 and `docs/specs/quota-sources.md` may only narrow it): the opt-in quota probe and its two passive feeds. The data root below is the plugin's data folder, `~/.finolabs/vibecode/` by default.

Replace the first sentence of "Cadence" (up to "or when the user runs that command;") with:

> - Cadence (owner decisions, 07/11/2026 and 15/12/2026; design in `docs/specs/quota-on-demand.md` and `docs/specs/quota-sources.md`): no timer, and no hook starts a reading. A reading starts only when the coordinator is about to route a delegation and a candidate install's newest valid reading of any source is older than the floor, by running the plugin's `quota_probe.py read` command for that family, or when the user runs that command. The floor is 5 minutes when a fresh group of that install has under 20% left, else 15 minutes; a lower `--max-age-minutes` is raised to the floor, and a successful reading is not repeated within the floor.

In the rest of "Cadence", replace "at most one new reading per family per 15 minutes," with "at most one new reading per install per floor,", and keep every other clause.

Insert after "Hook":

> - Feeds (owner decision, 15/12/2026; design in `docs/specs/quota-sources.md`): while the probe is on and `FNL_QUOTA_FEEDS` is not `off`, two passive sources may supply readings, and each starts no process and sends nothing. (1) The status line recorder, run with `--quota-label` for a recorded label, keeps from its stdin (at most 64 KiB) only `used_percentage` and `resets_at` of `rate_limits.five_hour` and `rate_limits.seven_day`, and writes at most once per 60 seconds per label unless a value changed. (2) `quota_probe.py read` and `status` open, under each recorded Codex home and the default one, only the `sessions` date folders of today and yesterday, at most the 3 newest `rollout-*.jsonl` files modified in the last 5 hours, each a regular file owned by the user with one link, not a symlink, inside a folder owned by the user that is not group- or world-writable; they read at most the last 256 KiB and keep only `used_percent`, `window_minutes` and `resets_at` of `primary` and `secondary` in the latest `token_count` line's `rate_limits`, and that line's `timestamp`. Each group takes the newest valid reading; an input that fails any check yields no reading, never a partial one. A feed reading is a routing hint only: it never counts as evidence for the same-family security fallback. A run spends a reading only when `delegate_env.py` starts it with the same install and none of the variable names `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `OPENAI_API_KEY` or `CODEX_API_KEY` is present (presence only, values never read); otherwise its quota is unknown.

Replace "Data" with:

> - Data: the cache, the single in-flight marker, the rate-limit markers and the backoff times live in the data root's private state folder, never in a location a repository can redirect; the plugin stores only group names, windows, remaining fractions, reset times, each group's source (`probe`, `statusline` or `session`) and time of reading, the next allowed attempt and error class (including `mismatch`), the family and time of a rate-limit marker, and the user's own labels. It never stores an account identity, plan name or a hash of either.

In "Network", replace "`FNL_QUOTA_PROBE=off` stops the probe." with "`FNL_QUOTA_PROBE=off` stops the probe and both feeds; `FNL_QUOTA_FEEDS=off` stops the feeds only."

In "Same-family security fallback" (section Reviews), replace "has a successful reading measured within the last 15 minutes" with "has a successful probe reading (never a feed reading) measured within the last 15 minutes".

### G2. `PRIVACY.md`, section "Quota probe"

Replace the third paragraph's first sentence with:

> `<data root>/state/quota/quota.json` stores, per agent and user-chosen label, only groups with `name`, `window`, `remaining_fraction`, `reset_time`, `measured` and `source` (`probe`, `statusline` or `session`). It contains no account, identity, email, path, plan, credit or token fields, and no hash of an account.

Add this paragraph after the third:

> Two passive feeds may also supply readings while the probe is on; `FNL_QUOTA_FEEDS=off` stops them. The Claude Code status line recorder, when its command names a recorded label, keeps only the used percentage and reset time of the five-hour and seven-day windows from the status line input it already reads. On Codex, `quota_probe.py` reads only the newest three session files of the last 5 hours under each recorded Codex home, at most their last 256 KiB, and keeps only the used percent, window length and reset time of the latest rate-limit entry and its time. Neither starts a process or sends anything. A reading names its install, never an account: when two sources of one install disagree on a reset by more than 10 minutes, the install is marked `mismatch` and its readings are not used for routing until the next probe reading. Feed readings never count as evidence for a same-family security review. After a failed reading, status shows the last value as unknown with its time.

In section "Context reading", append: "With the quota feed on, the recorder also keeps the four quota fields described under Quota probe."

### G3. Changes against today's text

- The probe floor becomes 5 minutes under 20% left, 15 otherwise (was 15 always), per install (was per family).
- Two passive feeds join the probe, under its opt-in, with their own off switch.
- `measured` and `source` move to each group; `mismatch` is a new error class.
- Feed readings are routing hints only; fallback evidence stays probe-only.
- A run that carries a credential override variable name spends no cached reading.
- No new command, network call or hook.
