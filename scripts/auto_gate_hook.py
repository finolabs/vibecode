#!/usr/bin/env python3
"""Claude Code PreToolUse nudge; every failure allows silently with exit 0.

It reads the file tools and the Bash calls that, read lexically, start a branch or a worktree
(docs/specs/auto-gate-start-of-work.md). A file write is claimed for the branch its checkout's `HEAD` names; a Bash
start of work for the new branch the command names with a literal word, else it is no decision
(docs/specs/route-evidence.md part A). The command and file path are used only in memory.
"""

import os
import re
import signal
import sys

FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
BASH_KEYS = {"command", "description", "timeout", "run_in_background"}


INPUT_LIMIT = 64 * 1024
LINKS = {"&&", "||", ";", "|", "\n"}
BRACE_EXPANSION = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")
OPERATORS = (";;&", ";;", ";&", "&&", "||", "|&", "&>>", "&>", "<<<", "<<-", "<<", ">>",
             "<&", ">&", "<>", ">|", "<", ">", ";", "&", "|", "(", ")", "\n")
REDIRECTIONS = {op for op in OPERATORS if "<" in op or ">" in op}
GROUPS = {"if": "fi", "for": "done", "select": "done", "while": "done", "until": "done", "{": "}", "[[": "]]"}
OPAQUE = "\0"  # impossible literal input; expansions cannot supply a verb or option
BRACE = "\1"  # impossible literal input; marks an unquoted brace expansion, which makes its link no decision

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


class ShellReader:
    """Find complete top-level links. Never evaluate a shell word."""

    def __init__(self, command):
        self.command = command
        self.pos = 0

    def continued(self, pos):
        while self.command.startswith("\\\n", pos):
            pos += 2
        return pos

    def operator(self):
        source = self.command
        end = self.pos + 1
        spelling = source[self.pos:end]
        ends = [end]
        for _ in range(2):
            pos = self.continued(end)
            if pos == len(source) or source[pos] not in ";&|<>()":
                break
            end = pos + 1
            spelling += source[pos]
            ends.append(end)
        if spelling.startswith(("<(", ">(")):
            return "", self.pos
        op = next(op for op in OPERATORS if spelling.startswith(op))
        return op, ends[len(op) - 1]

    def word(self, depth, stop="", delimiter=False):
        """Read a word, or the opaque contents of an arithmetic/parameter expansion."""
        source = self.command
        quote, quoted, nesting, parts, shape = "", False, 0, [], []
        while self.pos < len(source):
            char = source[self.pos]
            following = self.pos + 1
            if char in "$<>@+!?*" and quote != "'":
                following = self.continued(following)
            pair = char + source[following:following + 1]
            if not quote:
                if stop:
                    if char == stop:
                        if not nesting:
                            self.pos += 1
                            return "", False
                        nesting -= 1
                    elif char == {")": "(", "}": "{"}[stop]:
                        nesting += 1
                elif pair not in ("<(", ">(") and char in " \t\n;&|<>()":
                    break
            self.pos += 1
            if char == quote:
                quote = ""
            elif char in "'\"" and not quote:
                quote = char
                quoted = True
            elif quote == "'":
                parts.append(char)
            elif char == "\\":
                if self.pos == len(source):
                    raise ValueError
                escaped = source[self.pos]
                if quote and escaped not in '\\"$`\n':
                    parts.append(char)
                else:
                    if escaped != "\n":
                        parts.append(escaped)
                        quoted = True
                    self.pos += 1
            elif not quote and pair in ("$'", '$"') and not delimiter:
                # ANSI-C quoting and locale translation can change the literal word.
                quote = pair[1]
                self.pos = following + 1
                quoted = True
                parts.append(OPAQUE)
                if quote == "'":
                    self.skip_quoted("'")
                    quote = ""
            elif delimiter:
                if pair in ("$'", '$"', "$(", "<(", ">("):
                    raise ValueError  # the delimiter needs shell syntax we do not interpret
                parts.append(char)
            elif pair == "$(" and source.startswith("(", self.continued(following + 1)):
                self.pos = following
                self.expansion(depth, ")")
                parts.append(OPAQUE)
            elif pair == "$(" or (not quote and pair in ("<(", ">(")):
                self.pos = following + 1
                self.read(depth + 1, substitution=True)
                parts.append(OPAQUE)
            elif pair == "${":
                self.pos = following
                self.expansion(depth, "}")
                parts.append(OPAQUE)
            elif char == "`":
                self.skip_quoted("`")
                parts.append(OPAQUE)
            elif char == "$":
                parts.append(OPAQUE)
            elif not quote and char in "@+!?*" and pair.endswith("("):
                self.pos = following
                self.expansion(depth, ")")
                parts.append(OPAQUE)
            else:
                parts.append(char)
                shape.append(char if not quote else "q")
        if quote or stop:
            raise ValueError
        if not delimiter and BRACE_EXPANSION.search("".join(shape)):
            parts.append(BRACE)
        return "".join(parts), quoted

    def expansion(self, depth, stop):
        if depth >= 32:
            raise ValueError
        self.pos += 1
        self.word(depth + 1, stop)

    def skip_quoted(self, quote):
        while self.pos < len(self.command):
            char = self.command[self.pos]
            self.pos += 1
            if char == quote:
                return
            if char == "\\":
                self.pos += 1
        raise ValueError

    def skip_here_documents(self, documents):
        source = self.command
        for delimiter, strip_tabs, quoted in documents:
            parts = []
            while self.pos < len(source):
                end = source.find("\n", self.pos)
                if end < 0:
                    end = len(source)
                line = source[self.pos:end]
                self.pos = min(end + 1, len(source))
                if not quoted and end < len(source) and line.endswith("\\"):
                    trailing = len(line) - len(line.rstrip("\\"))
                    if trailing % 2:
                        parts.append(line[:-1])
                        continue
                parts.append(line)
                logical = "".join(parts)
                if (logical.lstrip("\t") if strip_tabs else logical) == delimiter:
                    break
                parts.clear()
            else:
                raise ValueError
        documents.clear()

    def read(self, depth=0, substitution=False):
        if depth > 32:
            raise ValueError
        source = self.command
        words, groups, documents = [], [], []
        skip, redirect, found = False, "", False
        prefix = ""
        while self.pos < len(source):
            start = self.pos
            char = source[start]
            if char in " \t" or source.startswith("\\\n", start):
                self.pos += 2 if char == "\\" else 1
                continue
            if char == "#":
                end = source.find("\n", start)
                self.pos = len(source) if end < 0 else end
                continue
            op, end = self.operator() if char in ";&|<>()\n" else ("", start)
            group = groups[-1] if groups else ""
            if not op:
                heredoc = redirect in ("<<", "<<-")
                word, quoted = self.word(depth, delimiter=heredoc)
                bare = not quoted
                if redirect:
                    if heredoc:
                        documents.append((word, redirect == "<<-", not bare))
                    redirect = ""
                    continue
                if group == "]]":
                    if bare and word == group:
                        groups.pop()
                    continue
                if group == "case-subject":
                    groups[-1] = "case-in"
                elif group == "case-in" and bare and word == "in":
                    groups[-1] = "case-pattern"
                    words.clear()
                    continue
                elif group == "case-pattern":
                    if not words and bare and word == "esac":
                        groups.pop()
                elif prefix == "function":
                    prefix = ""
                    continue  # the function name is followed by a compound body
                elif (not words or (prefix == "coproc" and len(words) == 1)) and bare:
                    if word == group or (group == "case-body" and word == "esac"):
                        groups.pop()
                    elif word in GROUPS:
                        groups.append(GROUPS[word])
                        if word in {"if", "while", "until", "{"}:
                            continue
                    elif word == "case":
                        groups.append("case-subject")
                    elif word in {"then", "elif", "else", "do", "!", "time", "coproc", "function"}:
                        skip = True
                        prefix = word
                        continue  # another keyword can follow this one
                if word.isascii() and word.isdigit() and bare and source[self.pos:self.pos + 1] in ("<", ">"):
                    continue  # an adjacent file descriptor is part of the redirection
                words.append(word)
                continue

            self.pos = end
            if group == "]]":
                continue
            if group == "case-pattern":
                if op == ")":
                    groups[-1] = "case-body"
                    words.clear()
                elif op == "(":
                    words.append(OPAQUE)  # optional opening parenthesis marks a pattern
                continue
            if op in REDIRECTIONS:
                skip |= bool(redirect)
                redirect = op
                continue
            if op == "(":
                if source.startswith("(", self.continued(self.pos)):
                    self.word(depth, stop=")")
                else:
                    groups.append(")")
                    words.clear()
                skip = True
                continue
            if op == ")":
                if group == ")":
                    groups.pop()
                    words.clear()  # a function's () may be followed by a compound body
                elif substitution and not groups and not documents:
                    return False
                else:
                    raise ValueError
                skip = True
                continue
            if group == "case-body" and op in (";;", ";&", ";;&"):
                groups[-1] = "case-pattern"
            if not substitution and not groups and not skip and not redirect and op in LINKS:
                found = found or starts_link(words)
            if op == "\n" and documents:
                self.skip_here_documents(documents)
            if found and not documents:
                return found
            words.clear()
            skip, redirect, prefix = op not in LINKS, "", ""
        if substitution or documents:
            raise ValueError
        return found or (not groups and not skip and not redirect and starts_link(words)) or None


def starts_work(command):
    """The literal new branch name of the first start of work, or None (none, or no literal name)."""
    if (not isinstance(command, str) or len(command) >= INPUT_LIMIT
            or any((ord(char) < 32 and char not in "\t\n") or ord(char) == 127 for char in command)):
        return None
    try:
        return ShellReader(command).read() or None
    except ValueError:
        return None  # the reader could not delimit a candidate


def starts_link(words):
    """The literal branch a listed git form creates, or None. An opaque part can occur in an argument, never in an
    option name; a branch name holding one is not literal, and `git worktree add` without `-b` or `-B` names none.
    A link with an unquoted brace expansion, or whose name is no valid branch, is no decision and hides no later
    link."""
    if any(BRACE in word for word in words):
        return None
    found = starts_form(words)
    try:
        from auto_gate import BRANCH
    except ImportError:
        return None  # no helper beside this script: no decision
    return found if found and OPAQUE not in found and BRANCH.fullmatch(found) else None


def starts_form(words):
    if not words or words[0] != "git":
        return False
    verb = 1
    while verb < len(words) and words[verb] == "-C":
        if verb + 1 == len(words) or not words[verb + 1] or words[verb + 1].startswith("-"):
            return False
        verb += 2
    if verb == len(words) or words[verb] not in FORMS:
        return False
    form = words[verb]
    rest = words[verb + 1:]
    if form == "worktree":
        if not rest or rest[0] != "add":
            return False
        rest = rest[1:]
    if "" in rest:
        return False
    flags, valued, prefixes, create, (low, high) = FORMS[form]
    creates, operands, i, names = 0, 0, 0, []
    while i < len(rest):
        word = rest[i]
        if word in valued or word in create:
            if i + 1 == len(rest) or rest[i + 1].startswith("-"):
                return False
            creates += word in create
            if word in create or word in ("-b", "-B"):
                names.append(rest[i + 1])
            i += 2
            continue
        if form == "switch" and word.startswith("--create="):
            if word[len("--create="):][:1] in ("", "-"):
                return False
            creates += 1
            names.append(word[len("--create="):])
        elif word.startswith("-"):
            if word not in flags and not any(word.startswith(p) and len(word) > len(p) for p in prefixes):
                return False
        else:
            operands += 1
        i += 1
    if not (low <= operands <= high and (creates == 1 or not create)):
        return False
    return names[0] if len(names) == 1 else False


def main():
    try:
        signal.signal(signal.SIGALRM, lambda *_: os._exit(0))
        signal.alarm(2)
        if os.environ.get("FNL_AUTO_GATE", "").lower() in {"off", "0", "false", "no"}:
            return 0
        if os.environ.get("FNL_RUN_ROLE") == "worker":
            return 0  # worker mode: the coordinator's dispatch already decided the branch
        import json
        from pathlib import Path

        raw = sys.stdin.buffer.read(INPUT_LIMIT)
        if len(raw) == INPUT_LIMIT:
            return 0
        event = json.loads(raw)
        if not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse":
            return 0
        tool = event.get("tool_name")
        tool_input = event.get("tool_input")
        if not isinstance(tool_input, dict):
            return 0  # an incomplete event spends no denial
        # Decide nothing unless this file is the plugin's own script (docs/specs/auto-gate-start-of-work.md, launch).
        root = os.environ.get("CLAUDE_PLUGIN_ROOT")
        if not root or not os.path.isabs(root):
            return 0
        root = os.path.realpath(root)
        if os.path.commonpath([root, os.path.realpath(__file__)]) != root:
            return 0

        sys.dont_write_bytecode = True
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # the reader checks names with auto_gate.py
        branch = None
        file_target = tool in FILE_TOOLS
        host_write = False
        if tool == "Bash":
            # Monitor has its own matcher and tool name; unexpected Bash keys also allow.
            if not set(tool_input) <= BASH_KEYS:
                return 0
            branch = starts_work(tool_input.get("command"))
            if branch is None:
                return 0
            location = event.get("cwd")
            if not isinstance(location, str) or not os.path.isabs(location):
                return 0
        elif file_target:
            location = tool_input.get(FILE_TOOLS[tool])
            agent = event.get("agent_id")
            host_write = not (isinstance(agent, str) and agent)
        else:
            return 0

        import settings
        from auto_gate import enabled, bucket, claim_denial

        snapshot = settings.load(canonical_only=True)
        if not enabled(lambda **options: settings.delegation(snapshot, **options)):
            return 0
        key = bucket(location, branch, symbolic=True, file_target=file_target)
        if key is None:
            return 0
        result = claim_denial(key, host_write=host_write)
        if result == "deny":
            # Claude Code's documented PreToolUse JSON decision, with exit 0.
            os.write(1, b'{"hookSpecificOutput":{"hookEventName":"PreToolUse",'
                     b'"permissionDecision":"deny","permissionDecisionReason":'
                     b'"A retry without a recorded decision is denied. '
                     b'Record a handoff with ledger.py start --kind implement --branch <name> --checkout <path> '
                     b'or a keep with record.py keep --branch <name>. Repeat the same call after recording the decision."}}\n')
        elif result == "deny-handoff":
            os.write(1, b'{"hookSpecificOutput":{"hookEventName":"PreToolUse",'
                     b'"permissionDecision":"deny","permissionDecisionReason":'
                     b'"Work on this branch was handed off. The host needs a keep to write here. '
                     b'Run record.py keep --branch <name> with a reason, then repeat the same call. '
                     b'A retry without a keep is denied."}}\n')
        elif result == "exhausted":
            os.write(1, b'{"hookSpecificOutput":{"hookEventName":"PreToolUse",'
                     b'"additionalContext":"Auto gate: No keep or handoff decision recorded for this branch after three denials."}}\n')
        elif result == "exhausted-handoff":
            os.write(1, b'{"hookSpecificOutput":{"hookEventName":"PreToolUse",'
                     b'"additionalContext":"Auto gate: Three denials. No keep recorded after the handoff for this branch."}}\n')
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
