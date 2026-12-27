#!/usr/bin/env python3
"""Preview or copy plugin data to an empty, account-owned local folder."""

import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import settings

FILES = {"host.md", "ledger.jsonl", "settings.json", "decision-matrix.json"}
FOLDERS = {"state", "logs", "bin"}


def existing_ancestor(path):
    current = path
    while not os.path.lexists(current):
        current = current.parent
    return current


def target_path(value):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("target must be absolute")
    current = existing_ancestor(path)
    with dr.relocated_folder(current) as folder:
        if current == path and os.listdir(folder):
            raise ValueError("target must be empty")
    source = dr.consent_root()
    if source is None:
        raise ValueError("invalid data root")
    if path == source or source in path.parents or path in source.parents:
        raise ValueError("target must be separate from the source")
    return path


def file_hash(folder, name, output=None):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("unsafe source file")
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                return digest.hexdigest()
            digest.update(chunk)
            if output is not None:
                output.write(chunk)
    finally:
        os.close(fd)


def settings_bytes(folder):
    try:
        raw, info = dr.read_file_stat(folder, "settings.json", settings.MAX_BYTES)
        settings.check(raw, info)
    except settings.Unsupported:
        raise ValueError("settings file refused: unsupported") from None
    except settings.Refused as error:
        raise ValueError("settings file refused: " + error.word) from None
    except (OSError, ValueError):
        raise ValueError("settings file refused: file") from None
    return raw


def inventory(folder, prefix=Path(), *, skip_settings=False):
    result = {}
    for name in sorted(os.listdir(folder)):
        if not prefix.parts and name == "settings.json":
            if not skip_settings:
                result[name] = hashlib.sha256(settings_bytes(folder)).hexdigest()
            continue
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
        relative = prefix / name
        if stat.S_ISREG(info.st_mode) and (prefix.parts or name in FILES):
            result[str(relative)] = file_hash(folder, name)
        elif stat.S_ISDIR(info.st_mode) and (prefix.parts or name in FOLDERS):
            with dr.descend(folder, name) as child:
                result.update(inventory(child, relative))
    return result


def digest_for(target, files):
    body = json.dumps({"target": str(target), "files": files}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def skip_repository_settings(root):
    """E6: leave the file behind only on a confirmed collision; an unknown identity refuses the move."""
    found = settings.collision(root)
    if found not in (settings.CONFIRMED, settings.NO_COLLISION):
        raise ValueError("data root identity unknown")
    return found == settings.CONFIRMED


def preview(target):
    target = target_path(target)
    try:
        with dr.root_folder() as source:
            files = inventory(source, skip_settings=skip_repository_settings(dr.data_root()[0]))
    except FileNotFoundError:
        if os.path.lexists(dr.data_root()[0]):
            raise  # A disappearing source file is not an empty installation.
        files = {}
    return target, files, digest_for(target, files)


def apply(target, digest, yes=False):
    if not yes or not digest or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise ValueError("a clear yes and full 64-hex preview digest are required")
    original = dr.consent_root()
    target = target_path(target)
    with dr.root_folder(create=True) as source:
        fcntl.flock(source, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if original != dr.consent_root() or not os.path.samestat(os.fstat(source), original.stat()):
            raise ValueError("data root moved; run again")
        skip_settings = skip_repository_settings(original)
        files = inventory(source, skip_settings=skip_settings)
        if digest_for(target, files) != digest.lower():
            raise ValueError("digest mismatch")
        return copy_locked(source, target, files, skip_settings)


def copy_locked(source, target, files, skip_settings):
    # Validate the pointer size before creating or copying anything.
    identity = os.urandom(24).hex()
    if len(json.dumps({"root": str(target), "id": identity}).encode()) > dr.MAX_POINTER:
        raise ValueError("target is too long")
    # A late settings refusal must also leave an existing empty target (and its mode) untouched.
    with dr.relocated_folder(existing_ancestor(target)) as parent:
        stage = ".move-" + identity
        os.mkdir(stage, 0o700, dir_fd=parent)
        try:
            with dr.descend(parent, stage, private=True) as staged:
                copy_files(source, staged, files)
                if inventory(source, skip_settings=skip_settings) != files:
                    raise ValueError("source changed during copy; pointer unchanged")
                with dr.relocated_folder(target, create=True) as destination:
                    fcntl.flock(destination, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    siblings = os.listdir(destination)
                    if os.path.samestat(os.fstat(destination), os.fstat(parent)):
                        siblings.remove(stage)
                    if siblings:
                        raise ValueError("target must be empty")
                    os.fchmod(destination, 0o700)
                    for name in os.listdir(staged):
                        # Reserve each name exclusively if another writer populated the target after the check.
                        if name in FOLDERS:
                            os.mkdir(name, 0o700, dir_fd=destination)
                        else:
                            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                         0o600, dir_fd=destination)
                            os.close(fd)
                        os.rename(name, name, src_dir_fd=staged, dst_dir_fd=destination)
                    dr.atomic_write(destination, ".root-id", identity.encode())
                    dr.write_pointer(target, identity)
        finally:
            shutil.rmtree(stage, dir_fd=parent)
    return target


def copy_files(source, destination, files):
    for relative, expected_hash in files.items():
        path = Path(relative)
        with dr.descend(source, path.parent) as old, dr.descend(destination, path.parent, create=True) as new:
            if relative == "settings.json":
                raw = settings_bytes(old)
                copied_hash = hashlib.sha256(raw).hexdigest()
                dr.atomic_write(new, path.name, raw)
            else:
                fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=new)
                with os.fdopen(fd, "wb") as stream:
                    copied_hash = file_hash(old, path.name, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
            if copied_hash != expected_hash:
                raise ValueError("source changed during copy; pointer unchanged")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preview", "apply"))
    parser.add_argument("--to", required=True)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--digest")
    args = parser.parse_args()
    try:
        if args.action == "preview":
            target, files, digest = preview(args.to)
            print("Target: " + str(target))
            for name in files:
                print(name)
            print("Digest: " + digest)
            print("Preview only; nothing written.")
        else:
            target = apply(args.to, args.digest, args.yes)
            print("Data root: " + str(target) + " (relocated)")
            print("Keep any project settings.json in the old folder and keep the data-location pointer (root.json).")
            print("After verifying the move, you may remove the old copies of the files listed in the preview.")
    except (OSError, ValueError, UnicodeError) as error:
        print("Data location refused: " + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
