#!/usr/bin/env python3
"""Claude Code PostToolUse hook: after a successful `gh pr merge`, remind the agent to clean up its worktree.

Reads one hook payload from stdin. When the event is PostToolUse for the Bash tool, the call was not
interrupted, any exit code the payload reports is 0, and the last command of the line is `gh pr merge`
(not `--auto`, `--disable-auto` or `--help`), it prints one fixed line as context for the agent. A failed
Bash call reaches the PostToolUseFailure event instead, so it prints nothing. One Bash call prints the
line at most once. The command text is tested in memory and discarded: it is never stored, logged or sent.
With a saved release stage, a second line suggests running `release_stage.py` to refresh it.
The hook stores nothing, always exits 0 and never blocks the session. After a merge it starts one detached
`ledger.py clean-worktrees --background` run of the `delegate` skill in the payload's working folder, which
removes the merged worktrees of finished delegated runs (`FNL_WORKTREE_CLEAN=manual` or `off` stops that); the
hook never waits for it.

The payload carries only the whole command's outcome, so the hook trusts it only where that outcome is
the merge's own: one line whose commands are joined by `;` or `&&` alone and whose last command is the
merge. It prints nothing for `||`, a pipe, a background `&`, a subshell or group, a redirection, a
command substitution, a line break, unbalanced quotes, a quote glued to other text, or a merge that is
not the last command. Quotes are removed from each word before the excluded flags are matched, as the
shell would, so `'--auto'` counts as `--auto`. It cannot
tell from the payload whether the shell ran with errexit off inside a sourced script, whether an alias or
function named `gh` replaced the real program, or whether a merge queue only queued the pull request.
"""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

OPERATORS = (";", "&&")  # the only separators whose last command decides the shell's exit status here
NOT_A_MERGE = ("--auto", "--disable-auto", "--help", "-h")
EXIT_KEYS = ("exit_code", "exitCode", "returnCode", "return_code")
MAX_COMMAND = 8192  # longer command text is not tested at all
LINE = ("fnl: a pull request merged. Finished delegated worktrees are being cleaned in the background "
        "(ledger.py clean-worktrees lists them). For your worktree, run worktree_sweep.py list and the two Git "
        "commands for a candidate. Rename the session after closing a spec, story or large pull request "
        "(tidy Titles, advisory). Ask the user once what to do with a worktree kept after its pull request merged, "
        "and say why it was kept (advisory).")
MANUAL_LINE = ("fnl: a pull request merged. With FNL_WORKTREE_CLEAN=manual, run ledger.py clean-worktrees for "
               "finished delegated runs. For your worktree, run worktree_sweep.py list and the two Git commands "
               "for a candidate. Rename the session after closing a spec, story or large pull request "
               "(tidy Titles, advisory). Ask the user once what to do with a worktree kept after its pull request "
               "merged, and say why it was kept (advisory).")
OFF_LINE = ("fnl: a pull request merged. FNL_WORKTREE_CLEAN=off keeps worktrees. Run worktree_sweep.py list and "
            "the two Git commands for a candidate. Rename the session after closing a spec, story or large pull "
            "request (tidy Titles, advisory). Ask the user once what to do with a worktree kept after its pull "
            "request merged, and say why it was kept (advisory).")
LEDGER = Path(__file__).resolve().parent.parent / "skills" / "delegate" / "scripts" / "ledger.py"


def cleanup_mode():
    """`on`, `manual` or `off`, read from FNL_WORKTREE_CLEAN the way `ledger.py` reads it."""
    value = os.environ.get("FNL_WORKTREE_CLEAN", "").lower()
    if value in {"off", "0", "false", "no"}:
        return "off"
    return "manual" if value == "manual" else "on"


def cleanup_on():
    return cleanup_mode() == "on"


def start_cleanup(cwd):
    """One detached background worktree cleanup in the merge's working folder; never waited for."""
    if not cleanup_on():
        return
    if not isinstance(cwd, str) or not os.path.isdir(cwd) or not LEDGER.is_file():
        return
    try:
        child = subprocess.Popen([sys.executable, "-I", str(LEDGER), "clean-worktrees", "--background", "--checkout",
                                  cwd], cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        child.returncode = 0  # detached on purpose and never waited for: no "still running" warning on exit
    except Exception:
        pass


def succeeded(response):
    """False when the payload says the call was interrupted or exited non-zero; True otherwise."""
    if not isinstance(response, dict):
        return True
    if response.get("interrupted") is True:
        return False
    for key in EXIT_KEYS:
        if key in response and response[key] not in (0, None):
            return False
    return True


def last_command(command):
    """The words of the line's last command, or None when its outcome is not the line's outcome."""
    if "\n" in command.strip() or "`" in command or "$(" in command or "\\" in command:
        return None
    # Not posix: a quoted ';' keeps its quotes, so it never reads as an operator.
    lexer = shlex.shlex(command, posix=False, punctuation_chars=True)
    lexer.whitespace_split = True
    shell = shlex.shlex(command, posix=True, punctuation_chars=True)
    shell.whitespace_split = True
    try:
        tokens = list(lexer)
        if len(list(shell)) != len(tokens):
            return None  # a quote glued to other text, like "--"auto, which the shell reads as one word
    except ValueError:  # unbalanced quotes
        return None
    commands = [[]]
    for token in tokens:
        if token in OPERATORS:
            commands.append([])
        elif lexer.punctuation_chars and token and all(c in lexer.punctuation_chars for c in token):
            return None  # ||, |, &, (, ), <, > and the like
        else:
            commands[-1].append(token)
    while commands and not commands[-1]:
        commands.pop()  # a trailing ;
    if not commands:
        return None
    # Now that operators are known, read each word as the shell passes it on: '--auto' is --auto.
    words = []
    for token in commands[-1]:
        try:
            parts = shlex.split(token)
        except ValueError:
            return None
        if len(parts) != 1:
            return None
        words.append(parts[0])
    return words


def merged(command):
    if isinstance(command, list) and all(isinstance(word, str) for word in command):
        words = command  # an argv array, as some hosts send it
    elif isinstance(command, str) and len(command) <= MAX_COMMAND and "merge" in command:
        words = last_command(command)
    else:
        return False
    if not words:
        return False
    while words and "=" in words[0] and words[0].split("=", 1)[0].isidentifier():
        words = words[1:]  # VAR=value words before the program
    return words[:3] == ["gh", "pr", "merge"] and not any(word in NOT_A_MERGE for word in words[3:])


def release_notice(cwd):
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return ""
    try:
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from project_progress import saved_release_stage
        saved, age = saved_release_stage(cwd)
        if saved is not None:
            return f"\nRelease flow{age}: run `release_stage.py` for what comes next."
    except Exception:
        pass  # Keep the original merge notice even if the stage cannot be read.
    return ""


def main():
    try:
        payload = json.loads(sys.stdin.read(65536) or "null")
        if not isinstance(payload, dict):
            return
        if payload.get("hook_event_name") != "PostToolUse" or payload.get("tool_name") != "Bash":
            return
        data = payload.get("tool_input")
        if not isinstance(data, dict) or not succeeded(payload.get("tool_response")):
            return
        if merged(data.get("command")):
            cwd = payload.get("cwd")
            context = {"on": LINE, "manual": MANUAL_LINE}.get(cleanup_mode(), OFF_LINE) + release_notice(cwd)
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}))
            sys.stdout.flush()
            start_cleanup(cwd)
    except Exception:
        pass  # a reminder never fails or blocks the session


if __name__ == "__main__":
    try:
        main()
    finally:
        sys.exit(0)
