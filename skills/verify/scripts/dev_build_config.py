"""The approved argument arrays of a repository's development build."""
import json

import checks_list as cl

FILE = 'dev-build.json'
APPROVALS = 'state/dev-build-approved'
REQUIRED = ('apply', 'return')
COMMANDS = (*REQUIRED, 'current', 'backup')


def parse(raw):
    data = json.loads(raw, object_pairs_hook=cl._object, parse_constant=cl._constant)
    if (not isinstance(data, dict) or set(data) - {'version', *COMMANDS}
            or not set(REQUIRED) <= data.keys() or type(data.get('version')) is not int or data['version'] != 1):
        raise ValueError('invalid development build file')
    for name in COMMANDS:
        if name in data:
            cl.check_argv(data[name])
    return {name: data[name] for name in COMMANDS if name in data}


def render(commands):
    raw = (json.dumps({'version': 1, **commands}, indent=2, ensure_ascii=True) + '\n').encode()
    parse(raw)
    return raw


def approved(code, root):
    raw, reason = cl.approved_bytes(code, root, filename=FILE, approvals=APPROVALS)
    if reason:
        return {}, reason
    try:
        return parse(raw), None
    except (ValueError, RecursionError):
        return {}, 'invalid'


def show(code, root):
    commands, reason = approved(code, root)
    if reason:
        print(f'Development build commands: none ({reason}).')
        return 0 if reason == 'no entry' else 3
    for name, argv in commands.items():
        print(f'{name} = {cl.check_argv(argv)}')
    return 0
