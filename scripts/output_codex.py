#!/usr/bin/env python3
"""Cut stdout from plain Codex shell commands."""
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).absolute().parent))

import errno
import json
import os
try:
    import pwd
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import re
import select
import time

PLAIN = re.compile(r"[a-zA-Z0-9_./,:=@%+\-]+")
COMMAND = re.compile(r"[a-zA-Z0-9_./,:=@%+'\"&|; \t-]+")
SESSION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,255}")
OPERATORS = {"&&", "||", ";"}  # never a user's own pipe: pipefail would change its exit status
SHELLS = {"zsh", "bash"}  # another login shell may not know pipefail
ZSH_KEYWORDS = {"end", "foreach", "repeat", "nocorrect", "noglob"}
BUILTINS = set("""
    . : alias autoload bg bind bindkey break builtin bye caller cd chdir command compadd comparguments
    compcall compctl compdescribe compfiles compgroups compquote comptags comptry compvalues continue
    declare dirs disable disown echo echotc echoti emulate enable eval exec exit export false fc fg float
    functions getcap getln getopts hash help history integer jobs kill let limit local log logout mapfile
    popd print printf pushd pushln pwd read readarray readonly rehash return sched set setcap setopt
    shift source stat suspend test times trap true ttyctl type typeset ulimit umask unalias unfunction
    unhash unlimit unset unsetopt vared wait whence where which zcompile zformat zftp zle zmodload
    zparseopts zprof zpty zregexparse zsocket zstyle ztcp
""".split())
UNWRITABLE = {errno.EACCES, errno.EPERM, errno.EROFS, errno.ENOSPC, errno.EDQUOT}
WINDOW = 5
# The cutter cannot see the exit code, and a checker that fails may print only places (`src/a.py:3:1: F401 unused`) or
# its own words for a finding. A comparison says with its exit code alone that two files differ. So the output of a
# command that names a checker, compares files or is asked for such an exit code stays whole, and so does one with a place.
CHECKER = re.compile(
    r"(?:^|[ /:_-])(?:\w*lint(?:er|s|-?ci)?|\w*check|\w*check-?style|ruff|flake8|bandit|semgrep|mypy|pyright|pytype|tsc|"
    r"biome|prettier|black|isort|clippy|vet|rubocop|sorbet|phpstan|psalm|detekt|typos|codespell|audit|fmt|format|verify|"
    r"validate)(?=$|[ :_=-])|^(?:\S*/)?(?:\w*diff[34]?|cmp|comm)(?=$| )|^(?:\S*/)?(?:kubectl|helm) (?:\S+ )*?diff(?=$| )|"
    r" --?(?:(?:detailed-)?exit-?(?:code|status)|no-index|quiet|brief|strict|fail\S*|error-on\S*|max-warnings)(?=$|[ =])",
    re.I)
# A name needs a suffix, a folder, the form `Makefile` or a second colon, so a time or `localhost:3000` is no place.
PLACE = re.compile(
    r"^\s*(?:-->\s*)?(?:(?:[^\s:]*(?:\.[A-Za-z][^\s:/]*|/[^\s:/]+)|[A-Z][a-z]+file):[0-9]+(?::|\s|$)|"
    r"[A-Za-z_][\w+-]*:[0-9]+:(?![0-9])|In \S+ line [0-9]+:)", re.M)
CHUNK = 65536


def insertion(command, cwd):
    """The end offset and kind hint of the last command of the line, when it is eligible, without rebuilding any words.

    Only the last one: a pipe runs its command in a subshell, and an earlier one may be a shell function or a builtin that
    sets up what follows (`nvm use 20 && npm test`), which no word list can tell."""
    from output_bash import bash_words
    from output_cut_hook import command_kind
    from run_name_gate import ASSIGNMENT, RESERVED, tokens

    if not 0 < len(command) <= CHUNK or not COMMAND.fullmatch(command):
        return None
    items = tokens(command)
    words, place = [], None
    for kind, value in [*items, ("op", "")]:
        if kind == "word":
            if re.search(r"[;&|]", value.raw) or value.raw.startswith("="):
                return None
            words.append(value)
            continue
        if kind != "op" or value and value not in OPERATORS:
            return None
        if not words:
            if value == "" and items and items[-1] == ("op", ";"):
                break
            return None
        program = words[0]
        if (not PLAIN.fullmatch(program.text) or program.text.startswith(("-", "=", "%"))
                or ASSIGNMENT.match(program.raw) or program.raw in RESERVED or program.raw in ZSH_KEYWORDS):
            return None
        place = None
        if program.text not in BUILTINS:
            end = words[-1].start + len(words[-1].raw)
            text = " ".join(word.text for word in words)
            place = None if CHECKER.search(text) else (end, command_kind(text))
        words = []
    if place is None or bash_words(command, cwd, plain_exit=True) is None:
        return None
    return place


def decide(event):
    if (not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse"
            or event.get("tool_name") != "Bash"):
        return None
    inputs, session, cwd = event.get("tool_input"), event.get("session_id"), event.get("cwd")
    if (not isinstance(inputs, dict) or inputs.keys() != {"command"}
            or not isinstance(inputs["command"], str)
            or not isinstance(session, str) or not SESSION.fullmatch(session)
            or not isinstance(cwd, str) or not os.path.isabs(cwd) or "\0" in cwd):
        return None
    python, script = sys.executable, str(Path(__file__).absolute())
    if any(not os.path.isabs(path) or not PLAIN.fullmatch(path) for path in (python, script)):
        return None
    command = inputs["command"]
    place = insertion(command, Path(cwd))
    if place is None:
        return None
    end, hint = place
    updated = f"set -o pipefail; {command[:end]} | {python} -I {script} --cut {hint} {session}{command[end:]}"
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "updatedInput": {"command": updated}}}


def login_shell():
    return os.path.basename(pwd.getpwuid(os.getuid()).pw_shell)


def hook():
    try:
        from output_cut_hook import configuration, deadline

        with deadline(4):
            if login_shell() in SHELLS and configuration() is not None:
                raw = sys.stdin.buffer.read(CHUNK * 6 + 1)
                if len(raw) <= CHUNK * 6:
                    answer = decide(json.loads(raw))
                    if answer is not None:
                        print(json.dumps(answer))
    except Exception:
        pass
    return 0


def excerpt(data, hint, session):
    from output_cut_hook import process
    from output_store import KINDS, run_scoped

    if (os.environ.get("FNL_OUTPUT_CUT", "").lower() == "off"
            or hint not in KINDS or not SESSION.fullmatch(session)):
        return data
    content = data.decode("utf-8")
    if "\0" in content or PLACE.search(content):
        return data
    item = ("Bash", {"stdout": content, "stderr": ""}, content, "", session, Path.cwd())
    try:
        updated, _ = process(item, hint=hint)
    except OSError as error:
        if error.errno not in UNWRITABLE or run_scoped():
            raise
        updated, _ = process(item, hint=hint, temporary=True)
    return updated["stdout"].encode() + b"\n" if updated is not None else data


def write_bytes(fd, data):
    pending = memoryview(data)
    while pending:
        pending = pending[os.write(fd, pending):]


def stream(source, target, render, *, clock=time.monotonic):
    until = clock() + WINDOW
    held, overflow, complete = bytearray(), b"", False
    try:
        from output_cut_hook import deadline
        from output_store import MAX_BYTES, THRESHOLD

        while len(held) <= MAX_BYTES:
            remaining = until - clock()
            if remaining <= 0 or not select.select([source], [], [], remaining)[0]:
                break
            data = os.read(source, min(CHUNK, MAX_BYTES + 1 - len(held)))
            if data:
                if len(held) + len(data) > MAX_BYTES:
                    overflow = data
                    break
                held.extend(data)
                continue
            complete = True
            remaining = until - clock()
            if len(held) > THRESHOLD and remaining > 0:
                with deadline(remaining):
                    rendered = render(bytes(held))
                if clock() < until:
                    held = rendered
            break
    except Exception:
        pass
    try:
        write_bytes(target, held)
        write_bytes(target, overflow)
        while not complete and (data := os.read(source, CHUNK)):
            write_bytes(target, data)
    except OSError:
        pass  # A closed pipe must never report an error or fail the pipeline.


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        raise SystemExit(hook())
    if len(args) == 3 and args[0] == "--cut":
        _, hint, session = args
        stream(0, 1, lambda data: excerpt(data, hint, session))
