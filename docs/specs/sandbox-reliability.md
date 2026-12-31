# Sandbox reliability

Status: implemented; parts A and B merged for 0.4.3. Part C implemented for 0.4.3. Claude Code auto mode remains unverified.

Part A approved by the owner on 23/12/2026 ("Làm luôn unit sandbox reliability cho 0.4.3 đi"); part B and its rule text approved by the owner on 23/12/2026 ("Duyệt phần B"). Part C and its rule text approved on 23/12/2026. Target: 0.4.3. Extends [shared-sandbox.md](shared-sandbox.md).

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

1. **Fall through to the next family.** `ledger.py finish` takes `--blocked-by login|sandbox` with `--outcome blocked` and stores the word. While the latest finished run of an install carries it and is under 60 minutes old, `route_pick.py`, `review_route.py` and `record.py` drop that install with the reason `recent run blocked (<word>)`, before the rule that keeps one install per family, so another install or family takes its place. A later finish clears it. A passing sandbox self-test recorded after the block also clears it for that install (owner decision, 28/12/2026). A passing outside login check clears a login block only. Routing reads the check records without running either check. An install dropped this way counts as unusable for `record.py exception`, and never as out of quota for the same-family security fallback.
2. **A refusal that names its cause.** `verify_claim.py` prints which required option is missing, or which of brief, evidence, checkout and receipt storage it refused, in fixed words and without a path. `brief_check.py` warns when a brief's `verify_claim.py` command has no `--brief`, `--base` or `--head`.
3. **One log folder rule.** `log_scan.py scan`, `show` and `redact` accept a log directly inside the folders that `ledger.py finish` accepts. Any other place prints `refused: the log is outside this repository's run-log folders`.
4. **No finding on known harmless fields.** `named_token` skips a value only when both name and shape match: `session_id` with a UUID, `credential_expires_at` with an ISO 8601 time. Any other value under these names is still a finding.
5. **A clear ledger line.** After a recorded finish whose scan is not clean: `ledger: recorded; log_scan: findings`.

## Part B: self-test before a wrapped run

Before every wrapped Claude Code run, `delegate_env.py` checks that the install can work inside the sandbox. The per-install lock serializes checks and renewals. The last sandbox result and the time of any successful outside login check are recorded for the install when private state is available. If the lock is unavailable, the inside check still runs and renewal is skipped.

1. The check is one short model call on the family's fast model inside the sandbox, with the run's own policy. It passes when the result JSON has no error.
2. On a login error, while holding the install lock, it makes the same call once outside the sandbox, where the CLI can renew its login, then repeats the check inside.
3. A failed check refuses the run with `login blocked in the sandbox` for a login error or `self-test failed in the sandbox` for another error. The coordinator follows [“Login or sandbox block” in the ledger](../../skills/delegate/references/ledger.md#finish).

On 23/12/2026, an install passed its check at 16:43:18 with about three minutes left on its access token. The run ended at 16:46:24 with a 401 for an expired OAuth access token. The next start at 16:46:26 reused the pass and ended with the same 401. A plain call outside the sandbox renewed the login about a minute later. The coordinator had already asked the owner to sign in again.

On 27/12/2026 the owner approved one renewal and retry after a wrapped Claude Code run ends on a login error in its result JSON, provided its self-test passed. The outside call holds the install lock. The retry uses the same checkout and adds one fixed line to the brief. It runs under the original deadline and the remainder of any spending limit after subtracting the first result's reported cost. A missing cost with a spending limit, a stop, or an exhausted limit prevents a retry. The saved log keeps both attempts and its last result supplies the run's outcome. A second login error follows the ledger procedure above. Codex and Antigravity have no self-test.

The check costs one fast-model call, up to three when it renews the login. Recovery after the run begins can add one more fast-model call.

### Rule text

Approved new bullet at the end of the scoped exception [Shared sandbox](../rules/exceptions.md#shared-sandbox):

> - **Self-test** (owner decision, 23/12/2026; design in `docs/specs/sandbox-reliability.md`). Before it starts a wrapped Claude Code run, `delegate_env.py` may run the same install's `claude -p` with one fixed prompt on the family's fast model inside the sandbox, and, only when that reports a login error, once outside the sandbox so that the program can renew its own login, then once more inside. No tools, no session kept, a 60-second limit for each call; the check runs before every wrapped Claude Code run and no result is reused. It also runs `claude --version` inside the sandbox before each wrapped run, with no model call, to read the program version. It reads only whether the result is an error and whether that error is a login error, stores only the install label, versions, a policy digest, the time and pass or fail in the data root's private state folder, and never reads or copies a login file. When it fails, the run is refused with one fixed line that names the cause. When a wrapped Claude Code run that passed this check ends with a login error, `delegate_env.py` may make the same call once outside the sandbox to renew the login, and then start the same command once more in the same checkout, with one fixed line added to the brief that says the earlier attempt was cut off and the work continues from the files as they are. It does this at most once per run, only while the run's hard cap and spending limit leave room, and the second attempt gets only what is left of both. A second login error ends the run as before.

`PRIVACY.md` (section "Shared sandbox") carries the same text.

## Part C: Claude Code auto mode denies a delegated launch

With the shared sandbox on, setup can allow the direct wrapped Codex and headless Antigravity commands in Claude Code's `permissions.allow`. [Claude Code's auto mode documentation](https://code.claude.com/docs/en/auto-mode-config) puts a matching allow rule before the classifier. With a rule installed, Claude Code denied 8 of 30 Codex launches on 23/12/2026. The denied launch forms fell outside the rule.

A harmless wrapper was probed with one such rule in Claude Code 2.1.356 in default permission mode. **Auto mode itself was not probed.**

| Command | Result |
| --- | --- |
| Plain wrapper command with a literal prompt | Allowed |
| Same command with `--codex-home <folder>` after the cap | Allowed |
| `cd <worktree> && <plain command>` | Allowed |
| Shell substitution of the brief with `"$(cat <file>)"` | Refused: quoted text cannot be checked |
| Stdout redirect inside or outside the worktree | Refused |
| A leading `umask 077;` or `B=<file>;` | Refused |
| `--codex-home` before `--dispatch-id` | Refused: no rule matches |

1. **Launch.** The [family forms](../../skills/delegate/references/agents.md#per-family-contracts) use a plain wrapper command, optionally after `cd <worktree> &&`. After the family, id, cap and optional install folder, pass `--brief-file <absolute file> --save-log --` before the child command. The wrapper reads one nonempty UTF-8 brief of at most 256 KiB from a regular file owned by the user with one link and no group or world write, with a no-follow open and a bounded read. It passes the text as one child argument in place of the single `{brief}` word. The wrapper never writes the brief text to a diagnostic or the ledger.
2. **Logs.** `ledger.py start --details` still prints `label:`, `slug:` and `log:`. Every start, with or without `--details`, prepares the private folder or says why it cannot, and records a digest of it when a stem is available. For a checkout that does not exist yet, the folder comes from its nearest existing parent folder when that belongs to the repository the command runs in. The wrapper validates the unused route, derives the same folder via `log_scan.py` and opens the two files through its checked directory descriptor in exclusive mode 0600. It sends stdout to `.log` for Codex or `.json` for the JSON runners. It sends the child's stderr and its own further diagnostics to `.err`. Legacy launch forms keep working. The gate checks the ledger label and accepts wrapper-owned logs without a stdout redirect. When stdout is redirected, it checks the target as before.
3. **Setup.** The [dispatch permission preview](../../skills/setup/references/sandbox.md#claude-code-dispatch-permissions) lists the existing narrow rule forms. Default includes the coordinating Claude Code install and the applicable families in its shared sandbox row, applies with the approved digest and backup after sandbox enablement, and names the removal command. Advanced asks separately. When auto mode denies the apply, give the approved command to the user. Doctor warns when the sandbox is on and a present family has no current rule.
4. **Denials.** A host permission denial is handled by the [common dispatch procedure](../../skills/delegate/references/agents.md#when-an-agent-coordinates). The install fallback in parts A and B applies to launches the wrapper reaches.

## Acceptance

Part A:

1. With a synthetic ledger whose latest run of the first install was blocked by `login` 10 minutes ago, routing prints another install or family and names the drop; at 61 minutes, or after a later accepted run, the first install returns.
2. With every candidate dropped, `record.py exception` gives a code. `merge_check.py --fallback-family` does not count a family as out of quota because of this drop.
3. `verify_claim.py --ledger-id <id>` alone names the missing options; the lint warns on a brief holding that command and stays silent on the full one.
4. From a linked worktree, `log_scan.py scan` reads a log in the main checkout's log folder; a log elsewhere prints the refusal; a symlink is still refused.
5. A synthetic Claude result JSON scans clean; the same names with a 40-character random value are findings.
6. The new ledger line appears only after the record is written.

Part B uses a fake `claude` to check that a second start immediately after a pass calls inside again, a login error on the second start renews once and passes, and a failed check names the right cause. Each start runs `claude --version`. The record stores the last check metadata without saving the prompt, output or checkout path.

Part C:

1. Synthetic dispatches verify literal brief argument passing, file refusals, private outputs and exclusive creation. The log and description tests cover wrapper-owned logs and old redirects.
2. Match the documented Codex and Antigravity headless commands to the rules from the setup preview. Exercise the Default preview before sandbox enablement and require the sandbox for apply. Doctor names missing rules for present families.
3. Help, the upgrade note, changelog and release record describe one launch form. The release drift check passes with the existing token ceilings.
