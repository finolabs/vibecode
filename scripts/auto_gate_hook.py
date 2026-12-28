#!/usr/bin/env python3
"""Claude Code host role gate. Errors allow silently."""

import os
import re
import signal
import sys
from copy import deepcopy
from subprocess import SubprocessError

FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
BASH_KEYS = {"command", "description", "timeout", "run_in_background", "dangerouslyDisableSandbox"}
HELD_SKILLS = {"speckit-implement", "executing-plans", "test-driven-development"}
QUESTION_CODE = re.compile(r"(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])")
LABELS = {"Host does it", "Hand off"}

START = ("Record a handoff with ledger.py start --kind implement --branch <name> --checkout <path> "
         "or an eligible keep with record.py keep --branch <name>, then retry. "
         "Use the command's --help for required fields and pass the routed options for a handoff.")
WRITE = "Host role: another agent writes this file. "
SPLIT_BRANCH_WRITE = "Host role: Start the branch in its own Bash call, then write the file in the next call."
SPLIT_MOVING_WRITE = "Host role: Run the moving Git command in its own Bash call, then write the file in the next call."
SUBAGENT_WRITE = "Host role: no open handoff names a subagent on this branch. "
SKILL = "Host role: the delegate runs this skill. "
SUBAGENT_SKILL = "Host role: this skill needs an open subagent handoff. "
PAUSE = "Host role: resolve the observed change before continuing with Bash. "
OBSERVED = "Host role: Bash changed a file outside the actor's write allowance. "
HOST_STEP = ("Record the handoff with ledger.py start --kind implement for the target checkout, "
             "then give it the work.")
OWNER_STEP = " The owner can let you do it by typing /delegate host and the task."
SUBAGENT_STEP = ("Return the work to the host to route to an implementation runner. "
                 "The host records it with ledger.py start --kind implement.")
START_HELP = " See ledger.py start --help for required fields. Pass the routed options."
SKILL_ROUTE = " For a planning handoff, add --pick-kind plan."
MARKDOWN_NOTICE = "Host role: 12,000 Markdown characters this turn. Hand off with the written text. "

INPUT_LIMIT = 64 * 1024
MARKDOWN_INPUT_LIMIT = 512 * 1024  # Allow crossing writes whose encoded tool input exceeds the shell reader's bound.
FILE_COMPLETION_LIMIT = 4 * 1024 * 1024
MARKDOWN_LIMIT = 12_000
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
        start = self.pos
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
            elif not quote and (char in "*?[" or (char == "~" and self.pos == start + 1)):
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
    """The new branch and its checkout operands for the first recognized start of work."""
    if (not isinstance(command, str) or len(command) >= INPUT_LIMIT
            or any((ord(char) < 32 and char not in "\t\n") or ord(char) == 127 for char in command)):
        return None
    try:
        return ShellReader(command).read() or None
    except ValueError:
        return None  # the reader could not delimit a candidate


def starts_link(words):
    """The literal branch and checkout operands of a listed Git form, or None. An opaque part can occur in an
    argument, never in an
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
    if found:
        branch, _ = found
        if OPAQUE not in branch and BRANCH.fullmatch(branch):
            return found
    return None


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
    return (names[0], words[2:verb:2]) if len(names) == 1 else False


def start_checkout(gate, cwd, paths):
    """Follow literal Git -C operands in order, without shell expansion or running Git."""
    folder = os.fspath(cwd)
    for path in paths:
        if OPAQUE in path:
            return None
        folder = os.path.abspath(os.path.join(folder, path))
        if not os.path.isdir(folder):
            return None
    return gate.checkout(folder)


def event_digest(gate, event, *fields):
    values = [event.get(field) for field in fields]
    if all(isinstance(value, str) and 0 < len(value) <= 256 and "\0" not in value for value in values):
        return gate.digest("\0".join(values))
    return None


def tool_call_digest(gate, event, cwd, turn, operand):
    call = event_digest(gate, event, "session_id", "tool_use_id")
    if call is None and cwd and (session := event_digest(gate, event, "session_id")):
        call = gate.digest(session + (turn or "") + gate.digest(cwd) + gate.digest(operand))
    return call


def subagent(event):
    value = event.get("agent_id")
    return isinstance(value, str) and bool(value)


def absolute(value):
    from pathlib import Path

    if isinstance(value, str) and 0 < len(value) <= 4096 and "\0" not in value and os.path.isabs(value):
        return Path(value).resolve()
    return None


def current_exception(gate, state, runs):
    exception = state.get("exception")
    if exception and (exception["branch"] == "ended"
                      or gate.handoff_after(runs, exception["branch"], exception["granted"])):
        return None
    return exception


def reconcile_start(gate, exception, *, release):
    if not exception or "start" not in exception:
        return
    import auto_gate_bash as bash
    import subprocess

    root, name, call = exception["start"]
    checkout = gate.checkout(root)
    if checkout is None or checkout.branch(name) != exception["branch"]:
        return
    try:
        exists = bash.branch_exists(checkout, name)
    except (OSError, ValueError, subprocess.SubprocessError):
        return
    if exists is True:
        del exception["start"]  # The grant stays bound even if the branch is later deleted.
    elif release and call is None and exists is False:
        del exception["start"]
        exception["branch"] = ""


def exception_covers(gate, state, branch, runs, *, claim):
    exception = current_exception(gate, state, runs)
    if claim:
        reconcile_start(gate, exception, release=True)
    if not exception or exception["branch"] not in ("", branch):
        return False
    if not exception["branch"]:
        if not claim or gate.handoff_after(runs, branch, exception["granted"]):
            return False
        exception["branch"] = branch
    return True


def minor_edit(state, token, document, existed):
    prior = state.get("minor", [])
    if not document or not existed or token in state.get("made", []):
        return False
    if prior and (prior[0] != token or prior[1] >= 2):
        return False
    state["minor"] = [token, prior[1] + 1 if prior else 1]
    return True


def remember_new(gate, state, token, document, existed):
    if document and not existed:
        made = state.setdefault("made", [])
        if token not in made and len(made) < gate.OBSERVED_FILES:
            made.append(token)


def counted_markdown(policy, existed):
    return policy == "markdown" or (policy == "instruction" and existed)


def markdown_full(state):
    return state is not None and state.get("markdown_chars", 0) >= MARKDOWN_LIMIT


def add_markdown(state, amount):
    if amount:
        state["markdown_chars"] = state.get("markdown_chars", 0) + amount


def new_text_length(tool, data, response):
    if tool == "MultiEdit":
        edits = data.get("edits")
        return (sum(len(edit["new_string"]) for edit in edits
                    if isinstance(edit, dict) and isinstance(edit.get("new_string"), str))
                if isinstance(edits, list) else 0)
    field = {"Write": "content", "Edit": "new_string", "NotebookEdit": "new_source"}[tool]
    new_text = data.get(field)
    if not isinstance(new_text, str):
        return 0
    if tool == "Edit" and data.get("replace_all") is True:
        if not isinstance(response, dict):
            raise ValueError("missing Edit result")
        original = response.get("originalFile")
        old_text = response.get("oldString", data.get("old_string"))
        if not isinstance(original, str) or not isinstance(old_text, str) or not old_text:
            raise ValueError("missing replacement evidence")
        return len(new_text) * original.count(old_text)
    return len(new_text)


def may_change(gate, state, checkout, runs, evidence, is_subagent, *, placed=False, removing=False,
               transferring=False):
    token, policy, existed = evidence
    branch = checkout.branch()
    if is_subagent and gate.subagent_open(runs, branch):
        return True
    if counted_markdown(policy, existed) and state is not None and (transferring or not markdown_full(state)):
        return True
    document = policy == "document"
    if not is_subagent and state is not None:
        if exception_covers(gate, state, branch, runs, claim=True):
            remember_new(gate, state, token, document, existed)
            return True
        if not removing and minor_edit(state, token, document, existed or placed):
            return True
    return False


def path_evidence(gate, bash, path, checkout):
    from host_write_policy import write_policy

    policy = write_policy(path, checkout.root, lambda relative: bash.ignored(checkout, relative))
    if policy == "allow":
        return None
    existed = policy in ("document", "instruction") and bash.signature(path)[1]
    return gate.digest(path), policy, existed


def counted_transfer_paths(gate, bash, reading, targets):
    source, target = bash.finished_transfer(reading, targets, {".md"})
    if source is None:
        return set()
    checkout = gate.checkout(os.fspath(source), file_target=True)
    if not checkout or not checkout.ref:
        return set()
    try:
        evidence = path_evidence(gate, bash, source, checkout)
        if evidence is None or not counted_markdown(evidence[1], evidence[2]):
            return set()
        if evidence[1] == "instruction" and bash.ignored(checkout, source.relative_to(checkout.root)):
            return set()
    except TimeoutError:
        raise
    except (OSError, ValueError, SubprocessError):
        return set()
    return {source, target}.intersection(targets)


def store_turn(gate, folder, turn, previous, state):
    if state != previous:
        if state:
            gate.save_role(folder, "turn", turn, state)
        else:
            gate.erase_role(folder, "turn", turn)


def recovery(message, actor, *, skill=False):
    step = SUBAGENT_STEP if actor else HOST_STEP + ("" if skill else OWNER_STEP)
    return message + step + START_HELP + (SKILL_ROUTE if skill else "")


def file_call(gate, event, tool, data, cwd, turn):
    path = data.get(FILE_TOOLS[tool])
    if (isinstance(path, str) and 0 < len(path) <= 4096 and "\0" not in path
            and (call := tool_call_digest(gate, event, cwd, turn, path))):
        actor = gate.digest(event["agent_id"]) if subagent(event) else ""
        return gate.digest(call + actor + tool + gate.digest(path))
    return None


def after_file(gate, event, kind, tool, data, cwd, turn):
    if not (call := file_call(gate, event, tool, data, cwd, turn)):
        return
    with gate.role_state() as folder:
        saved = gate.read_role(folder, "file", call)
        if not saved:
            return
        gate.erase_role(folder, "file", call)
        if kind == "PostToolUse" and 0 <= gate.clock() - saved["time"] <= 3600 * 1000000:
            amount = new_text_length(tool, data, event.get("tool_response"))
            if amount:
                state = gate.read_role(folder, "turn", saved["turn"])
                add_markdown(state, amount)
                gate.save_role(folder, "turn", saved["turn"], state)


def file_or_skill(gate, bash, event, tool, data, cwd, turn):
    is_file = tool in FILE_TOOLS
    if is_file:
        target = absolute(data.get(FILE_TOOLS[tool]))
        checkout = gate.checkout(os.fspath(target), file_target=True) if target else None
    else:
        skill = data.get("skill")
        if not isinstance(skill, str) or skill.split(":", 1)[-1] not in HELD_SKILLS:
            return None
        checkout = gate.checkout(os.fspath(cwd)) if cwd else None
    if not checkout or not checkout.ref:
        return None
    if is_file:
        evidence = path_evidence(gate, bash, target, checkout)
        if evidence is None:
            return None
    with gate.role_state(create=True) as folder:
        runs = gate.run_records(folder)
        state = gate.read_role(folder, "turn", turn) if turn else None
        previous = deepcopy(state)
        actor = subagent(event)
        if is_file:
            _, policy, existed = evidence
            markdown = counted_markdown(policy, existed)
            allowed = may_change(gate, state, checkout, runs, evidence, actor)
            if markdown:
                if not allowed and markdown_full(state):
                    return "permissionDecisionReason", recovery(MARKDOWN_NOTICE, actor)
                if (allowed and turn and not (actor and gate.subagent_open(runs, checkout.branch()))
                        and (call := file_call(gate, event, tool, data, cwd, turn))):
                    gate.save_role(folder, "file", call, {"turn": turn, "time": gate.clock()})
        elif actor:
            allowed = gate.subagent_open(runs, checkout.branch())
        else:
            allowed = state is not None and exception_covers(gate, state, checkout.branch(), runs, claim=False)
        if allowed:
            store_turn(gate, folder, turn, previous, state)
            return None
        message = (SUBAGENT_WRITE if actor else WRITE) if is_file else (SUBAGENT_SKILL if actor else SKILL)
        return "permissionDecisionReason", recovery(message, actor, skill=not is_file)


def typed_exception(gate, event, turn):
    if not turn or subagent(event):
        return
    with gate.role_state(create=True) as folder:
        state = gate.read_role(folder, "turn", turn)
        if not current_exception(gate, state, gate.run_records(folder)):
            state["exception"] = {"branch": "", "granted": gate.clock()}
            gate.save_role(folder, "turn", turn, state)


def question_spec(data):
    questions = data.get("questions")
    if not isinstance(questions, list) or len(questions) != 1:
        return None
    question = questions[0]
    if not isinstance(question, dict) or question.get("header") != "Host role" or question.get("multiSelect") is not False:
        return None
    message, options = question.get("question"), question.get("options")
    if (not isinstance(message, str) or not isinstance(options, list) or len(options) != 2
            or not all(isinstance(option, dict) and isinstance(option.get("label"), str) for option in options)
            or {option["label"] for option in options} != LABELS):
        return None
    codes = QUESTION_CODE.findall(message)
    return (message, codes[0]) if len(codes) == 1 else None


def use_code(gate, folder, state, turn, code, entry, approve):
    if approve and current_exception(gate, state, gate.run_records(folder)):
        return
    # Consume before granting. An interrupted write can lose approval but cannot replay it.
    entry["status"] = "used"
    gate.save_role(folder, "code", gate.digest(code), entry)
    if approve:
        state["exception"] = {"branch": entry["branch"], "granted": gate.clock()}
    elif state.get("exception", {}).get("branch") in ("", entry["branch"]):
        state["exception"]["branch"] = "ended"
        state["exception"].pop("start", None)
    if state:
        gate.save_role(folder, "turn", turn, state)


def question_event(gate, event, kind, data, cwd, turn):
    if not turn or not cwd or subagent(event):
        return
    question = question_spec(data)
    response = event.get("tool_response")
    if question is None and kind == "PostToolUse" and isinstance(response, dict):
        question = question_spec(response)
    if question is None:
        return
    checkout = gate.checkout(os.fspath(cwd))
    if not checkout or not checkout.ref:
        return
    message, code = question
    # The prompt can change during the native tool call. The grant belongs to the completion's turn.
    call = event_digest(gate, event, "session_id", "tool_use_id")
    key = gate.digest(("tool:" + call if call else turn) + gate.digest(message))
    repo = gate.digest(checkout.common)[:12]
    with gate.role_state(create=(kind == "PreToolUse")) as folder:
        entry = gate.live_code(folder, code, repo, "ready", gate.clock())
        if not entry:
            return
        if kind == "PreToolUse":
            if "answers" not in data:
                gate.save_role(folder, "question", key, {"ready": True})
            return
        if not gate.read_role(folder, "question", key):
            return
        gate.erase_role(folder, "question", key)
        answers = response.get("answers") if isinstance(response, dict) else None
        if not isinstance(answers, dict) or answers.keys() != {message} or answers[message] not in ("Host does it", "Hand off"):
            return
        state = gate.read_role(folder, "turn", turn)
        use_code(gate, folder, state, turn, code, entry, answers[message] == "Host does it")


def afk_answer(gate, control, turn, event):
    script, args, cwd = control
    if subagent(event) or not turn or script != "afk.py" or args[0] != "log":
        return
    codes = [arg.partition("=")[2] for arg in args if arg.startswith("--host-task=")]
    codes += [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "--host-task"]
    if len(codes) != 1 or not gate.CODE.fullmatch(codes[0]):
        return
    from away_lease import covered_lease

    checkout = gate.checkout(os.fspath(cwd))
    lease = covered_lease(os.fspath(cwd), gate.clock() / 1000000)
    if not lease or not checkout or not checkout.ref:
        return
    with gate.role_state() as folder:
        code = codes[0]
        entry = gate.live_code(folder, code, gate.digest(checkout.common)[:12], "afk", gate.clock())
        if entry and entry["lease"] == gate.digest(lease["id"]):
            state = gate.read_role(folder, "turn", turn)
            use_code(gate, folder, state, turn, code, entry, True)


def participating(gate, bash, cwd, reading):
    checkouts = {}
    for path in (cwd, *reading.paths, *reading.targets, *reading.applies):
        path = absolute(os.fspath(path))
        if path is None:
            continue
        found = gate.checkout(os.fspath(path), file_target=not path.is_dir())
        if found and found.ref:
            checkouts.setdefault(found.identity, found)
            if len(checkouts) >= bash.CHECKOUTS:
                break
    return checkouts


def paused(gate, folder, turn, state, runs, actor):
    pauses = state.get("agent_pauses", {}) if actor else state
    key = actor or "pause"
    pause = pauses.get(key)
    if not pause or pause["count"] >= gate.MAX_DENIALS:
        return False
    now = gate.clock()
    handed_off = {run["branch"] for run in runs
                  if gate.is_run_open(run, now) or pause["since"] < run["opened"] <= now}
    outstanding = [branch for branch in pause["branches"] if branch not in handed_off
                   and not exception_covers(gate, state, branch, runs, claim=False)]
    # An owner-typed exception can claim the host's remaining branch at the next held write.
    claimable = not actor and len(outstanding) == 1 and state.get("exception", {}).get("branch") == ""
    denied = bool(outstanding) and not claimable
    previous = deepcopy(state)
    pause["branches"] = outstanding
    if denied:
        pause["count"] += 1
    if not outstanding or pause["count"] == gate.MAX_DENIALS:
        del pauses[key]
        if actor and not pauses:
            del state["agent_pauses"]
    store_turn(gate, folder, turn, previous, state)
    return denied


def resolved_targets(reading):
    return sorted({target for path in reading.targets if (target := absolute(os.fspath(path)))})


def other_writer(gate, runs, checkout, actor, *, since=None):
    return gate.run_open(runs, checkout, since=since, agent="delegate" if actor else None)


def before_bash(gate, bash, command, cwd, reading, turn, call, control, actor, setup_target=None):
    from host_write_policy import HOST_INSTRUCTIONS, instruction_path

    start_branch = start_origin = None
    if not control and (start := starts_work(command)):
        branch, paths = start
        current = start_checkout(gate, cwd, paths)
        if current and current.ref and not gate.start_allowed(key := current.branch(branch)):
            if actor or not turn or not call:
                return "permissionDecisionReason", START
            start_branch = key
            start_origin = [os.fspath(current.root), branch, call]
    if reading.harmless and reading.complete_targets and not start_branch:
        return None
    targets = resolved_targets(reading)
    prepaid = [gate.digest(setup_target)] if setup_target else []
    markdown_checkouts = set()
    markdown_transfer = set()
    with gate.role_state(create=True) as folder:
        started = gate.clock()
        runs = gate.run_records(folder)
        state = gate.read_role(folder, "turn", turn) if turn else None
        markdown_open = state is not None and not markdown_full(state)
        if not control and (not reading.harmless or start_branch):
            if start_branch:
                exception = current_exception(gate, state, runs) if state else None
                reconcile_start(gate, exception, release=True)
                if not exception or exception["branch"] != "":
                    return "permissionDecisionReason", START
            markdown_transfer = counted_transfer_paths(gate, bash, reading, targets)
            moving_companions = {absolute(path) for path in reading.nonmoving_targets} if reading.moves else set()
            checked_targets = []
            for target in targets:
                checkout = gate.checkout(os.fspath(target), file_target=True)
                if not checkout or not checkout.ref:
                    continue
                evidence = path_evidence(gate, bash, target, checkout)
                if evidence is None:
                    continue
                _, policy, existed = evidence
                if (counted_markdown(policy, existed) and target not in markdown_transfer
                        and not (actor and gate.subagent_open(runs, checkout.branch()))):
                    if target in moving_companions:
                        return "permissionDecisionReason", SPLIT_BRANCH_WRITE if start_branch else SPLIT_MOVING_WRITE
                    # Preserve the Markdown recovery message even if an earlier Bash violation set a pause.
                    if markdown_full(state) and (actor or not exception_covers(
                            gate, deepcopy(state), checkout.branch(), runs, claim=True)):
                        return "permissionDecisionReason", recovery(MARKDOWN_NOTICE, actor)
                    markdown_checkouts.add(checkout.identity)
                checked_targets.append((target, checkout, evidence))
            host_instructions = (targets and reading.complete_targets and not reading.applies
                                 and all(target.name in HOST_INSTRUCTIONS for target in targets))
            if state and not host_instructions and paused(gate, folder, turn, state, runs, actor):
                return "permissionDecisionReason", recovery(PAUSE, actor)
            previous = deepcopy(state)
            if start_branch and not exception_covers(gate, state, start_branch, runs, claim=True):
                return "permissionDecisionReason", START
            write_reason = SPLIT_BRANCH_WRITE if start_branch else recovery(SUBAGENT_WRITE if actor else WRITE, actor)
            for folder_path in reading.applies:
                target = absolute(os.fspath(folder_path))
                checkout = gate.checkout(os.fspath(target)) if target else None
                if not checkout or not checkout.ref:
                    continue
                if actor:
                    allowed = gate.subagent_open(runs, checkout.branch())
                else:
                    allowed = state is not None and exception_covers(gate, state, checkout.branch(), runs, claim=True)
                if not allowed:
                    return "permissionDecisionReason", write_reason
            source, placement = (None, None) if actor else bash.finished_transfer(reading, targets)
            for target, checkout, evidence in checked_targets:
                if target == setup_target:
                    continue
                placed = target == placement and not instruction_path(target.relative_to(checkout.root))
                if not may_change(gate, state, checkout, runs, evidence, bool(actor),
                                  placed=placed, removing=target == source, transferring=target in markdown_transfer):
                    if counted_markdown(evidence[1], evidence[2]) and markdown_full(state):
                        return "permissionDecisionReason", recovery(MARKDOWN_NOTICE, actor)
                    return "permissionDecisionReason", write_reason
                prepaid.append(evidence[0])
            # Ref edits in the same call can erase evidence of a successful start.
            if start_branch and not reading.changes_refs:
                state["exception"]["start"] = start_origin
            store_turn(gate, folder, turn, previous, state)

    if not call or not reading.needs_observation:
        return None
    checkouts = participating(gate, bash, cwd, reading)
    observed = {}
    for key, checkout in checkouts.items():
        if actor and gate.subagent_open(runs, checkout.branch()):
            continue
        concurrent_writer = other_writer(gate, runs, key, actor)
        if not concurrent_writer or key in markdown_checkouts:
            observed[key] = bash.snapshot(checkout, targets,
                                          opaque=(not reading.complete_targets or not targets) and not concurrent_writer)
    if observed:
        with gate.role_state(create=True) as folder:
            if gate.read_role(folder, "bash", call):
                gate.erase_role(folder, "bash", call)
                return None  # ambiguous paired events without a distinct tool id
            gate.save_role(folder, "bash", call, {"checkouts": observed, "prepaid": prepaid, "time": started,
                                                  "markdown_open": markdown_open,
                                                  "markdown_transfer": sorted(gate.digest(path) for path in markdown_transfer)})
    return None


def after_bash(gate, bash, event, cwd, reading, turn, call, actor, setup_target=None):
    if not call or not reading.needs_observation:
        return None
    with gate.role_state() as folder:
        saved = gate.read_role(folder, "bash", call)
        if not saved:
            return None
        gate.erase_role(folder, "bash", call)
        runs = gate.run_records(folder)
    if not 0 <= gate.clock() - saved["time"] <= 3600 * 1000000:
        return None
    checkouts = participating(gate, bash, cwd, reading)
    reported = bash.changed_paths(event.get("tool_response"), cwd)
    targets = resolved_targets(reading)
    target_tokens = {gate.digest(path) for path in targets}
    observed = []
    for key, before in saved["checkouts"].items():
        checkout = checkouts.get(key)
        if checkout and checkout.branch() == before["branch"]:
            literal_only = other_writer(gate, runs, key, actor, since=saved["time"])
            visibility_since = (saved["time"] if setup_target == checkout.root / ".gitignore"
                                and gate.digest(setup_target) in saved["prepaid"] else None)
            observed.append((checkout, list(bash.changes(checkout, before, reported, targets,
                                                          literal_only=literal_only,
                                                          visibility_since=visibility_since))))
    with gate.role_state() as folder:
        runs = gate.run_records(folder)
        state = gate.read_role(folder, "turn", turn) if turn else None
        previous = deepcopy(state)
        violations = set()
        markdown_growth = 0
        markdown_denied = False
        for checkout, changes in observed:
            branch = checkout.branch()
            if actor and gate.subagent_open(runs, branch, since=saved["time"]):
                continue
            open_run = gate.run_open(runs, checkout.identity, since=saved["time"])
            concurrent_writer = other_writer(gate, runs, checkout.identity, actor, since=saved["time"])
            for evidence, growth in changes:
                token, policy, existed = evidence
                markdown = counted_markdown(policy, existed)
                if (open_run and not markdown) or (concurrent_writer and token not in target_tokens):
                    continue
                if markdown and targets and reading.complete_targets and token not in target_tokens:
                    continue
                if markdown and state is not None and "markdown_open" in saved:
                    if token in saved.get("markdown_transfer", []):
                        continue
                    # All paths in this call share its pre-call allowance, even if another call crossed it first.
                    if saved["markdown_open"] or (not actor and exception_covers(gate, state, branch, runs, claim=True)):
                        markdown_growth += growth
                    else:
                        markdown_denied = True
                        violations.add(branch)
                    continue
                if token in saved["prepaid"]:
                    continue
                if not may_change(gate, state, checkout, runs, evidence, bool(actor)):
                    violations.add(branch)
                    if state is not None:
                        remember_new(gate, state, token, policy == "document", existed)
        if state is not None:
            add_markdown(state, markdown_growth)
        if state is not None and violations:
            pause = {"count": 0, "since": gate.clock(), "branches": sorted(violations)}
            if actor:
                pauses = state.setdefault("agent_pauses", {})
                if actor not in pauses and len(pauses) == gate.AGENT_PAUSES:
                    del pauses[min(pauses, key=lambda key: pauses[key]["since"])]
                pauses[actor] = pause
            else:
                state["pause"] = pause
        store_turn(gate, folder, turn, previous, state)
    if violations:
        return "additionalContext", recovery(MARKDOWN_NOTICE if markdown_denied else OBSERVED, actor)
    return None


def bash_event(gate, bash, event, kind, data, cwd, root, turn):
    command = data.get("command")
    if not cwd or not isinstance(command, str) or not command or len(command) >= INPUT_LIMIT or set(data) - BASH_KEYS:
        return None
    from shell_writes import read

    reading = read(command, os.fspath(cwd), os.fspath(gate.dr.account_home()), plugin_root=root)
    if reading is None:
        return None
    control = None if reading.harmless else bash.control_call(command, cwd, root)
    if control and kind == "PostToolUse":
        afk_answer(gate, control, turn, event)
    actor = gate.digest(event["agent_id"]) if subagent(event) else None
    call = tool_call_digest(gate, event, cwd, turn, command)
    if call and actor:
        call = gate.digest(call + actor)
    setup_target = None if actor else bash.setup_git_target(command, cwd, root)
    if kind == "PreToolUse":
        return before_bash(gate, bash, command, cwd, reading, turn, call, control, actor, setup_target)
    if not actor and turn and not control and (start := starts_work(command)):
        branch, paths = start
        checkout = start_checkout(gate, cwd, paths)
        if checkout:
            with gate.role_state() as folder:
                state = gate.read_role(folder, "turn", turn)
                previous = deepcopy(state)
                exception = state.get("exception", {})
                if call and exception.get("start") == [os.fspath(checkout.root), branch, call]:
                    exception["start"][2] = None  # A concurrent claim cannot reuse a start still in flight.
                    reconcile_start(gate, exception, release=False)
                    store_turn(gate, folder, turn, previous, state)
    return after_bash(gate, bash, event, cwd, reading, turn, call, actor, setup_target)


def handle(event, root):
    import auto_gate as gate
    import auto_gate_bash as bash
    import settings

    kind = event.get("hook_event_name")
    tool = event.get("tool_name")
    data = event.get("tool_input")
    if kind == "UserPromptSubmit":
        from typed_delegate import delegate_prompt, typed_prompt
        if delegate_prompt(typed_prompt(event)) != "host":
            return None
    elif (kind not in ("PreToolUse", "PostToolUse", "PostToolUseFailure") or not isinstance(data, dict)
          or tool not in (*FILE_TOOLS, "Skill", "Bash", "AskUserQuestion")
          or (kind != "PreToolUse" and tool == "Skill")):
        return None
    settings_snapshot = settings.load(canonical_only=True)
    if not gate.enabled(lambda **options: settings.delegation(settings_snapshot, **options)):
        return None
    turn = event_digest(gate, event, "session_id", "prompt_id")
    cwd = absolute(event.get("cwd"))
    if kind == "UserPromptSubmit":
        if cwd and (checkout := gate.checkout(os.fspath(cwd))) and checkout.ref:
            typed_exception(gate, event, turn)
    elif tool == "Bash":
        return bash_event(gate, bash, event, kind, data, cwd, root, turn)
    elif tool == "AskUserQuestion":
        if kind != "PostToolUseFailure":
            question_event(gate, event, kind, data, cwd, turn)
    elif kind != "PreToolUse":
        after_file(gate, event, kind, tool, data, cwd, turn)
    else:
        return file_or_skill(gate, bash, event, tool, data, cwd, turn)
    return None


def timeout(*_):
    raise TimeoutError("host role gate timeout")


def main():
    try:
        signal.signal(signal.SIGALRM, timeout)
        signal.alarm(2)
        if os.environ.get("FNL_AUTO_GATE", "").lower() in {"off", "0", "false", "no"}:
            return 0
        if os.environ.get("FNL_RUN_ROLE") == "worker":
            return 0
        import json
        from pathlib import Path

        root = absolute(os.environ.get("CLAUDE_PLUGIN_ROOT"))
        if root is None or not Path(__file__).resolve().is_relative_to(root):
            return 0
        raw = sys.stdin.buffer.read(FILE_COMPLETION_LIMIT + 1)
        if len(raw) > FILE_COMPLETION_LIMIT:
            return 0
        event = json.loads(raw)
        if not isinstance(event, dict):
            return 0
        if len(raw) >= INPUT_LIMIT:
            tool, data = event.get("tool_name"), event.get("tool_input")
            field = FILE_TOOLS.get(tool) if isinstance(tool, str) else None
            target = data.get(field) if field and isinstance(data, dict) else None
            file_completion = field and event.get("hook_event_name") == "PostToolUse"
            if not file_completion and (len(raw) >= MARKDOWN_INPUT_LIMIT
                                        or not isinstance(target, str) or not target.lower().endswith(".md")):
                return 0
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        result = handle(event, root)
        if result:
            field, message = result
            output = {"hookEventName": event["hook_event_name"], field: message}
            if field == "permissionDecisionReason":
                output["permissionDecision"] = "deny"
            os.write(1, (json.dumps({"hookSpecificOutput": output}) + "\n").encode())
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
