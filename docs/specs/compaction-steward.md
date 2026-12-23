> Retirement: `fnl-steward` is retired. Follow `tidy` Context pressure and its `context_steward.py` script; this document retains the historical design.

0.4.2 update: Claude Code and Codex compact automatically. Save handovers at milestones. The Codex handover reminder prompts a save and writeback, and the agent offers manual compaction only on request. The design below records the original steward decision and its advisory signals. See [Compaction nudge](compaction-nudge.md).


# Compaction steward (option B)

Status: implemented; option B: local handover storage, threshold decision and compact re-injection (release 0.1.10, package 2, pull request 99); real-host delivery remains unverified.

Decision: 2026-11-06, owner: option B of the compaction analysis, built on the
host thresholds of `compaction-threshold.md`. Option A (a central orchestrator
that every session must ask) is not built. Scope: this document; the Antigravity
hard stop and any new blocking hook are out of scope (see Open decisions).

## Goal

Make sure a session past the chosen threshold does not silently drift: the user
learns of it, a handover survives the compaction, and the next story can start
in a fresh session. A script decides; the model only judges "safe boundary?".

## Verified limits the design rests on

- No hook receives the context percentage (Claude Code gives it to the status
  line only), and no hook can start a compaction.
- `send_message "/compact"` between desktop sessions is not executed as a
  command. `claude -p '/compact' --resume <id>` is, headlessly. `agy -p
  '/compact'` is unproven.
- A coordinator in the desktop app can read another session's context with
  `get_usage(session_id)`. Nothing else reads it across sessions.
- The compaction summary is written by the host model; a script controls only
  when to ask and what is re-injected afterwards.

Context numbers can now come from the opt-in Claude Code and Antigravity status-line [context snapshot](context-snapshot.md); missing or stale readings never supply invented counts. Codex 0.167.0 exposes context telemetry through app-server and built-in TUI items, not an external JSON status-line command; this recorder does not cover it (vendor docs and pinned source, 07/11/2026; details in the snapshot spec).

## Parts

### 1. Handover state (F)

For 0.4.0, [coordinating host takeover](host-takeover.md) defines repository-scoped saves with `--repo <path>` and their priority within the cap. The session-only format and read lifetime below still apply.

`scripts/handover_state.py`, stdlib only, no network, no subprocess.

- `write --session <id> [--repo <code>]` reads UTF-8 text on stdin (at most 8 KiB;
  more is refused, never truncated) and stores it at
  `<data root>/state/handover/<sha256(session id)[:16]>.md`, mode 0600 in a 0700
  folder, atomically. At most 20 files; the oldest by mtime is removed first.
- `read --session <id>` prints the file when it exists, is owned by the user, is
  not a symlink, is a regular file at most 8 KiB, and is younger than 24 hours;
  otherwise prints nothing and exits 0.
- The text is the agent's own handover (goal, decisions, work in progress, next
  action). It stays on the machine; nothing in it enters metrics.
- Data root resolution, ancestors, symlink and ownership checks reuse
  `data_root.py`; a folder that fails them disables the feature (exit 0, no output).
- Enforcer: the script checks file safety and limits. That an agent writes the
  file is advisory (agent judgment), prompted by the PreCompact reminder.

### 2. Re-injection

No hook file changes: the existing `session_start.py` entry already runs on
`compact` in Claude Code (its matcher lists it) and on every start in Codex. However,
changing bundled scripts can also require renewed Codex trust even with unchanged declarations (normalized event/matcher/handler plus bundle-byte fingerprint, pinned `rust-v0.167.0` source, 07/11/2026). `session_start.py`
reads the hook input from stdin (bounded, 64 KiB); when `source` is `compact` and
a `session_id` is present it reads that session's saved handover. The whole compact
output fits 9,500 UTF-8 bytes. The stored-output list gives way first. When the
handover fits it appears verbatim under `Handover before compaction`. Otherwise
the heading marks it incomplete, and the hook prints a prefix, the byte count
shown and a command to read the original. The prefix ends at the last line
boundary that fits if it uses at least half the available room, or at the last
character boundary that fits. When less than 500 bytes of handover fit, only
the notice and command appear. A live afk overlay stays whole. If
the fixed output already exceeds the budget, the notice and read command go on
the first line, followed by the away instructions and overlay, with any room
left used for whole lines of the rules. Missing and unreadable handovers get
distinct notices, with a retry command for an unreadable one. The hook uses no
network and leaves output for other sources unchanged.

The handover heading, or the incomplete notice when it appears alone, gives
the first eight hex characters of the saved text's SHA-256 digest. It asks the
agent to state the code and next action in its first message (advisory).
`handover_state.py check --session <id>` reads the local Claude Code transcript
on demand. After the latest compact boundary it checks the plugin's received
SessionStart content and the first main-agent message with text. It returns
`not saved` for the missing notice, `cut` when delivery is incomplete, and
`received` or `not stated` for a complete handover depending on the reply.
Unavailable evidence exits 2 with a fixed message on stderr.

On the same `compact` input, when Delegation mode is not `manual`,
it first prints one fixed reminder of at most 500 characters and no data: under
`auto`, apply `delegate` "Keep or hand off" to each implementation task before code
reads, writes or branch and worktree creation. Under `suggest`, apply it before
starting multiple independent tasks. Send reviews and parallel work to another agent family when one is present, and
re-read `delegate` if its steps are not in context. A compaction drops the skill
body; in a small sample of 10 sessions (November 2026 usage events) runs handed to
other families fell from 1.37 to 0.70 per hour after the first compaction, with
confounds noted in the 0.2.1 backlog. Agent judgment enforces the behavior (advisory).
`precompact.py` text becomes: "Before compaction, write the handover (goal,
decisions, work in progress, next action) with handover_state.py write, then
write back decisions." Claude Code PreCompact stdout feeds summary instructions (up to 10,000 characters), not documented as added to model context. **On Codex a plain-text reminder does not reach the model**: PreCompact and PostCompact ignore plain stdout. Thus the agent must write the handover on `prepare`, before compaction (advisory, agent judgment); this reminder is no guarantee of a write.

SessionStart with `source: compact` is the documented delivery path on both hosts. Claude Code adds stdout to model context, including after compact; Codex 0.167.0 adds plain stdout or JSON `additionalContext` as developer context before the next model request. Codex SessionStart input includes `session_id`, nullable `transcript_path`, `cwd`, `hook_event_name`, `model`, `permission_mode`, and `source` (`startup`, `resume`, `clear`, `compact`, `fork`). Claude PostCompact receives `trigger` and `compact_summary`.

Sources: Claude Code [hooks](https://code.claude.com/docs/en/hooks.md) and [context-window docs](https://code.claude.com/docs/en/context-window.md), Codex [hooks docs](https://learn.chatgpt.com/docs/hooks) and pinned [rust-v0.167.0 source](https://github.com/openai/codex/tree/rust-v0.167.0), researched 07/11/2026. These verify vendor contracts only; live delivery/order of this plugin remains unverified.

### 3. Steward check (the threshold decision)

`scripts/context_steward.py check --used <tokens> --window <tokens>
--threshold <tokens> [--boundary yes|no|unknown]` prints one JSON line with
`action` and a one-sentence `reason`:

| Condition | action |
|---|---|
| used below the first band (default 85% of threshold) | `ok` |
| first band up to threshold | `prepare` (write the handover now) |
| used >= threshold and boundary `no` | `wait` (finish the unit of work first) |
| used >= threshold and boundary `yes` or `unknown` | `compact` (ask the user, or fresh session with handover when the story just closed) |

All numbers are integers in range; anything else is refused with exit 2 and a
fixed message. The CLI reads the first nudge band from the canonical host config as specified in `compaction-nudge.md`. The threshold is the one the user chose in `setup`; the steward
never invents one.

### 4. Steward agent

`agents/fnl-steward.md`, read-only (`disallowedTools: [Write, Edit,
NotebookEdit]`), model tier fast (host config decides the model). Input: a
session's title, used and window tokens (from `get_usage`, a status line, or the
user), and a short summary of the last turns. It (a) runs `context_steward.py
check`, (b) when the answer is `compact` and the boundary is not obvious, asks
Jev one narrow question through the user's `typesafe-ai` skill ("is this a safe
boundary to compact: yes / no / unknown", over the supplied summary only, spend
guard on), (c) reports the action and a ready-to-send message for the user. It
changes nothing and starts no session. Without Jev it reports `unknown`.
Jev informs; the script's table decides. Report a Jev use only with a validated
reply.

### 5. Skill text

`tidy` "Context pressure" names the steward, the `prepare`
action and who enforces what: the host enforces its threshold; the script
decides the action; the model judges the boundary; the agent writing the
handover is advisory. the load-sharing rule of `delegate` may call the steward for a
child session whose context it can read. `setup` explains the steward after
the threshold step and writes nothing new. README and `PRIVACY.md` (the
handover file: local, 0600, user's own text, never sent, 24-hour life).
CHANGELOG `Unreleased`.

## Not in scope

- A central orchestrator that sessions must consult (option A).
- Ordering `/compact` into another desktop session (does not execute).
- Antigravity `PreInvocation` hard stop (needs a new `CLAUDE.md` exception).
- Running `claude -p '/compact' --resume` automatically (a possible later,
  separate opt-in; untested against an interactively open session).
- New metrics events.

## Acceptance

1. `handover_state.py`: write/read round trip; refuses over 8 KiB, symlink,
   wrong owner, group/world-writable folder or file, expired file; keeps 20 files;
   exits 0 with no output on any failure of `read`.
2. `context_steward.py`: every row of the table, boundary values at the first band and
   100%, refusal of non-integers, negatives, zero window, used above window by
   more than 10x.
3. `session_start.py` with stdin `{"source":"compact","session_id":...}` prints
   the whole handover or an incomplete notice and exact read command within
   the byte budget, including with an 8 KiB live overlay. A missing or
   unreadable handover prints its own notice and no handover text. Other
   sources, absent ids and invalid or oversized input retain their output.
4. `fnl-steward` has the required front matter, forbids writes, and the skill
   text states each enforcer.
5. README and CHANGELOG updated; `check-references.py`, `claude
   plugin validate .` and the targeted tests pass.

## Open decisions

- Antigravity hard stop: owner has not approved a second blocking hook.
- Headless `claude -p '/compact' --resume` as an optional actuator: owner's call
  after the steward has run for a while.
- Whether `get_usage` readings may feed the steward automatically from a
  coordinator session: advisory use only in this version.
