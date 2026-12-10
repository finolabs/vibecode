#!/usr/bin/env python3
"""Read host settings as JSON; show sources or set confirmed sections, always exit 0."""

import argparse
import json
import os
import re
import stat
from pathlib import Path

import sys
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr

SETTINGS = {"delegation_mode": ("Delegation mode", "FNL_DELEGATION_MODE", {"manual", "suggest", "auto"}),
            "routing": ("Routing", "FNL_ROUTING", {"on", "off"}),
            "auto_gate": ("Auto gate", "FNL_AUTO_GATE", {"on", "off"})}
MAX_BYTES = 262144


def config_path():
    """The explicit override remains available for non-consent settings only."""
    explicit = os.environ.get("ORCHESTRATION_HOST_CONFIG")
    return Path(os.path.abspath(os.path.expanduser(explicit))) if explicit else dr.data_root()[0] / "host.md"


def effective(details=False, keys=None, gate_opt_in=False, environment=True):
    from settings import delegation
    return delegation(details=details, keys=keys, gate_opt_in=gate_opt_in, environment=environment)


def replace_section(text, heading, body):
    """Replace a unique level-two section, preserving all bytes outside it."""
    pattern = re.compile(rb"^## " + re.escape(heading.encode()) + rb"[ \t]*\r?$.*?(?=^#{1,2} |\Z)", re.M | re.S)
    matches = list(pattern.finditer(text))
    if len(matches) > 1:
        raise ValueError("duplicate heading")
    newline = b"\r\n" if b"\r\n" in text else b"\n"
    section = ("## " + heading + "\n\n" + body.strip() + "\n\n").encode().replace(b"\n", newline)
    if matches:
        match = matches[0]
        return text[:match.start()] + section + text[match.end():]
    return text + (newline if text and not text.endswith(newline * 2) else b"") + section


def atomic_write(path, transform):
    """Anchor traversal and replacement to directory descriptors; refuse every symlink."""
    path = Path(os.path.abspath(path))
    if path.suffix.lower() != ".md" or any(
        p.lower().startswith((".env", "credentials", "secrets")) or
        p.lower() in {".aws", ".ssh", ".gnupg"} for p in path.parts
    ):
        raise ValueError("excluded path")
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    temporary = None
    try:
        for part in path.parts[1:-1]:
            try:
                os.mkdir(part, mode=0o700, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        try:
            source = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        except FileNotFoundError:
            old = b""
            permissions = 0o600
        else:
            try:
                info = os.fstat(source)
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                    raise ValueError("not a bounded regular file")
                old = os.read(source, MAX_BYTES + 1)
                old.decode("utf-8")
                if len(old) > MAX_BYTES:
                    raise ValueError("file too large")
                permissions = stat.S_IMODE(info.st_mode)
            finally:
                os.close(source)
        new = transform(old)
        if new == old:
            return False
        # Random name, exclusive creation in the already opened parent.
        temporary = ".host-" + os.urandom(12).hex()
        target = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         permissions, dir_fd=fd)
        with os.fdopen(target, "wb") as stream:
            stream.write(new)
            stream.flush()
            os.fsync(stream.fileno())
        # Recheck the final component before replacing it.
        try:
            if stat.S_ISLNK(os.stat(path.name, dir_fd=fd, follow_symlinks=False).st_mode):
                raise ValueError("symlink refused")
        except FileNotFoundError:
            pass
        os.replace(temporary, path.name, src_dir_fd=fd, dst_dir_fd=fd)
        temporary = None
        os.fsync(fd)
        return True
    finally:
        if temporary:
            os.unlink(temporary, dir_fd=fd)
        os.close(fd)


def canonical_change(root, changes, yes, token):
    import settings_writer as writer

    patch = {"mode" if key == "delegation_mode" else key: value for key, value in changes.items()}
    with writer.locked_root(root) as folder:
        plan = writer.feature_plan(folder, root, "delegation", lambda area: {**area, **patch})
        if plan is not None:
            approvals = ["delegation.auto_gate"] if changes.get("auto_gate") == "on" else []
            if not yes:
                writer.display(plan, approvals)
                return
            writer.authorize(plan, token, approvals)
            writer.publish(folder, plan)
            print("Updated machine settings.")
            return
        try:
            old = dr.read_file(folder, "host.md", MAX_BYTES)
        except FileNotFoundError:
            old = None
        new = old or b""
        for key, value in changes.items():
            new = replace_section(new, SETTINGS[key][0], value)
        if len(new) > MAX_BYTES:
            raise ValueError("host too large")
        digest = writer.legacy_token(root, old, new)
        if not yes:
            print("Target: host.md (legacy)")
            print("Token: " + digest)
        elif token != digest:
            raise ValueError("preview stale")
        elif new != old:
            dr.atomic_write(folder, "host.md", new)
            print("Updated host settings.")
        else:
            print("No difference.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("show", "set"), nargs="?")
    parser.add_argument("--delegation-mode", choices=sorted(SETTINGS["delegation_mode"][2]))
    parser.add_argument("--routing", choices=("on", "off"))
    parser.add_argument("--auto-gate", choices=("on", "off"))
    parser.add_argument("--token", help="token from the canonical settings or host preview")
    parser.add_argument("--yes", action="store_true", help="write only after the user confirmed the shown change")
    try:
        args = parser.parse_args()
        if args.action is None:
            print(json.dumps(effective()))
        else:
            state = effective(details=True)
            for key, row in state.items():
                proposed = getattr(args, key) if args.action == "set" else None
                print(f'{SETTINGS[key][0]}: {row["value"]}' +
                      (f' -> {proposed}' if proposed else "") + f' (source: {row["source"]})')
                if row["file_overridden"]:
                    print(f'{SETTINGS[key][1]} overrides the file; writing the file has no effect while it is set.')
            if args.action == "set":
                changes = {k: getattr(args, k) for k in SETTINGS if getattr(args, k)}
                if not changes:
                    print("No change requested.")
                else:
                    path = config_path()
                    root = dr.consent_root()
                    separate = bool(os.environ.get("ORCHESTRATION_HOST_CONFIG")) and path != dr.data_root()[0] / "host.md"
                    if separate and "delegation_mode" in changes:
                        if len(changes) != 1:
                            print("Settings use different files; set Delegation mode separately; nothing written.")
                        elif not args.yes:
                            print("Preview only; a clear yes is required before writing.")
                        else:
                            changed = atomic_write(path, lambda raw: replace_section(raw, "Delegation mode",
                                                                                    changes["delegation_mode"]))
                            print("Updated host settings." if changed else "No difference.")
                    else:
                        canonical_change(root, changes, args.yes, args.token)
    except SystemExit:
        pass
    except ValueError as error:
        print("Preview stale; preview again." if str(error) == "preview stale" else "Settings unavailable or unsafe path; nothing written.")
    except OSError:
        print("Settings unavailable or unsafe path; nothing written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
