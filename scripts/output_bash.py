"""Lexical Bash exemptions for output cutting."""
from fnmatch import fnmatchcase
import re
import shlex
from pathlib import Path

from auto_gate_hook import BRACE, OPAQUE, REDIRECTIONS, ShellReader
from output_store import RUN, STATE, STORE, TEMP_PARENT

PROTECTED_NAMES = re.compile(
    r"skills|references|rules|agents|instructions|notes|memories|memory|briefs?|handovers?|constitution|"
    r"(?:skills?|references?|rules?|agent|instructions?|claude(?:\.local)?|agents(?:\.[a-z0-9_-]+)?|gemini|"
    r"copilot-instructions|"
    r"host(?:-template)?|notes?|memory|memories|briefs|handovers)\.md|(?:[a-z0-9]+[-_])*(?:constitution|brief|handover)"
    r"(?:[-_][a-z0-9]+)*\.md|settings(?:\.local)?\.json|config\.toml|\.(?:cursor|windsurf|cline)rules|\.claude\.json|\.mcp\.json", re.I)
CREDENTIAL_FILES = re.compile(
    r"\.env(?:\..+|rc)?|\.?(?:credentials?|secrets?)(?:\.(?:json|ya?ml|toml|ini|txt))?|"
    r"\.aws|\.ssh|\.gnupg|\.kube|\.netrc|_netrc|\.npmrc|\.pypirc|\.git-credentials|"
    r"hosts\.yml|application_default_credentials\.json|id_(?:rsa|dsa|ecdsa|ed25519)|"
    r".+\.(?:key|pem|p12|pfx|kdbx)", re.I)
CREDENTIAL_COMMANDS = {
    "env": (), "printenv": (), "set": ("",), "export": ("", "-p"), "declare": ("", "-p", "-x", "-xp"),
    "typeset": ("", "-p", "-x", "-xp"), "security": (), "secret-tool": (), "pass": (), "vault": (),
    "op": (), "bw": (), "gopass": (), "keyctl": (), "ssh-add": (), "gpg": ("--export-secret",),
    "gh": ("auth token", "auth status", "auth refresh"), "git": ("credential", "credential-*"),
    "aws": ("secretsmanager", "ssm get-parameter*", "configure export-credentials", "sts assume-role*", "ecr get-login*"),
    "gcloud": ("secrets", "auth print-access-token", "auth print-identity-token", "auth application-default"),
    "az": ("keyvault", "account get-access-token"), "kubectl": ("get secret", "get secrets"),
    "docker": ("secret inspect",), "npm": ("token", "config list", "config get"),
}
RULE_SCRIPTS = {
    "brief_check.py", "review_brief.py", "handover_state.py", "handover_survey.py",
    "instructions_write.py", "session_start.py", "precompact.py",
}
FILE_READERS = {"cat", "tac", "sed", "head", "tail", "less", "more", "bat", "nl", "awk"}
ASSIGNMENT = re.compile(r"([a-zA-Z_][a-zA-Z0-9_]*)=(.*)", re.S)
VARIABLE = re.compile(r"\$(?:\{([a-zA-Z_][a-zA-Z0-9_]*)\}|([a-zA-Z_][a-zA-Z0-9_]*))")
OTHER_PARAMETER = re.compile(r"\$[a-zA-Z0-9_@*#?\$!{\-]")
DYNAMIC = re.compile(r"[$`*?\[\]~\0\1]")
PREFIX_WORDS = {"if", "then", "elif", "else", "while", "until", "do", "{", "!", "time", "command", "builtin", "exec",
                "sudo"}


def path_flags(path):
    """Words in a path are matched as complete components."""
    parts = Path(path).parts
    stored = any(next_part == STORE and (part in (STATE, TEMP_PARENT) or RUN.fullmatch(part))
                 for part, next_part in zip(parts, parts[1:]))
    stored = stored or any(
        folder == ".system_generated" and steps == "steps" and number.isascii() and number.isdecimal()
        and name == "output.txt"
        for folder, steps, number, name in zip(parts, parts[1:], parts[2:], parts[3:]))
    prompts = any(pair in {(".claude", "commands"), (".codex", "prompts"), (".agents", "workflows")}
                  for pair in zip(parts, parts[1:]))
    return (stored or prompts or any(PROTECTED_NAMES.fullmatch(part) for part in parts),
            stored or any(CREDENTIAL_FILES.fullmatch(part) for part in parts))


def protected(path, cwd, *, reader=True):
    if not path or len(path) > 4096 or any(c in path for c in ("\0", "\n", "\r")) or "://" in path:
        return False
    if path.startswith("~/"):
        from data_root import account_home
        path = str(account_home() / path[2:])
    direct = path_flags(path)
    if direct[1] or (reader and direct[0]):
        return True
    literal_path = Path(path)
    if cwd is None and not literal_path.is_absolute():
        return False
    joined = literal_path if cwd is None else cwd / literal_path
    joined_flags = path_flags(joined)
    if joined_flags[1] or (reader and joined_flags[0]):
        return True
    resolved = path_flags(joined.resolve())
    return resolved[1] or (reader and resolved[0])


def links(command):
    """Yield words and redirection operands, excluding comments and here document bodies."""
    shell = ShellReader(command)
    words, redirects, documents = [], [], []
    redirect, parens, pending = "", 0, False
    while shell.pos < len(command):
        start = shell.pos
        char = command[start]
        if char in " \t" or command.startswith("\\\n", start):
            shell.pos = shell.continued(start + (char in " \t"))
            continue
        if char == "#":
            end = command.find("\n", start)
            shell.pos = len(command) if end < 0 else end
            continue
        op, end = shell.operator() if char in ";&|<>()\n" else ("", start)
        if not op:
            heredoc = redirect in ("<<", "<<-")
            word, quoted = shell.word(0, delimiter=heredoc)
            raw = command[start:shell.pos]
            if redirect:
                if heredoc:
                    documents.append((word, redirect == "<<-", quoted))
                elif redirect not in ("<<<", "<&", ">&"):
                    redirects.append((word, raw, redirect.startswith("<")))
                redirect = ""
            elif not (not quoted and word.isascii() and word.isdigit()
                      and command[shell.pos:shell.pos + 1] in ("<", ">")):
                words.append((word, raw))
            pending = False
            continue
        shell.pos = end
        if redirect:
            raise ValueError("missing redirect operand")
        if op in REDIRECTIONS:
            redirect = op
            continue
        if op == "(":
            parens += 1
        elif op == ")":
            parens -= 1
            if parens < 0:
                raise ValueError("unmatched subshell")
        if words or redirects:
            yield words, redirects
            words, redirects = [], []
        if op != "\n":
            pending = op in ("&&", "||", "|", "|&")
        if op == "\n" and documents:
            shell.skip_here_documents(documents)
    if redirect or documents or parens or pending:
        raise ValueError("unfinished shell link")
    if words or redirects:
        yield words, redirects


def literal(word, raw, assignments, seen=frozenset()):
    """Follow plain variable assignments without expanding a command."""
    if OPAQUE in word:
        if OTHER_PARAMETER.search(VARIABLE.sub("", raw)):
            return None
        if not VARIABLE.search(raw):
            return word
        if any(c in raw for c in "'\\"):
            return None
        spelling = shlex.split(raw)
        if len(spelling) != 1:
            return None
        raw = spelling[0]
        names = {match[1] or match[2] for match in VARIABLE.finditer(raw)}
        if not names <= assignments.keys() or names & seen or len(seen) >= 16:
            return None
        values = {}
        for name in names:
            assigned = assignments[name]
            if assigned is None:
                return None
            value = literal(*assigned, assignments, seen | {name})
            if value is None:
                return None
            values[name] = value
        word = VARIABLE.sub(lambda m: values[m[1] or m[2]], raw)
    return word


def remember(assignments, assignment, raw):
    name = assignment[1]
    value = assignment[2], raw.split("=", 1)[-1]
    assignments[name] = value if assignments.get(name, value) == value else None


def script_operands(words):
    """Omit sed and awk program text, with -e/-f and awk variable/field separator options."""
    operands, program_supplied, skip = [], False, False
    for word, raw in words:
        if skip:
            skip = False
        elif word == "-e" or word == "--expression":
            program_supplied = skip = True
        elif word.startswith(("-e", "--expression=")):
            program_supplied = True
        elif word in ("-v", "-F"):
            skip = True
        elif word in ("-f", "--file"):
            program_supplied = True
        elif word.startswith(("-f", "--file=")):
            program_supplied = True
            prefix = 2 if word.startswith("-f") else len("--file=")
            operands.append((word[prefix:], raw[prefix:]))
        elif word.startswith("-") or program_supplied:
            operands.append((word, raw))
        else:
            program_supplied = True
    return operands


def directory_at(cwd, name):
    if name is None or DYNAMIC.search(name):
        return None
    target = Path(name)
    return target if target.is_absolute() else cwd / target if cwd is not None else None


def bash_words(command, cwd, *, plain_exit=False):
    """Return the program links for classification, or None for an exempt command."""
    assignments, commands = {}, []
    previous_cwd = cwd
    for words, redirects in links(command):
        git_bases, program, wrapper = [], "", False
        while words:
            word, raw = words[0]
            assignment = ASSIGNMENT.fullmatch(word)
            if assignment:
                remember(assignments, assignment, raw)
            elif wrapper and word.startswith("-"):
                if word not in ("--", "-p", "-n"):
                    return None
                if word == "--":
                    wrapper = False
            elif word not in PREFIX_WORDS or word != raw:
                break
            else:
                wrapper = word in ("command", "builtin", "exec", "sudo", "time")
            del words[0]
        read = False
        if words:
            program = Path(words[0][0]).name
            args = [word for word, _ in words[1:]]
            if program == "env":
                # An env invocation with a program is a wrapper. A dump has no program.
                args_start = next((i for i, (word, _) in enumerate(words[1:], 1)
                                   if not word.startswith("-") and not ASSIGNMENT.fullmatch(word)), None)
                if args_start is None or any(word in ("-S", "--split-string", "-u", "--unset") for word in args):
                    return None
                for word, raw in words[1:args_start]:
                    if assignment := ASSIGNMENT.fullmatch(word):
                        remember(assignments, assignment, raw)
                words = words[args_start:]
                program, args = Path(words[0][0]).name, [word for word, _ in words[1:]]
            if program in ("source", ".", "eval", "sh", "bash", "dash", "zsh", "ksh", "fish"):
                if not (plain_exit and program in ("sh", "bash", "dash", "zsh", "ksh")
                        and len(args) == 2 and args[0] == "-c" and re.fullmatch(r"exit [0-9]{1,3}", args[1])):
                    return None
            if program in ("cd", "pushd", "popd"):
                previous_cwd = cwd
                target = words[1:]
                while target and target[0][0] in ("-L", "-P", "-e", "--"):
                    option, _ = target.pop(0)
                    if option == "--":
                        break
                name = literal(*target[0], assignments) if program == "cd" and len(target) == 1 else None
                cwd = directory_at(cwd, name) if name and name != "-" else None
            if program == "git":
                index = 1
                git_cwd = cwd
                while index < len(words):
                    flag = words[index][0]
                    if flag == "-C" and index + 1 < len(words):
                        name = literal(*words[index + 1], assignments)
                        if name != "":
                            git_cwd = directory_at(git_cwd, name)
                            git_bases.append(git_cwd)
                        index += 2
                    elif flag in ("-c", "--git-dir", "--work-tree") and index + 1 < len(words):
                        index += 2
                    elif flag.startswith("-"):
                        index += 1
                    else:
                        break
                if index < len(words):
                    words = [words[0], *words[index:]]
                    args = [word for word, _ in words[1:]]
            if program in CREDENTIAL_COMMANDS:
                forms = CREDENTIAL_COMMANDS[program]
                joined = " ".join(args)
                if not forms or any(fnmatchcase(joined, form) or fnmatchcase(joined, form + " *") for form in forms):
                    return None
            if program.startswith("python"):
                script = next((word for word in args if not word.startswith("-")), "")
                if script and not {"-m", "-c"}.intersection(args[:args.index(script)]):
                    program = Path(script).name
            if program in RULE_SCRIPTS or program == "output.py" and ("find" in args or "list" in args):
                return None
            read = program in FILE_READERS or program == "git" and args[:1] == ["show"]
            if OPAQUE in program or BRACE in program:
                return None
            commands.append(" ".join(word for word, _ in words))
        operands = script_operands(words[1:]) if program in ("sed", "awk") else words[1:]
        if program in ("cd", "pushd", "popd"):
            operands = []
        bases = ((None,) if (git_bases or [cwd])[-1] is None
                 else dict.fromkeys((cwd, previous_cwd, *git_bases)))
        for word, raw, incoming in [*((word, raw, False) for word, raw in operands), *redirects]:
            examine_as_reader = read or incoming and not words
            if word.startswith("-") and "=" not in word:
                continue
            if word.startswith("-") and "=" in word:
                word, raw = word.split("=", 1)[1], raw.split("=", 1)[-1]
            if read and program == "git" and ":" in word:
                word = re.sub(r"^(?:[^:]+:|:[0-3]:|:)", "", word)
                raw = re.sub(r"^(?:[^:]+:|:[0-3]:|:)", "", raw)
            value = literal(word, raw, assignments)
            if value is None:
                if examine_as_reader:
                    return None
                continue
            if examine_as_reader and DYNAMIC.search(value):
                # A dynamic directory can be followed by a literal basename.
                basename = value.rsplit("/", 1)[-1]
                if basename == value or not basename or DYNAMIC.search(basename):
                    return None
            path = value.replace(OPAQUE, "_").replace(BRACE, "_")
            if any(protected(path, base, reader=examine_as_reader) for base in bases):
                return None
    return "\n".join(commands)
