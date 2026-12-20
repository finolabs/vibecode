#!/usr/bin/env python3
"""Preview and install or remove the optional Antigravity output hook."""
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import shlex
import stat
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compact_setup as common
import compact_stop_setup as hooks
import data_root as dr

GROUP = "vibecode-output-cut"


def hook_group():
    root = Path(__file__).absolute().parents[3]
    hooks.check_plugin_root(root)
    script = root / "scripts/output_cut_hook.py"
    folder = os.open(script.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        directory = os.fstat(folder)
        info = os.stat(script.name, dir_fd=folder, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or any(row.st_uid != os.getuid() or row.st_mode & 0o022
                                                 for row in (directory, info))):
            raise common.Refusal("unsafe output hook script or folder")
    finally:
        os.close(folder)
    command = f"python3 -I {shlex.quote(str(script))} --antigravity 2>/dev/null; exit 0"
    return {"PostToolUse": [{"matcher": "run_command", "hooks": [
        {"type": "command", "command": command, "timeout": 5}]}]}


def install(digest=None, remove=False):
    path = hooks.hooks_path()
    entry = None if remove else hook_group()
    done = "already removed" if remove else "already installed"
    with dr.relocated_folder(path.parent) as folder:
        if digest is not None:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raw, mode = common.read_target(folder, path.name)
        updated = hooks.replace_hook_group(raw, GROUP, entry)
        token = common.digest([str(path), mode, common.content_hash(raw), common.content_hash(updated)])
        if digest is None:
            print("Target: " + str(path))
            print("Group: " + GROUP)
            print("The group is removed." if remove else json.dumps(entry, indent=2))
            if raw == updated:
                print(f"Hook is {done}.")
            elif raw is not None:
                print("Apply will back up the existing hooks file beside it.")
            print("Digest: " + token)
            return
        if digest != token:
            raise common.Refusal("target or hook changed; preview again")
        if raw == updated:
            print(f"Hook is {done}.")
            return
        if raw is not None:
            backup = hooks.backup_name(folder, path.name)
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), mode & 0o600)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(folder)
            if common.read_target(folder, path.name) != (raw, mode):
                raise common.Refusal("target changed during backup; preview again")
            print("Backup: " + str(path.with_name(backup)))
        common.write_target(folder, path.name, updated, mode)
    print("Antigravity Token saver hook removed." if remove else "Antigravity Token saver hook installed.")


def main(argv=None):
    try:
        parser = common.Parser(description=__doc__)
        commands = parser.add_subparsers(dest="action", required=True)
        preview = commands.add_parser("preview", help="show the change without writing any files")
        apply = commands.add_parser("apply")
        apply.add_argument("--digest", required=True)
        apply.add_argument("--yes", action="store_true")
        for command in (preview, apply):
            command.add_argument("--remove", action="store_true", help="take the hook out")
        args = parser.parse_args(argv)
        if args.action == "preview":
            install(remove=args.remove)
        elif args.yes and re.fullmatch(r"[0-9a-f]{64}", args.digest):
            install(args.digest, args.remove)
        else:
            raise common.Refusal("clear yes and full 64-hex preview digest required")
        return 0
    except common.Refusal as error:
        print("Token saver hook setup refused: " + str(error), file=sys.stderr)
    except (OSError, ValueError, RecursionError):
        print("Token saver hook setup refused: unsafe, unreadable or invalid file", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
