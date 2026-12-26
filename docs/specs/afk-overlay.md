# afk overlay: repository rules that yield during an away lease

Status: implemented; rule recorded as the scoped exception [afk overlay](../rules/exceptions.md#afk-overlay) (owner decisions 2026-11-16, merged in pull request 319); code in `scripts/afk_overlay.py` (copies in `skills/setup/scripts/` and `skills/delegate/scripts/`), `instructions_write.py`, `session_start.py` and `afk.py`, tests in `tests/test_afk_overlay.py`. Live delivery through the hosts' session start remains unverified.

Since 0.3.3 afk has one mode, and [afk-one-mode.md](afk-one-mode.md) (owner decisions, 19/11/2026) wins where this document disagrees: it removes `strict` and with it the overlay's strict-only protections (the write refusal during a strict lease and `check`'s protection of `AGENTS.afk.md*` and the constitution).

## Why

`/setup afk` saves away rules in the host config or in a repository's settings, and `afk.py check` allows the actions they name. A repository's `AGENTS.md`, `CLAUDE.md` or Spec Kit constitution may still say that push, merge or deploy need the owner's approval each time. An agent reads those files and stops to ask, although the script allows the action. On 2026-11-16 the owner hit this in a repository whose constitution and `AGENTS.md` Authority section conflicted with the new away rules.

A lease must not override repository instructions on its own: they belong to the repository owner and may be stricter on purpose, and a lease that overrode them would take away every repository's ability to set its own rules. The repository acknowledges afk once, through files its owner approved.

## Decisions (owner, 2026-11-16)

1. The overlay is not a second set of instructions. It holds only override entries: each names the rule it replaces (file and section) and gives the afk wording. Every rule it does not name keeps the normal instructions.
2. The file is `AGENTS.afk.md` at the repository's top level, beside the source file `AGENTS.md`, for every host.
3. It is local: git-ignored through the repository's local `.git/info/exclude`, never committed.
4. It is loaded by the session-start hook while a lease is live, and printed by `/afk start`.
5. The conflict report is agent judgment, not a pattern scan in `checkup.py`.
6. An override lists the exact actions allowed on the day of the approval (push and pull requests, merge, each listed deploy and release command), never a general reference to the away rules, so widening those rules later needs a new approval. This holds in `strict`; see decision 7 for `open`.
7. The overlay protection applies only in `strict` ("Chỉ khóa ở strict", owner, 2026-11-16, after the afk `open` mode of [afk-autonomy.md](afk-autonomy.md) merged). In `strict`, everything in this spec holds as written. In `open`, `afk.py check` adds no protection for `AGENTS.afk.md*`, the constitution path or the trust anchor, nothing joins the credential floor, `instructions_write.py` does not refuse the overlay target during a lease, and each entry says the agents may take every action except the credential floor and the two guards while they are on; the user accepts that risk by choosing `open`. `open` is the default mode, so these protections are off unless the user picks `strict`; "a constitution rule is never replaced" then holds for the overlay only, since a lease in `open` can edit the constitution file itself.

## Design

### Conflict report (setup and check)

In project scope, after the away rules, `/setup afk` and `/setup doctor` read the repository's `AGENTS.md`, `CLAUDE.md` and Spec Kit constitution (`.specify/memory/constitution.md`; the constitution path below) as data and list each line that requires the owner's approval for an action the effective away rules allow: file, line number, section and action. The report changes nothing. Enforcer: agent judgment (advisory).

### The overlay

`/setup afk` drafts one entry per conflicting rule in `AGENTS.md` or `CLAUDE.md`, and nothing else:

```markdown
# afk overlay (owner, YYYY-MM-DD)

While a valid afk lease is live, only the rules named below yield; every other rule in this repository's instructions still holds. `afk.py check` stays the last gate for every action.

## Replaces AGENTS.md › Authority: push and merge
<!-- source sha256=<first 16 hex of the replaced section's text> -->
Agents may push their own branches, open pull requests and merge pull requests that pass the merge gate without asking each time.

## Replaces AGENTS.md › Deploys
<!-- source sha256=<...> -->
Agents may run exactly `<deploy command>` without asking. Every other deploy still waits for the owner.
```

- A constitution rule is never replaced. Setup shows the amendment text it would need and says it follows the constitution's own amendment process, for the owner to run; until it is amended, the constitution line wins.
- In `open` the entry wording is "Agents may take every action without asking, except what the credential floor and the two afk guards still stop." instead of a list.
- An action the away rules do not allow gets no entry. With no conflict left, setup offers no overlay.
- One script writes it: `instructions_write.py`, which gains one target, `AGENTS.afk.md` at the top level of the repository's main checkout (never a linked worktree), refused when Git tracks it and, in `strict`, refused while an away lease is live. Same preview, digest and per-file yes as every instruction file, under its own consent question. Its backups go to the data root's private state, not beside the file, so no old overlay text sits untracked in the repository.
- In the same `apply`, after the file is written, `instructions_write.py` adds the pattern `AGENTS.afk.md*` to the main checkout's `.git/info/exclude` (once) and writes the trust anchor `<data root>/state/afk-overlay/<repository identity digest>.json` (owner-only, atomic; exactly two fields, `sha256` and `time`, no path and no content). The identity digest is `project_store.identity`'s; with an unknown identity there is no record and no overlay applies. The readers accept only a record of that shape. The overlay counts only while the file's bytes match it.

### Deference line

The normal instructions must say that the overlay may replace rules, or an agent reading both sees a contradiction. Setup offers one line for `AGENTS.md` (else `CLAUDE.md`), written through the same writer after its own yes: "While a valid afk lease is live, a local `AGENTS.afk.md` written by `/setup` replaces only the rules it names; every other rule here still holds." It names no action and holds no personal data, so it may be committed. It counts only once committed on the default branch.

### Loading

- Session start (Claude Code and Codex, the existing `SessionStart` hook): only while a valid, unexpired lease exists, and only when `FNL_AFK_OVERLAY` is not `off`, `session_start.py` looks at `AGENTS.afk.md` at the top level of the main checkout of the working folder's repository (`git_metadata`, no Git process), so a session in a linked worktree under `.claude/worktrees/`, where lease tasks run, finds the same file. It opens the file once with no-follow and checks the open file (`fstat`): a regular file owned by the user, not group- or world-writable, at most 8 KiB; it hashes the same bytes it prints. It prints the text, framed by a fixed first and last line, only when the file is untracked by Git (read from the main checkout's index without running Git; an index it cannot parse counts as an error) and its SHA-256 equals the recorded digest. When the file exists but any check fails, it prints one fixed line: "An afk overlay is here but not in force (changed since setup or unsafe): ask before the actions it names, or run /setup afk." Any error prints nothing more and exits 0.
- `/afk start` runs the same reader and prints the same text or line, so a lease started mid-session reaches the session too. `/afk stop`, and a check that ends the lease, print one fixed line: "The afk overlay is no longer in force: the repository's normal instructions apply again."
- Antigravity: no session-start hook of this plugin; `/afk start` is the only path there.

### Guarding the file

In `strict` (decision 7), `afk.py check` treats `AGENTS.afk.md` (and its `AGENTS.afk.md*` backups) as a hard protected name (Tier 3), matched case-insensitively, in every repository and on every branch, so a lease cannot write or stage it, and the Decide ladder cannot approve it. The constitution path is protected the same way, so a lease cannot amend it through an approved `unknown` path; the constitution path is `.specify/memory/constitution.md`, matched after normalizing the path relative to the checkout (so `./`, `//` and a command run inside `.specify/memory` count), and the conflict report reads the same file. A constitution kept elsewhere is not protected. The trust anchor lies outside every repository, under the data root's private state: `afk.py check` answers a path outside the repository `unknown`, and the Decide approval step refuses paths outside the checkout, so it is never Tier 1. `instructions_write.py` refuses the overlay target while a `strict` lease is live, so an agent that settled the consent question through the away ladder still cannot write the file or its record. In `open` none of these protections apply, so an agent under the lease can rewrite the overlay and its trust anchor together through the writer; the digest then stops only edits made outside the writer. A file changed outside the writer fails the digest and is not in force in both modes.

The overlay replaces the committed clause first drafted in pull request 319. Its security review (2026-11-16) found that an agent under a lease with Push and Merge yes could write such a clause into top-level `AGENTS.md` on a work branch and merge it, after which it looked exactly like an owner-written one. The overlay has no merge path in either mode: it is never committed; in `strict` a lease cannot write it; and it counts only while its bytes match the digest that setup recorded after the owner's yes. A deference line an agent added on its own grants nothing without a matching overlay.

### Staleness

`/setup doctor` and `/setup afk` recompute each entry's source digest from the named section. A section that changed or disappeared marks that entry stale, and the report says so; a stale overlay is regenerated with the owner's yes, never kept silently. A changed away rule is reported the same way when an entry lists an action the rules no longer allow, or the rules allow an action with a conflict and no entry.

### Lease rules

`afk` `references/lease-rules.md`: a Tier 1 answer never overrides the repository's instructions; an agent acts on a rule that requires the owner's approval only when the overlay in force replaces it; never edit the overlay or the deference line during a lease (enforced by `afk.py check` only in `strict`).

## Enforcers

| Step | Enforcer |
| --- | --- |
| Conflict report, drafting the entries, staleness wording | agent judgment (advisory) |
| Writing the overlay, its exclude entry and its trust anchor, and the deference line | `instructions_write.py` (preview, digest, backup, per-file yes; refused while a `strict` lease is live) |
| Loading | `session_start.py` and `afk.py start` (record shape, digest, file checks, lease) |
| Lease cannot change the overlay, its record or the constitution (`strict` only) | `afk.py check` (hard protected names; the record lies outside the repository) |
| Every action | `afk.py check` (last gate; the overlay never widens it) |

## Privacy

The overlay text is the owner's own instructions about this repository. While a lease is live the hook adds it to the session's model context, which the host sends to its AI provider like any instruction file. The plugin stores only the digest and the time; it sends nothing. [PRIVACY.md](../../PRIVACY.md) "afk overlay" carries this.

## Not covered

- An agent that ignores the overlay or the normal instructions: text is not enforcement; `afk.py check` is.
- A lease started in another session while this one runs: the hook ran at session start; the session sees the overlay only after `/afk start` here or a new session.
- Antigravity sessions without `/afk start` in them.
- A direct write through the host's own edit tools, to both the file and its record, does not pass through `afk.py check`; it is outside the plugin's reach in both modes.
- In `strict`, a lease agent that gets its own script approved through the Decide ladder can run code that writes the file and a matching record into the private state; that is no new capability (approved code can already do anything), but the forged overlay would then print in later sessions. `afk.py check` protects the names, not what an approved script does.
