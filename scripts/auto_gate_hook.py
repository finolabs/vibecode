#!/usr/bin/env python3
"""Claude Code PreToolUse nudge; every failure allows silently with exit 0.

It reads the file tools and the Bash calls that, read lexically, start a branch or a worktree
(docs/specs/auto-gate-start-of-work.md). The command is matched in memory and never stored.
"""

import os
import signal
import sys

FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


def starts_work(command):
    """True only when the command certainly runs `git worktree add`, `git switch -c|-C|--create` or
    `git checkout -b|-B`, alone or in a chain joined only by `&&` or `;`; anything unclear is False."""
    if not isinstance(command, str) or any(mark in command for mark in ("\n", "\r", "`", "$(", "\\")):
        return False
    import shlex
    try:
        # Non-POSIX mode keeps quotes on each token, so a quoted "&&" stays a word; each word is then
        # unquoted on its own and must stay exactly one word.
        lexer = shlex.shlex(command, posix=False, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
        links, link = [], []
        for token in tokens:
            if token in ("&&", ";"):
                if not link:
                    return False
                links.append(link)
                link = []
            elif token.startswith("#") or set(token) <= set("();<>|&"):
                return False
            else:
                words = shlex.split(token, comments=False, posix=True)
                if len(words) != 1:
                    return False
                link.append(words[0])
    except ValueError:
        return False
    if link:
        links.append(link)
    elif tokens and tokens[-1] != ";":
        return False
    return any(starts_link(words) for words in links)


def starts_link(words):
    if len(words) < 3 or words[0] != "git":
        return False
    rest = words[2:words.index("--")] if "--" in words else words[2:]
    if words[1] == "worktree":
        return words[2] == "add"
    if words[1] == "switch":
        return any(w in ("-c", "-C", "--create") or w.startswith("--create=") for w in rest)
    if words[1] == "checkout":
        return any(w in ("-b", "-B") for w in rest)
    return False


def main():
    try:
        signal.signal(signal.SIGALRM, lambda *_: os._exit(0))
        signal.alarm(2)
        if os.environ.get("FNL_AUTO_GATE", "").lower() in {"off", "0", "false", "no"}:
            return 0

        import json
        from pathlib import Path

        raw = sys.stdin.buffer.read(64 * 1024)
        if len(raw) == 64 * 1024:
            return 0
        event = json.loads(raw)
        if not isinstance(event, dict):
            return 0
        tool = event.get("tool_name")
        if tool == "Bash":
            tool_input = event.get("tool_input")
            if not isinstance(tool_input, dict) or not starts_work(tool_input.get("command")):
                return 0
        elif tool not in FILE_TOOLS:
            return 0
        cwd = event.get("cwd")
        if not isinstance(cwd, str) or not os.path.isabs(cwd):
            return 0

        sys.dont_write_bytecode = True
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from mode import effective
        from auto_gate import enabled, repository_key, claim_denial

        if not enabled(effective):
            return 0
        key = repository_key(cwd)
        if key and claim_denial(key):
            # Claude Code's documented PreToolUse JSON decision, with exit 0.
            os.write(1, b'{"hookSpecificOutput":{"hookEventName":"PreToolUse",'
                     b'"permissionDecision":"deny","permissionDecisionReason":'
                     b'"Run the keep-or-hand-off step of delegate, then retry."}}\n')
    except Exception:
        pass
    finally:
        try:
            signal.alarm(0)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
