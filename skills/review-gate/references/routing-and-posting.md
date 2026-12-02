# Routing and posting interface

## Host sections

Enforcer: `review_config.py`, read-only. Only `setup` writes settings after the user confirms the shown lines (advisory, agent judgment). Read from canonical `host.md` under the resolved data root; repository config and `ORCHESTRATION_HOST_CONFIG` never supply these sections. Fenced examples are ignored. Duplicate headings or keys, unknown keys, malformed lines and sections over ten lines discard that whole section.

Roles and the judge come only from canonical `## Assignment matrix` (written by `setup`, parsed only by `assignments.py`); the retired `## Agent roles` section is never read. Valid with its own `- Consent: yes (<date>)` line, the matrix alone decides: `roles code-review`, `security-review` and `navigator` on an agent line assign that review, an extra Claude Code command counts as the `claude` family, and a role no line names is unassigned, and `review_route.py` exits 2 for that review kind rather than picking a family. Invalid, or without a yes consent, it leaves every role unset and the judge at `host`, and `review_route.py` exits 2, so no review is routed. `merge_check.py --independent` does not ask routing: it still counts a review already recorded as independent (the marker's `Reviewer: <family>` with that family's posting record at the head, none of the author families). Without a matrix no role is set, the judge is `host` and routing uses the capability order among present families. An assignment to a family absent from `## Agents on this machine` is skipped for that review kind; the presence table remains a restriction even when its check dates are stale. Presence and roles do not grant model access or permission. `/setup delegation` converts an old `## Agent roles` section (`matrix_setup.py migrate`).

`## Review posting` uses a checked date on each family line:

```markdown
## Review posting
- claude: unverified (checked 2026-11-07)
- codex: yes (checked 2026-11-07)
- antigravity: no (checked 2026-11-07)
```

Only `yes`, `no`, `unverified`, a valid non-future date, and the three family keys are accepted. Invalid or absent sections mean no verified posting preference. A date records the observation, not a permission grant or an expiry policy. The coordinator verifies the marker and expected comment identity before setup records `yes` (advisory, agent judgment; `post_review.posting_verified` checks the supplied evidence).

## Route

```text
python3 -I <skill folder>/scripts/review_route.py --base <base ref> [--kind code|security|both|docs|ui] [--lane] [--security-trigger] [--level <1-5>] [--pr <n> --repo <owner/name> [--owner-scope delta|bar]]
```

Enforcer: `review_route.py`. Run in the checkout being reviewed with the reviewed base ref. A head is bound to a family in the local ledger in one of two ways: the coordinator finishes an implementation dispatch with `ledger.py finish <id> --head <head SHA>` (the family is copied from the start record), or the session that committed runs `ledger.py bind-head --agent <agent>` in its checkout after its last commit (a desktop or local task session, which has no dispatch). The router's author families are every family bound to a commit in `base..HEAD`; the head itself must be bound. It checks every commit in the range from local Git objects, including packed objects and linked worktrees, without invoking git: each commit except a merge commit needs at least one `Co-Authored-By` trailer, and every co-author line, merges included, must be a recognized trailer of a bound family, so a pull request that two families wrote routes away from both. Claude model suffixes are accepted. Missing base, an unbound head, missing trailers or a trailer of a family with no binding in the range exit 2: no reviewer is picked from untrusted trailers alone. Old task or project labels are insufficient (docs/specs/routing-resolver.md).

When a pull request exists, pass `--pr <n> --repo <owner/name>` to enforce its [rework round cap](rework.md). The router reads those comments through `gh` and exits 2 if it cannot establish the count, including when the comment page is full.

The router imports `quota_probe.status_lines`, the implementation of `quota_probe.py status`, in process. The coordinator uses `delegate` to refresh due candidate readings before routing (advisory, agent judgment). Every routing quota answer comes from one function, `quota_probe.quota_state`, which `route_pick.py` also uses (docs/specs/routing-resolver.md). The merge check's same-family fallback does not infer from it: it reads only live evidence (`quota_probe.live_out`, decision 12), so before routing a review to the author's family the coordinator runs `quota_probe.py read --family <family>` for every other present family (advisory, agent judgment; `merge_check.py` never starts a reading). A current rate-limit marker puts its family out. A reading counts only while it is fresh (measured no later than now, every group reset ahead and inside its window); a stale or missing one is `unknown` and excludes nothing. An install is out when any pool its run spends is below 10% (`OUT_PERCENT`): every pool for Codex, `week-all` for Claude, the model's own pool for Antigravity; a family is out when every expected install is (the quota config's installs, else those with a reading), so one available Claude install keeps the family eligible. Antigravity's `app`, unset or `default` model has no known pool: it is out only when every pool is. A weekly pool below the weekly floor the user recorded for that install makes it a `reserve`, not out: review routing uses a reserve family only when no other independent family is available, before the author's own (`weekly-reserve`), and the merge check never counts it as evidence. `agy` in quota status maps to `antigravity` in roles. When the valid matrix's Antigravity line has `models` rules, Antigravity is judged per review kind instead, on the model the line chooses for that kind (at `--level`, when given; a level-bound rule never matches without it) and its `then`: one pool's depletion leaves it eligible when that model, or its fallback, reads another pool. The user's own quota statement takes precedence (advisory, agent judgment).

Selection: a valid assigned independent family first; otherwise present, available independent families in code capability order (Claude, Codex, Antigravity), with posting `yes` preferred between otherwise valid fallback candidates; otherwise an independent family held back only by its weekly floor; otherwise an available author family. A blocked or absent author is not a fallback. An unknown presence section or no available family exits 2.

Output has no heading: one `family form reason` line per kind, code then security by default. `form` is `agent` for Claude, `desktop` for Antigravity (the `agybird` desktop transport, `agy -p` only as its fallback) or `headless` for Codex and ZCode. Reasons start with `assigned`, `capability`, `weekly-reserve` or `same-family`; `-one-run-two-comments` describes combined coverage. `--kind docs` and `--kind ui` print one line for that kind's role owner, else the code route; `--lane` is an alias of `--kind docs`. Exit 0 means routed; exit 1 with `--security-trigger` and `same-family` means stop for the user's decision; exit 2 means invalid input or unavailable evidence. Do not dispatch after exits 1 or 2 (advisory, agent judgment).

Enforcers: `merge_check.py --kinds` decides which kinds a pull request needs; invoking it before routing is advisory (agent judgment). The coordinator makes one run with one packet when both lines name the same family and obtains two comments, not two runs (advisory, agent judgment).

## Packet

Enforcer: `review_route.build_packet(checkout, base, head, criteria, decisions, known_consumers)`. The coordinator calls this Python function when assembling a brief. It resolves refs to full OIDs and computes per-file additions/removals, binary changes and mode changes from local Git trees and blobs. This is the local-object equivalent of the packet's `git diff --stat`; it runs no subprocess. Unsupported or oversized objects fail closed. The return value contains `base`, `head`, `diff_stat`, `known_consumers`, `acceptance_criteria` and `decisions`. Criteria, decisions and starting consumers come from the coordinator, never inferred by the script. Keep it in the review brief; no packet content enters an event or receipt (advisory, agent judgment).

Add test results, requested coverage, the hard budget and the triggered security-audit requirement before dispatch. Follow the `handoff` brief template for `## Proportion` and `## Out of scope` ([convergence.md](convergence.md)). A review run is one-shot and saves no session (`codex exec review --ephemeral`, `claude -p --no-session-persistence`), so a re-review is a new run on the new head whose brief carries the earlier findings and the diff since the reviewed head (advisory, agent judgment). Reading that diff and tracing its consumers remain the reviewer's work.

## Post

Enforcer: `post_review.py`. In the authorized checkout:

```text
python3 -I <skill folder>/scripts/post_review.py 31
```

This creates an owner-only run folder under the canonical data root and an empty `body.md`, and prints that absolute filename. Fill the created file with the finished report. A read-only reviewer that cannot create or fill the file returns `cannot-post: no-permission` with its report; do not broaden its tools silently (advisory, agent judgment). Then:

```text
python3 -I <skill folder>/scripts/post_review.py 31 --body-file <created body.md>
```

The PR number is the only positional argument and `--body-file` the only accepted option. The script derives the repository from the checkout's `origin` GitHub remote; `--repo`, `--web`, `--edit-last` and abbreviated flags are rejected. GitHub SSH and HTTPS remotes are accepted; other hosts and credential-bearing URLs are refused. Its internal fixed argv pins `github.com`. Owner-checked descriptor traversal refuses symlinked Git metadata and special files. Linked `.git` files must point outside the worktree into a main repository's `.git/worktrees/<name>`, with matching `commondir` and `gitdir` back-pointer; internal fake Git directories are rejected.

The body must be a regular owner-only file, at most 64 KiB, inside its private run folder. Descriptor traversal refuses symlinks and resolved-path escapes. Its exact first line must be:

```text
<!-- fnl-review kind=code head=0123456789abcdef0123456789abcdef01234567 verdict=APPROVE -->
```

`kind` is `code`, `security`, `docs` or `ui`, the head is forty hex digits, and the verdict is `APPROVE` or `REWORK`; `post_review.py` refuses the retired ` lane=yes` suffix and a relayed `kind=docs` or `kind=ui` comment (the relay receipt records code and security only). Content beyond that first line is not inspected. A comment in a public repository is public. Keep report content out of telemetry (advisory, agent judgment).

Only `gh pr view` and `gh pr comment` run, with fixed argv and no shell. The child environment allows only approved `GH_TOKEN`/`GITHUB_TOKEN` injection, locale values, canonical account `HOME`, fixed system `PATH` and disabled prompts/update notices. Ambient host, repository, enterprise token, proxy, socket, config and loader overrides are excluded, with one exception: inside a Codex sandbox with its network proxy on (`CODEX_NETWORK_PROXY_ACTIVE` set), `HTTPS_PROXY` is kept when it is exactly `http://` to a loopback address with a port and no credentials, query, whitespace or path beyond a bare `/`, because that sandbox reaches the network only through Codex's own loopback proxy; TLS still runs end to end through the tunnel. `gh` is selected from `/opt/homebrew/bin`, `/usr/local/bin` or `/usr/bin`, with a resolved installation path owned by the user or root and no group/other writable components; workspace and temporary executables cannot be selected through `PATH`. View calls receive closed stdin. The wrapper checks the current PR head, passes already checked bytes on stdin (never asks gh to reopen the body path), posts once and observes the body afterward. Exit 0 means prepared or observed posted; exit 1 prints exactly `cannot-post: no-cli|no-network|no-auth|no-permission|other`, choosing one reason; exit 2 refuses invalid input. After an uncertain post, do not retry automatically: inspect the PR first (advisory, agent judgment). The wrapper stores no token, host setting or event; its only receipt is the relay receipt below. After observing a successful post, it deletes that run's `body.md` and folder. Failed or unobserved posts retain the private draft for manual inspection and deletion; there is no automatic retry. The draft is report content, not a metadata receipt. `posting_verified` requires explicit unedited-comment evidence and rejects a second-line relay attribution, including when reviewer and coordinator share a login.

Enforcer: the coordinator’s relay policy (advisory, agent judgment for reporting once); `post_review.py` and the metrics schema for the relay receipt. On every relay, pass `--relay-reviewer FAMILY --relayed-by FAMILY --relay-authority standing-code|lease-security|owner-pr` with the body path written out ([relay-and-posting-setup.md](relay-and-posting-setup.md) "Relay"); after the observed post the wrapper leaves one relay receipt through `record.py`, only with metrics consent, and `status` counts it. A relay posted without these options is not counted. A cannot-post report may be relayed only once per run when the repository's existing approval authorizes that kind of relay. Explain the exact missing capability and the `setup` repair to the user. Relay never verifies the reviewer's own posting identity and never becomes the normal path. The wrapper grants no posting or relay authority; approved host permissions and the repository's adoption govern that authority.
