# Sandbox reliability

Status: implemented; parts A and B merged for 0.4.3.

Part A approved by the owner on 23/12/2026 ("Làm luôn unit sandbox reliability cho 0.4.3 đi"); part B and its rule text approved by the owner on 23/12/2026 ("Duyệt phần B"). Target: 0.4.3. Extends [shared-sandbox.md](shared-sandbox.md).

## Goal

A delegated run that the shared sandbox cannot serve fails before it starts, with the cause named, and routing moves to the next agent family. A run that worked is not reported as refused, and a clean log is not reported as a leak.

## Evidence

| Case | What was seen | Cause |
| --- | --- | --- |
| Wrapped Claude runs end in seconds with `401 OAuth access token has expired` | twice on 16/12/2026, three runs on 22/12/2026; the same install worked outside the sandbox, and after one plain call outside it on 16/12 the next wrapped run worked | Likely, not reproduced: Claude Code renews an expired token under `.oauth_refresh.lock` in its config folder (the name is in the 2.1.356 program), and the policy lets a run write only `projects`, `sessions`, `debug`, `logs` and `cache` there, so a wrapped run cannot renew. It is not tied to one CLI version. |
| The wrapper reports exit 0 for some failed runs | the 401 is in the result JSON (`is_error`) | the exit code alone does not show it |
| A failed install keeps its family's place | on 22/12/2026 `route_pick.py` kept choosing the failing install, dropped Codex-side fallbacks as "earlier eligible install of the same family", and refused the host exception because a candidate was left | routing does not read the outcome of recent runs |
| `verify_claim.py` refused inside delegated runs | four briefs of 23/12/2026 | the briefs gave only `--ledger-id`; `--brief`, `--base` and `--head` were missing, and one message covers every cause. The sandbox was not the cause: a run with the full command got its receipt. |
| `log_scan.py scan` prints `not_scanned` from another working folder | a log in the main checkout's log folder, scanned from a worktree, while `ledger.py finish` reads the same log | `scan` accepts only the current checkout's folder; `finish` also accepts the named and the main checkout's |
| Every Claude result JSON gives two `named_token` findings | `session_id` and `credential_expires_at` | the names match the sensitive-name pattern; the values are a UUID and a time |
| `ledger: log_scan: findings` read as a refusal | another coordinator, 23/12/2026 | the line does not say that the run was recorded |

## Part A: no rule change

1. **Fall through to the next family.** `ledger.py finish` takes `--blocked-by login|sandbox` with `--outcome blocked` and stores the word. While the latest finished run of an install carries it and is under 60 minutes old, `route_pick.py`, `review_route.py` and `record.py` drop that install with the reason `recent run blocked (<word>)`, before the rule that keeps one install per family, so another install or family takes its place. A later accepted run of the install clears it. An install dropped this way counts as unusable for `record.py exception`, and never as out of quota for the same-family security fallback.
2. **A refusal that names its cause.** `verify_claim.py` prints which required option is missing, or which of brief, evidence, checkout and receipt storage it refused, in fixed words and without a path. `brief_check.py` warns when a brief's `verify_claim.py` command has no `--brief`, `--base` or `--head`.
3. **One log folder rule.** `log_scan.py scan`, `show` and `redact` accept a log directly inside the folders that `ledger.py finish` accepts. Any other place prints `refused: the log is outside this repository's run-log folders`.
4. **No finding on known harmless fields.** `named_token` skips a value only when both name and shape match: `session_id` with a UUID, `credential_expires_at` with an ISO 8601 time. Any other value under these names is still a finding.
5. **A clear ledger line.** After a recorded finish whose scan is not clean: `ledger: recorded; log_scan: findings`.

## Part B: self-test before a wrapped run

Before `delegate_env.py` starts a wrapped Claude run, it checks that the install can work inside the sandbox, unless a check or a run of the same install, CLI version, `srt` version and policy passed in the last four hours.

1. The check is one short model call on the family's fast model inside the sandbox, with the run's own policy. It passes when the result JSON has no error.
2. On a login error it makes the same call once outside the sandbox, where the CLI can renew its login, then repeats the check inside.
3. If that fails too, the run is refused with `login blocked in the sandbox`, or `self-test failed in the sandbox` for another error. The coordinator records it with `--blocked-by`, and part A.1 routes on.

Codex and Antigravity get no check: no login failure of theirs is recorded. The wrapped run still cannot renew a token that expires while it runs. Letting it write the lock file is left out: a renewal whose result cannot be stored could sign the owner's install out, and that was not tested.

Cost: one fast-model call per install at most every four hours of use, two when the login needed renewal. A live call on 23/12/2026 with a larger model cost $0.05.

### Rule text

Approved new bullet at the end of the fourteenth scoped exception ("shared sandbox") in `CLAUDE.md`:

> - **Self-test** (owner decision, 23/12/2026; design in `docs/specs/sandbox-reliability.md`). Before it starts a wrapped Claude Code run, `delegate_env.py` may run the same install's `claude -p` with one fixed prompt on the family's fast model inside the sandbox, and, only when that reports a login error, once outside the sandbox so that the program can renew its own login, then once more inside. No tools, no session kept, a 60-second limit for each call, at most once per install, program version, `srt` version and policy in four hours. It also runs `claude --version` inside the sandbox before each wrapped run, with no model call, to read the program version. It reads only whether the result is an error and whether that error is a login error, stores only the install label, versions, a policy digest, the time and pass or fail in the data root's private state folder, and never reads or copies a login file. When it fails, the run is refused with one fixed line that names the cause.

`PRIVACY.md` (section "Shared sandbox") carries the same text.

## Acceptance

Part A:

1. With a synthetic ledger whose latest run of the first install was blocked by `login` 10 minutes ago, routing prints another install or family and names the drop; at 61 minutes, or after a later accepted run, the first install returns.
2. With every candidate dropped, `record.py exception` gives a code. `merge_check.py --fallback-family` does not count a family as out of quota because of this drop.
3. `verify_claim.py --ledger-id <id>` alone names the missing options; the lint warns on a brief holding that command and stays silent on the full one.
4. From a linked worktree, `log_scan.py scan` reads a log in the main checkout's log folder; a log elsewhere prints the refusal; a symlink is still refused.
5. A synthetic Claude result JSON scans clean; the same names with a 40-character random value are findings.
6. The new ledger line appears only after the record is written.

Part B: with a fake `claude`, the check passes, renews once and passes, or refuses with the right line; a second run within four hours makes no call; a version change makes one; no prompt, output or path is stored.
