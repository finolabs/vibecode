"""Read literal write targets from a Bash or zsh command without executing it."""

import ast
import os
import re
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional


INPUT_LIMIT = 64 * 1024
DEPTH_LIMIT = 24
LIST_LIMIT = 64
STEP_LIMIT = 24 * 1024

# Source text cannot contain these characters. Keep expansion and quoting
# information until a word is used as a command, argument, or assignment.
VARIABLE = "\0"
TILDE = "\1"
UNKNOWN = "\2"
UNQUOTED = "\3"
NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z_0-9]*)=")
EXPANSION = re.compile(r"([\0\3])([A-Za-z_][A-Za-z_0-9]*)\0|[\1\2]")
LANGUAGE = re.compile(r"python(?:[23](?:\.\d+)?)?|node|ruby|perl")
SHELLS = {"ash", "bash", "dash", "ksh", "mksh", "sh", "zsh"}
OPERATORS = (";;&", "<<<", "<<-", "&>>", ";;", ";&", "&&", "||", "|&",
             "&>", "<<", ">>", "<&", ">&", "<>", ">|",
             "<", ">", ";", "&", "|", "(", ")", "\n")
OUTPUT = {">", ">>", ">|", ">&", "&>", "&>>", "<>"}
INPUT = {"<", "<&", "<<", "<<-", "<<<", "<>"}
REDIRECTS = OUTPUT | INPUT
PIPES = {"|", "|&"}
CONDITIONAL = {"&&", "||"}
LIST_END = {";", "\n", "&"}
UNSUPPORTED = {"if", "then", "else", "elif", "fi", "while", "until", "case",
               "esac", "select", "function", "[[", "]]", "coproc", "time", "in",
               "do", "done", "}"}


@dataclass
class Writes:
    targets: list = field(default_factory=list)
    nonmoving_targets: list = field(default_factory=list)
    applies: list = field(default_factory=list)
    paths: list = field(default_factory=list)
    opaque: bool = False
    moves: bool = False
    harmless: bool = True
    placement: Optional[tuple] = None  # not `tuple | None`: Python 3.9 evaluates it
    unlisted: bool = False
    changes_refs: bool = False

    @property
    def complete_targets(self):
        return not (self.opaque or self.unlisted)

    @property
    def needs_observation(self):
        return not self.moves and (not self.harmless or not self.complete_targets)


class Unreadable(ValueError):
    pass


class BudgetExceeded(Unreadable):
    pass


class Budget:
    def __init__(self):
        self.remaining = STEP_LIMIT

    def step(self, count=1):
        self.remaining -= count
        if self.remaining < 0:
            raise BudgetExceeded


@dataclass
class Word:
    text: str
    bare: bool
    assignment: str = ""
    splits: bool = False

    def keyword(self, text):
        return self.bare and self.text == text


@dataclass
class Redirect:
    op: str
    word: Word
    fd: str
    body: str = None


class Lexer:
    def __init__(self, source):
        self.source = source
        self.pos = 0
        # Associate expansions with their outer token so definitions can defer them.
        self.effects = []
        self.token_offset = 0

    def skip_space(self):
        source = self.source
        while self.pos < len(source):
            if source[self.pos] in " \t":
                self.pos += 1
            elif source.startswith("\\\n", self.pos):
                self.pos += 2
            else:
                break

    def skip_backticks(self):
        source = self.source
        self.pos += 1
        while self.pos < len(source):
            char = source[self.pos]
            self.pos += 1
            if char == "`":
                return
            if char == "\\":
                self.pos += 1
        raise Unreadable

    def dollar(self, depth, quoted):
        source = self.source
        prefix = VARIABLE if quoted else UNQUOTED
        self.pos += 1
        if source.startswith("(", self.pos):
            if source.startswith("((", self.pos):
                self.pos += 2
                self.expression(depth + 1, "$((")
                return UNKNOWN
            self.pos += 1
            tokens = []
            self.scan(tokens, substitution=True, depth=depth + 1)
            self.effects.append((self.token_offset, tokens))
            return UNKNOWN
        if source.startswith("{", self.pos):
            start = self.pos + 1
            self.pos = start
            quote, braces = "", 1
            while self.pos < len(source):
                char = source[self.pos]
                self.pos += 1
                if char == "\\" and quote != "'":
                    self.pos += 1
                elif char == quote:
                    quote = ""
                elif not quote:
                    if char in "'\"":
                        quote = char
                    elif char == "{":
                        braces += 1
                    elif char == "}":
                        braces -= 1
                        if not braces:
                            name = source[start:self.pos - 1]
                            if NAME.fullmatch(name):
                                return prefix + name + VARIABLE
                            self.effects.append((self.token_offset, None))
                            return UNKNOWN
            raise Unreadable
        name = NAME.match(source, self.pos)
        if name:
            self.pos = name.end()
            return prefix + name[0] + VARIABLE
        if source[self.pos:self.pos + 1] and source[self.pos] in "0123456789@*#?$!-":
            self.pos += 1
            return UNKNOWN
        return "$"

    def ansi_quote(self):
        source = self.source
        escapes = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f",
                   "n": "\n", "r": "\r", "t": "\t", "v": "\v", "'": "'",
                   '"': '"', "\\": "\\", "?": "?"}
        parts = []
        self.pos += 2
        while self.pos < len(source):
            char = source[self.pos]
            self.pos += 1
            if char == "'":
                return "".join(parts)
            if char == "\\":
                if self.pos == len(source):
                    break
                char = escapes.get(source[self.pos], UNKNOWN)
                self.pos += 1
            parts.append(char)
        raise Unreadable

    def word(self, depth, delimiter=False, *, expression=""):
        source = self.source
        start = self.pos
        parts, quote, bare, brace, assignment = [], "", True, False, ""
        splits = False
        while self.pos < len(source):
            char = source[self.pos]
            pair = source[self.pos:self.pos + 2]
            # zsh arithmetic commands can close at )) even after a quote that shell word parsing would consume.
            if expression == "((" and (char in "'\"" or pair in ("$'", '$"', "\\'", '\\"')):
                raise Unreadable
            if not quote and not delimiter and expression in ("", "[[") and pair in ("<(", ">("):
                self.pos += 2
                self.effects.append((self.token_offset, None))
                self.scan([], substitution=True, depth=depth + 1)
                parts.append(UNKNOWN)
                continue
            if not quote and char in " \t\n;&|<>()":
                break
            if not quote and not delimiter and pair == "$'":
                parts.append(self.ansi_quote())
                bare = False
                continue
            if not delimiter and quote != "'" and char == "$":
                if not quote and pair == '$"':
                    parts.append(UNKNOWN)
                    quote, bare = '"', False
                    self.pos += 2
                else:
                    expansion = self.dollar(depth, bool(quote))
                    parts.append(expansion)
                    splits |= not quote and expansion != "$"
                continue
            self.pos += 1
            if char == quote:
                quote = ""
            elif not quote and char in "'\"":
                quote, bare = char, False
            elif quote != "'" and char == "\\":
                if self.pos == len(source):
                    raise Unreadable
                escaped = source[self.pos]
                if quote and escaped not in '\\"$`\n':
                    parts.append(char)
                else:
                    self.pos += 1
                    if escaped != "\n":
                        parts.append(escaped)
                        bare = False
            elif not delimiter and quote != "'" and char == "`":
                self.pos -= 1
                backtick = self.pos
                self.skip_backticks()
                content = source[backtick + 1:self.pos - 1]
                if "\\" in content:
                    self.effects.append((self.token_offset, None))
                else:
                    nested = Lexer(content)
                    tokens = []
                    nested.scan(tokens, depth=depth + 1)
                    self.effects.extend((self.token_offset, effect) for _, effect in nested.effects)
                    self.effects.append((self.token_offset, tokens))
                parts.append(UNKNOWN)
                splits |= not quote
            elif not delimiter and not quote:
                if char in "*?[":
                    parts.append(UNKNOWN)
                elif char == "~" and (not parts or (assignment and self.pos == start + len(assignment) + 2)):
                    following = source[self.pos:self.pos + 1]
                    parts.append(TILDE if following in ("", "/", " ", "\t", "\n", ";", ")", "&", "|", ">", "<")
                                 else UNKNOWN)
                else:
                    if char == "=" and not assignment and bare:
                        match = ASSIGNMENT.fullmatch(source[start:self.pos]) if self.pos - start <= 256 else None
                        if match:
                            assignment = match[1]
                    brace |= char == "{"
                    parts.append(char)
            else:
                parts.append(char)
        if quote or self.pos == start:
            raise Unreadable
        value = "".join(parts)
        if source[start:self.pos] == "[":
            value = "["  # The test builtin has no closing glob bracket.
        if brace and any("," in match[1] or ".." in match[1] for match in re.finditer(r"\{([^{}]*)\}", value)):
            value += UNKNOWN
        return Word(value, bare, assignment, splits)

    def expression(self, depth, opening):
        """Read the expression's delimiters and expansions without lexing redirections."""
        if depth > DEPTH_LIMIT:
            raise Unreadable
        arithmetic = opening != "[["
        source, parentheses = self.source, 0
        while self.pos < len(source):
            self.skip_space()
            char = source[self.pos:self.pos + 1]
            if arithmetic and not parentheses and source.startswith("))", self.pos):
                self.pos += 2
                return
            if not char or char == ";" or (not arithmetic and char == "#"):
                break
            if char not in ";&|<>()\n" or (not arithmetic and source.startswith(("<(", ">("), self.pos)):
                word = self.word(depth, expression=opening)
                if not arithmetic and not parentheses and word.keyword("]]"):
                    return
                continue
            if char == ")" and not parentheses:
                break  # A single close may belong to a nested shell command.
            parentheses += (char == "(") - (char == ")")
            if depth + parentheses > DEPTH_LIMIT:
                break
            self.pos += 1
        raise Unreadable

    def here_documents(self, pending):
        source = self.source
        for redirect in pending:
            delimiter = redirect.word.text
            lines, continued = [], []
            while self.pos < len(source):
                end = source.find("\n", self.pos)
                newline = end >= 0
                end = end if newline else len(source)
                line = source[self.pos:end]
                self.pos = end + newline
                if redirect.op == "<<-":
                    line = line.lstrip("\t")
                if redirect.word.bare and newline and line.endswith("\\"):
                    if (len(line) - len(line.rstrip("\\"))) % 2:
                        continued.append(line[:-1])
                        continue
                if continued:
                    continued.append(line)
                    line = "".join(continued)
                    continued.clear()
                if line == delimiter:
                    redirect.body = "".join(lines)
                    break
                lines.append(line + ("\n" if newline else ""))
            else:
                raise Unreadable
        pending.clear()

    def scan(self, tokens, substitution=False, depth=0):
        if depth > DEPTH_LIMIT:
            raise Unreadable
        source, pending, parentheses = self.source, [], 0
        command_start = True
        while self.pos < len(source):
            self.skip_space()
            if self.pos == len(source):
                break
            if not depth:
                self.token_offset = len(tokens)
            char = source[self.pos]
            if char == "#":
                end = source.find("\n", self.pos)
                self.pos = len(source) if end < 0 else end
                continue
            if command_start:
                opening = source[self.pos:self.pos + 2]
                following = source[self.pos + 2:self.pos + 3]
                if opening == "((" or (opening == "[[" and following in " \t\n;&|<>()"):
                    self.pos += 2
                    self.expression(depth + 1, opening)
                    tokens.append(opening)
                    command_start = False
                    continue
            if char not in ";&|<>()\n" or source.startswith(("<(", ">("), self.pos):
                word = self.word(depth)
                if (word.bare and word.text.isascii() and word.text.isdigit()
                        and source[self.pos:self.pos + 1] in ("<", ">")
                        and not source.startswith(("<(", ">("), self.pos)):
                    self.redirection(tokens, pending, depth, word.text)
                else:
                    tokens.append(word)
                command_start = (command_start and word.bare and
                                 word.text in {"!", "{", "if", "then", "elif", "else", "while", "until", "do"})
                continue
            op = next(op for op in OPERATORS if source.startswith(op, self.pos))
            if op in REDIRECTS:
                self.redirection(tokens, pending, depth, "")
                command_start = False
                continue
            self.pos += len(op)
            if op == ")" and substitution and not parentheses and not pending:
                return
            parentheses += (op == "(") - (op == ")")
            if op == "\n" and pending:
                self.here_documents(pending)
            tokens.append(op)
            command_start = (op in PIPES | CONDITIONAL | LIST_END or op == "("
                             or op == ")" and tokens[-2:-1] == ["("])
        if substitution or pending:
            raise Unreadable

    def redirection(self, tokens, pending, depth, fd):
        op = next(op for op in OPERATORS if self.source.startswith(op, self.pos))
        self.pos += len(op)
        self.skip_space()
        is_document = op in ("<<", "<<-")
        if self.source[self.pos:self.pos + 1] == "#":
            raise Unreadable
        redirection = Redirect(op, self.word(depth, delimiter=is_document), fd)
        if is_document:
            pending.append(redirection)
        tokens.append(redirection)


@dataclass
class Command:
    words: list
    redirects: list
    group: list = None
    loop: list = None
    negate: bool = False
    subshell: bool = False
    branches: list = None
    expression: bool = False
    function: str = ""
    deferred_expansions: bool = False


class Parser:
    """Parse the small compound-command subset used by the reader."""

    def __init__(self, tokens, effects=()):
        self.tokens = tokens
        self.pos = 0
        self.effect_offsets = {offset for offset, _ in effects}
        self.deferred = set()

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self):
        token = self.peek()
        self.pos += 1
        return token

    def keyword(self, spelling):
        return isinstance(self.peek(), Word) and self.peek().keyword(spelling)

    def newlines(self):
        while self.peek() == "\n":
            self.take()

    def group(self, end, depth, *alternatives):
        self.newlines()
        program = []
        while (self.peek() is not None and self.peek() != end
               and not any(self.keyword(word) for word in (end, *alternatives))):
            program.append(self.link(depth))
        if self.peek() is None or (program and program[-1][1] in PIPES | CONDITIONAL):
            raise Unreadable
        if not alternatives:
            self.take()
        return program

    def if_branches(self, depth):
        self.take()  # if
        branches = []
        while True:
            condition = self.group("then", depth)
            body = self.group("fi", depth, "elif", "else")
            if not condition or not condition[-1][1] or not body or not body[-1][1]:
                raise Unreadable
            branches.append((condition, body))
            ending = self.take().text
            if ending == "fi":
                return branches
            if ending == "else":
                body = self.group("fi", depth)
                if not body or not body[-1][1]:
                    raise Unreadable
                return [*branches, (None, body)]

    def command(self, depth):
        if depth > DEPTH_LIMIT:
            raise Unreadable
        words, redirects, group, loop = [], [], None, None
        branches = None
        negate = self.keyword("!")
        if negate:
            self.take()
        start, function = self.pos, ""
        name = self.peek()
        if (isinstance(name, Word) and name.bare and NAME.fullmatch(name.text)
                and self.tokens[self.pos + 1:self.pos + 3] == ["(", ")"]
                and name.text not in UNSUPPORTED and name.text not in ("for", "if")):
            self.pos += 3
            self.newlines()
            if not self.keyword("{"):
                raise Unreadable
            function = name.text
        subshell = self.peek() == "("
        expression = self.peek() in ("((", "[[")
        if expression:
            self.take()
        elif subshell:
            self.take()
            group = self.group(")", depth + 1)
        elif self.keyword("{"):
            self.take()
            group = self.group("}", depth + 1)
            if not group or not group[-1][1]:
                raise Unreadable
        elif self.keyword("for"):
            self.take()
            variable = self.take()
            if not isinstance(variable, Word) or not variable.bare or not NAME.fullmatch(variable.text):
                raise Unreadable
            if self.keyword("in"):
                self.take()
                values = []
                while isinstance(self.peek(), Word):
                    values.append(self.take())
            else:
                values = [Word(UNKNOWN, False)]  # The positional arguments are unknown.
            if self.take() not in (";", "\n"):
                raise Unreadable
            self.newlines()
            if not self.keyword("do"):
                raise Unreadable
            self.take()
            group = self.group("done", depth + 1)
            if not group or not group[-1][1]:
                raise Unreadable
            loop = (variable.text, values)
        elif self.keyword("if"):
            branches = self.if_branches(depth + 1)
        elif isinstance(self.peek(), Word) and self.peek().bare and self.peek().text in UNSUPPORTED:
            raise Unreadable

        while isinstance(self.peek(), (Word, Redirect)):
            token = self.take()
            if isinstance(token, Word):
                if group is not None or branches is not None or expression:
                    raise Unreadable
                words.append(token)
            else:
                redirects.append(token)
        if not words and not redirects and group is None and branches is None and not expression:
            raise Unreadable
        if any(redirect.op in ("<<", "<<-") and redirect.body is None for redirect in redirects):
            raise Unreadable
        deferred_expansions = False
        if function:
            offsets = range(start, self.pos)
            deferred_expansions = not self.effect_offsets.isdisjoint(offsets)
            self.deferred.update(offsets)
        return Command(words, redirects, group, loop, negate, subshell, branches, expression,
                       function, deferred_expansions)

    def link(self, depth=0):
        command = self.command(depth)
        token = self.peek()
        if token is None or token == ")" or self.keyword("}") or self.keyword("done"):
            return command, ""
        if not isinstance(token, str) or token not in PIPES | CONDITIONAL | LIST_END:
            raise Unreadable
        self.take()
        self.newlines()
        return command, token


@dataclass
class State:
    cwd: str
    variables: dict = field(default_factory=dict)
    functions: dict = field(default_factory=dict)

    def bind(self, updates):
        # Bound the amount of state copied when a shell assignment is made.
        values = self.variables | updates
        if len(values) > 2 * LIST_LIMIT:
            raise Unreadable
        return replace(self, variables=values)

    def define(self, name, moves):
        functions = self.functions | {name: moves}
        if len(functions) > LIST_LIMIT:
            raise Unreadable
        return replace(self, functions=functions)


def joined(left, right):
    if left is None or left == right:
        return right
    if right is None:
        return left
    variables = {key: value for key, value in left.variables.items() if right.variables.get(key) == value}
    functions = left.functions | right.functions
    functions.update((name, True) for name, moves in left.functions.items() if moves)
    if len(functions) > LIST_LIMIT:
        raise Unreadable
    return State(left.cwd if left.cwd == right.cwd else None, variables, functions)


def absolute(path, cwd):
    if not path or UNKNOWN in path or "\0" in path:
        return None
    if not path.startswith("/"):
        if cwd is None:
            return None
        path = os.path.join(cwd, path)
    return os.path.normpath("/" + path.lstrip("/"))


def shell_reads_stdin(args):
    stdin = False
    options = iter(args)
    for arg in options:
        if arg in ("-", "--"):
            return stdin or next(options, None) is None
        if not arg.startswith(("-", "+")):
            return stdin
        if arg in ("--help", "--version"):
            return False
        if arg in ("--init-file", "--rcfile", "-o", "+o", "-O", "+O"):
            next(options, None)
        elif arg.startswith("-") and not arg.startswith("--"):
            if "c" in arg[1:] or "n" in arg[1:]:
                return False
            stdin |= "s" in arg[1:]
    return True


READ_ONLY = {
    ":", "true", "false", "echo", "printf", "pwd", "cat", "head", "tail", "wc", "grep",
    "egrep", "fgrep", "cut", "tr", "ls", "stat", "diff", "cmp", "readlink",
    "realpath", "which", "uname", "test", "[", "uptime", "sleep", "pgrep", "ps",
}
GIT_MOVERS = {"am", "checkout", "cherry-pick", "clean", "merge", "pull", "rebase",
              "reset", "restore", "revert", "stash", "switch"}
BRANCH_REF_FLAGS = {"--move", "--copy", "--delete"}
GIT_READ_ONLY = {"blame", "cat-file", "check-attr", "check-ignore", "describe", "diff", "diff-files",
                 "diff-index", "diff-tree", "for-each-ref", "grep", "log", "ls-files", "ls-remote",
                 "ls-tree", "merge-base", "rev-list", "rev-parse", "show", "show-ref", "status"}
GIT_READ_EFFECTS = ("--output", "--ext-diff", "--textconv", "--open-files-in-pager",
                    "--upload-pack", "--exec", "--filters", "--show-signature")
GIT_TRACE_FILES = re.compile(
    r"GIT_TRACE(?:_(?:CURL|FSMONITOR|PACK_ACCESS|PACKET|PERFORMANCE|REFS|SETUP|SHALLOW)|2(?:_EVENT|_PERF)?)?"
)
EXECUTION_VARIABLE = re.compile(
    r"^(?:PATH|BASH_ENV|ENV|CDPATH|PAGER|GH_PAGER|GIT_PAGER|GIT_EXTERNAL_DIFF|"
    r"GIT_SSH(?:_COMMAND)?|GIT_PROXY_COMMAND|GIT_CONFIG(?:_[A-Z0-9_]+)?|(?:LD|DYLD)_.*)$"
)
HEREDOC_EXPANSION = re.compile(r"\\([$\x60\\])|\$([A-Za-z_][A-Za-z_0-9]*)|\$\{([A-Za-z_][A-Za-z_0-9]*)\}"
                               r"|\$(?=[{('\x22$@*#?!0-9-])|\x60")


class Reader:
    def __init__(self, cwd, home, isdir, plugin_root=None):
        self.state = State(absolute(os.fspath(cwd) if cwd is not None else None, None))
        self.home = absolute(os.fspath(home) if home is not None else None, None)
        self.isdir = isdir
        self.plugin_root = plugin_root
        self.budget = Budget()
        self.result = Writes()
        self.targets, self.nonmoving_targets, self.applies, self.paths = set(), set(), set(), set()
        self.scripts = {}

    def uncertain(self):
        self.result.opaque = True
        self.result.harmless = False

    def unlisted_writes(self):
        """The shell syntax is known, but the command can write beyond its listed targets."""
        self.result.unlisted = True
        self.result.harmless = False

    def word(self, text, state, assignment=False):
        def replace(match):
            if match[0] == TILDE:
                return self.home or UNKNOWN
            if match[0] == UNKNOWN:
                return UNKNOWN
            value = state.variables.get(match[2], UNKNOWN)
            if match[1] == UNQUOTED and not assignment and (
                not value or any(char in value for char in " \t\n*?[")
            ):
                return UNKNOWN
            self.budget.step(len(value) // 64)
            return value

        return EXPANSION.sub(replace, text)

    def assignments(self, words, state):
        values = {}
        for word in words:
            key = word.assignment
            if key:
                if EXECUTION_VARIABLE.fullmatch(key):
                    self.result.harmless = False
                value = self.word(word.text[len(key) + 1:], state.bind(values), assignment=True)
                values[key] = value
        return state.bind(values) if values else state

    def path(self, word, cwd):
        path = absolute(word, cwd)
        if path is not None:
            self.paths.add(path)
        return path

    def target(self, word, cwd, *, moving=False):
        path = self.path(word, cwd)
        if path is None:
            self.uncertain()
        elif path != "/dev" and not path.startswith("/dev/"):
            self.result.harmless = False
            self.targets.add(path)
            if not moving:
                self.nonmoving_targets.add(path)
            self.scripts.pop(path, None)
            return path
        return None

    def apply(self, cwd):
        self.result.harmless = False
        if cwd is None:
            self.uncertain()
        else:
            self.paths.add(cwd)
            self.applies.add(cwd)

    def remember_script(self, path, body):
        if body is not None and path is not None:
            if len(self.scripts) >= LIST_LIMIT and path not in self.scripts:
                self.uncertain()
            else:
                self.scripts[path] = body

    def transfer(self, sources, dest, cwd, *, move=False, directory=None, moving=False):
        dest_path = self.path(dest, cwd)
        for source in sources:
            if move:
                self.target(source, cwd, moving=moving)
            elif self.path(source, cwd) is None:
                self.uncertain()
        if dest_path is None:
            self.uncertain()
            return
        if directory is None:
            try:
                directory = dest in (".", "..") or dest.endswith("/") or len(sources) > 1 or self.isdir(dest_path)
            except Exception:
                self.uncertain()
                return
        if not directory:
            self.target(dest_path, cwd, moving=moving)
            return
        for source in sources:
            if UNKNOWN in source or not source or os.path.basename(source.rstrip("/")) in ("", ".", ".."):
                self.uncertain()
            else:
                self.target(os.path.join(dest_path, os.path.basename(source.rstrip("/"))), cwd, moving=moving)

    def document(self, redirect, state):
        if not redirect.word.bare:
            return redirect.body

        def replace(match):
            if match[1] is not None:
                return match[1]
            name = match[2] or match[3]
            if name is None:
                self.uncertain()
                return UNKNOWN
            value = state.variables.get(name, UNKNOWN)
            self.budget.step(1 + len(value) // 64)
            return value

        return HEREDOC_EXPANSION.sub(replace, redirect.body)

    def redirects(self, redirects, state, stdin):
        stdout = None
        for redirect in redirects:
            word = self.word(redirect.word.text, state)
            op, fd = redirect.op, redirect.fd
            if op in OUTPUT:
                descriptor = word == "-" or re.fullmatch(r"[0-9]+-?", word)
                if op == ">&" and descriptor:
                    continue
                if word != "/dev/null":
                    self.result.harmless = False
                if op == ">&" and fd and fd != "1":
                    self.uncertain()
                    continue
                path = self.target(word, state.cwd)
                if fd in ("", "1"):
                    stdout = (path, op in (">>", "&>>", "<>"))
            elif op in ("<<", "<<-"):
                body = self.document(redirect, state)
                if fd in ("", "0"):
                    stdin = body
            elif fd in ("", "0"):
                if op == "<<<":
                    stdin = word + "\n"
                else:
                    if op == "<":
                        self.path(word, state.cwd)
                    stdin = None
        return stdin, stdout

    def program(self, program, start):
        """Follow shell lists with an abstract success and failure state."""
        success, failure = start, None
        previous, index, background = ";", 0, False
        while index < len(program):
            command, end = program[index]
            pipeline = [command]
            index += 1
            while end in PIPES and index < len(program):
                command, end = program[index]
                pipeline.append(command)
                index += 1
            current = success if previous == "&&" else failure if previous == "||" else joined(success, failure)
            if current is not None:
                scoped = end == "&" or len(pipeline) > 1
                ok, bad, body = None, None, None
                pipe_paths = set() if self.plugin_root is not None and len(pipeline) > 1 else None
                for command in pipeline:
                    if pipe_paths and any(redirect.fd in ("", "0") and redirect.op in INPUT
                                          for redirect in command.redirects):
                        pipe_paths.clear()
                    ok, bad, body = self.execute(command, current, body, pipe_paths)
                    if pipe_paths and any(redirect.fd in ("", "1") and redirect.op in OUTPUT - {"<>"}
                                          for redirect in command.redirects):
                        pipe_paths.clear()
                if scoped:
                    ok = current if ok is not None else None
                    bad = current if bad is not None else None
                if end == "&":
                    ok, bad, background = current, None, True
            else:
                if self.result.harmless and not self.proves_read_only(
                    [(item, "|" if offset < len(pipeline) - 1 else end)
                     for offset, item in enumerate(pipeline)], joined(success, failure) or start
                ):
                    self.result.harmless = False
                ok, bad = None, None
            success = joined(success if previous == "||" else None, ok)
            failure = joined(failure if previous == "&&" else None, bad)
            previous = end
        if background:
            self.result.harmless = False
        return success, failure

    def proves_read_only(self, program, start):
        probe = Reader(start.cwd, self.home, lambda _: False)
        probe.budget = self.budget
        probe.program(program, start)
        return probe.result.harmless

    def execute(self, command, state, stdin, pipe_paths=None):
        if (self.plugin_root is None or command.loop is not None
                or command.branches is not None or command.group is not None):
            return self.execute_link(command, state, stdin)
        # Hold read-only operands for a downstream link that takes code or
        # command arguments from the pipe.
        paths, harmless = self.paths, self.result.harmless
        self.paths, self.result.harmless = set(), True
        keep_paths = True
        try:
            result = self.execute_link(command, state, stdin, paths, pipe_paths)
            keep_paths = (not self.result.harmless or any(UNKNOWN in word.text for word in command.words)
                          or any(UNKNOWN in redirect.word.text for redirect in command.redirects))
            return result
        finally:
            if keep_paths:
                paths.update(self.paths)
                # A preceding cd can give this link a foreign write context.
                if state.cwd is not None and state.cwd != self.state.cwd:
                    paths.add(state.cwd)
            elif pipe_paths is not None:
                pipe_paths.update(self.paths)
            self.paths = paths
            self.result.harmless = harmless and self.result.harmless

    def execute_link(self, command, state, stdin, named_paths=None, pipe_paths=None):
        self.budget.step(1 + len(command.words) + len(command.redirects))
        if command.function:
            # Probe deferred effects with isolated state and no filesystem lookup.
            probe = Reader(state.cwd, self.home, lambda _: False)
            probe.budget = self.budget
            probe.execute_link(replace(command, function=""), state, stdin)
            complete = probe.result.complete_targets and not command.deferred_expansions
            if not probe.result.harmless or not complete:
                self.result.opaque = True
            moves = probe.result.moves and complete and not (probe.targets or probe.applies)
            state = state.define(command.function, moves)
            return (None, state, None) if command.negate else (state, None, None)

        body, output = self.redirects(command.redirects, state, stdin)
        if command.loop is not None:
            var, words = command.loop
            if EXECUTION_VARIABLE.fullmatch(var):
                self.result.harmless = False
            values = [self.word(word.text, state) for word in words[:LIST_LIMIT]]
            if len(words) > LIST_LIMIT:
                self.uncertain()
            ok, bad, produced = state, None, None
            for value in values:
                self.budget.step()
                current = joined(ok, bad).bind({var: value})
                ok, bad = self.program(command.group, current)
            if any(UNKNOWN in value for value in values) and not self.result.harmless:
                self.uncertain()
            if len(words) > LIST_LIMIT:
                return State(None), State(None), None
        elif command.branches is not None:
            pending, ok, bad, produced = state, None, None, None
            for condition, branch in command.branches:
                if condition:
                    ready, rejected = self.program(condition, pending)
                    # Check both arms, even when the abstract shell state only
                    # knows how to follow one outcome of the condition.
                    ready, pending = ready or pending, rejected or pending
                else:
                    ready, pending = pending, None
                branch_ok, branch_bad = self.program(branch, ready)
                ok, bad = joined(ok, branch_ok), joined(bad, branch_bad)
            ok = joined(ok, pending)  # No matching condition is a successful if.
        elif command.group is not None:
            ok, bad = self.program(command.group, state)
            if command.subshell:
                ok = state if ok is not None else None
                bad = state if bad is not None else None
            produced = None
        elif command.expression:
            ok, bad, produced = state, state, None
        else:
            try:
                ok, bad, produced = self.simple(command.words, state, body, named_paths, pipe_paths)
            except BudgetExceeded:
                raise
            except Unreadable:
                self.uncertain()
                ok, bad, produced = state, state, None
        if output is not None:
            path, append = output
            self.remember_script(path, UNKNOWN if append and produced is not None else produced)
            produced = None
        if command.negate:
            ok, bad = bad, ok
        return ok, bad, produced

    def argument_paths(self, args, cwd, *, skip=None):
        for index, arg in enumerate(args):
            if index == skip:
                continue
            if arg.startswith(("/", "./", "../")):
                self.path(arg, cwd)
            elif "=" in arg:
                _, value = arg.split("=", 1)
                if value.startswith("/"):
                    self.path(value, cwd)

    def simple(self, words, state, stdin, named_paths, pipe_paths):
        start = 0
        while start < len(words) and words[start].assignment:
            start += 1
        if start == len(words):
            return self.assignments(words, state), None, None
        if any(EXECUTION_VARIABLE.fullmatch(word.assignment) for word in words[:start]):
            self.result.harmless = False
        args = [self.word(word.text, state) for word in words[start:]]
        index = 0
        while index + 1 < len(args) and args[index] in ("command", "builtin", "exec"):
            if args[index + 1] == "--" and index + 2 < len(args):
                index += 2
            elif not args[index + 1].startswith("-"):
                index += 1
            else:
                break
        cmd, args = args[index], args[index + 1:]
        name = os.path.basename(cmd)
        cwd = state.cwd
        if index == 0 and cmd in state.functions:
            self.argument_paths(args, cwd)
            self.unlisted_writes()
            self.result.moves |= state.functions[cmd]
            state = State(None, functions=state.functions)
            return state, state, None
        if UNKNOWN not in cmd and LANGUAGE.fullmatch(name):
            script = None
            try:
                script = self.interpreter(name, args, cwd, stdin, pipe_paths)
            finally:
                self.argument_paths(args, cwd, skip=script)
            return state, state, None
        self.argument_paths(args, cwd)

        if UNKNOWN in cmd or not cmd:
            self.uncertain()
            return state, state, None
        operands = words[start + index + 1:]
        if name in CHECKED_READS or name in ("awk", "git", "sed"):
            if any(word.splits and UNKNOWN in arg for word, arg in zip(operands, args)):
                self.result.harmless = False
        if "/" in cmd and cmd not in (f"/bin/{name}", f"/usr/bin/{name}"):
            self.result.harmless = False
        if pipe_paths and (name == "xargs" or name in SHELLS and shell_reads_stdin(args)):
            self.paths.update(pipe_paths)
            pipe_paths.clear()
        if name == "cd":
            operands = args[1:] if args[:1] in (["--"], ["-L"], ["-P"]) else args
            folder = self.home if not operands else (
                self.path(operands[0], cwd) if len(operands) == 1 and not operands[0].startswith("-") else None
            )
            if folder is None:
                if len(operands) > 1 or (operands and operands[0].startswith("-") and operands[0] != "-"):
                    self.uncertain()
                return replace(state, cwd=None), state, None
            (self.paths if named_paths is None else named_paths).add(folder)
            # A literal cd supplies the lexical directory for subsequent links.
            return replace(state, cwd=folder), None, None
        if name in ("export", "readonly", "local", "declare", "typeset") and start == 0:
            if any(not word.assignment and not NAME.fullmatch(word.text) for word in words[1:]):
                self.result.harmless = False
            return self.assignments(words[1:], state), None, None
        if name in ("unset", "read"):
            if any(not NAME.fullmatch(arg) or EXECUTION_VARIABLE.fullmatch(arg) for arg in args):
                self.result.harmless = False
            return state.bind({arg: UNKNOWN for arg in args if NAME.fullmatch(arg)}), state, None
        if name == "pushd":
            operands = args[1:] if args[:1] == ["-n"] else args
            operands = operands[1:] if operands[:1] == ["--"] else operands
            if len(operands) == 1 and not operands[0].startswith(("-", "+")):
                self.path(operands[0], cwd)
        if name in ("source", ".", "eval", "pushd", "popd"):
            self.uncertain()
            return State(None), State(None), None
        if name == "false":
            return None, state, None
        if name in (":", "true"):
            return state, None, None

        output = None
        if name == "git":
            trace_state = self.assignments(words[:start], state)
            for key, value in trace_state.variables.items():
                if not GIT_TRACE_FILES.fullmatch(key):
                    continue
                if UNKNOWN in value:
                    self.uncertain()
                elif value.startswith("/"):
                    self.target(value, cwd)
                    if key.startswith("GIT_TRACE2"):
                        self.unlisted_writes()  # Trace2 also accepts a directory and names the log itself.
            self.git(args, cwd)
        elif name == "sed":
            self.sed(args, cwd)
        elif name == "awk":
            if not read_awk(args, operands):
                self.unlisted_writes()
        elif name in CHECKED_READS:
            if not CHECKED_READS[name](args):
                self.unlisted_writes()
        elif name in ("cp", "mv", "install"):
            self.copy_command(name, args, cwd)
        elif name == "tee":
            self.result.harmless = False
            files, options, _ = parse_options(args, {"-a", "-i"}, {"--append", "--ignore-interrupts"}, {})
            for word in files:
                self.remember_script(self.target(word, cwd), UNKNOWN if options & {"-a", "--append"} else stdin)
            output = stdin
        elif name == "dd":
            self.result.harmless = False
            destination = next((arg[3:] for arg in reversed(args) if arg.startswith("of=")), None)
            if destination is not None:
                self.target(destination, cwd)
            elif any(UNKNOWN in arg for arg in args):
                self.uncertain()
        elif name == "patch":
            self.patch(args, cwd)
        elif name in ("rm", "ln"):
            self.uncertain()
        elif name == "cat" and args in ([], ["-"], ["--", "-"]):
            output = stdin
        elif name == "printf" and args[:1] == ["-v"]:
            if len(args) >= 2 and NAME.fullmatch(args[1]):
                if EXECUTION_VARIABLE.fullmatch(args[1]):
                    self.result.harmless = False
                state = state.bind({args[1]: UNKNOWN})
            else:
                self.uncertain()
                state = replace(state, variables={})
        elif name in ("echo", "printf"):
            output = literal_output(name, args)
        elif name in ("test", "[") and set(args) & {"-v", "-R"}:
            self.result.harmless = False
        elif name == "mkdir":
            self.result.harmless = False
        elif name not in READ_ONLY:
            self.result.harmless = False
            script = self.path(cmd, cwd) if "/" in cmd else None
            if script in self.scripts:
                self.direct_script(self.scripts[script], cwd, [cmd, *args])
            else:
                self.unlisted_writes()
        return state, state, output

    def copy_command(self, name, args, cwd, git=False):
        self.result.harmless = False
        if git:
            short, long, parameters = {"-f", "-k", "-n", "-v"}, {"--force", "--dry-run", "--verbose"}, {}
        else:
            short = {"-" + flag for flag in "abDdfHiLlNnPpRrsSTUuvx"}
            long = {"--archive", "--backup", "--dereference", "--directory", "--force", "--interactive", "--link",
                    "--logical", "--no-clobber", "--no-dereference", "--no-target-directory", "--physical",
                    "--preserve", "--recursive", "--remove-destination", "--sparse", "--strip",
                    "--symbolic-link", "--update", "--verbose", "--reflink", "--parents",
                    "--preserve-context", "--no-preserve", "--one-file-system"}
            parameters = {"-t": "target", "--target-directory": "target", "-S": "suffix",
                          "--suffix": "suffix"}
            if name == "install":
                parameters |= {flag: "metadata" for flag in ("-B", "-f", "-g", "-m", "-M", "-o",
                                                             "--group", "--mode", "--owner", "--strip-program")}
        operands, options, values = parse_options(args, short, long, parameters)
        if name == "install" and options & {"-d", "--directory"}:
            self.uncertain()
            return
        if options & {"--parents", "-l", "--link", "-s", "--symbolic-link"} and name == "cp":
            self.uncertain()
            return
        if name == "cp" and options & {"-a", "-R", "-r", "--archive", "--recursive"}:
            self.uncertain()
        if "target" in values and operands:
            self.transfer(operands, values["target"], cwd, move=name == "mv", directory=True, moving=git)
        elif len(operands) >= 2:
            force_file = "-T" in options or "--no-target-directory" in options
            self.transfer(operands[:-1], operands[-1], cwd, move=name == "mv",
                          directory=False if force_file else None, moving=git)
        else:
            self.uncertain()

    def plain_transfer(self, program):
        """Identify one direct cp/mv with literal operands and harmless companions."""
        transfers = {"cp", "mv", "/bin/cp", "/bin/mv", "/usr/bin/cp", "/usr/bin/mv"}
        candidates = [command for command, _ in program if command.words and command.words[0].text in transfers]
        if len(candidates) != 1 or self.state.cwd is None:
            return None
        transfer, = candidates
        directories = []
        for command, link in program:
            words = [word.text for word in command.words]
            if (not words or link in PIPES | {"&"} or command.negate or command.group is not None
                    or command.branches is not None or command.expression
                    or command.words[0].assignment or any(EXPANSION.search(word) for word in words)):
                return None
            name, *args = words
            if command is transfer:
                if command.redirects:
                    return None
                if args[:1] == ["--"]:
                    args = args[1:]
                elif any(word.startswith("-") for word in args):
                    return None
                if len(args) != 2 or not all(args):
                    return None
                source, target = (os.path.join(self.state.cwd, word) for word in args)
                move = os.path.basename(name) == "mv"
            elif name in {"mkdir", "/bin/mkdir", "/usr/bin/mkdir"} and args[:1] == ["-p"]:
                if command.redirects or len(args) < 2 or any(not word or word.startswith("-") for word in args[1:]):
                    return None
                directories.extend(os.path.join(self.state.cwd, word) for word in args[1:])
            else:
                probe = Reader(self.state.cwd, self.home, self.isdir)
                probe.budget = self.budget
                ok, bad, _ = probe.execute(command, self.state, None)
                if not probe.result.harmless or any(state not in (None, self.state) for state in (ok, bad)):
                    return None
        return source, target, move, directories

    def git(self, args, cwd):
        index = 0
        while index < len(args) and args[index].startswith("-"):
            option = args[index]
            index += 1
            if option == "-C" or option.startswith("-C") and len(option) > 2:
                if option == "-C":
                    if index == len(args):
                        self.uncertain()
                        return
                    folder = args[index]
                    index += 1
                else:
                    folder = option[2:]
                if folder:
                    cwd = self.path(folder, cwd)
            elif option in ("-c", "--config-env", "--git-dir", "--work-tree", "--namespace"):
                if index == len(args):
                    self.uncertain()
                    return
                if option in ("--git-dir", "--work-tree"):
                    self.path(args[index], cwd)
                if option in ("-c", "--config-env"):
                    self.result.harmless = False
                index += 1
            elif option not in ("--no-pager", "--paginate", "--no-optional-locks", "--bare", "-p", "-P") and not option.startswith(
                ("--git-dir=", "--work-tree=", "--namespace=", "--config-env=", "-c")
            ):
                self.result.harmless = False
                return
            elif option in ("--paginate", "-p") or option.startswith(("--config-env=", "-c")):
                self.result.harmless = False

        verb = args[index] if index < len(args) else ""
        operands = args[index + 1:]
        flags = operands[:operands.index("--")] if "--" in operands else operands
        help_only = operands in (["-h"], ["--help"])
        read_stash = verb == "stash" and operands[:1] in (["list"], ["show"])
        if verb in GIT_MOVERS and not read_stash and not help_only:
            self.result.moves = True
        if help_only:
            return
        if verb in ("update-ref", "symbolic-ref") or verb == "branch" and any(
            flag.startswith("--") and len(flag) > 2 and any(option.startswith(flag) for option in BRANCH_REF_FLAGS)
            or re.match(r"^-[afilqrtv]*[mMcCdD]", flag) for flag in flags
        ):
            self.result.changes_refs = True
        read_effects = any(
            UNKNOWN in flag and flag.startswith(("-", UNKNOWN))
            or flag.startswith("--") and len(flag) > 2
            and any(option.startswith(flag.partition("=")[0]) for option in GIT_READ_EFFECTS)
            or verb == "grep" and re.match(r"^-[^-]*O", flag) for flag in flags
        )
        if read_stash:
            if read_effects:
                self.result.harmless = False
            return
        if verb == "apply":
            if read_effects:
                self.result.harmless = False
            if "--apply" in flags or not set(flags) & {"--check", "--stat", "--dry-run", "--numstat", "--summary"}:
                self.apply(cwd)
        elif verb == "mv":
            dry_run = "--dry-run" in flags or any(
                flag.startswith("-") and not flag.startswith("--") and "n" in flag[1:] for flag in flags
            )
            if not dry_run:
                self.result.moves = True
                self.copy_command("mv", operands, cwd, git=True)
        elif verb in ("branch", "tag", "worktree", "fetch"):
            if not read_git(verb, operands):
                self.result.harmless = False
        elif verb not in GIT_READ_ONLY or read_effects:
            self.result.harmless = False
            if UNKNOWN in verb:
                self.uncertain()

    def patch(self, args, cwd):
        # Directory/output options consume their operand before testing flags.
        _, options, values = parse_options(
            args, {"-" + flag for flag in "CbEflNnRsTtuvZ"},
            {"--backup", "--check", "--dry-run", "--stat", "--force", "--forward", "--reverse",
             "--silent", "--quiet", "--batch", "--binary", "--posix", "--verbose", "--remove-empty-files"},
            {"-d": "directory", "--directory": "directory", "-o": "output", "--output": "output",
             "-i": "input", "--input": "input", "-p": "strip", "--strip": "strip",
             "-r": "reject", "--reject-file": "reject", "-F": "fuzz", "--fuzz": "fuzz",
             "-z": "suffix", "--suffix": "suffix"},
        )
        if options & {"-C", "--check", "--stat", "--dry-run"}:
            return
        if "directory" in values:
            cwd = self.path(values["directory"], cwd)
        if "output" in values:
            if values["output"] != "-":
                self.target(values["output"], cwd)
        else:
            self.apply(cwd)
        if "reject" in values and values["reject"] != "-":
            self.target(values["reject"], cwd)

    def sed(self, args, cwd):
        inplace, script, files, index = False, False, [], 0
        expressions, external, ambiguous = [], False, False
        while index < len(args):
            option = args[index]
            index += 1
            if option == "--":
                files.extend(args[index:])
                break
            if option in ("--help", "--version"):
                if inplace:
                    self.result.harmless = False
                return
            if option == "--in-place" or option.startswith("--in-place="):
                inplace = True
            elif option in ("--expression", "--file", "--line-length"):
                if index == len(args):
                    raise Unreadable
                if option == "--expression":
                    expressions.append(args[index])
                external |= option == "--file"
                index += 1
                script |= option != "--line-length"
            elif option.startswith(("--expression=", "--file=", "--line-length=")):
                if option.startswith("--expression="):
                    expressions.append(option.partition("=")[2])
                external |= option.startswith("--file=")
                script |= not option.startswith("--line-length=")
            elif option.startswith("--"):
                if option not in {"--quiet", "--silent", "--regexp-extended", "--posix", "--unbuffered",
                                  "--separate", "--zero-terminated", "--sandbox", "--debug"}:
                    raise Unreadable
            elif option.startswith("-") and option != "-":
                flags = re.fullmatch(r"-[Enrsuzab]*(?:(i|e|f|l)(.*))?", option, re.S)
                if not flags:
                    raise Unreadable
                mode, attached = flags.groups()
                if mode == "i":
                    inplace = True
                    if not attached and index < len(args) and (
                        args[index] == "" or re.fullmatch(r"\.[A-Za-z0-9_.~-]+", args[index])
                    ):
                        index += 1  # BSD's separate backup suffix
                elif mode in ("e", "f"):
                    if not attached:
                        if index == len(args):
                            raise Unreadable
                        attached = args[index]
                        index += 1
                    if mode == "e":
                        expressions.append(attached)
                    external |= mode == "f"
                    script = True
                elif mode == "l" and not attached and index < len(args) and args[index].isdigit():
                    index += 1
            else:
                files.append(option)
                ambiguous |= option.startswith(UNKNOWN)
        if inplace:
            self.result.harmless = False
            for path in files if script else files[1:]:
                if path != "-":
                    self.target(path, cwd)
        elif (external or ambiguous
              or not read_sed("\n".join(expressions if script else files[:1]))):
            self.unlisted_writes()

    def interpreter(self, name, args, cwd, stdin, pipe_paths):
        self.result.harmless = False
        python = name.startswith("python")
        text, inplace, index = [], False, 0
        known_options = True
        while index < len(args):
            option = args[index]
            if option == "--":
                index += 1
                break
            if not option.startswith("-") or option == "-":
                break
            index += 1
            if option in ("--help", "--version") or python and option in ("-h", "-V"):
                return
            if name == "node" and option in ("-c", "--check"):
                return
            inline = (python and re.fullmatch(r"-[IEsSuBbOdqv]*c(.*)", option, re.S)
                      or name in ("perl", "ruby") and re.fullmatch(r"-[0-9anlpwW]*[eE](.*)", option, re.S)
                      or name == "node" and re.fullmatch(r"(?:-e|-p|-pe|--eval|--print)(?:=(.*))?", option, re.S))
            if inline:
                if inline[1]:
                    text.append(inline[1])
                elif index < len(args):
                    text.append(args[index])
                    index += 1
                else:
                    raise Unreadable
                if python or name == "node":
                    break
            elif name in ("perl", "ruby") and re.fullmatch(r"-[0-9anlpwW]*i.*", option, re.S):
                inplace = True
            elif python and option == "-m":
                self.unlisted_writes()
                return
            elif option in ("-I", "-M", "-X", "-W", "-r", "--require", "--import", "--input-type") and (
                not python or option in ("-X", "-W")
            ):
                if index == len(args):
                    raise Unreadable
                index += 1
            elif UNKNOWN in option:
                raise Unreadable
            elif not python or not re.fullmatch(r"-[IBbEOPsSudqv]+", option):
                known_options = False

        rest = args[index:]
        if inplace:
            for path in (rest if text else rest[1:]):
                if path != "-":
                    self.target(path, cwd)
        script_operand = None
        if text:
            program, argv = "\n".join(text), ["-c", *rest]
        elif not rest or rest[0] == "-":
            if pipe_paths:
                self.paths.update(pipe_paths)
                pipe_paths.clear()
            program, argv = stdin, rest or ["-"]
        else:
            path = absolute(rest[0], cwd)
            if path is not None:
                if known_options and self.plugin_script(rest[0], cwd):
                    script_operand = index
                else:
                    self.paths.add(path)
            program, argv = self.scripts.get(path), rest
        if program is not None:
            self.inline(name, program, cwd, argv)
        else:
            self.unlisted_writes()
        return script_operand

    def plugin_script(self, operand, cwd):
        if self.plugin_root is None:
            return False
        try:
            path = (Path(cwd or "/") / operand).resolve(strict=True)
            return path.is_relative_to(self.plugin_root) and path.is_file()
        except (OSError, RuntimeError, ValueError):
            return False

    def direct_script(self, body, cwd, argv):
        if body == UNKNOWN:
            self.uncertain()
            return
        if body.startswith("#!"):
            words = body.partition("\n")[0][2:].split()
            if words:
                name = os.path.basename(words[0])
                if name == "env" and len(words) > 1:
                    name = words[1]
                if LANGUAGE.fullmatch(name):
                    self.inline(name, body, cwd, argv)

    def inline(self, name, body, cwd, argv):
        self.budget.step(1 + len(body) // 16)
        if UNKNOWN in body:
            self.uncertain()
        elif name.startswith("python"):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    warnings.simplefilter("ignore", DeprecationWarning)
                    tree = ast.parse(body)
            except (SyntaxError, ValueError, RecursionError):
                self.uncertain()
            else:
                Python(self, cwd, argv).visit(tree.body)
        else:
            literal_calls(self, name, body, cwd)


def parse_options(args, short, long, parameters):
    """Separate operands, flags, and option values without treating values as files."""
    operands, flags, values = [], set(), {}
    args = iter(args)
    for word in args:
        if word == "--":
            operands.extend(args)
            break
        if not word.startswith("-") or word == "-":
            operands.append(word)
            continue
        if word.startswith("--"):
            name, equals, value = word.partition("=")
            if name in parameters:
                values[parameters[name]] = value if equals else next(args, None)
            elif name in long:
                flags.add(name)
            else:
                raise Unreadable
            continue
        for index, char in enumerate(word[1:], 2):
            name = "-" + char
            if name in parameters:
                values[parameters[name]] = word[index:] or next(args, None)
                break
            if name not in short:
                raise Unreadable
            flags.add(name)
    if None in values.values():
        raise Unreadable
    return operands, flags, values


SED_BRACKET = re.compile(r"\[\^?\]?(?:\[:[A-Za-z]+:\]|[^][\\\n]|\[(?![:.=]))+\]")
SED_DIGITS = re.compile(r"[0-9]+")
SED_FLAGS = re.compile(r"[gpiImM0-9]*")
SED_SPACE = re.compile(r"[ \t]*")


def read_sed(source):
    """Recognize addresses and literal sed commands that have no write effect."""
    if UNKNOWN in source:
        return False
    # A regex field accepts a complete bracket expression, so a delimiter in
    # that expression cannot be mistaken for the end of the field.
    index = 0
    while index < len(source):
        if source[index] in " \t;\n":
            index += 1
            continue
        if source[index] == "#":
            newline = source.find("\n", index)
            index = len(source) if newline < 0 else newline + 1
            continue
        for _ in range(2):
            index = SED_SPACE.match(source, index).end()
            char = source[index:index + 1]
            if char == "/":
                index = sed_field(source, index + 1, "/", regex=True)
                if source[index:index + 1] in ("I", "M"):
                    index += 1
            elif char == "$":
                index += 1
            elif number := SED_DIGITS.match(source, index):
                index = number.end()
            index = SED_SPACE.match(source, index).end()
            if source[index:index + 1] != ",":
                break
            index += 1
        if source[index:index + 1] == "!":
            index = SED_SPACE.match(source, index + 1).end()
        verb = source[index:index + 1]
        index += 1
        if verb in ("{", "}"):
            continue
        if verb in ("s", "y"):
            delimiter = source[index:index + 1]
            if not delimiter or delimiter in "\\\n\r" or not delimiter.isascii():
                return False
            index = sed_field(source, index + 1, delimiter, regex=verb == "s")
            index = sed_field(source, index, delimiter)
            if verb == "s":
                index = SED_FLAGS.match(source, index).end()
        elif verb in ("q", "Q"):
            index = SED_SPACE.match(source, index).end()
            if number := SED_DIGITS.match(source, index):
                index = number.end()
        elif verb not in ("=", "d", "D", "g", "G", "h", "H", "l", "n", "N", "p", "P", "x", "z"):
            return False
        index = SED_SPACE.match(source, index).end()
        if index < len(source) and source[index] not in ";\n}":
            return False
    return True


def sed_field(source, index, delimiter, *, regex=False):
    while index < len(source):
        char = source[index]
        if char == delimiter:
            return index + 1
        if char == "\\":
            index += 2
        elif regex and char == "[":
            match = SED_BRACKET.match(source, index)
            if not match:
                raise Unreadable
            index = match.end()
        else:
            index += 1
    raise Unreadable


AWK_EFFECT = re.compile(r"\bsystem\b|[>|@]")
AWK_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|#[^\n]*|\b(?:print|printf|system)\b|\|\||>>|[>|@"();{}]')


def read_awk(args, words):
    index = 0
    while index < len(args):
        option = args[index]
        if option == "--":
            index += 1
            break
        if not option.startswith("-"):
            break
        if option[:2] not in ("-F", "-v") or UNKNOWN in option:
            return False
        index += 2 if len(option) == 2 else 1
    if index >= len(args):
        return False
    program = args[index]
    if program != words[index].text or UNKNOWN in program:
        return False
    if not all(arg == "-" or not arg.startswith(("-", UNKNOWN)) for arg in args[index + 1:]):
        return False
    # Regex literals can contain quote and comment characters. In that case
    # require the effect tokens to be absent even before skipping strings.
    if "/" in program:
        return not AWK_EFFECT.search(program)
    depth, printing = 0, None
    for match in AWK_TOKEN.finditer(program.replace("\\\n", "")):
        token = match[0]
        if token in ("system", "|", ">>", "@", '"'):
            return False
        if token in ("print", "printf"):
            printing = depth
        elif token == ">" and printing is not None and depth <= printing:
            return False
        elif token in (";", "{", "}") and printing is not None and depth <= printing:
            printing = None
        depth += (token == "(") - (token == ")")
    return True


def read_find(args):
    words = iter(args)
    for word in words:
        if UNKNOWN in word or word.startswith(("-exec", "-ok", "-delete", "-fprint", "-fls")):
            return False
        if word in ("-name", "-iname", "-path", "-ipath", "-regex", "-iregex", "-lname", "-ilname"):
            if UNKNOWN in next(words, ""):
                return False
    return True


def read_sort(args):
    parse_options(
        args, {"-" + flag for flag in "bcCdfghimMnsruVz"},
        {"--check", "--merge", "--unique", "--ignore-leading-blanks", "--dictionary-order",
         "--ignore-case", "--general-numeric-sort", "--human-numeric-sort", "--ignore-nonprinting",
         "--month-sort", "--numeric-sort", "--reverse", "--stable", "--version-sort", "--zero-terminated"},
        {"-k": "key", "-t": "sep", "--key": "key", "--field-separator": "sep", "--sort": "type"},
    )
    flags = args[:args.index("--")] if "--" in args else args
    return not any(arg.startswith(UNKNOWN) for arg in flags)


def read_uniq(args):
    operands, _, _ = parse_options(
        args, {"-" + flag for flag in "cdiuz"},
        {"--count", "--repeated", "--ignore-case", "--unique", "--zero-terminated"},
        {"-f": "fields", "-s": "chars", "-w": "width", "--skip-fields": "fields",
         "--skip-chars": "chars", "--check-chars": "width"},
    )
    return len(operands) <= 1 and not any(UNKNOWN in arg for arg in operands)


def read_date(args):
    operands, _, _ = parse_options(
        args, {"-u", "-j"}, {"--utc", "--universal", "--rfc-3339", "--rfc-email", "--iso-8601"},
        {"-r": "reference", "--reference": "reference", "--date": "time"},
    )
    return len(operands) <= 1 and all(arg.startswith("+") for arg in operands)


def read_gh(args):
    if not args or any(UNKNOWN in arg for arg in args):
        return False
    if args[0] == "api":
        operands, _, values = parse_options(
            args[1:], {"-i"}, {"--include", "--paginate", "--slurp", "--silent"},
            {"-X": "method", "--method": "method", "-H": "header", "--header": "header",
             "-q": "jq", "--jq": "jq", "-t": "template", "--template": "template",
             "--hostname": "host"},
        )
        # Repeated methods are resolved by gh; require each one to be GET.
        return (len(operands) == 1 and operands[0] != "graphql" and values.get("method", "GET") == "GET"
                and not any(arg.startswith("-i") and arg != "-i" for arg in args[1:])
                and sum(arg.startswith(("-X", "--method")) for arg in args[1:]) <= 1
                and sum(arg.startswith(("-H", "--header")) for arg in args[1:]) <= 1
                and ("header" not in values or values["header"].partition(":")[0].lower()
                     in ("accept", "x-github-api-version")))
    verbs = {
        "pr": {"view", "list", "status", "checks", "diff"},
        "issue": {"view", "list", "status"},
        "repo": {"view", "list"},
        "run": {"view", "list", "watch"},
        "release": {"view", "list"},
        "search": {"code", "commits", "issues", "prs", "repos"},
    }
    if len(args) < 2 or args[1] not in verbs.get(args[0], ()):
        return False
    parse_options(
        args[2:], set(),
        {"--comments", "--draft", "--fail-fast", "--required", "--watch", "--patch",
         "--name-only", "--exit-status", "--log", "--log-failed"},
        {flag: flag for flag in ("--json", "--jq", "--template", "--repo", "-R", "--state",
                                 "--limit", "-L", "--search", "-S", "--author", "-A", "--assignee",
                                 "-a", "--base", "-B", "--head", "-H", "--label", "-l", "--interval", "-i",
                                 "--job", "-j", "-q", "-t")},
    )
    return True


def read_git(verb, args):
    if any(arg.startswith(UNKNOWN) for arg in args):
        return False
    if verb == "worktree":
        return args[:1] == ["list"] and set(args[1:]) <= {"--porcelain", "--verbose", "-v", "-z"}
    if verb == "fetch":
        parse_options(
            args, {"-" + flag for flag in "afkPpqtv"},
            {"--all", "--append", "--atomic", "--dry-run", "--force", "--keep", "--multiple", "--no-tags",
             "--no-recurse-submodules", "--prune", "--prune-tags", "--quiet", "--tags", "--verbose",
             "--no-write-fetch-head", "--no-auto-maintenance"},
            {flag: flag for flag in ("--depth", "--deepen", "--shallow-since", "--shallow-exclude")},
        )
        return True
    if verb == "branch" and args == ["--show-current"]:
        return True
    operands, flags, _ = parse_options(
        args, {"-v", "-l", "-a", "-r"},
        {"--list", "--all", "--remotes", "--verbose", "--no-color", "--ignore-case"},
        {flag: flag for flag in ("--sort", "--format", "--points-at")},
    )
    return not operands or "--list" in flags or verb == "tag" and "-l" in flags


def read_file(args):
    options = iter(args)
    for arg in options:
        if arg == "--":
            break
        if arg.startswith(("-", UNKNOWN)) and UNKNOWN in arg:
            return False
        if arg.startswith("--"):
            name = arg.partition("=")[0]
            if "--compile".startswith(name):
                return False
            if arg == name and arg in ("--exclude", "--exclude-quiet", "--files-from", "--magic-file",
                                       "--parameter", "--separator"):
                next(options, None)
            continue
        if match := re.match(r"^-[^-CemfFMP]*([CemfFMP])", arg):
            if match[1] == "C":
                return False
            if match.end() == len(arg):
                next(options, None)
    return True


CHECKED_READS = {
    "date": read_date,
    "file": read_file,
    "find": read_find,
    "gh": read_gh,
    "sort": read_sort,
    "uniq": read_uniq,
    "umask": lambda args: args in ([], ["-S"], ["-p"]),
}


def literal_output(name, args):
    if any(UNKNOWN in arg for arg in args):
        return UNKNOWN
    if name == "echo" and (not args or not args[0].startswith("-")) and not any("\\" in arg for arg in args):
        return " ".join(args) + "\n"
    if name == "printf" and args:
        fmt, *values = args
        if fmt in ("%s", "%s\\n", "%s\n"):
            return ("\n" if fmt != "%s" else "").join(values or [""]) + ("\n" if fmt != "%s" else "")
        if len(args) == 1 and "%" not in fmt and "\\" not in fmt:
            return fmt
    return None


class PythonRef(str):
    """A recognized name, separate from a literal string."""


@dataclass(eq=False)
class PythonFunction:
    node: ast.AST
    defaults: dict


class PythonPath(str):
    """A path constructed by a recognized pathlib expression."""


PYTHON_NAMES = {"open", "print", "str", "Path", "pathlib", "os", "sys", "shutil", "io", "builtins"}
PYTHON_OPEN = {"open", "io.open", "builtins.open"}
PYTHON_FILE = PythonRef("file")


class Python:
    """Walk Python for writes, keeping only values derived from literal input."""

    def __init__(self, reader, cwd, argv):
        self.reader, self.cwd, self.argv = reader, cwd, argv
        self.values, self.active = {}, set()
        self.depth, self.shared = 0, set()

    def unknown(self):
        self.reader.uncertain()
        return UNKNOWN

    def visit(self, node):
        if isinstance(node, list):
            for item in node:
                self.visit(item)
            return UNKNOWN
        if node is None:
            return UNKNOWN
        self.reader.budget.step()
        if self.depth >= DEPTH_LIMIT:
            return self.unknown()
        self.depth += 1
        try:
            return self.walk(node)
        finally:
            self.depth -= 1

    def walk(self, node):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str) and node.value.startswith("/"):
                self.reader.path(node.value, None)
            return node.value
        if isinstance(node, ast.Name):
            if node.id in self.values:
                return self.values[node.id]
            if node.id in PYTHON_NAMES:
                return PythonRef(node.id)
            return self.unknown()
        if isinstance(node, ast.Attribute):
            return self.attribute(self.visit(node.value), node.attr)
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, (ast.Tuple, ast.List, ast.Dict)):
            return self.collection(node)
        if isinstance(node, ast.Subscript):
            seq, index = self.visit(node.value), self.visit(node.slice)
            if isinstance(seq, (tuple, list)) and type(index) is int and -len(seq) <= index < len(seq):
                return seq[index]
            if isinstance(seq, dict) and type(index) in (str, int) and index in seq:
                return seq[index]
            return self.unknown()
        if isinstance(node, ast.BinOp):
            left, right = self.visit(node.left), self.visit(node.right)
            if self.text(left) and self.text(right):
                self.reader.budget.step((len(left) + len(right)) // 64)
                if isinstance(node.op, ast.Add) and type(left) is type(right) is str:
                    return left + right
                if isinstance(node.op, ast.Div) and isinstance(left, PythonPath):
                    return PythonPath(os.path.join(left, right))
            return self.unknown()
        if isinstance(node, ast.JoinedStr):
            parts = [self.visit(part) for part in node.values]
            if all(self.text(part) for part in parts):
                self.reader.budget.step(sum(map(len, parts)) // 64)
                return "".join(parts)
            return self.unknown()
        if isinstance(node, ast.FormattedValue):
            value = self.visit(node.value)
            self.visit(node.format_spec)
            if node.conversion == -1 and node.format_spec is None and (self.text(value) or type(value) is int):
                return str(value)
            return self.unknown()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                self.reader.budget.step()
                head = alias.name.partition(".")[0]
                if isinstance(node, ast.Import):
                    self.values[alias.asname or head] = PythonRef(alias.name if alias.asname else head)
                elif node.module and not node.level and alias.name != "*":
                    self.values[alias.asname or alias.name] = PythonRef(node.module + "." + alias.name)
                else:
                    self.unknown()
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return self.define(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.AugAssign)):
            value = self.visit(node.value)
            if isinstance(node, ast.AnnAssign):
                self.visit(node.annotation)
                if node.value is None:
                    return UNKNOWN
            if isinstance(node, ast.AugAssign):
                value = self.unknown()
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                self.bind(target, value)
            return value
        elif isinstance(node, (ast.If, ast.IfExp, ast.While)):
            self.visit(node.test)
            start = self.state()
            left, taken = self.branch(node.body, start)
            # A while body can run zero times before its else suite.
            if isinstance(node, ast.While):
                self.join(start, taken)
                self.visit(node.orelse)
                return self.unknown()
            right, skipped = self.branch(node.orelse, start)
            self.join(taken, skipped)
            if isinstance(node, ast.IfExp):
                return left if self.same(left, right) else self.unknown()
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            items = self.visit(node.iter)
            if isinstance(items, dict):
                items = tuple(items)
            if isinstance(items, tuple):
                for item in items:
                    self.reader.budget.step()
                    self.bind(node.target, item)
                    self.visit(node.body)
            else:
                start = self.state()
                self.values = self.copy(self.values)
                self.bind(node.target, self.unknown())
                self.visit(node.body)
                self.join(start, self.state())
            self.visit(node.orelse)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                value = self.visit(item.context_expr)
                self.bind(item.optional_vars, value if value is PYTHON_FILE else UNKNOWN)
            self.visit(node.body)
        elif isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            self.try_block(node)
        elif isinstance(node, ast.ExceptHandler):
            self.visit(node.type)
            if node.name:
                self.values[node.name] = UNKNOWN
            self.visit(node.body)
            if node.name:
                self.values[node.name] = UNKNOWN
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            # A shared binding may have changed when this call returns.
            self.shared.update(node.names)
            self.unknown()
        elif isinstance(node, (ast.Expr, ast.Return)):
            return self.visit(node.value)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                self.bind(target, UNKNOWN)
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            cwd, outer = self.state()
            self.values = self.copy(outer)
            for generator in node.generators:
                self.visit(generator.iter)
                self.bind(generator.target, UNKNOWN)
                self.visit(generator.ifs)
            self.visit([node.key, node.value] if isinstance(node, ast.DictComp) else node.elt)
            self.values = outer
            if cwd != self.cwd:
                self.cwd = None
            self.unknown()
        elif isinstance(node, ast.ClassDef):
            self.visit([*node.decorator_list, *node.bases, *node.keywords])
            start = self.state()
            self.branch(node.body, start)
            self.values = start[1]
            self.values[node.name] = self.unknown()
        elif not isinstance(node, ast.Pass):
            for child in ast.iter_child_nodes(node):
                self.visit(child)
            self.unknown()
        return UNKNOWN

    @staticmethod
    def text(value):
        return type(value) in (str, PythonPath) and UNKNOWN not in value

    def attribute(self, receiver, attr):
        if isinstance(receiver, PythonRef):
            if receiver == "sys" and attr == "argv":
                return self.argv
            self.reader.budget.step(len(receiver) // 64)
            return PythonRef(receiver + "." + attr)
        if isinstance(receiver, PythonPath) and attr == "parent":
            return PythonPath(os.path.dirname(receiver) or ".")
        return self.unknown()

    def collection(self, node):
        if isinstance(node, ast.Dict):
            pairs = [(self.visit(key), self.visit(value)) for key, value in zip(node.keys, node.values)]
            if len(pairs) <= LIST_LIMIT and all(type(key) in (str, int) and key != UNKNOWN for key, _ in pairs):
                return dict(pairs)
        else:
            items = tuple(self.visit(item) for item in node.elts)
            if len(items) <= LIST_LIMIT:
                return items
        return self.unknown()

    def call(self, node):
        if isinstance(node.func, ast.Attribute):
            method = node.func.attr
            receiver = self.visit(node.func.value)
            fn = self.attribute(receiver, method) if isinstance(receiver, PythonRef) else UNKNOWN
        else:
            method, receiver = "", UNKNOWN
            fn = self.visit(node.func)
        args = [self.visit(item) for item in node.args]
        keywords = {kw.arg: self.visit(kw.value) for kw in node.keywords}

        if isinstance(fn, PythonFunction):
            unpacked = None in keywords or any(isinstance(item, ast.Starred) for item in node.args)
            return self.local_call(fn, args, keywords, unpacked)
        name = fn if isinstance(fn, PythonRef) else ""

        def arg(index, key, default=UNKNOWN):
            return args[index] if index < len(args) else keywords.get(key, default)

        joinpath = method == "joinpath" and isinstance(receiver, PythonPath)
        if joinpath or name in ("Path", "pathlib.Path", "pathlib.PosixPath", "pathlib.PurePath",
                                "pathlib.PurePosixPath", "os.path.join"):
            parts = [receiver, *args] if method == "joinpath" else args
            if not keywords and all(self.text(part) for part in parts):
                self.reader.budget.step(sum(map(len, parts)) // 64)
                path = os.path.join(*parts) if parts else "."
                return path if name == "os.path.join" else PythonPath(path)
            return self.unknown()
        if name in ("Path.cwd", "pathlib.Path.cwd", "Path.home", "pathlib.Path.home", "os.getcwd"):
            path = self.reader.home if name.endswith(".home") else self.cwd
            return (path if name == "os.getcwd" else PythonPath(path)) if path is not None else self.unknown()
        if name in ("str", "os.fspath") and args and self.text(args[0]):
            return str(args[0])
        if isinstance(receiver, dict) and method == "items" and not (args or keywords):
            return tuple(receiver.items())
        if method in ("write_text", "write_bytes"):
            self.target(receiver if isinstance(receiver, PythonPath) else UNKNOWN)
        elif name in PYTHON_OPEN or method == "open" and not name:
            if name in PYTHON_OPEN:
                path, mode = arg(0, "file"), arg(1, "mode", "r")
            else:
                path = receiver if isinstance(receiver, PythonPath) else UNKNOWN
                mode = arg(0, "mode", "r")
            flags = set(mode) if self.text(mode) and len(mode) <= 3 else set()
            if (len(flags & set("rwax")) != 1 or len(flags) != len(mode) or
                    flags - set("rwax+bt") or {"b", "t"} <= flags or None in keywords):
                self.unknown()
            elif flags & set("wax+"):
                self.target(path)
            elif self.text(path):
                self.reader.path(path, self.cwd)
            return PYTHON_FILE
        elif name in ("shutil.copy", "shutil.copy2", "shutil.move"):
            src, dst = arg(0, "src"), arg(1, "dst")
            self.reader.transfer([src if self.text(src) else UNKNOWN], dst if self.text(dst) else UNKNOWN,
                                 self.cwd, move=name == "shutil.move")
        elif name in ("shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree"):
            src, dst = arg(0, "src"), arg(1, "dst")
            if self.text(src):
                self.reader.path(src, self.cwd)
            if name == "shutil.copytree":
                if self.text(dst):
                    self.reader.path(dst, self.cwd)
                self.unknown()  # The descendant names are not supplied in the command.
            else:
                self.target(dst)
        elif name in ("os.rename", "os.replace"):
            if {"src_dir_fd", "dst_dir_fd", None} & keywords.keys():
                self.unknown()
            else:
                self.target(arg(0, "src"))
                self.target(arg(1, "dst"))
        elif name == "os.chdir":
            path = arg(0, "path")
            self.cwd = self.reader.path(path, self.cwd) if self.text(path) else None
            if self.cwd is None:
                self.unknown()
        elif name not in ("print", "builtins.print", "file.write", "file.writelines", "file.close"):
            self.unknown()
        return UNKNOWN

    def target(self, value):
        if self.text(value):
            self.reader.budget.step(len(value) // 64)
            self.reader.target(value, self.cwd)
        else:
            self.unknown()

    def bind(self, target, value, depth=0):
        if target is None:
            return
        self.reader.budget.step()
        if depth >= DEPTH_LIMIT:
            self.unknown()
            return
        if isinstance(target, ast.Name):
            self.values[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            items = value if isinstance(value, tuple) and len(value) == len(target.elts) else (UNKNOWN,) * len(target.elts)
            for child, item in zip(target.elts, items):
                self.bind(child, item, depth + 1)
        else:
            self.visit(target)
            if isinstance(target, (ast.Attribute, ast.Subscript)) and isinstance(target.value, ast.Name):
                self.values[target.value.id] = UNKNOWN
            self.unknown()

    def define(self, node):
        args = node.args
        positional = args.posonlyargs + args.args
        defaults = {param.arg: self.visit(value) for param, value in zip(
            positional[len(positional) - len(args.defaults):], args.defaults)}
        defaults.update((param.arg, self.visit(value)) for param, value in zip(args.kwonlyargs, args.kw_defaults)
                        if value is not None)
        function = PythonFunction(node, defaults)
        if isinstance(node, ast.Lambda):
            return function
        annotations = [param.annotation for param in ast.iter_child_nodes(args) if isinstance(param, ast.arg)]
        self.visit([*node.decorator_list, *annotations, node.returns])
        self.values[node.name] = function if not node.decorator_list else self.unknown()
        return UNKNOWN

    def local_call(self, function, passed, keywords, unpacked):
        node = function.node
        if node in self.active:
            return self.unknown()
        args = node.args
        positional = args.posonlyargs + args.args
        saved, shared = self.values, self.shared
        self.values, self.shared = self.copy(saved), set()
        self.active.add(node)
        try:
            for index, param in enumerate(positional + args.kwonlyargs):
                value = passed[index] if index < min(len(passed), len(positional)) else keywords.get(
                    param.arg, function.defaults.get(param.arg, UNKNOWN))
                self.values[param.arg] = UNKNOWN if unpacked else value
            for param in (args.vararg, args.kwarg):
                if param is not None:
                    self.values[param.arg] = UNKNOWN
            if isinstance(node, ast.Lambda):
                return self.visit(node.body)
            if len(node.body) == 1 and isinstance(node.body[0], ast.Return):
                return self.visit(node.body[0])
            return self.visit(node.body)
        finally:
            for name in self.shared:
                saved[name] = UNKNOWN
            shared.update(self.shared)
            self.values, self.shared = saved, shared
            self.active.remove(node)

    def state(self):
        return self.cwd, self.values

    def copy(self, values):
        self.reader.budget.step(len(values))
        return values.copy()

    def same(self, left, right):
        if isinstance(left, str) and isinstance(right, str) and left is not right:
            self.reader.budget.step(min(len(left), len(right)) // 64)
        return left is right or (type(left) is type(right) and isinstance(left, (str, int)) and left == right)

    def join(self, left, right):
        self.cwd = left[0] if left[0] == right[0] else None
        a, b = left[1], right[1]
        self.reader.budget.step(len(a) + len(b))
        self.values = {key: a[key] if key in a and self.same(a[key], b.get(key, UNKNOWN)) else UNKNOWN
                       for key in a.keys() | b.keys()}

    def branch(self, nodes, start):
        self.cwd, values = start
        self.values = self.copy(values)
        return self.visit(nodes), self.state()

    def try_block(self, node):
        start = self.state()
        _, body = self.branch(node.body, start)
        _, success = self.branch(node.orelse, body)
        self.join(start, body)
        failure = self.state()
        for handler in node.handlers:
            _, handled = self.branch(handler, failure)
            self.join(success, handled)
            success = self.state()
        self.cwd, self.values = success
        self.visit(node.finalbody)


@dataclass
class Quoted:
    text: str


CODE_WORD = re.compile(r"[A-Za-z_$][A-Za-z_0-9$]*|[ \t\r]+|::|=>|[^\n]|\n")
REGEX_LITERAL = re.compile(r"/(?:\\[^\n]|\[(?:\\[^\n]|[^\]\\\n])*\]|[^/[\\\n])*/")
QUOTE_LIKE = {
    "perl": re.compile(r"(qq|qw|qx|qr|tr|q|m|s|y)(?=[/({\[<!|])"),
    "ruby": re.compile(r"(%[qQrwxW]?)(?=[/({\[<!|])"),
}


def code_string(source, index, language):
    quote = source[index]
    double = quote != "'"
    parts = []
    index += 1
    while index < len(source):
        char = source[index]
        index += 1
        if char == quote:
            return Quoted("".join(parts)), index
        if char == "\\":
            if index == len(source):
                break
            following = source[index]
            index += 1
            if following == quote or following == "\\":
                char = following
            elif double and following in ("n", "r", "t"):
                char = {"n": "\n", "r": "\r", "t": "\t"}[following]
            else:
                char = UNKNOWN
        elif ((language == "perl" and double and char in "$@")
              or (language == "node" and quote == "`" and char == "$" and source[index:index + 1] == "{")
              or (language == "ruby" and double and char == "#" and source[index:index + 1] in ("{", "@", "$"))):
            char = UNKNOWN
        parts.append(char)
    raise Unreadable


def delimited(source, index, opener, closer):
    start, nested = index, 0
    while index < len(source):
        char = source[index]
        index += 1
        if char == "\\":
            index += 1
        elif char == closer:
            if not nested:
                return source[start:index - 1], index
            nested -= 1
        elif char == opener:
            nested += 1
    raise Unreadable


def code_tokens(source, language):
    """Keep string literals as single tokens and discard comments."""
    tokens, index = [], 0
    nesting = []
    close = {"(": ")", "[": "]", "{": "}"}
    while index < len(source):
        char = source[index]
        if (language == "node" and source.startswith("//", index)) or (language != "node" and char == "#"):
            end = source.find("\n", index)
            index = len(source) if end < 0 else end
        elif language == "node" and source.startswith("/*", index):
            end = source.find("*/", index + 2)
            if end < 0:
                raise Unreadable
            index = end + 2
        elif char in "'\"`":
            token, index = code_string(source, index, language)
            tokens.append(token if char != "`" or language == "node" else Quoted(UNKNOWN))
        elif (pattern := QUOTE_LIKE.get(language)) and (match := pattern.match(source, index)):
            opener = source[match.end()]
            closer = {"(": ")", "{": "}", "[": "]", "<": ">"}.get(opener, opener)
            part, index = delimited(source, match.end() + 1, opener, closer)
            if match[1] in ("s", "tr", "y"):
                if closer == opener:
                    _, index = delimited(source, index, opener, closer)
                else:
                    if source[index:index + 1] != opener:
                        raise Unreadable
                    _, index = delimited(source, index + 1, opener, closer)
            literal = part if match[1] in ("q", "%q") and "\\" not in part else UNKNOWN
            tokens.append(Quoted(literal))
        elif char == "/" and tokens and isinstance(tokens[-1], str) and tokens[-1] in {
            "=", "(", ",", ":", "return", "[", "=>", "!", ";", "?", "=~", "m", "qr", "~",
        }:
            # A regex literal can contain text that looks like a write call.
            regex = REGEX_LITERAL.match(source, index)
            if not regex:
                raise Unreadable
            index = regex.end()
            tokens.append(Quoted(UNKNOWN))
        else:
            match = CODE_WORD.match(source, index)
            index = match.end()
            if char in close:
                nesting.append(close[char])
                if len(nesting) > DEPTH_LIMIT:
                    raise Unreadable
            elif char in ")]}" and (not nesting or nesting.pop() != char):
                raise Unreadable
            if char not in " \t\r":
                tokens.append(match[0])
    if nesting:
        raise Unreadable
    return tokens


def code_arguments(tokens, index, count, budget):
    parens = index < len(tokens) and tokens[index] == "("
    index += parens
    args, start, depth = [], index, 0
    while index < len(tokens) and len(args) < count:
        budget.step()
        token = tokens[index]
        if not depth and (token == "," or token == ")" or not parens and token in (";", "\n", "or", "||", "do")):
            args.append(tokens[start:index])
            start = index + 1
            if token != ",":
                return args
        elif isinstance(token, str):
            depth += (token in ("(", "[", "{")) - (token in (")", "]", "}"))
        index += 1
    if len(args) < count and start < len(tokens):
        args.append(tokens[start:index])
    return args


NODE_WRITE = {"appendFile", "appendFileSync", "writeFile", "writeFileSync", "createWriteStream"}
NODE_COPY = {"copyFile", "copyFileSync", "cp", "cpSync"}
NODE_MOVE = {"rename", "renameSync"}


def literal_calls(reader, language, source, cwd):
    tokens = code_tokens(source, language)
    for index, token in enumerate(tokens):
        reader.budget.step()
        if isinstance(token, Quoted) and token.text.startswith("/"):
            reader.path(token.text, None)
        if not isinstance(token, str):
            continue
        previous = tokens[index - 2:index]
        following = tokens[index + 1:index + 2]
        if language == "node":
            if following != ["("]:
                continue
            if token in NODE_WRITE:
                operation, count = "write", 1
            elif token in NODE_COPY | NODE_MOVE:
                operation, count = ("move" if token in NODE_MOVE else "copy"), 2
            elif token in ("open", "openSync") and previous[1:] == ["."]:
                operation, count = "open", 2
            else:
                continue
        elif language == "ruby":
            if previous in (["File", "."], ["IO", "."]) and token in ("write", "binwrite", "open", "rename"):
                operation = {"binwrite": "write", "rename": "move"}.get(token, token)
                count = 1 if operation == "write" else 2
            elif previous == ["FileUtils", "."] and token in ("cp", "mv", "copy", "move"):
                operation, count = ("transfer" if token in ("cp", "copy") else "transfer_move"), 2
            else:
                continue
        elif token in ("open", "sysopen"):
            operation, count = ("perl_open" if token == "open" else "perl_sysopen"), 3
        else:
            continue

        args = code_arguments(tokens, index + 1, count, reader.budget)
        values = [part[0].text if len(part) == 1 and isinstance(part[0], Quoted) else UNKNOWN for part in args]
        values.extend([UNKNOWN] * (count - len(values)))
        if operation == "write":
            reader.target(values[0], cwd)
        elif operation in ("copy", "move"):
            if operation == "move":
                reader.target(values[0], cwd)
            else:
                reader.path(values[0], cwd)
            reader.target(values[1], cwd)
        elif operation in ("transfer", "transfer_move"):
            reader.transfer(values[:1], values[1], cwd, move=operation == "transfer_move")
        elif operation == "open":
            if values[1] == UNKNOWN:
                if args[1:]:
                    reader.uncertain()
            elif any(flag in values[1] for flag in "wax+"):
                reader.target(values[0], cwd)
        elif operation == "perl_sysopen":
            reader.uncertain()
        else:
            mode, path = values[1:]
            if mode == UNKNOWN:
                reader.uncertain()
            elif re.match(r"^(?:\+?[<>]{1,2}|\|)", mode):
                if mode.startswith("|"):
                    reader.uncertain()
                elif mode.startswith((">", "+")):
                    if len(args) == 2:
                        path = re.sub(r"^\+?[<>]{1,2}\s*", "", mode)
                    reader.target(path, cwd)


def shell_program(parser, reader):
    program = []
    parser.newlines()
    try:
        while parser.peek() is not None:
            link = parser.link()
            if parser.peek() is not None and not link[1]:
                raise Unreadable
            program.append(link)
        if program and program[-1][1] in PIPES | CONDITIONAL:
            reader.uncertain()
    except Unreadable:
        reader.uncertain()
    return program


def read(command, cwd, home, isdir=os.path.isdir, *, plugin_root=None):
    """Return literal write files and patch directories plus checkout discovery hints.

    The shell's current directory and home are supplied by the caller. Only
    copy/move destinations may be probed with isdir. The result is partial when
    parsing or bounded evaluation cannot continue, and never executes input.
    With a plugin root, the hints omit plugin script operands and read-only paths
    except directory changes and paths piped into command or code consumers.
    """
    try:
        reader = Reader(cwd, home, isdir, plugin_root)
    except Exception:
        return Writes(opaque=True, harmless=False)
    try:
        if (not isinstance(command, str) or len(command) > INPUT_LIMIT
                or len(command.encode("utf-8")) > INPUT_LIMIT
                or any(char in command for char in (VARIABLE, TILDE, UNKNOWN, UNQUOTED))):
            raise Unreadable
        lexer, tokens = Lexer(command), []
        try:
            lexer.scan(tokens)
        except Unreadable:
            reader.uncertain()
            while tokens and tokens[-1] not in (";", "\n", "&&", "||", "&"):
                tokens.pop()
        parser = Parser(tokens, lexer.effects)
        program = shell_program(parser, reader)
        effects = [effect for offset, effect in lexer.effects if offset not in parser.deferred]
        if None in effects:
            reader.uncertain()
        reader.program(program, reader.state)
        for substitution in effects:
            if substitution is not None and not reader.proves_read_only(
                shell_program(Parser(substitution), reader), reader.state
            ):
                reader.uncertain()
        if reader.targets and not reader.result.opaque and not effects:
            try:
                reader.result.placement = reader.plain_transfer(program)
            except BudgetExceeded:
                pass  # The ordinary write reading is already complete.
    except Exception:
        reader.uncertain()
    reader.result.targets = sorted(reader.targets)
    reader.result.nonmoving_targets = sorted(reader.nonmoving_targets)
    reader.result.applies = sorted(reader.applies)
    reader.result.paths = sorted(reader.paths)
    return reader.result
