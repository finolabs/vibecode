#!/usr/bin/env python3
"""Claude Code PreToolUse nudge; every failure allows silently with exit 0.

It reads the file tools and the Bash calls that, read lexically, start a branch or a worktree
(docs/specs/auto-gate-start-of-work.md). The command is matched in memory and never stored.
"""

import os
import signal
import sys

FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


RESERVED = {"!", "{", "}", "[[", "]]", "if", "then", "elif", "else", "fi", "case", "esac", "for", "select", "while",
            "until", "do", "done", "function", "time", "coproc"}
OPERATOR = set(";&|<>()")
EXPANDING = set("$*?[]{}")
# Per subcommand: flags, options whose value is the next word, `--name=` prefixes, create options, operand range.
FORMS = {
    "worktree": ({"-f", "--force", "-d", "--detach", "--checkout", "--no-checkout", "--lock", "-q", "--quiet", "--track",
                  "--no-track", "--guess-remote", "--no-guess-remote"},
                 {"-b", "-B", "--reason"}, ("--reason=",), set(), (1, 2)),
    "switch": ({"-f", "--force", "--discard-changes", "-m", "--merge", "-q", "--quiet", "--progress", "--no-progress",
                "-t", "--track", "--no-track", "--guess", "--no-guess", "--ignore-other-worktrees",
                "--recurse-submodules", "--no-recurse-submodules"},
               set(), ("--track=", "--conflict="), {"-c", "-C", "--create"}, (0, 1)),
    "checkout": ({"-f", "--force", "-m", "--merge", "-q", "--quiet", "--progress", "--no-progress", "-t", "--track",
                  "--no-track", "--guess", "--no-guess", "--ignore-other-worktrees", "--overwrite-ignore",
                  "--no-overwrite-ignore", "--recurse-submodules", "--no-recurse-submodules"},
                 set(), ("--track=", "--conflict="), {"-b", "-B"}, (0, 1)),
}


def tokens(command):
    """The lexical contract of docs/specs/auto-gate-start-of-work.md: words and operator runs, or None."""
    if not isinstance(command, str) or "$(" in command or any(
            c in "\\`" or (ord(c) < 32 and c != "\t") or ord(c) == 127 for c in command):
        return None
    out, word, i = [], None, 0
    while i < len(command):
        c = command[i]
        if c in "'\"":
            close = command.find(c, i + 1)
            if close < 0:
                return None
            word = (word or "") + command[i + 1:close]
            i = close + 1
            continue
        if c in " \t" or c in OPERATOR:
            if word is not None:
                out.append(("word", word))
                word = None
            if c in OPERATOR:
                run = c
                while i + 1 < len(command) and command[i + 1] in OPERATOR:
                    i += 1
                    run += command[i]
                out.append(("op", run))
            i += 1
            continue
        if c in EXPANDING or (c == "#" and word is None):
            return None
        word = (word or "") + c
        i += 1
    if word is not None:
        out.append(("word", word))
    return out


def starts_work(command):
    """True only when the command certainly runs `git worktree add`, `git switch -c|-C|--create` or
    `git checkout -b|-B`, alone or in a chain joined only by `&&` or `;`; anything unclear is False."""
    parts = tokens(command)
    if not parts:
        return False
    links, link = [], []
    for kind, value in parts:
        if kind == "op":
            if value not in ("&&", ";") or not link:
                return False
            links.append(link)
            link = []
        else:
            link.append(value)
    if link:
        links.append(link)
    elif parts[-1] != ("op", ";"):
        return False
    if any(words[0] in RESERVED for words in links):
        return False
    return any(starts_link(words) for words in links)


def starts_link(words):
    if len(words) < 2 or words[0] != "git" or words[1] not in FORMS:
        return False
    rest = words[2:]
    if words[1] == "worktree":
        if not rest or rest[0] != "add":
            return False
        rest = rest[1:]
    flags, valued, prefixes, create, (low, high) = FORMS[words[1]]
    creates, operands, i = 0, 0, 0
    while i < len(rest):
        word = rest[i]
        if word in valued or word in create:
            if i + 1 >= len(rest) or not rest[i + 1] or rest[i + 1].startswith("-"):
                return False
            creates += word in create
            i += 2
            continue
        if words[1] == "switch" and word.startswith("--create="):
            if word[len("--create="):][:1] in ("", "-"):
                return False
            creates += 1
        elif word.startswith("-"):
            if word not in flags and not any(word.startswith(p) and len(word) > len(p) for p in prefixes):
                return False
        else:
            operands += 1
        i += 1
    return (creates == 1 or not create) and low <= operands <= high


def main():
    try:
        signal.signal(signal.SIGALRM, lambda *_: os._exit(0))
        signal.alarm(2)
        if os.environ.get("FNL_AUTO_GATE", "").lower() in {"off", "0", "false", "no"}:
            return 0
        # Decide nothing unless this file is the plugin's own script (docs/specs/auto-gate-start-of-work.md, launch).
        root = os.environ.get("CLAUDE_PLUGIN_ROOT")
        if not root or not os.path.isabs(root):
            return 0
        root = os.path.realpath(root)
        if os.path.commonpath([root, os.path.realpath(__file__)]) != root:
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
