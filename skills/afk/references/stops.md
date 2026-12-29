# Stops while the user is away

`<script>` is `afk.py` from `delegate`, as in `SKILL.md`. Blocking stays the host's job (its permission rules, auto mode and sandbox); these steps settle the places where an agent would otherwise wait for the user (docs/specs/afk-decider.md).

## Start lines

Read the start summary's Claude Code lines: add the printed allow rules with `/permissions` so the lease commands never prompt, copy the `Lease commands:` and `End a turn:` lines as the exact form of every `afk.py` command: `<script>` written out as this install's absolute path, arguments without spaces (labels and notes in words joined by hyphens), no shell variable, `;`, `&&`, pipe, quotes or `$`. On Claude Code the afk permission hook allows a lease command without a prompt only in that form (hook), so a variable form of `log --kind idle` leaves the turn unable to end; `check --argv-json` needs quotes and passes without a prompt only through the printed allow rules, and on a `Warning:` line tell the user before they leave that nothing on the host blocks credential reads until `/setup afk` adds the native deny rules (advisory (agent judgment)).

## End a turn

Outside coverage or in worker mode the stop hook lets a turn end. When the repository registry names a coordinator, the hook holds only that session. An absent coordinator or unreadable registry keeps the default hold. In a session the hook holds, every item of this repository's queue must be done or parked: then record `python3 -I <script> log --kind idle --session <Session id>`, the Session id the session start printed, exactly as the start summary's `End a turn:` line gives it: `<script>` written out as its absolute path, alone, with no shell variable, `;`, quotes or other shell syntax, the only form the afk permission hook allows without a prompt (hook). The script refuses `idle` while an item is open (it names them) and before `goal` built a queue; once the lease has ended it accepts. A `parked` record closes one item (`--item <n>`), not the turn: go on with the next item. Before logging `idle`, first add the next backlog items, as [lease-rules.md](lease-rules.md) says; `idle` is allowed when no backlog item can be done or `goal` refuses more items. On Claude Code the afk stop hook sends a turn back once unless this session wrote an `idle` record since its last stop for this repository at its current queue revision, so a record made before another session added an item no longer counts; it lets the turn end when the lease has ended or its setup changed, since Lease hours is the only limit (hook, `FNL_AFK_STOP=off` disables it). The next stop after that one block passes, so the self-paced loop and the host goal are what bring the agent back (advisory (agent judgment)); elsewhere recording `idle` is advisory too.

## Ending the lease

Only the user's `/afk stop` runs `stop --all`, which ends the lease for every covered session. Plain `stop` is refused.

## Permission prompts

On Claude Code the afk permission hook denies a host permission prompt in a covered repository with a fixed message ending in `Request digest: <64 hex>`. Take it up "Decide" with two options (1 run it, 2 park it); "Where it must stop" parks it instead. A rung that settles on 1 records `--approve-request <digest>` on its `log --kind decision` attempt; then retry the same request once, unchanged, from the same folder (hook: the approval is used once and expires after 30 minutes or with the lease). A second denial of the same request says to park it: record `log --kind parked` and move on. Both messages also give the plain form a lease command needs; a denied `afk.py` command is retried in that form, not taken up "Decide". `check` never uses a permission approval. Blocking stays the host's job: its permission rules, auto mode and sandbox.

When the host's auto mode refuses an action under a live lease, do not take its offer to ask the user, and never retry the action another way. Record `log --kind parked`, name it once in the closing report without a question or buttons, and take the next item (advisory, agent judgment).
