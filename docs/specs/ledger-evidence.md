# Ledger evidence: say why, and learn from it

Status: implemented; for 0.4.4, with local fixtures; owner decision, 26/12/2026. Extends [ledger-closure.md](ledger-closure.md).

## Why

The ledger decides which agent gets the next task, so a line that says too little costs later. Of 2,296 dispatches between 12/12/2026 and 26/12/2026:

- 310 of 907 accepted implementations had no receipt, and the ledger keeps only a digest of the reason. Since 0.4.3 the share is 53 of 113, almost all in two projects.
- 170 of 320 failed runs have no note, and 96 of 102 blocked runs name no cause.
- 69 runs are open for more than a day. `ledger.py stale` can already close them; nothing tells the coordinator to run it.
- 65 accepted runs since 0.4.3 do not record the model that ran.
- 503 of 846 accepted implementations used less than a quarter of their budget, 58 went over it and 24 runs hit the hard cap.

## Rules for every part

- New facts are optional fields with values from closed lists. No new event kind and no new outcome, because an older plugin on the same machine reads the same file.
- No free text, command, path or content is stored. `--note` and `reason_id` stay as they are.
- Old lines stay valid and count as `unknown` in reports.

## Part A: why a run was accepted without a receipt

`finish --accept-unverified` needs `--unverified-cause <word>` beside `--reason`:

| Word | Use when |
|---|---|
| `nothing-to-test` | the change has no check that could fail, such as an image or a text |
| `checks-elsewhere` | tests or a check ran, but not through a receipt |
| `cannot-run-here` | the check needs a service, device or login this machine lacks |
| `receipt-refused` | a receipt was tried and refused |

Without the word, `finish` refuses and prints the list. The word is stored as `unverified_cause`. `ledger.py summary` and `status` show, per project, the share of accepted implementations without a receipt and its most common cause. Nothing is blocked by that share.
Enforcer: `ledger.py`. Picking the true word is agent judgment, advisory.

## Part B: why a run failed

`finish` takes `--cause <word>` for `blocked`, `error`, `rejected` and `needs-permission`: `login`, `sandbox`, `permission`, `launch`, `brief`, `wrong-result`, `tests-failed`, `out-of-scope`, `environment`, `other`. Without it, `finish` refuses and prints the list.
`--blocked-by login|sandbox` stays, fills the same word, and keeps its effect on routing. `--outcome blocked` with the cause `login` or `sandbox` is the same record, however the word was given. No other word changes routing in 0.4.4.
When `delegate_env.py` itself refuses a run, it already knows the cause, so it adds the word to the run's `ended` line and `finish` uses it unless the coordinator gives another.

An `ended` line closes a dispatch id, so the wrapper writes one only for a refusal after which the same id cannot start again. Exit is 125, and `stale --close` keeps the word when it closes the record as `error`.

| Refusal of a validated dispatch | Line | Word |
|---|---|---|
| `login blocked in the sandbox` | always | `login` |
| `self-test failed in the sandbox` | always | `sandbox` |
| `another checkout`, `no checkout`, `missing Git folder`, `missing command`, `output outside sandbox`, `nested sandbox` | once the run's log files exist (`--save-log`) | `launch` |
| any other sandbox cause | once the run's log files exist | `sandbox` |
| any other refusal, such as a differing run name or a program that does not start | once the run's log files exist | `launch` |

Every other refusal leaves the id open, as before: wrong arguments, a missing program, a route mismatch, or a review run that could not post. The coordinator corrects the launch and uses the same id. If it gives the run up instead, it names the cause itself. A failure after the child started is not a refusal and writes no cause.
Enforcer: `ledger.py`, `delegate_env.py`.

## Part C: old open runs

No new command. The session-start line "Open ledger dispatches" also gives the number of this project's runs that are open for more than a day, and names `ledger.py stale`. The command keeps its preview, project scope and digest (`docs/specs/ledger-closure.md` D). A run that nobody judged never becomes `accepted`.
Enforcer: the session-start hook prints; closing is agent judgment, advisory.

## Part D: the model that ran

When `finish` gets `--log-path` and no `--actual-model`, it reads the model from the host's own result in that log. It records a value only when the log reports exactly one model. It never uses the model that was requested, and more than one model or no report stays `unknown`. A given `--actual-model` that differs from the log is refused. An accepted review with no observed model is refused before appending a finish unless the coordinator uses `--accept-unverified`.
Each host's log form is proved on a real log first. A host whose log reports no model stays as today, and the spec names it.

The coordinator checked two recent real logs per host for keys that name a model (26/12/2026):

| Host | Log form | Model |
|---|---|---|
| Claude Code | one JSON object (`--output-format json`) | `modelUsage` is an object whose keys are model ids, each with a `canonicalModel` |
| Codex | JSON lines (`codex exec --json`) | no key names a model: stays `unknown` |
| Antigravity | `agy -p --output-format json` | no key names a model: stays `unknown` |

So `finish` reads only the log of a headless Claude Code dispatch. It records the `canonicalModel`, or the key when there is none; on a gateway install it takes the key, which is the id behind the opaque key the ledger stores. Several keys with one `canonicalModel` are one model. A Claude Code run that also used a small helper model reports two models and stays `unknown` without `--actual-model`; a given model must then be one of those the log names.
Enforcer: `ledger.py`. The independence rules for reviews do not change.

## Part E: budgets from measured time

After `ledger.py start`, one line gives the usual time when the ledger holds at least 20 accepted runs of the same kind and level in the last 30 days: the median and the 90th percentile of start to `ended`. When `--budget` is more than twice the 90th percentile or below the median, the line says so. It never changes or refuses the budget. The line goes to standard error, so standard output stays the dispatch id.
Enforcer: `ledger.py` prints; the choice is agent judgment, advisory.

## Out of scope

- Early failures within 90 seconds (117 since 12/12): Part B has to name their causes first. Look again two weeks after the release.
- One project under two names (`vibecode`, `finolabs-vibecode`).
- Refusing work without a receipt per project.

## Acceptance criteria

1. Each closed list is enforced, and a refusal prints the allowed words.
2. The ledger readers of 0.4.3 read a file with the new fields without an error or a changed route.
3. A refusal by the wrapper reaches the `finish` line without the coordinator typing the cause.
4. For each host, a test on a synthetic log of the proved form shows the recorded model, and `unknown` for no model and for two.
5. The budget line appears only with 20 runs or more, and `start` takes no more than 0.3 s longer on a ledger of 21,000 lines.
6. Skill text, help pages, `PRIVACY.md`, what `/setup doctor` reports, upgrade notes and the changelog name the new required words.

## Tests

- `tests/test_ledger_evidence.py`: the closed lists and their refusals, `--blocked-by`, the wrapper's word at `finish`, the share per project, the readers of tag `v0.4.3` on a ledger with and without the new fields (skipped without the tag), the three log forms, the usual time line and its cost on 21,000 lines.
- `tests/test_delegate_env.py` and `tests/test_sandbox_self_test.py`: which refusals close an id, and with which word.
- `tests/test_session_start.py` and `tests/test_status_report.py`: the count of runs open for more than a day, and the share in the status report.

## What stays unverified

- The Claude Code log form was read on two logs. A later version that renames `modelUsage` gives `unknown`, never a wrong model.
- Whether coordinators pick the true word is agent judgment.
