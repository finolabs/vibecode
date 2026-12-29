#!/usr/bin/env python3
"""Claude Code PreToolUse run-name gate (docs/specs/run-names.md part C); every other path prints nothing, exit 0.

It checks the ledger label of a direct dispatch or a background shell script launch with a literal dispatch id.
Direct dispatches also get the log name check. The command is read lexically in memory only: never expanded, run,
stored, logged, printed or sent. It never prints an allow.
"""

import os
import re
import signal
import stat
import sys

INPUT_LIMIT = 64 * 1024
LEDGER_LIMIT = 4 * 1024 * 1024
LABEL_LIMIT = 120
DISPATCH_ID = re.compile(r'd[0-9]{8}-[0-9]{6}-[0-9a-f]{4}')
ID_IN_CALL = DISPATCH_ID
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*=')
VARIABLE_FD = re.compile(r'\{[A-Za-z_][A-Za-z0-9_]*\}')
MESSAGE = ('Run-name gate: a delegated run must carry its ledger label as the Bash description and write its log '
           'under the ledger log stem (delegate references/loop.md step 4).')
SCRIPT_SENTENCE = ' A call that does not start the run belongs in the foreground, or after the run has ended.'
OPERATORS = ('&&', '||', ';;', '|&', '&>>', '&>', '>>', '<<<', '<<-', '<<', '<>', '>|', '>&', '<&',
             '>', '<', ';', '&', '|', '(', ')')
SEPARATORS = {';', '&&', '||', '&', '|', '|&', '\n'}
REDIRECTS = {'>', '>>', '<', '<<<', '<>', '>|', '>&', '<&', '&>', '&>>'}
RESERVED = {'if', 'then', 'else', 'elif', 'fi', 'while', 'until', 'for', 'do', 'done', 'case', 'esac', 'function',
            'select', '{', '}', '[[', ']]', '!', 'time', 'coproc'}
PYTHON = {'python', 'python3'}
SHELLS = {'bash', 'sh', 'zsh'}
SHELL_FLAGS = re.compile(r'-[efilnuvx]+')
INTERPRETER_FLAGS = {'-I', '-B', '-E', '-s', '-S', '-u', '-IB', '-BI'}
WRAPPER_OPTIONS = ('--family', '--dispatch-id', '--hard-cap-minutes', '--claude-config-dir', '--codex-home',
                   '--brief-file', '--save-log')  # in order
SAVED_LOG = object()
SCRIPT_LAUNCH = object()
FAMILIES = {'claude', 'codex', 'antigravity', 'zcode'}
UNCERTAIN_TARGET = set('$`~*?[')


class Uncertain(Exception):
    """The command cannot be classified with certainty: no decision."""


class Word:
    def __init__(self, raw, text, start=None):
        self.raw = raw  # as written
        self.text = text  # quotes and escapes removed; expansions kept as written
        self.start = start  # offset of `raw` in the command

    def base(self):
        return self.text.rsplit('/', 1)[-1]


def skip_nested(command, index, closer):
    """Index after the `closer` that ends a `$(`, `${` or backtick unit started before `index`; quotes nest."""
    depth = 1
    while index < len(command):
        char = command[index]
        if char == '\\':
            index += 2
            continue
        if closer == '`':
            if char == '`':
                return index + 1
            index += 1
            continue
        if char == "'":
            end = command.find("'", index + 1)
            if end < 0:
                raise Uncertain()
            index = end + 1
            continue
        if char == '"':
            index = read_double(command, index + 1)[0]
            continue
        if char == '`':
            index = skip_nested(command, index + 1, '`')
            continue
        if char == '$' and command[index + 1:index + 2] in ('(', '{'):
            index = skip_nested(command, index + 2, ')' if command[index + 1] == '(' else '}')
            continue
        opener = '(' if closer == ')' else '{'
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    raise Uncertain()


def read_double(command, index):
    """(index after the closing quote, text) of a double-quoted string whose opening quote is before `index`."""
    text = []
    while index < len(command):
        char = command[index]
        if char == '"':
            return index + 1, ''.join(text)
        if char == '\\' and index + 1 < len(command):
            following = command[index + 1]
            text.append(following if following in '$`"\\\n' else char + following)
            index += 2
        elif char == '`' or (char == '$' and command[index + 1:index + 2] in ('(', '{')):
            end = skip_nested(command, index + 1 if char == '`' else index + 2,
                              '`' if char == '`' else (')' if command[index + 1] == '(' else '}'))
            text.append(command[index:end])
            index = end
        else:
            text.append(char)
            index += 1
    raise Uncertain()


def tokens(command):
    """Words, IO numbers and operators of the command; Uncertain on anything it cannot read lexically."""
    out, index, size = [], 0, len(command)
    while index < size:
        char = command[index]
        if char in ' \t':
            index += 1
        elif command.startswith('\\\n', index):
            index += 2
        elif char == '#':
            end = command.find('\n', index)
            index = size if end < 0 else end
        elif char == '\n':
            out.append(('op', '\n'))
            index += 1
        elif char in ';&|<>()':
            op = next(op for op in OPERATORS if command.startswith(op, index))
            if op in ('<', '>') and command[index + 1:index + 2] == '(':
                raise Uncertain()  # process substitution
            out.append(('op', op))
            index += len(op)
        else:
            start, text = index, []
            while index < size and command[index] not in ' \t\n;&|<>()':
                char = command[index]
                if char == '\\':
                    if index + 1 >= size:
                        raise Uncertain()
                    if command[index + 1] != '\n':
                        text.append(command[index + 1])
                    index += 2
                elif char == "'":
                    end = command.find("'", index + 1)
                    if end < 0:
                        raise Uncertain()
                    text.append(command[index + 1:end])
                    index = end + 1
                elif char == '"':
                    index, part = read_double(command, index + 1)
                    text.append(part)
                elif char == '`' or (char == '$' and command[index + 1:index + 2] in ('(', '{')):
                    end = skip_nested(command, index + 1 if char == '`' else index + 2,
                                      '`' if char == '`' else (')' if command[index + 1] == '(' else '}'))
                    text.append(command[index:end])
                    index = end
                else:
                    text.append(char)
                    index += 1
            raw = command[start:index]
            if (raw.isdigit() or VARIABLE_FD.fullmatch(raw)) and index < size and command[index] in '<>':
                out.append(('io', raw))
            else:
                out.append(('word', Word(raw, ''.join(text), start)))
    return out


def simple_commands(items):
    """[(words, redirects, piped)] at the top level; a redirect is (fd or None, operator, target Word)."""
    commands, words, redirects, io = [], [], [], None
    index = 0
    while index < len(items):
        kind, value = items[index]
        if kind == 'io':
            io = value
        elif kind == 'op' and value in REDIRECTS:
            if index + 1 >= len(items) or items[index + 1][0] != 'word':
                raise Uncertain()
            redirects.append((io, value, items[index + 1][1]))
            io = None
            index += 1
        elif kind == 'op' and value in SEPARATORS:
            if words or redirects:
                commands.append((words, redirects, value in ('|', '|&')))
            elif value != '\n':
                raise Uncertain()
            words, redirects = [], []
        elif kind == 'op':
            raise Uncertain()  # a subshell, a case arm, a here-document or a function definition
        else:
            if not words and value.raw in RESERVED:
                raise Uncertain()  # a compound statement or brace group
            words.append(value)
        index += 1
    if io is not None:
        raise Uncertain()
    if words or redirects:
        commands.append((words, redirects, False))
    return commands


def literal_id(word):
    """The id a word spells literally, bare or in one pair of quotes; Uncertain for any other value."""
    raw = word.raw
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in '\'"':
        raw = raw[1:-1]
    if not DISPATCH_ID.fullmatch(raw):
        raise Uncertain()
    return raw


def dispatch_command(commands):
    """(words, redirects, piped, script index) of the one simple command that runs `delegate_env.py`: prefix
    assignments, a Python interpreter with its options, then the script word. Uncertain otherwise."""
    found = [(words, redirects, piped, index) for words, redirects, piped in commands
             for index, word in enumerate(words) if word.base() == 'delegate_env.py']
    if len(found) != 1:
        raise Uncertain()
    words, redirects, piped, script = found[0]
    position = 0
    while position < script and ASSIGNMENT.match(words[position].raw):
        position += 1
    if position >= script or words[position].base() not in PYTHON:
        raise Uncertain()
    if any(word.raw not in INTERPRETER_FLAGS for word in words[position + 1:script]):
        raise Uncertain()
    return words, redirects, piped, script


def valid_cap(word):
    """True when the cap is what the wrapper accepts: ASCII digits, 1 to 1440, bare or in one pair of quotes."""
    raw = word.raw
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in '\'"':
        raw = raw[1:-1]
    return re.fullmatch(r'0*[0-9]{1,4}', raw) is not None and 1 <= int(raw) <= 1440


def shell_script_args(words):
    """Arguments of a literal shell-script form, or no arguments if the script position is unclear."""
    position = 0
    while position < len(words) and ASSIGNMENT.match(words[position].raw):
        position += 1
    if position == len(words):
        return ()
    executable = words[position]
    position += 1
    if executable.text.endswith('.sh'):
        return words[position:]
    if executable.base() not in SHELLS:
        return ()
    while position < len(words) and SHELL_FLAGS.fullmatch(words[position].text):
        if 'n' in words[position].text:
            return ()  # syntax check does not run the script
        position += 1
    if position < len(words) and words[position].text == '--':
        position += 1
    elif position < len(words) and words[position].text.startswith(('-', '+')):
        return ()  # includes command-string and stdin modes
    if position == len(words):
        return ()
    path = words[position].text
    if not path or path == '-' or (not path.endswith('.sh') and UNCERTAIN_TARGET.intersection(path)):
        return ()
    return words[position + 1:]


def dispatch(command, *, script_background=False):
    """(id, stdout) of the dispatch. stdout is a target Word, None for no redirect, SAVED_LOG for a wrapper-opened
    file, SCRIPT_LAUNCH for a background shell script, or Ellipsis for an uncertain target.
    Raise Uncertain when there is no single readable launch."""
    items = tokens(command)
    commands = simple_commands(items)
    if script_background and not any('delegate_env.py' in word.text for kind, word in items if kind == 'word'):
        last = next((item for item in reversed(items) if item != ('op', '\n')), None)
        if last in (('op', '&&'), ('op', '||'), ('op', '|'), ('op', '|&')):
            raise Uncertain()  # an unfinished chain or pipeline
        ids = set(ID_IN_CALL.findall(command))
        if len(ids) == 1:
            ident = next(iter(ids))
            for words, _, _ in commands:
                if any(word.text == ident and literal_id(word) == ident for word in shell_script_args(words)):
                    return ident, SCRIPT_LAUNCH
        raise Uncertain()
    words, redirects, piped, script = dispatch_command(commands)
    ids = []
    for word in words[:script]:
        if not ASSIGNMENT.match(word.raw):
            break
        name, _, value = word.raw.partition('=')
        if name == 'FNL_DISPATCH_ID':
            if ids:
                raise Uncertain()  # a repeated prefix
            ids.append(literal_id(Word(value, '')))
    names, values, position = [], {}, script + 1
    while position < len(words) and words[position].raw != '--':
        option = words[position].raw
        if option not in WRAPPER_OPTIONS or option in names:
            raise Uncertain()
        names.append(option)
        if option == '--save-log':
            position += 1
            continue
        if position + 1 >= len(words):
            raise Uncertain()
        values[option] = words[position + 1].raw
        if option == '--dispatch-id':
            ids.append(literal_id(words[position + 1]))
        if option == '--family' and words[position + 1].raw not in FAMILIES:
            raise Uncertain()
        if option == '--hard-cap-minutes' and not valid_cap(words[position + 1]):
            raise Uncertain()  # delegate_env.py main refuses it
        position += 2
    children = words[position + 1:]
    if position >= len(words) or not children or not ids or len(set(ids)) != 1 or '--family' not in names:
        raise Uncertain()
    # delegate_env.py environment_options refuses a config folder of another family.
    if ('--claude-config-dir' in names and values['--family'] != 'claude'
            or '--codex-home' in names and values['--family'] != 'codex'):
        raise Uncertain()
    # The wrapper's own order rule (delegate_env.py main): with an id or a cap argument the options keep this order;
    # older capped launches without an id argument may put the cap first.
    if set(names).intersection(('--dispatch-id', '--hard-cap-minutes', '--brief-file', '--save-log')):
        order = [option for option in WRAPPER_OPTIONS if option in names]
        legacy = (['--hard-cap-minutes', '--family', *order[2:]]
                  if '--dispatch-id' not in names and '--hard-cap-minutes' in names else order)
        if names not in (order, legacy):
            raise Uncertain()
    reserved = WRAPPER_OPTIONS if '--brief-file' in names or '--save-log' in names else WRAPPER_OPTIONS[:-2]
    if '--dispatch-id' in names and any(word.text == '--' or word.text.partition('=')[0] in reserved
                                        for word in children):
        raise Uncertain()
    target = Ellipsis if piped else stdout_target(redirects)
    if target is None and '--save-log' in names and not any(
            io == '1' or (io is None and op not in ('<', '<<<', '<&')) for io, op, _ in redirects):
        target = SAVED_LOG
    return ids[0], target


def stdout_target(redirects):
    """The dispatch's own stdout target, applied left to right as the shell does."""
    inherit = None
    targets = {'1': inherit, '2': inherit}
    for io, op, target in redirects:
        if io is not None and io.startswith('{'):
            return Ellipsis  # `{fd}>f` opens another descriptor and names it in a variable
        if op in ('<', '<<<'):
            if io in ('1', '2'):
                return Ellipsis
            continue
        fd = io or ('0' if op == '<&' else '1')
        if op in ('&>', '&>>'):
            if io is not None:
                return Ellipsis
            targets['1'] = targets['2'] = target
        elif op in ('>&', '<&'):
            name = target.raw
            if name in ('1', '2') and fd in ('1', '2'):
                targets[fd] = targets[name]
            elif fd in ('1', '2') and op == '>&' and io is None and not name.isdigit() and name != '-':
                targets['1'] = targets['2'] = target
            elif fd in ('1', '2'):
                return Ellipsis
        elif op in ('<>', '>|'):
            if fd in ('1', '2'):
                return Ellipsis
        elif fd in ('1', '2'):
            targets[fd] = target
    return targets['1']


def log_ok(target, ident, slug):
    """True when the stdout target names `<id>-<slug>.json` or `.log` in a `.finolabs/logs` folder."""
    if target is SAVED_LOG:
        return True
    if target is Ellipsis:
        return True  # cannot compare: only the description is enforced
    if target is None:
        return False
    raw = target.raw
    if any(char in UNCERTAIN_TARGET for char in raw):
        return True
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in '\'"':
        raw = raw[1:-1]
    parts = raw.split('/')
    return parts[-3:-1] == ['.finolabs', 'logs'] and parts[-1] in (f'{ident}-{slug}.json', f'{ident}-{slug}.log')


def unique_keys(pairs):
    """`object_pairs_hook` refusing a repeated key: an ambiguous record is never read either way."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def refuse_constant(name):
    """`parse_constant` refusing NaN, Infinity and -Infinity, which strict JSON does not have."""
    raise ValueError('not strict JSON')


def ledger_record(ident):
    """The open start record of `ident`, kept to the fields the gate reads; None for no decision."""
    import json
    import data_root as dr
    with dr.root_folder() as folder:
        fd = os.open('ledger.jsonl', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022
                    or info.st_nlink != 1):
                return None
            # Only the last LEDGER_LIMIT bytes of the size the descriptor names; a change during the read is no decision.
            start_at = max(0, info.st_size - LEDGER_LIMIT)
            os.lseek(fd, start_at, os.SEEK_SET)
            chunks, remaining = [], info.st_size - start_at
            while remaining:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            after = os.fstat(fd)
        finally:
            os.close(fd)
    if remaining or (after.st_size, after.st_mtime_ns) != (info.st_size, info.st_mtime_ns):
        return None
    data = b''.join(chunks)
    # In a larger ledger a line counts as whole only when the newline before it is in the part read, so the first
    # line goes before any decoding, also when the part happens to start at that line: nothing earlier is read to tell.
    if start_at:
        data = data.partition(b'\n')[2]
    text = data.decode('utf-8')  # strict, once: a byte that is not UTF-8 raises
    records = []
    for line in text.split('\n'):
        if not line.strip():
            continue
        # Any malformed or ambiguous line raises, and so does NaN, Infinity or -Infinity.
        record = json.loads(line, object_pairs_hook=unique_keys, parse_constant=refuse_constant)
        if not isinstance(record, dict):
            return None
        if record.get('id') == ident:
            records.append(record)
    starts = [record for record in records if record.get('event') == 'start']
    if len(starts) != 1 or any(record.get('event') in ('finish', 'ended') for record in records):
        return None
    start = {key: starts[0].get(key) for key in (
        'agent', 'model', 'project', 'task', 'install', 'gateway', 'kind', 'coordinator', 'slug', 'log'
    )}
    if not all(isinstance(start[key], str) for key in ('agent', 'model', 'project', 'task')):
        return None
    if start['install'] is not None and not isinstance(start['install'], str):
        return None
    if start['slug'] is not None and not (isinstance(start['slug'], str) and len(start['slug']) <= 40
                                          and SLUG.fullmatch(start['slug'])):
        return None
    if start['log'] is not None and not isinstance(start['log'], bool):
        return None
    return start


def decide(event):
    """The deny reason for this hook input, or None for no decision."""
    if not isinstance(event, dict) or event.get('tool_name') != 'Bash':
        return None
    tool_input = event.get('tool_input')
    if not isinstance(tool_input, dict):
        return None
    command, description = tool_input.get('command'), tool_input.get('description')
    if not isinstance(command, str) or not isinstance(description, str):
        return None
    try:
        ident, stdout = dispatch(command, script_background=tool_input.get('run_in_background') is True)
    except (Uncertain, IndexError, StopIteration):
        return None
    try:
        record = ledger_record(ident)
    except Exception:
        return None
    if record is None:
        return None
    from run_names import SEPARATOR, run_label
    agent = record['agent']
    if agent == 'subagent' and record['kind'] == 'review' and isinstance(record['coordinator'], str):
        agent = record['coordinator']
    fields = (agent, record['model'], record['project'], record['task'], record['install'])
    label = run_label(*fields, gateway=record['gateway'] is True)
    through_script = stdout is SCRIPT_LAUNCH
    checks_log = not through_script and record['slug'] is not None and record['log'] is True
    if description == label and (not checks_log or log_ok(stdout, ident, record['slug'])):
        return None
    reason = MESSAGE + SCRIPT_SENTENCE if through_script else MESSAGE
    # Only the formatter supplies the shape and separators. Check the source too, before whitespace is folded.
    if (len(label) <= LABEL_LIMIT and all(value is None or value.isascii() for value in fields)
            and all(' ' <= char <= '~' for char in label[1:].replace(SEPARATOR, ' '))):
        reason += f' Expected description: {label}.'
    if checks_log:
        reason += f' Expected log: .finolabs/logs/{ident}-{record["slug"]}.json or .log.'
    return reason


def main():
    try:
        signal.signal(signal.SIGALRM, lambda *_: os._exit(0))
        signal.setitimer(signal.ITIMER_REAL, 1.0)
        if os.environ.get('FNL_RUN_NAME_GATE', '').lower() in {'off', '0', 'false', 'no'}:
            return 0
        # Decide nothing unless this file is the plugin's own script (docs/specs/run-names.md, Launch).
        root = os.environ.get('CLAUDE_PLUGIN_ROOT')
        if not root or not os.path.isabs(root):
            return 0
        root = os.path.realpath(root)
        if os.path.commonpath([root, os.path.realpath(__file__)]) != root:
            return 0
        import json
        raw = sys.stdin.buffer.read(INPUT_LIMIT)
        if len(raw) == INPUT_LIMIT:
            return 0
        sys.dont_write_bytecode = True
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        reason = decide(json.loads(raw))
        if reason is not None:
            # Claude Code's documented PreToolUse JSON decision, with exit 0, written after every check.
            os.write(1, (json.dumps({'hookSpecificOutput': {
                'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                'permissionDecisionReason': reason}}) + '\n').encode())
    except BaseException:
        pass
    finally:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
