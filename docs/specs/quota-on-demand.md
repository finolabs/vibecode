# Quota reading on demand, with a rate-limit marker (release 0.2.0)

Status: implemented; release 0.2.0 on-demand reads and rate-limit markers have local fixture tests; live StopFailure payload and provider readings remain unverified.

For Codex, a reading can come from the install's own session files before the program runs, since 0.4.4: see [Codex quota from its own session files](quota-sources.md).

## Why

The quota probe of release 0.1.8 (`release-0.1.8.md` package 13) reads each agent's usage limits through a detached
worker that the session-start and `PostToolUse` hooks start when a cache is older than 4 hours. The owner rejected
that timer on 2026-11-07: a periodic background run is not wanted, and what the coordinator needs is a fresh answer
at the moment it decides whom to delegate to. Checking the documentation of Claude Code the same day showed that
hooks do not receive a quota snapshot; the status line input carries `rate_limits`, and the
`StopFailure` hook event reports `error: rate_limit` without a reset time. A fixed Homebrew prefix also blocked the
Codex probe: `/opt/homebrew` is a git work tree, and the executable check refuses any executable inside one.

Claude Code [official hooks docs](https://code.claude.com/docs/en/hooks.md), researched 07/11/2026, verify the StopFailure stdin contract: common `session_id`, `transcript_path`, `cwd`, always-present `error`, optional `error_details` and `last_assistant_message`. The rate-limit value is exactly `rate_limit`; other documented values include `overloaded`, `authentication_failed`, `billing_error`, `server_error`, `max_output_tokens` and `unknown`. StopFailure receives no token counts and ignores hook output and exit code. This verifies the vendor contract only; no live event or plugin delivery was verified by this research.

## Decisions settled (owner, 2026-11-07)

- Hook-started periodic reading is removed. A reading happens on demand, right before a routing or delegation
  decision, when the cached reading of a candidate family is older than 15 minutes.
- A `StopFailure` marker records that Claude Code hit a rate limit, as a reactive signal.
- The executable check gets one narrow exception for the Homebrew prefix `/opt/homebrew`.
- The status line route (writing `rate_limits` to a file) is not built. It stays a later option.

## A. On-demand reading

On due Antigravity quota probes, `agy models` uses the same runner when its list needs refreshing and caches only offered model IDs and their measurement time beside the quota reading for reuse for up to 30 minutes.

- New command `quota_probe.py read --family <agy|claude|codex> [--max-age-minutes N]`, in every copy of the script. `N` is raised to 15 when lower; no caller can read more often than once per 15 minutes per family. A success writes `retry_after` 15 minutes ahead (the 4-hour `FRESH` constant goes); the 30-minute failure and 7-day prompt backoffs stay; unexpected shapes use the reset-based retry below.
  It reads the canonical host config (`Quota probe: on`, `FNL_QUOTA_PROBE=off`, the same checks as today), the cache,
  and the backoff times; if the family's reading is newer than the maximum age, a failed run is still inside its 30
  minutes, or an unexpected shape is still before its reset-based retry, it prints the cached state and runs nothing. Otherwise it
  runs the family's one command exactly as the 0.1.8 worker did (fixed argv, no shell, allowlisted environment,
  neutral empty working folder, 30-second limit with the process group killed, 64 KiB cap) and writes the cache.
  It waits for its own run, starts no detached worker and prints one line per install: family (and the user's label), state
  (`fresh`, `read`, `backoff`, `off`, `busy`, `unverified`) and age, and, when a reading in this call failed,
  `; reason <word>`: a fixed word from the script (the failed shape check, such as `line`, `missing line`, `zone`, `result` or
  `parse`, or `prompt`, `timeout`, `output-limit`, `execution`), printed only and never stored; never provider text. `agy` and `codex` each read usage once. `claude` reads each listed install sequentially, up to four, and may renew and read again as described below. Each call has its own 30-second limit.
- At most one reading runs at a time. A single in-flight marker holds a per-run random token and its start time, plus the family for a Claude reading. The stale bound is 150 seconds for other readers and 390 seconds for Claude, which can run three commands per install. A marker at or beyond its bound is stale and replaced. A second command finding a live marker prints `busy` and reads the cache.
- The child `claude -p` run keeps `FNL_METRICS=off` and runs with the update check off (`FNL_UPDATE_CHECK=off` in its allowlisted environment), because the nonce that quieted its hooks is gone; the other hooks only read local files. The setup consent sentence about the usual configuration running stays.
- Reading is still opt-in and never turns on from the environment. The setup text changes (no 4-hour background step):
  "When the coordinator is about to delegate, and a reading is older than 15 minutes, it runs each agent's own
  read-only usage command (`agy`, `claude`, `codex`) once; those programs contact their providers with your own
  accounts, and the plugin sends nothing about you."
- The session-start and `PostToolUse` hooks stop starting workers: they keep reading the cache only. The worker
  code, its nonce guard (`FNL_QUOTA_WORKER`, imported today by `session_start.py`, `metrics_hook.py`, `update_check.py`, `auto_gate_hook.py` and `precompact.py`) and its tests are removed, each importer updated; the guard test that no hook starts a
  worker is kept and strengthened (no hook starts any process).
- Owner decision, 19/12/2026. With the probe on, `route_pick.py pick` and `ledger.py start` read quota in process for each candidate family and the dispatched family, respectively, when its cached reading is older than 30 minutes or missing. An install still without a successful reading of at most 30 minutes is dropped from the pick and refused at start. An install with no plan limits and a run covered by the owner's quota exception pass the freshness check. Off or unresolved settings disable this check and these reads.
- Owner decision, 27/12/2026. With the probe on, review routing also drops an install without a fresh reading as `quota unread` and takes the next eligible reviewer. When unread quota leaves no reviewer available, the router says so and exits 2. Unread quota supplies no evidence of depletion for same-family fallback, a higher-model review or a pull request owner exception. With the probe off, review routing keeps its existing behavior.

### Claude login renewal (owner decision, 27/12/2026)

When a Claude install's usage reply has an unexpected shape, the probe may run the same install's `claude -p` once with the fixed prompt of the self-test, on the family's fast model, with no tools and no session kept, so that the program can renew its own login, and then read the usage once more. It does this at most once per install in 30 minutes. If the second reply still cannot be read, the wait stays as it is. The call costs one short model turn.

The probe records the attempt time in that install's backoff under its state lock before launching the renewal. Each command uses the same executable checks, closed environment, neutral folder and 30-second limit as the first usage read. A successful second read replaces the shape-error wait with the normal success cadence. A successful sandbox self-test or wrapped-run renewal can end only that Claude install's shape-error wait so the next quota read can run immediately. The renewal cadence still applies.

## B. The rate-limit marker

- One new hook entry in the Claude plugin manifest (not Codex, not Antigravity) for the `StopFailure` event, running a small script. It reads the event input (capped at 64 KiB, JSON) and writes only when `error` equals the exact string `rate_limit`. It reads the canonical `host.md` (no-follow, owned by the user) to check `Quota probe: on` and `FNL_QUOTA_PROBE`, and `state/quota/limits.json` (private folder, mode 0600, no-follow, owner-checked) under an exclusive lock, then replaces it atomically with `{claude: <UTC time>}`. It runs no process and sends nothing. It exits 0 on every path; fails closed means no write. The payload shape is pinned by a test fixture and supported by vendor docs (07/11/2026), but remains unverified against a live event; a real one is captured before release.
- The marker is advisory. A repository can influence the error (for example through a project `ANTHROPIC_BASE_URL`), and the marker is per family, so one limited install marks all Claude installs. Therefore a newer successful `read` of the family overrides the marker, it excludes the family only from routing offers, and the user's statement wins.
- Expiry, single rule: out of quota until the family's cached reset time when that lies in the future and within five hours after the marker; otherwise one hour after the marker; never longer than five hours. A test pins both cases and the override.
- Codex and Antigravity get no marker (no documented equivalent was found); their on-demand reading is the signal.
- Adding a hook entry to the Claude manifest makes Claude Code ask the user to trust the changed hooks. Codex and Antigravity get no new hook entry, but Codex hook trust also covers the plugin bundle's file contents: changed bundled scripts can require renewed trust even with unchanged hook declarations (vendor documentation and source researched 07/11/2026, recorded in README's hook-trust guidance). This is called out in the release notes and the PR.

## C. The Homebrew exception to the executable check

The quota probe finds each agent by its command name on PATH at each run. It checks the executable and refuses programs inside a git work tree. The narrow exception, now in [Quota probe](../rules/exceptions.md#quota-probe): the walk from the file up to the root may meet a `.git` only at exactly `/opt/homebrew`; a `.git` at any other level (a tap under `Library/Taps`, a clone) still refuses. The resolved target and any interpreter (for example `node`) must lie inside `/opt/homebrew`, with no symlink leaving it. Every component from the prefix to the file is owned by the user and not world-writable; a component may be group-writable only when its group is `admin` (the stock Homebrew layout is `drwxrwxr-x user admin`, and members of `admin` already hold `sudo`). All other checks stay (owner, no temporary or downloads folder, interpreter rules). The Intel prefix needs no exception (its repository is `/usr/local/Homebrew`, not an ancestor of `bin` or `Cellar`; its modes are unverified).

## D. Not in scope

The status line route; a marker for Codex or Antigravity; reading quota from provider APIs; a reading on session
start; any new network call by the plugin; changing which commands are run.

## Acceptance

- `read` runs nothing with probe off, with `FNL_QUOTA_PROBE=off`, with a fresh reading, inside a backoff, or with a
  live in-flight marker; it runs exactly one command per due install otherwise (one for `agy` or `codex`, up to four sequential commands for `claude`), kills the process group on timeout, and
  never starts a detached process (a fake executable that forks is reaped or reported); output is one line per install without
  provider text; fixtures with fake `agy`, `claude`, `codex` as in 0.1.8.
- Hooks start no process and make no reading (the guard test iterates the hook commands of every manifest); the worker
  code and nonce are gone, and a test shows a child `claude` run triggers no update-check request.
- `read` raises `--max-age-minutes 0` to 15, and a success is not repeated within 15 minutes.
- The `StopFailure` hook writes the marker only for `error: rate_limit` and only with the probe on, writes
  family and time only, exits 0 on bad input, a missing folder, a symlinked state folder or a failed write, and does
  nothing for any other error value; a planted `FNL_STATE_DIR`, `HOME` or `XDG_STATE_HOME` redirects nothing.
- Routing: a test pins the 15-minute age, that a marker excludes its family until the reset time or one hour (never
  more than five), that an older cache is `unverified`, and that the user's statement wins.
- Homebrew: tests for the stock layout (group `admin`, group-writable, allowed), a group-writable component of another group, a world-writable component, a symlink leaving the prefix, a tap or nested repository under the prefix, an interpreter outside the prefix, and an executable in another repository (all refused).
- Every consumer of the 4-hour cadence or the hook-started worker is updated: `tests/test_quota_probe.py` (the cadence sentence and nonce tests), `tests/test_session_start.py`, `tests/test_metrics_hook.py`, README, `setup` `SKILL.md`, `check.md` and `host-template.md`, the `FRESH` constant in the script copies (CI compares them), `dashboard-freshness.md`, `autopilot.md`, and `PRIVACY.md` (which keeps the line about the family and time of a rate-limit marker).
- `PRIVACY.md`, `delegate` text and references, `setup` Check/preview text, `docs/specs/release-0.1.8.md`
  (a note that its cadence and its "no new hook entry" premise are superseded here) and `CHANGELOG.md` updated; the rule [Quota probe](../rules/exceptions.md#quota-probe) is this spec's source
  and was merged first.
- The implementation pull request gets its own security review.

## Open decisions

None blocking. Later: a status-line feed for Claude (documented `rate_limits` fields, account-or-session scope
unverified); whether Codex hooks expose a rate-limit event.

## Routing thresholds, 18/12/2026

Implementation and review routing drop an install when a pool the run spends has less quota left than its threshold. The threshold is the install's weekly floor for a weekly window when set, or `quota_probe.reserve` in the canonical machine settings. Both settings accept whole percents from 5 to 95. Setup records 5% by default. The owner's exception covers one named install and refuses 0%. Same-family security fallback still uses the raw fraction below 10% as live evidence, independent of weekly floors.

## Recorded quota outcomes, 15/12/2026

Routing also uses [recorded quota outcomes](quota-outcome.md). The existing cache can supply a reset even when the probe is in backoff or another group has already reset. A recorded outcome supplies no proof to the merge check.

## Owner decisions, 19/11/2026

1. A cached install reading is fresh until its earliest group `reset_time`, provided `measured` is not in the future and each reset is at most `measured` + its window (5 hours for `5h`, 7 days for `weekly` or `unknown`) + 15 minutes; parsers reject a later reset as `ShapeError`. At or after that reset it is unverified and excludes nothing from routing; a reading with no future reset is unverified. This replaces the fixed 8-hour freshness rule everywhere, including routing, same-family fallback evidence, session startup and the dashboard.
2. After an unexpected reply shape (`unverified`), retry at the earliest reset still in the future among that install's last cached groups, no sooner than 30 minutes and no later than 5 hours after failure. Without a cached reading or a future reset, retry after 5 hours. This replaces the 24-hour shape backoff. The 15-minute minimum between successful readings, 30-minute failed-run retry, 7-day prompt retry and rate-limit marker rules stay unchanged.
3. A Claude reply with `type: result`, `subtype: success`, `is_error: false`, zero turns and zero cost, and no line starting `Current `, is a failed reading when it names a subscription ("your subscription") or when that install's cached weekly window is still open: the cached reading stays and the retry comes after 30 minutes, with no model call (owner decision, 30/12/2026). Otherwise it means API billing without plan limits. Record error class `no-limits` and print `Quota claude/<label>: no plan limits (no reading)`. It never excludes an install from routing. The install is read again on demand once the reply is 24 hours old, and a busy or failed re-read keeps the record, whatever its age, until a reply says otherwise, so routing never loses the install. The stored `retry_after` stays 7 days after the reply, as older releases expect, which read the record as expired after that time; a failed re-read moves it so that the next try comes after that failure's own wait, at most 5 hours: the reply time read back from the record then stays older than any live rate-limit marker. Any `Current ` lines that fail parsing remain `unverified`. No new command, network call or stored field is added. A Claude reply with weekly lines and no session line (Claude Code 2.1.346) is read and stores the weekly groups only, because the 5-hour window is then not reported; two session lines, or a weekly line missing or repeated, are still refused.
4. Status prints expired pools as `<name> <window>: reset passed at <time>` in place of the old percentage. Status consumers skip this form and treat the whole install as unverified; live pools keep the existing percentage format.

### Implementation and proof plan

- Update the canonical probe and its byte-identical copies, then routing and its copies, session startup, merge fallback evidence, dashboard refresh and page stale flags.
- Update current rule surfaces, privacy and release records; preserve historical `release-0.1.8.md` and unrelated time windows.
- Prove reset-based freshness, bounded retries, no-limits and expired status output with synthetic fixtures, starting from failing tests. Run every module selected by `scripts/select_tests.py --base origin/main` (at most two per command), plus reference checks; do not run real probes.
