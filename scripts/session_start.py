#!/usr/bin/env python3
"""SessionStart reminder for Claude Code and Codex; fail open, exit 0.

In worker mode (a run `delegate_env.py` launched; docs/specs/worker-mode.md) it prints one fixed line and nothing else.
After the reminder it prints the plugin's state from local files only: the
delegation mode, roles and posting state, cached quota and this project's open ledger
dispatches (per-family words only for the families the host config lists as present), a fixed warning when the repository's main checkout is off its default
branch and, when available, this session's fresh context counts. The coordinator advisory prints a validated host and
UTC timestamp, age and stale status for another session's holder record. The state summary uses fixed words and capped integers because
the hook also runs in untrusted repositories.
One scoped exception: while an away lease is live, the afk overlay the owner approved for this repository (its bytes
must match the recorded digest; see `afk_overlay.py`).
The context probe gets the host's own session id only when it is a lowercase UUID. On compact starts, the hook also
shows this session's saved handover or a notice with a read command when needed.
It makes no network call. Claude Code's opt-in output check can trim expired records and
write and remove a built-in sample. On macOS, creating the store can call tmutil.
"""

import json
import math
import os
import re
import shlex
import sys
from pathlib import Path

MODES = ("manual", "suggest", "auto")
# Cache key in `quota_probe.py` -> the family name printed.
FAMILIES = (("claude", "claude-code"), ("codex", "codex"), ("agy", "antigravity"), ("zcode", "zcode"))
# Family names in fixed order; per-family words print only for the families `present_families` returns.
ALL_FAMILIES = ("claude", "codex", "antigravity", "zcode")
QUOTA_FAMILY = {"claude": "claude", "codex": "codex", "agy": "antigravity", "zcode": "zcode"}
# The only id shape printed for the context probe; anything else prints nothing.
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
OPEN_CAP = 99


# The skills marked `disable-model-invocation: true` (tests/test_session_start.py keeps this list equal to the folders).
USER_ONLY = ("help", "setup", "afk", "update")
USER_ONLY_LINE = (
    "User-only skills (" + ", ".join(USER_ONLY) + ") are for the user to type; never call them "
    "with the Skill tool. Answer questions about this plugin by reading the help skill's references{route}; "
    "when a user-only skill is needed, tell the user the command to type (advisory, agent judgment).\n")
ROUTE_CLAUSE = ", route coding work through coding-router and second opinions through advisor"


def user_only_line(routing):
    return USER_ONLY_LINE.format(route=ROUTE_CLAUSE if routing == "on" else ", get second opinions through advisor")


COMPACT_TITLE = (
    "\nAfter compaction (advisory): if this session's title is stale, rename it in the session-start title format, "
    "then continue from the handover.\n")
COMPACT_TITLE_WITH_HANDOVER = (
    "\nAfter compaction (advisory): rename a stale title using your session-start title format.\n")
COMPACT_DELEGATION = (
    "\nDelegation (advisory): follow the auto host role above. Send reviews to another agent family when present. "
    "Accept on receipts. Run verify_claim.py or checks.py run --dispatch only if the delegate's sandbox cannot. "
    "In suggest, offer before several independent tasks. Start runs in the host's background mode, never "
    "`( … ) &` or nohup; use the label from `ledger.py start`.\n")
COMPACT_CHAR_LIMIT = 4350  # Allow for 52 additional characters in the shared host role rules.
# Claude Code previews above about 10,000 characters; Codex spills above 2,500 tokens (UTF-8 bytes / 4).
COMPACT_BYTE_LIMIT = 9500
COMPACT_TITLE_FORMAT = "Session title format: `<emoji> <project> <scope>: <activity>`. Rules: `tidy`.\n"


def delegation_word():
    try:
        from mode import effective
        value = effective(keys=("delegation_mode",), gate_opt_in=True)["delegation_mode"]
        return value if isinstance(value, str) and value in MODES else "unknown"
    except Exception:
        return "unknown"


def present_families(text=None):
    """The families the resolver's source lines (`decision_matrix.py summary`) or `## Agents on this machine` lists as
    present, in fixed order.

    All four when neither lists one, or on any error, so a missing or broken config hides nothing.
    """
    try:
        import decision_matrix
        import review_config as config
        if text is None:
            text = config.host_text()
        if not isinstance(text, str):
            raise ValueError("host")
        found = set(config.present_families(text))
        facts, _ = config.facts(text, decision_matrix.load_source(text))
        found |= facts["lined"]
        return tuple(family for family in ALL_FAMILIES if family in found) or ALL_FAMILIES
    except Exception:
        return ALL_FAMILIES


def roles_words(families=ALL_FAMILIES, text=None):
    """Read canonical roles once; render only closed enumerations, never config text."""
    keys = ("code review", "security review", "judge")
    try:
        import review_config as config
        if text is None:
            text = config.host_text()
        if not isinstance(text, str):
            raise ValueError("host")
        import decision_matrix
        roles, posting = config.read_roles(text, decision_matrix.load_source(text)), config.posting_states(text)
        parts = []
        for key in keys:
            allowed = ("host", "jev") if key == "judge" else ALL_FAMILIES
            value = roles.get(key, "host" if key == "judge" else "unassigned")
            word = value if isinstance(value, str) and value in (*allowed, "unassigned") else "unknown"
            # Jev was retired (owner decision, 26/11/2026): `judge.py` reads `Judge: jev` as host, and so does this line.
            word = "host (jev retired)" if key == "judge" and word == "jev" else word
            parts.append(f"{key} {word}")
        # The ui-review role (28/11/2026) prints only when assigned, so the line is unchanged without it.
        for key in ("ui review", "docs review"):
            owner = roles.get(key)
            if owner is not None:
                parts.append(key + " " + (owner if isinstance(owner, str) and owner in ALL_FAMILIES else "unknown"))
        posts = []
        for family in families:
            value = posting.get(family, "unverified")
            word = value if isinstance(value, str) and value in ("yes", "no", "unverified") else "unknown"
            posts.append(f"{family} {word}")
        # A matrix line that still names the retired navigator role is read as advisor (0.4.0) and named once here; an
        # invalid matrix sets no role, so it names none.
        import assignments
        matrix = assignments.parse(text)
        if matrix.state == 'valid' and matrix.retired:
            parts.append("navigator retired, read as advisor")
        return "; ".join(parts) + "; posting " + ", ".join(posts)
    except Exception:
        return ("code review unknown; security review unknown; judge unknown; "
                "posting claude unknown, codex unknown, antigravity unknown, zcode unknown")


def assignments_line(text=None):
    """One fixed line with a count only, and only while the resolver's source routes (`decision_matrix.py summary`)."""
    try:
        import review_config as config
        if text is None:
            text = config.host_text()
        import decision_matrix
        count = config.matrix_agents(text, decision_matrix.load_source(text)) if isinstance(text, str) else None
        if type(count) is int and 0 <= count <= 8:
            return f"Assignments: {count} agents set; dispatch with route_pick.py's model and effort\n"
    except Exception:
        pass
    return ""


# The word printed for each state of `quota_probe.quota_state`, the one quota decision routing and the merge check use.
QUOTA_WORDS = {"ok": "ok", "unknown": "unverified", "out": "out"}


def family_quota(probe, agent, labels, lines, configured, current):
    """One fixed word from the shared quota decision and, when measured, the lowest remaining percent (display only).

    `limited` is a live rate-limit marker; the percent is the lowest pool of the fresh readings, never the decision."""
    family = QUOTA_FAMILY[agent]
    markers = [line for line in lines if probe.MARKED.fullmatch(line)]
    if markers and probe.quota_state(markers, family, current=current) == "out":
        return "limited", None
    word = QUOTA_WORDS[probe.quota_state(lines, family, configured=configured.get(family), current=current)]
    fractions = []
    for entry in labels.values():
        if not probe.fresh(entry, current):
            continue
        for group in entry["groups"]:
            fraction = group["remaining_fraction"]
            if not isinstance(fraction, (int, float)) or isinstance(fraction, bool) or not math.isfinite(fraction):
                raise ValueError("fraction")
            fractions.append(fraction)
    if word == "unverified" or not fractions:
        return word, None
    return word, min(100, max(0, int(min(fractions) * 100)))


def quota_words(families=ALL_FAMILIES):
    try:
        import quota_probe as probe
        # One coherent view (codex-installs.md): the recorded installs and the cache are read under a shared lock,
        # so a setup change cannot pair a rebound install with its previous home's reading.
        with probe.state_folder(shared=True) as folder:
            configured = probe.configured_labels()
            cache = probe.read_cache(folder)
            limits = probe.limit_markers(folder)
            unlimited = probe.no_limits(folder)
            lines = probe.status_lines()
        if not isinstance(cache, dict) or not isinstance(limits, dict):
            return "unknown"
        current = probe.now()
        parts = []
        for agent, name in FAMILIES:
            labels = cache.get(agent)
            no_plan = agent == "claude" and bool(unlimited)
            if QUOTA_FAMILY[agent] not in families or (not labels and agent not in limits and not no_plan):
                continue
            word, percent = family_quota(probe, agent, labels or {}, lines, configured, current)
            parts.append(f"{name} {word}" + (f" {percent}%" if percent is not None else ""))
        return ", ".join(parts) or "no reading"
    except FileNotFoundError:
        return "no reading"
    except Exception:
        return "unknown"


def capped(count):
    return f"{OPEN_CAP}+" if count > OPEN_CAP else str(count)


def open_dispatches():
    """This project's open ledger dispatches, those past their budget and those open for more than a day, as `parallel_slots` scopes them; else unknown."""
    try:
        from parallel_slots import status
        state = status(os.getcwd())
        if state["scope"] is None:
            return "unknown outside a repository"
        opened, stale, old = state["open"], state["stale"], state["day_old"]
        if any(type(count) is not int or count < 0 for count in (opened, stale, old)):
            return "unknown"
        hint = ((f", {capped(stale)} past budget" if stale else "")
                + (f", {capped(old)} open for more than a day" if old else ""))
        hint += "; ledger.py stale previews old ones to close" if hint else ""
        return f"{capped(opened)} open in this project{hint}"
    except Exception:
        return "unknown"


def parallel_words(families=ALL_FAMILIES):
    try:
        from parallel_slots import summary
        return summary(os.getcwd(), families=families)
    except Exception:
        return "unknown"


AWAY_LINE = ('Away mandate active: never ask or wait for the user; afk "Decide" settles it. Before other work, load the '
             'afk lease rules and run afk.py goal for this repository. Run afk.py lease commands alone as python3 -I '
             '<its absolute path> <command> [args]: no shell variable, ;, quote or other shell syntax.\n')
# A delegated run (`delegate_env.py` passes FNL_DISPATCH_ID) holds one brief, not the lease: its coordinator checks
# actions, and in the run's own sandbox `afk.py` cannot read the lease and answers Tier 3 for everything.
AWAY_RUN_LINE = ('Away mandate active, and this is a delegated run: follow its brief and never ask or wait for the user. '
                 'Do not load the afk lease rules or run afk.py: the coordinator that started the run does that.\n')


def away_line():
    """The fixed away line only when a live lease covers this working repository."""
    try:
        import time
        import away_lease
        if away_lease.covered_lease(os.getcwd(), time.time()) is None:
            return ""
        return AWAY_RUN_LINE if os.environ.get("FNL_DISPATCH_ID") else AWAY_LINE
    except Exception:
        return ""


def overlay_lines():
    """While a valid lease is live: the afk overlay in force for this repository, or its fixed not-in-force line.

    For the ninth scoped exception (docs/specs/afk-overlay.md), use only the bytes of a
    local, untracked `AGENTS.afk.md` whose SHA-256 equals the trust anchor the owner approved. Any error prints nothing.
    """
    try:
        import afk_overlay
        return afk_overlay.lines(os.getcwd())
    except Exception:
        return ""


CHECKOUT_LINE = ('The main checkout is not on its default branch: keep it on the default branch and work in a worktree '
                 '(commit-messages "Branches").\n')
ORIGIN_HEAD = "ref: refs/remotes/origin/"


def checkout_line():
    """The fixed line when the main checkout of the working directory's repository is off its default branch.

    Reads Git metadata through the no-follow, owner-checked readers (no Git process); prints no name or path.
    An unknown default (no symbolic `refs/remotes/origin/HEAD`) or any error prints nothing.
    """
    try:
        from git_metadata import bounded, git_dirs
        _, common = git_dirs(os.getcwd())
        default = bounded(common / "refs/remotes/origin/HEAD", 4096).decode("utf-8").strip()
        if not default.startswith(ORIGIN_HEAD) or not default[len(ORIGIN_HEAD):]:
            return ""
        head = bounded(common / "HEAD", 4096).decode("utf-8").strip()
        return "" if head == "ref: refs/heads/" + default[len(ORIGIN_HEAD):] else CHECKOUT_LINE
    except Exception:
        return ""


def release_flow_line(cwd=None):
    """Print the effective preferences and the saved stage's fixed next action."""
    try:
        from project_progress import RELEASE_STAGE_NEXT, find_root, release_flow, saved_release_stage
        cwd = cwd or os.getcwd()
        flow = release_flow(find_root(cwd))
        release, build = flow['release-branch'][0], flow['dev-build'][0]
        if 'on' in (release, build):
            line = f"Release flow: release branch {release}"
            if build == 'on':
                line += ", dev build on"
            if release == 'on':
                saved, age = saved_release_stage(cwd, flow)
                if saved is not None:
                    stage = saved['stage']
                    line += f"; {stage}{age}. {RELEASE_STAGE_NEXT[stage]}"
            return line + '\n'
    except (OSError, ValueError, ImportError):
        pass
    return ""


def state_block(cwd=None, *, away=None):
    # Read the host text once; when the reader is unavailable each line falls back to its own fixed words.
    try:
        import review_config
        text = review_config.host_text()
    except Exception:
        text = None
    families = present_families(text)
    return ("\nPlugin state (local files; fixed words and counts only)\n"
            f"Delegation mode: {delegation_word()}\n"
            f"Roles: {roles_words(families, text)}\n"
            f"{assignments_line(text)}"
            f"Quota (cached): {quota_words(families)}\n"
            f"Open ledger dispatches: {open_dispatches()}\n"
            f"Parallel slots: {parallel_words(families)}\n"
            f"{away_line() + overlay_lines() if away is None else away}"
            f"{release_flow_line(cwd)}"
            f"{checkout_line()}")


WORKER_LINE = ("Delegated run: follow the brief; skip coding-router; do not run merge_check.py or gh pr; "
               "the coordinator owns gates and reviews. In a delegated run, run every command in the foreground. "
               "Never start a background command or end your turn while one runs. Commit before you report.\n")


def worker():
    """Worker mode (docs/specs/worker-mode.md): a valid FNL_DISPATCH_ID and FNL_RUN_ROLE=worker; any error is not."""
    try:
        from run_env import worker_mode
        return worker_mode() is True
    except Exception:
        return False


def startup_event():
    try:
        import select
        if sys.stdin.isatty():
            return {}
        try:
            ready = bool(select.select([sys.stdin], [], [], 0.5)[0])
        except (OSError, ValueError, TypeError):
            ready = True  # a stream without a descriptor is read directly
        if ready:
            raw = sys.stdin.buffer.read(64 * 1024 + 1)
            if len(raw) <= 64 * 1024:
                event = json.loads(raw.decode("utf-8"))
                if isinstance(event, dict):
                    return event
    except Exception:
        pass
    return {}


def byte_size(text):
    return len(text.encode("utf-8"))


def handover_read_command(session):
    script = Path(__file__).resolve().with_name("handover_state.py")
    return f"python3 -I {shlex.quote(str(script))} read --session {shlex.quote(session)}"


def unreadable_handover(command):
    # Keep the transcript marker in handover_state.py in sync. This also handles a failed import of that module.
    return f"\nSaved handover could not be read. Retry: {command}\n"


def compact_output(rules, state, away, session, cwd):
    from handover_state import (CODE_PROMPT, HANDOVER_TITLE, INCOMPLETE_NOTICE, INCOMPLETE_TITLE,
                                NO_HANDOVER, RECOVERY_PREFIX, handover_code, session_snapshot)

    reminders = ""
    if delegation_word() != "manual":
        reminders += COMPACT_DELEGATION
    try:
        snapshot = session_snapshot(session, strict=True)
        unreadable = False
    except Exception:
        snapshot = None
        unreadable = True

    command = handover_read_command(session)
    heading = code = ""
    if snapshot is not None:
        handover = snapshot[1]
        code = f" Code {handover_code(handover)}{CODE_PROMPT}"
        heading = f"\n{HANDOVER_TITLE}{code}\n"
        full = heading + handover
    elif unreadable:
        full = unreadable_handover(command)
    else:
        full = f"\n{NO_HANDOVER}\n"

    outputs = ""
    try:
        from output_store import compact_outputs
        cwd = Path(cwd) if isinstance(cwd, str) and os.path.isabs(cwd) else Path.cwd()
        # The compact reminder already covers titles. Reuse that space for the stored output list.
        compact_rules = "".join(COMPACT_TITLE_FORMAT if line.startswith("Name this session in its first turn")
                                else line for line in rules.splitlines(keepends=True))
        # Add exactly the code prompt to the list budget when a handover has one.
        budget = COMPACT_CHAR_LIMIT + len(code) - len(compact_rules + state + COMPACT_TITLE + reminders + heading)
        if budget > 0:
            outputs = compact_outputs(cwd, session, budget)
            if outputs:
                rules = compact_rules
    except Exception:
        pass

    # Save 52 bytes for the handover under the unchanged host cap. Keep the list's allowance independent.
    title = COMPACT_TITLE_WITH_HANDOVER if snapshot is not None else COMPACT_TITLE
    fixed = rules + state + title + reminders
    if outputs and byte_size(fixed + outputs + full) <= COMPACT_BYTE_LIMIT:
        return fixed + outputs + full
    if byte_size(fixed + full) <= COMPACT_BYTE_LIMIT:
        return fixed + full

    notice = full
    if snapshot is not None:
        raw = handover.encode("utf-8")

        def incomplete(shown, prompt=""):
            return f"{INCOMPLETE_NOTICE}{shown} of {len(raw)} bytes shown.{prompt} Read all: {command}\n"

        heading = f"\n{INCOMPLETE_TITLE}{code}\n"
        available = COMPACT_BYTE_LIMIT - byte_size(fixed + heading + incomplete(0))
        # Reserve the extra digits for the displayed byte count.
        room = available - (len(str(max(available, 0))) - 1)
        if room + len(str(max(room + 1, 0))) <= available:
            room += 1
        if room >= 500:
            clipped = raw[:room]
            end = clipped.rfind(b"\n")
            use_line_end = 2 * (end + 1) >= room
            excerpt = (clipped[:end + 1] if use_line_end else clipped[:-1]).decode("utf-8", errors="ignore")
            shown = byte_size(excerpt)
            if shown >= 500:
                return fixed + heading + excerpt + ("" if use_line_end else "\n") + incomplete(shown)
        notice = "\n" + incomplete(0, code)
    if byte_size(fixed + notice) <= COMPACT_BYTE_LIMIT:
        return fixed + notice

    # The maximum overlay plus the ordinary fixed text can exceed the host budget.
    # Preserve the recovery line and the away instructions, then use whole rule lines that still fit.
    first = RECOVERY_PREFIX + notice.lstrip("\n") + away
    room = COMPACT_BYTE_LIMIT - byte_size(first)
    rules_prefix = rules.encode("utf-8")[:max(0, room)]
    return first + rules_prefix[:rules_prefix.rfind(b"\n") + 1].decode("utf-8")


def main(argv=()):
    routing = "on"
    try:
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # support python -I
    except Exception:
        pass
    if worker():
        # A delegated run gets this one line and nothing else: never the id, state, router or handover text.
        try:
            print(WORKER_LINE, end="")
        except (OSError, UnicodeError):
            pass
        return 0
    try:
        from mode import effective
        routing = effective(keys=("routing",))["routing"]
    except Exception:
        pass  # an unavailable reader must keep the default reminder
    event = startup_event()
    session = event.get("session_id")
    valid_session = isinstance(session, str) and bool(session)
    compact = valid_session and event.get("source") == "compact"
    try:
        text = (Path(__file__).resolve().parent.parent / "rules/AGENTS.md").read_text(encoding="utf-8")
        if routing == "off":
            text = "\n".join(line for line in text.splitlines() if "coding-router" not in line) + "\n"
    except (OSError, UnicodeError):
        text = ("Read skills, references, briefs, handovers, host config and scoped instructions to the last line "
                "with the file-read tool in line ranges, never through a shell command or search excerpt.\n"
                "Invoke the delegate skill before handing work to another agent.\n")
        if routing == "on":
            text = "Use coding-router before coding or coordinating office documents, audio, video or HTML.\n" + text
    text += user_only_line(routing)
    state, health, away = "", "", ""
    cwd = event.get("cwd")
    try:
        state_cwd = cwd if isinstance(cwd, str) and os.path.isabs(cwd) else None
        if compact:
            away = away_line() + overlay_lines()
            state = state_block(state_cwd, away=away)
        else:
            state = state_block(state_cwd)
    except Exception:
        pass
    if "--output-cut-health" in argv:
        try:
            from output_cut_hook import health_line
            health = health_line()
        except Exception:
            pass
    try:
        from output_cut_hook import deadline
        import output_store as store
        if not store.run_scoped():
            with deadline(0.25), store.open_parent(lock=True, temporary=True) as (path, parent):
                with store.open_store(path, parent) as output:
                    store.trim(output, store.inventory(output), expire_only=True)
    except Exception:
        pass
    identity = f"Session id: {session}\n" if valid_session and SESSION_ID.fullmatch(session) else ""
    advisory = ""
    if valid_session:
        try:
            from handover_state import holder
            status = holder(os.getcwd(), session, advisory=True)
            if status.startswith("other "):
                advisory = f"Another session coordinates this repository ({status[6:]}). Ask the user before writing.\n"
            elif status.startswith("stale "):
                advisory = f"Repository holder is stale ({status[6:]}). Ask the user before writing.\n"
        except Exception:
            pass
    fixed = state + health + identity + advisory
    output = text + fixed
    if compact:
        try:
            print(compact_output(text, fixed, away, session, cwd), end="")
            return 0
        except Exception:
            try:
                notice = unreadable_handover(handover_read_command(session))
                byte_size(notice)  # A malformed session id cannot be used in the retry command.
                print(output + notice, end="")
                return 0
            except Exception:
                pass  # Keep the startup text even when the notice cannot be printed.
    elif valid_session:
        try:
            from context_snapshot import read as read_context
            context = read_context(session)
            if context is not None:
                output += (f"Context: {context['percent']}% of a {context['window']} window, "
                           f"read {context['age_seconds']}s ago (status line)\n")
        except Exception:
            pass
    try:
        print(output, end="")
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
