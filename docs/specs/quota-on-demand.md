# Quota read live for every decision

Status: implemented; live reading for every decision (owner decision, 30/12/2026) has local fixture tests; real provider readings and a renewal of a real expired login remain unverified.

[Quota probe](../rules/exceptions.md#quota-probe) governs. This page explains the design.

## Why

Until 30/12/2026 the probe kept each reading and reused it by age, with waits after a success and after a failure, a rate-limit marker written by a `StopFailure` hook, a guess from runs that had ended on quota, and Codex's session files as a second source. On that day the stored state was wrong in four ways:

- One unusual reply recorded an install with 83% left as having no plan limits, and nothing asked again for 24 hours.
- The same install was dropped as out of quota until a guessed time, four hours after its window had reopened.
- Another install's window had reopened, but the 15-minute rule refused a new reading.
- Session start printed stored percentages, and agents repeated them as facts.

A live read takes one to eight seconds per install and no model turn, so the stored state saved little and cost correctness. Four earlier fixes had shortened or special-cased it. The mechanism is gone.

## How a command reads quota

1. The command works out which installs it considers, then asks their programs side by side (`quota_probe.read_installs`). It waits for the slowest one, not for the sum.
2. The replies live in the memory of that process. A review route and a pick in one process share them. The next command asks again.
   A reset can pass while a slower install still answers. So when the last reply of the set has arrived, `read_installs` takes one instant and judges every reply at it. A reply whose reset has passed by then becomes a failed reading (`reset passed`) on its own, which neither offers an install nor shows a family out; another label of the same install keeps its usable reply. Routing, `ledger.py start`, review routing and the merge check all use that verdict and read no clock again, so a reset that passes between two of their checks changes nothing.
3. A failed try is repeated once at once. After a second failure the install has no reading: routing prints `drop <install>: quota unread (<reason>)`, `ledger.py start` refuses it, and the next command asks again without a wait. The reason is a fixed word of the script, such as `timeout`, `execution`, `prompt` or the failed shape check, never provider text.
4. Two sessions can read at the same time. Nothing marks a reading as in progress.

Commands that read: `quota_probe.py read` and `status`, `route_pick.py`, `review_route.py`, `decision_matrix.py resolve`, `ledger.py start` and `finish`, `record.py keep` and `exception`, `merge_check.py --fallback-family`, `/setup doctor`, the agent scan and `matrix_setup.py discover`. Session start and hooks read nothing and show no quota number. A delegated run is refused `read` and `status`.

`quota_probe.py read --family <agy|claude|codex>` reads one family and `status` reads every recorded install. `--max-age-minutes` is accepted and ignored for one release, so older instructions still run.

With the probe off, or its settings unreadable, no program starts and routing has no quota evidence. With the probe on, an install missing from the quota settings is unread.

## Claude replies

- A reply of an unexpected shape can start one login renewal before the second try: `claude -p` with the fixed prompt of the self-test, on the fast model, without tools or a kept session, at most once per install in 30 minutes. It costs one short model turn.
- A valid reply without usage lines means "no plan limits" only when it names no subscription and the install has never shown a plan limit. Otherwise it is a failed reading. An install that really moved from a plan to API billing stays unread until its record is dropped: turn `/setup quota` off and on again.
- A reply with weekly lines and no session line gives the weekly groups only, and the 5-hour window is then unknown. Two session lines, or a weekly line that is missing or repeated, are refused.

## What is stored

`state/quota/installs.json` in the data root holds, per Claude label, `renewed` (the time of the last login renewal) and `limits` (the install has shown a plan limit). Neither is a quota number. Both are written only while the label still names the folder that was asked, checked under the lock that setup takes to change it. When the file cannot be read, every install counts as one that has shown a limit.

The ledger keeps the reading a run started and ended with, for the reports; no decision reads it. State files of earlier releases (`quota.json`, `backoff.json`, `limits.json`, `models.json`, `inflight.json`) are ignored and can be deleted.

A login or sandbox failure recorded in the ledger still keeps an install out for a while. That is a login fact, not a quota guess. An advisor the user names is kept through it, so that install is still asked for its quota.

## Routing thresholds, 18/12/2026

Implementation and review routing drop an install when a pool the run spends has less quota left than its threshold. The threshold is the install's weekly floor for a weekly window when set, or `quota_probe.reserve` in the canonical machine settings. Both settings accept whole percents from 5 to 95. Setup records 5% by default. The owner's exception covers one named install and refuses 0%. Same-family security fallback still uses the raw fraction below 10% as live evidence, independent of weekly floors.

## The Homebrew exception to the executable check

The quota probe finds each agent by its command name on PATH at each run. It checks the executable and refuses programs inside a git work tree. The narrow exception, now in [Quota probe](../rules/exceptions.md#quota-probe): the walk from the file up to the root may meet a `.git` only at exactly `/opt/homebrew`; a `.git` at any other level (a tap under `Library/Taps`, a clone) still refuses. The resolved target and any interpreter (for example `node`) must lie inside `/opt/homebrew`, with no symlink leaving it. Every component from the prefix to the file is owned by the user and not world-writable; a component may be group-writable only when its group is `admin` (the stock Homebrew layout is `drwxrwxr-x user admin`, and members of `admin` already hold `sudo`). All other checks stay (owner, no temporary or downloads folder, interpreter rules). The Intel prefix needs no exception (its repository is `/usr/local/Homebrew`, not an ancestor of `bin` or `Cellar`; its modes are unverified).

## Acceptance

- A stored reading, a backoff record, a rate-limit marker, a "no plan limits" record and a ledger run that ended on quota, each contradicting the live reply, never change a decision, in either direction.
- Reads run side by side, one reply per install serves one command, a failed read is tried twice, and two sessions reading at once both get their answer.
- Hooks start no reading. `read` runs nothing with the probe off, kills the process group on a timeout and never starts a detached process.
- Homebrew: tests for the stock layout (group `admin`, group-writable, allowed), a group-writable component of another group, a world-writable component, a symlink leaving the prefix, a tap or nested repository under the prefix, an interpreter outside the prefix, and an executable in another repository (all refused).
- No output or stored file holds reply text, credentials or environment values.
