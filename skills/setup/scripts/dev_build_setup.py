#!/usr/bin/env python3
"""Preview, approve, show or remove the development build commands of this repository."""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import checks_setup as setup
import dev_build_config as config

STATE = 'state/dev-build-setup'


def preview(root, action, commands, migrates_data=False):
    data_root = setup.dr.consent_root()
    if data_root is None:
        raise ValueError('invalid data root')
    main, common = setup.cl.layout(root)
    code = setup.cl.code_of(main)
    previous = setup.current_project(main, config.FILE)
    content = config.render(commands).decode() if action == 'save' else None
    plan, digest = setup.preview_file(root, action, content, previous, code, main, common, data_root,
                                      filename=config.FILE, state_dir=STATE)
    target = main.joinpath(*setup.cl.PROJECT_FOLDERS, config.FILE)
    print(f'Target: {target}')
    if content is None:
        print(f'Remove the command file and approved digest for repository {code}.')
    else:
        print(content, end='')
        print(setup.PREVIEW_NOTICE)
        print('Apply approves these exact bytes. An edited file needs approval again before a command can run.')
        if migrates_data and 'backup' not in commands:
            print('Warning: this build migrates data. Add a backup command or keep a copy of the data before applying.')
    if plan['backup']:
        print(f'Backup: {target.with_name(plan["backup"])}')
    if plan['add_exclude']:
        print('Apply adds .finolabs/ to .git/info/exclude.')
    print(f'Digest: {digest}')
    print('Preview expires in 60 minutes. No command was run.')


def main(argv=None):
    parser = setup.cs.Parser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    draft = actions.add_parser('preview')
    for name in config.COMMANDS:
        draft.add_argument('--' + name, required=name in config.REQUIRED, metavar='JSON_ARRAY')
    draft.add_argument('--migrates-data', action='store_true', help='the build changes stored data')
    apply = actions.add_parser('apply')
    apply.add_argument('--yes', action='store_true')
    apply.add_argument('--digest', required=True)
    actions.add_parser('show')
    actions.add_parser('remove')
    try:
        args = parser.parse_args(argv)
        if args.action == 'apply':
            removed = setup.apply_file(args.digest, args.yes, filename=config.FILE, state_dir=STATE,
                                      approvals=config.APPROVALS, actions=('save', 'remove'), validate=config.parse)
            print('Development build commands removed.' if removed else 'Development build commands saved and approved.')
            return 0
        root = setup.repository(None)
        if args.action == 'show':
            return config.show(setup.pp.repository_code(root), root)
        if args.action == 'remove':
            preview(root, 'remove', {})
        else:
            commands = {name: json.loads(value) for name in config.COMMANDS if (value := getattr(args, name)) is not None}
            preview(root, 'save', commands, args.migrates_data)
        return 0
    except setup.Said as error:
        print(f'Development build setup refused: {error}', file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        print('Development build setup refused: invalid commands, unsafe file or stale preview. Preview again.',
              file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
