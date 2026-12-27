"""In-memory Bash evidence for the host role gate."""
import os
import re
import shlex
import stat
import subprocess
from collections import deque
from pathlib import Path

import auto_gate as gate
from host_write_policy import MINOR_EXTENSIONS, write_policy

GIT = ("/usr/bin/git", "/bin/git", "/opt/homebrew/bin/git", "/usr/local/bin/git")
CHECKOUTS = gate.OBSERVED_CHECKOUTS
FILES = gate.OBSERVED_FILES
SCAN_ENTRIES = FILES * 16
GIT_OUTPUT = 512 * 1024
PYTHON = re.compile(r"python3(?:\.[0-9]+)?")
CONTROL = {
    "record.py": {"keep", "exception", "verify"},
    "ledger.py": {"start", "finish", "bind-head"},
    "delegate_env.py": None,
    "route_pick.py": None,
    "route_task.py": None,
    "decision_matrix.py": {"resolve", "retry"},
    "quota_probe.py": {"read", "status"},
    "afk.py": {"log", "check"},
    "verify_claim.py": None,
    "checks.py": {"run"},
}


def git(checkout, *args, overlay=None, allowed=(0,)):
    if not args or args[0] not in ("status", "rev-parse", "check-ignore", "for-each-ref"):
        raise ValueError("unsupported Git observation")
    if overlay is not None and set(overlay) != {"GIT_DIR", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"}:
        raise ValueError("unsupported Git status view")
    program = next((path for path in GIT if os.access(path, os.X_OK)), None)
    if program is None:
        raise OSError("no Git")
    env = {"HOME": str(gate.dr.account_home()), "PATH": "/usr/bin:/bin", "LC_ALL": "C",
           "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
    if overlay:
        env.update(overlay)
    result = subprocess.run(
        [program, "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
         "-c", "core.hooksPath=/dev/null", "-C", os.fspath(checkout.root), *args],
        env=env, capture_output=True, timeout=0.65,
    )
    if result.returncode not in allowed or len(result.stdout) > GIT_OUTPUT:
        raise ValueError("Git observation failed")
    return result


def branch_exists(checkout, name):
    """True or False for a readable ref store, None when Git cannot establish absence."""
    ref = "refs/heads/" + name
    result = git(checkout, "for-each-ref", "--count=1", "--format=%(refname)", "--", ref)
    if result.stderr:
        return None
    return result.stdout == os.fsencode(ref) + b"\n"


def ignored(checkout, relative):
    return git(checkout, "check-ignore", "-q", "--", "./" + os.fspath(relative),
               allowed=(0, 1)).returncode == 0


def signature(path):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return "", False, 0
    regular = stat.S_ISREG(info.st_mode)
    return (gate.digest(f"{info.st_mode}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"),
            regular, info.st_size if regular else 0)


def finished_transfer(reading, targets, extensions=MINOR_EXTENSIONS):
    """Resolve the source and target of a plain copy/move using current filesystem metadata."""
    if reading.placement is None:
        return None, None
    source, destination, move, directories = reading.placement
    try:
        source_info = os.lstat(source)
        if not stat.S_ISREG(source_info.st_mode) or source_info.st_nlink != 1:
            return None, None
        extension = Path(source).suffix.lower()
        if extension not in extensions:
            return None, None
        if os.path.isdir(destination):
            destination = os.path.join(destination, os.path.basename(source))
        elif destination.endswith(("/", "/.", "/..")):
            return None, None
        try:
            old = os.lstat(destination)
        except FileNotFoundError:
            old = None
        if old is not None and (not stat.S_ISREG(old.st_mode) or old.st_nlink != 1):
            return None, None
        target = Path(destination).resolve()
        source = Path(source).resolve()
        if (target.suffix.lower() != extension or target == source
                or any(Path(folder).resolve().is_relative_to(target) for folder in directories)):
            return None, None
    except (OSError, RuntimeError, ValueError):
        return None, None
    if set(targets) != ({source, target} if move else {target}):
        return None, None
    return source, target


def head(checkout):
    value = git(checkout, "rev-parse", "--verify", "HEAD", allowed=(0, 128))
    if value.returncode == 128 and value.stderr == b"fatal: Needed a single revision\n":
        return ""  # a symbolic, unborn HEAD
    oid = value.stdout.strip().decode("ascii")
    if not gate.HASH.fullmatch(oid):
        raise ValueError("invalid HEAD")
    return oid


def checkout_path(checkout, relative):
    path = Path(os.fsdecode(relative))
    if path.is_absolute() or not path.parts or any(part in ("..", ".git") for part in path.parts):
        raise ValueError("invalid status path")
    return checkout.root / path


def status(checkout, overlay=None):
    result = git(checkout, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames",
                 "--ignore-submodules=dirty", overlay=overlay)
    entries = result.stdout.split(b"\0")
    if len(entries) - 1 > FILES or entries[-1]:
        raise ValueError("status outside its bounds")
    paths = set()
    for line in entries[:-1]:
        if len(line) < 4 or line[2:3] != b" ":
            raise ValueError("invalid status entry")
        paths.add(checkout_path(checkout, line[3:]))
    return paths


def status_against(checkout, previous_head):
    """Compare the current index/worktree to the old HEAD without changing either."""
    # The fixed Git commands share the real object store and index. Only a private
    # HEAD file is temporary, and it follows the same data root as the observation.
    root = gate.dr.consent_root()
    if root is None:
        raise ValueError("no data root")
    directory = root / gate.ROLE_FOLDER
    name = ".status-" + os.urandom(12).hex()
    with gate.dr.data_folder(gate.ROLE_FOLDER, private=True) as folder:
        observed = os.stat(directory, follow_symlinks=False)
        opened = os.fstat(folder)
        if (observed.st_dev, observed.st_ino) != (opened.st_dev, opened.st_ino):
            raise ValueError("role state folder changed")
        if sum(item.startswith(".status-") for item in os.listdir(folder)) >= gate.RECORD_CAP:
            raise ValueError("too many Git status views")
        os.mkdir(name, 0o700, dir_fd=folder)
        try:
            view = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            try:
                ref = previous_head or "ref: refs/host-role-gate/unborn"
                gate.dr.atomic_write(view, "HEAD", (ref + "\n").encode("ascii"))
                return status(checkout, {"GIT_DIR": str(directory / name), "GIT_COMMON_DIR": str(checkout.common),
                                         "GIT_INDEX_FILE": str(checkout.git / "index"),
                                         "GIT_WORK_TREE": str(checkout.root)})
            finally:
                try:
                    os.unlink("HEAD", dir_fd=view)
                except FileNotFoundError:
                    pass
                finally:
                    os.close(view)
        finally:
            os.rmdir(name, dir_fd=folder)


def in_checkout(path, checkout):
    return path.is_relative_to(checkout.root) and path.resolve().is_relative_to(checkout.root)


def markdown_paths(root):
    """Bound the metadata walk used when the shell reader cannot name all targets."""
    pending = deque([root])
    remaining = SCAN_ENTRIES
    while pending and remaining:
        try:
            with os.scandir(pending.popleft()) as entries:
                for entry in entries:
                    remaining -= 1
                    if entry.name != ".git":
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                        elif entry.name.lower().endswith(".md") and entry.is_file(follow_symlinks=False):
                            yield Path(entry.path)
                    if not remaining:
                        return
        except OSError:
            continue


def snapshot(checkout, targets, *, opaque):
    before = head(checkout)
    listed = status(checkout)
    paths = listed | {checkout.root / ".gitignore"} | {path for path in targets if in_checkout(path, checkout)}
    if len(paths) > FILES:
        raise ValueError("too many observed paths")
    files = {}
    for path in paths:
        sig, regular, size = signature(path)
        # Git only lists tracked or non-ignored paths. Literal targets are checked again after the call.
        policy = write_policy(path, checkout.root, lambda _: False)
        meta = [sig, regular, policy, path in listed]
        if policy in ("markdown", "instruction"):
            meta.append(size)
        files[gate.digest(path)] = meta
    if opaque and len(files) < FILES:
        for path in markdown_paths(checkout.root):
            if path not in paths:
                policy = write_policy(path, checkout.root, lambda _: False)
                if policy in ("markdown", "instruction"):
                    sig, regular, size = signature(path)
                    files[gate.digest(path)] = [sig, regular, policy, False, size]
                    if len(files) == FILES:
                        break
    if head(checkout) != before:
        raise ValueError("HEAD changed during observation")
    return {"head": before, "branch": checkout.branch(), "files": files}


def changed_paths(response, cwd):
    if not isinstance(response, dict) or not isinstance(response.get("bashEditDiff"), dict):
        return ()
    files = response["bashEditDiff"].get("changedFiles")
    if isinstance(files, dict):
        files = list(files)
    if not isinstance(files, list):
        return ()
    if len(files) > FILES:
        raise ValueError("too many reported paths")
    paths = []
    for item in files:
        values = (item.get(field) for field in ("path", "file", "filePath", "file_path", "oldPath", "newPath")
                  ) if isinstance(item, dict) else (item,)
        for value in values:
            if isinstance(value, str) and 0 < len(value) <= 4096 and "\x00" not in value:
                paths.append(Path(os.path.abspath(cwd / value)))
    return paths


def changes(checkout, before, reported, targets, *, literal_only, visibility_since=None):
    """Yield evidence and positive size growth for observed changes."""
    after = head(checkout)
    candidates = {path for path in targets if in_checkout(path, checkout)}
    if not literal_only:
        candidates.add(checkout.root / ".gitignore")
        candidates.update(path for path in reported if in_checkout(path, checkout))
        candidates.update(status(checkout))
        if before["head"] != after:
            candidates.update(status_against(checkout, before["head"]))
        present = {gate.digest(path) for path in candidates}
        restored = {token for token, meta in before["files"].items()
                    if meta[3] and meta[2] in ("markdown", "instruction") and token not in present}
        if restored:
            candidates.update(path for path in markdown_paths(checkout.root) if gate.digest(path) in restored)
    if len(candidates) > FILES:
        raise ValueError("too many observed changes")
    seen = set()
    for path in sorted(candidates):
        found = gate.checkout(str(path), file_target=True)
        if found != checkout or not in_checkout(path, checkout):
            continue
        token = gate.digest(path)
        seen.add(token)
        old = before["files"].get(token)
        sig, _, size = signature(path)
        if old is not None and sig == old[0]:
            continue
        # An approved ignore removal can reveal an existing file in Git status without editing it.
        if visibility_since is not None and old is None and path not in reported:
            try:
                if os.lstat(path).st_ctime_ns < visibility_since * 1000:
                    continue
            except FileNotFoundError:
                pass
        policy = write_policy(path, checkout.root, lambda relative: ignored(checkout, relative))
        if policy == "allow":
            continue
        if literal_only and policy not in ("markdown", "instruction"):
            continue
        existed = bool(old[1]) if old is not None else False
        if old is None and policy in ("document", "markdown", "instruction") and before["head"]:
            existed = git(checkout, "rev-parse", "--verify",
                          before["head"] + ":" + os.fspath(path.relative_to(checkout.root)),
                          allowed=(0, 128)).returncode == 0
        # File size is the Bash measurement. The hook does not read document contents.
        growth = 0
        if policy in ("markdown", "instruction"):
            growth = max(0, size - old[4]) if old is not None and len(old) == 5 else (0 if existed else size)
        yield (token, policy, existed), growth
    for token, (_, regular, policy, listed, *_) in before["files"].items():
        # A formerly dirty file can become clean or disappear entirely.
        if not literal_only and listed and token not in seen and policy != "allow":
            yield (token, policy, regular), 0
    if head(checkout) != after:
        raise ValueError("HEAD changed during observation")


def control_call(command, cwd, root):
    """Trust only a literal invocation of a known script in this plugin."""
    from output_bash import links
    from auto_gate_hook import BRACE, OPAQUE

    try:
        commands = list(links(command))
    except ValueError:
        return None
    if len(commands) == 2:
        leading, redirects = commands[0]
        if redirects or len(leading) != 2 or leading[0][0] != "cd":
            return None
        folder, spelling = leading[1]
        # Only a successfully completed literal cd can change the script's cwd.
        if (not folder or OPAQUE in folder or BRACE in folder
                or not re.match(r"^\s*cd[ \t]+" + re.escape(spelling) + r"[ \t]*&&", command)):
            return None
        cwd = (cwd / folder).resolve()
        commands.pop(0)
    if len(commands) != 1:
        return None
    words, redirects = commands[0]
    words = [word for word, _ in words]
    if not words or any(OPAQUE in word or BRACE in word for word in words):
        return None
    if any(OPAQUE in word or BRACE in word
           or (not incoming and not (cwd / word).resolve().is_relative_to(cwd / ".finolabs"))
           for word, _, incoming in redirects):
        return None
    if re.fullmatch(r"FNL_DISPATCH_ID=d[0-9]{8}-[0-9]{6}-[0-9a-f]{4}", words[0]):
        words.pop(0)
    if words and PYTHON.fullmatch(Path(words[0]).name):
        command_path = words.pop(0)
        if "/" in command_path and (not os.path.isabs(command_path) or Path(command_path).parent not in
                                    (Path("/usr/bin"), Path("/usr/local/bin"), Path("/opt/homebrew/bin"))):
            return None
        while words and words[0] in ("-I", "-B", "-IB", "-BI", "--"):
            words.pop(0)
    if not words:
        return None
    script = (cwd / words[0]).resolve()
    args = words[1:]
    if script.name not in CONTROL or not script.is_relative_to(root):
        return None
    relative = script.relative_to(root).parts
    if relative[:-1] != ("scripts",) and not (len(relative) == 4 and relative[0] == "skills"
                                              and relative[2] == "scripts"):
        return None
    verbs = CONTROL[script.name]
    return (script.name, args, cwd) if verbs is None or (args and args[0] in verbs) else None


def setup_git_target(command, cwd, root):
    """Only a standalone isolated invocation of the resolved project Git writer."""
    script = root / 'skills/setup/scripts/git_setup.py'
    spelling = os.fspath(script)
    word = re.escape(shlex.quote(spelling))
    if word == re.escape(spelling):
        word = rf"(?:{word}|'{word}'|\"{word}\")"
    if not re.fullmatch(
            rf"\s*(?:/(?:usr/(?:local/)?|opt/homebrew/)bin/)?python3(?:\.[0-9]+)?[ \t]+-I[ \t]+{word}[ \t]+apply"
            r"(?:[ \t]+--only[ \t]+(?:[\w.:/-]+|'[\w.:/*-]+'))*"
            r"[ \t]+--yes[ \t]+--digest[ \t]+[0-9a-f]{64}\s*", command, re.ASCII) or (
                not script.is_file() or script.resolve() != script):
        return None
    checkout = gate.checkout(os.fspath(cwd))
    return checkout.root / '.gitignore' if checkout and checkout.ref else None
