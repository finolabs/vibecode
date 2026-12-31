# Auto-merge: a standing merge authority the owner records in setup

Status: implemented; in 0.3.5; owner decisions 30/11/2026; the `CLAUDE.md` rule below approved by the owner as written on 30/11/2026 ("Duyệt"), including the same-family fallback consequence; the pull request that creates the setting merges only on the owner's go. Since 0.4.4 the one yes of the Default setup can also turn it on at user scope ([Default means fast, cheap and autonomous](default-autonomy.md); owner decision, 26/12/2026).

## Why

A pull request merges today only on the owner's go in chat, even when every condition `merge_check.py` checks holds: the review kinds its content needs are posted and approve the head, checks pass, the router marker is present. The owner then answers one merge question per pull request that adds no information the check did not already have. An away lease lets the decider merge while the owner is away, but only for the lease's hours. The owner asked (30/11/2026) for a setting that, once recorded, lets the host merge every pull request that passes the check without asking.

## Settled decisions

| # | Decision | Owner's answer (30/11/2026) |
| --- | --- | --- |
| 1 | Scope | Two places, both off by default: user scope, one line in `## Reviews` of the canonical host config under the data root; project scope, one key in the repository's approved project settings file. Project scope overrides user scope in that repository, both on and off. Setup asks each with its own neutral consent question and shows the exact line or value first. |
| 2 | Which pull requests | Every pull request for which `merge_check.py` prints `MERGE OK`. No exception by content, author family, instruction file or enforcer script. |
| 3 | Who merges | The coordinator, and the session that authored the pull request. Each re-runs `merge_check.py ... --auto-merge` immediately before merging, then runs `gh pr merge <number> --merge --match-head-commit <head the check printed> --repo <owner/name>`. |
| 4 | Report | After each auto-merge: one line in chat, and one record in the plugin's local auto-merge log holding the pull request number, the head, the merge commit and the review kinds counted. Metadata only. |

## The setting

### User scope

One line in `## Reviews` of `host.md` under the data root, written by setup after its own yes:

```
- Auto-merge: on (YYYY-MM-DD)
```

`off` instead of `on` records a no. The reader takes exactly one such line, with a real date not in the future; a missing section, a missing, duplicate or malformed line, or an unreadable file reads as off. The host config is read only from the canonical data root (`review_config.host_text`), never from a repository or an environment override; without recorded consent for the data root it is empty and so off.

### Project scope

One key in the repository's project settings file (`.finolabs/vibecode/settings.json` of the main checkout, shared by linked worktrees), written only by `project_progress.py settings --set auto-merge=on|off` after setup's yes:

```json
"auto-merge": "on"
```

The file counts only when its SHA-256 matches the approval record in the data root's private state (`project_store.settings_state` is `approved`). A file a repository ships or a hand edit is never approved, so a repository cannot turn its own auto-merge on. A broken approved file (edited, deleted, unsafe) reads as off, never as user scope. `--clear auto-merge` removes the key, so user scope applies again.

The project value is bound to one GitHub repository. Setting it (`on` or `off`) needs a validated repository identity and an `origin` whose single fetch URL and push URL (its `pushurl`, else its `url`) name the same github.com repository, read from the repository's own Git config by `project_store` (an include, a URL rewrite or any line it does not recognize is doubt); setup refuses otherwise. The approval record keeps that repository as its `target`, the same field the away settings bind, so a binding never moves while the other of those two keys is set. On read, the value counts only while `origin` still fetches from and pushes to that bound repository: a changed, split or unreadable origin reads as off ("auto-merge needs setup again for this origin"), never as user scope. Because project scope overrides user scope, it must be readable: the check runs from a checkout of the `--repo` repository whose origin fetches from and pushes to it. From anywhere else (no checkout, another repository, a split or unreadable origin) the setting reads as off ("run it from a checkout of that repository"), never as user scope.

### Effective value

| Project key (approved, origin matches its binding and `--repo`) | User line | Effective |
| --- | --- | --- |
| `on` | any | on (project) |
| `off` | any | off (project) |
| set, origin changed, split or unreadable | any | off (auto-merge needs setup again for this origin) |
| check run outside a checkout of `--repo` | any | off (run it from a checkout of that repository) |
| not set | `on` | on (user) |
| not set | `off`, missing or invalid | off (user) |
| broken project file | any | off (project settings need setup again) |
| any error reading either | any | off |

## The reader and the record

`skills/review/scripts/auto_merge.py` (stdlib, no network of its own):

- `state --repo owner/name` prints the effective value and its source (`auto-merge: on (project)`, `auto-merge: off (user)`), read from the current working directory. Exit 0 always; it is information.
- `effective(repo)` is the function `merge_check.py` imports. Any exception is off.
- `record --repo owner/name --pr <number> --head <full SHA> --kinds <kinds>` runs after a merge. It reads the pull request with `gh pr view --json state,headRefOid,mergeCommit` and appends a record only when the state is `MERGED` and its head equals `--head`; it takes the merge commit from that answer, never from an argument. `--kinds` is a comma list of `code`, `security`, `docs`, `ui` (the kinds line `merge_check.py` printed). It prints the one chat line.
- `log [--repo owner/name]` prints the records, newest last, filtered to that repository when given.

`merge_check.py <number> --repo owner/name --auto-merge` runs the ordinary check with independence required (and `--fallback-family` when given) and then, only on `MERGE OK`, reads the effective value:

- on: prints `auto-merge: on (<source>)` and `AUTO-MERGE OK: merge pinned to the head above without asking`, exit 0;
- off: prints `auto-merge: off (<source>)` and `AUTO-MERGE NO: ask the owner`, exit 1;
- on, for a light unit with open review findings: names the kinds in a note and prints `AUTO-MERGE NO: ask the owner`, exit 1;
- a blocked or unknown check keeps its own lines and exit code (1 or 2).

Explicit `--independent` holds such a unit too: it prints the same note and `MERGE OWNER ONLY` instead of `MERGE OK`, exits 1 and records no away receipt.

A plain or independent `MERGE OK` notes when auto-merge is on and directs a rerun with `--auto-merge`, except for light units, a live away lease that covers the repository and recorded away receipts.

The ordinary, deferred and version merge checks require `statusCheckRollup` to be a list of objects before a local or batch receipt can count. A missing or malformed rollup makes the result `UNKNOWN` (exit 2), with or without `--auto-merge`. An empty list means no checks reported.

Under `--auto-merge` the check implies `--independent`. It compares the reviewer family evidenced by the marker and ledger to the bound author families. A review from an author family needs a model that ranks above the author's ([higher-model-reviews.md](higher-model-reviews.md)), or the recorded fallback and `--fallback-family`. It needs at least one hosted check that concluded `SUCCESS` (skipped or neutral checks alone block). Where the repository has none, the local receipt of the approved check list is the test proof (owner decision, 30/12/2026): no hosted check besides `merge-check` is reported, `hosted-ci` is off, the base commit holds no file under `.github/workflows`, and the receipt matches the head and the current list with no failure, not even one that failed before. An unreadable answer, an unclean batch receipt or a carried review blocks. The release pull request follows the same rule. A changed-file list it cannot read in full (a failed compare, or one at the API's file cap) is `UNKNOWN` (exit 2) instead of the ordinary fallback to code and security, so a required kind is never lost.

`--auto-merge` refuses `--kinds`, `--lane` and `--ci-context` (exit 2).

### The record

`<data root>/state/auto-merge/merges.jsonl`, in the private state folder (owner-only, no-follow, atomic rewrite, at most 500 records, oldest dropped). One JSON object per line:

| Field | Value |
| --- | --- |
| `time` | the UTC time of the record, ISO 8601, seconds |
| `repo` | the first 16 hex of SHA-256 of `owner/name` in lower case (no repository name is stored) |
| `pr` | the pull request number |
| `head` | the 40-hex head the merge was pinned to |
| `merge` | the 40-hex merge commit GitHub reports |
| `kinds` | the review kinds counted, in fixed order |

No title, body, branch name, author, path, command text or review content is stored. The record never leaves the machine and is not a usage-metrics event. `PRIVACY.md` gets a section for it.

### The chat line

```
Auto-merged #<number> at <head 12> as <merge 12> (reviews: code, security).
```

## Procedure (the coordinator and the authoring session)

1. Reviews posted, fixes re-reviewed, and the head is the one the reviews name ([Pull requests](../../skills/review/references/pull-requests.md)).
2. Immediately before merging, run `merge_check.py <number> --repo <owner/name> --auto-merge` from a checkout of that repository. Only `AUTO-MERGE OK` lets the host merge without asking; any other answer asks the owner as before.
3. Merge with the head it printed: `gh pr merge <number> --merge --match-head-commit <head> --repo <owner/name>`. A moved head fails the merge; start again at 2.
4. Run `auto_merge.py record ...` and post its line in chat.
5. Run the worktree sweep as after any merge (`commit-messages` "Branches").

Under a live away lease the afk merge gate applies instead and needs no auto-merge setting; the two never stack.

## Limits

- **Advisory.** The setting and the text are advisory: `merge_check.py --auto-merge` prints whether the host may merge without asking, and nothing stops an agent from running `gh pr merge` without it, or from merging when it says no. The same was true of the rule it replaces. GitHub's branch protection, if the repository sets it, stays the only hard gate.
- **The host's own classifier.** Claude Code's auto mode classifier, Codex's approval policy and Antigravity's permission rules may still refuse or prompt for a merge that has no explicit go in the conversation. The setting cannot override them and does not try; a refused merge falls back to asking the owner.
- **Self-weakening risk (owner-accepted, 30/11/2026).** With no content exceptions, a pull request that weakens `merge_check.py`, `auto_merge.py`, `review_config.py` or this rule merges itself once its own reviews approve and the current check (from the base checkout) passes. The code and security reviews such a change needs (instruction files and scripts count as code) are the only guard. The owner accepted this risk on 30/11/2026 when choosing decision 2.
- **Same-family fallback.** Outside a lease, a pull request whose security review counted only through the recorded same-family fallback merged only on the owner's go. With auto-merge on, it merges like any other that passes (decision 2).
- **The owner's own instructions.** A user-scope instruction file that says merges need explicit authority is the owner's to change; the setting is written to be that authority, recorded by setup.
- **Hosts.** The procedure is the same text on Claude Code, Codex and Antigravity; nothing here is a hook.

## Not in scope

- A hook or host permission rule that allows or denies `gh pr merge` (`merge-guard.md` stays retired).
- GitHub's own auto-merge (`gh pr merge --auto`), which merges later without the check re-run.
- Squash or rebase merges: the repository's merge style stays `--merge`.

## Plan

| Part | Files |
| --- | --- |
| Rule | [docs/rules/reviews.md](../rules/reviews.md) "Auto-merge" (the draft below, after the owner's yes) |
| Reader and record | `skills/review/scripts/auto_merge.py`; `merge_check.py --auto-merge`; `review_config.auto_merge` (copies in `delegate` kept equal) |
| Project key | `project_store.py` `SETTING_KEYS` and `valid_setting` (all copies), `project_progress.py` `--set`/`--clear` (all copies) |
| Setup | `skills/setup/references/features/auto-merge.md`, asked only through `/setup auto-merge` (never offered from the menu, which keeps the beginner step inside its size budget and makes the grant an explicit request); `setup_features.py`; `delegate/references/host-template.md` |
| Gates | `review` `SKILL.md` (the merge-authority sentence) and the "Auto-merge" section of its `references/merge-check.md`; `relay-and-posting-setup.md`; `afk/references/merge-gate.md` (one line: the lease needs no setting) |
| Docs | `README.md`, `PRIVACY.md`, help (`skills/review.md`, `setup.md`, `map.md`), `CHANGELOG.md`, `update/references/upgrades.json` |
| Tests | `tests/test_merge_check.py` (flag), a new `tests/test_auto_merge.py` (reader, record), project settings tests for the key |

## Rule in the "Reviews" section of `CLAUDE.md`

Added as a new paragraph after "Same-family security fallback":

> Auto-merge (owner decisions, 30/11/2026; design in `docs/specs/auto-merge.md`): a merge waits for the owner's go, except when auto-merge is on for that repository. It is off unless the user turned it on in `setup`, with its own consent question and a shown preview, at user scope (`- Auto-merge: on (YYYY-MM-DD)` under `## Reviews` of the canonical host config) or at project scope (`"auto-merge": "on"` in the repository's approved project settings file, which overrides user scope in that repository, on or off, and counts only for pull requests of the repository the checkout's `origin` names). While it is on, the coordinator or the session that authored a pull request may merge it without asking when `merge_check.py <number> --repo <owner/name> --auto-merge`, run immediately before, prints `AUTO-MERGE OK`, with `gh pr merge <number> --merge --match-head-commit <the head it printed>`; every pull request that passes is eligible, with no exception by content, including one that changes `merge_check.py`, this rule or the same-family fallback (owner-accepted risk, 30/11/2026: such a pull request can merge itself once its reviews approve). After each auto-merge the merging session posts one line in chat and runs `auto_merge.py record`, which keeps the pull request number, head, merge commit and review kinds counted in the data root's private state and nothing else. The setting is advisory (enforcer: `merge_check.py --auto-merge` prints the answer; nothing blocks a merge without it), and a host's own permission rules or auto-mode classifier may still refuse or ask; that refusal stands. Under a live away lease the afk merge gate applies instead.

And in the "Same-family security fallback" paragraph, "the merge itself still waits for the owner's go" becomes "the merge itself still waits for the owner's go unless auto-merge is on".
