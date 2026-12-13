#!/usr/bin/env python3
"""Compaction nudge (UserPromptSubmit): one fixed line at each configured band of the base.

Claude Code: the base is the user's own auto-compact threshold for the session's model, else an
assumed 400,000 tokens while the session is below that size (owner decision, 03/12/2026), else the
model's context window (owner decision, 28/11/2026). Reads only the integer `usage` counts
of the latest assistant entry in the session's transcript tail, that entry's model id (only to
look up its per-model setting and a `[1m]` suffix, never stored, logged or printed), the
compaction settings and, with no user threshold, the window of this session's own context
snapshot. Codex (`--host codex`): reads
only `last_token_usage.total_tokens` and `model_context_window` of the latest `token_count`
event and the top-level `model_auto_compact_token_limit` of the Codex home's config.toml.
Prints nothing in worker mode (docs/specs/worker-mode.md). Never blocks, always exits 0, sends
nothing. See docs/specs/compaction-nudge.md and the eighth scoped exception in CLAUDE.md.
"""
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

INPUT_LIMIT = 64 * 1024
TAIL = 256 * 1024
MAX_MARKS = 200
MARK_LIMIT = 32
TOKENS = (1000, 10000000)
MODEL = re.compile(r"[a-z0-9][a-z0-9.\[\]-]{0,63}")
USAGE = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
FOLDER = "state/compaction-nudge"
AUTO = "auto"
ONE_MILLION = "[1m]"
THRESHOLD = "auto-compact threshold"
WINDOW = "context window"
ASSUMED = "assumed auto-compact threshold"
# What Claude Code 2.1.334 gives "auto" where it lowers it; no hook can read the resolved size.
ASSUMED_AUTO = 400000
MESSAGE = ("Context is at {}% of the {} {}. Before the host compacts, run "
           "tidy now: save the handover, write back decisions and lessons, note background runs "
           "and open pull requests, then hand the user a ready /compact line that names the saved "
           "handover, or offer a fresh session.\n")


def config_dir(environ):
    selected = environ.get("CLAUDE_CONFIG_DIR", "")
    if os.path.isabs(selected):
        return Path(selected)
    import data_root as dr
    return dr.account_home() / ".claude"


def transcript_tail(value, projects):
    """Bytes of the last 256 KiB of a regular, non-symlink file inside `projects`, else None."""
    if not isinstance(value, str) or not os.path.isabs(value) or "\0" in value:
        return None
    path = Path(value)
    real = Path(os.path.realpath(path))
    root = Path(os.path.realpath(projects))
    if root not in real.parents:
        return None
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode):
        return None
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            return None
        start = max(0, opened.st_size - TAIL)
        os.lseek(fd, start, os.SEEK_SET)
        data, size = bytearray(), 0
        while size < TAIL:
            chunk = os.read(fd, TAIL - size)
            if not chunk:
                break
            data.extend(chunk)
            size += len(chunk)
        if start:
            data = data[data.find(b"\n") + 1:] if b"\n" in data else bytearray()
        return bytes(data)
    finally:
        os.close(fd)


def codex_home(environ):
    selected = environ.get("CODEX_HOME", "")
    if os.path.isabs(selected):
        return Path(selected)
    import data_root as dr
    return dr.account_home() / ".codex"


def codex_usage(tail):
    """(used, window) from the latest `token_count` event with info; no other field is kept."""
    lines = tail.split(b"\n")
    if not tail.endswith(b"\n"):
        lines = lines[:-1]  # only complete lines
    for line in reversed(lines):
        if b'"token_count"' not in line:
            continue
        try:
            entry = json.loads(line)
        except (ValueError, UnicodeError, RecursionError):
            continue
        payload = entry.get("payload") if isinstance(entry, dict) else None
        if not isinstance(payload, dict) or payload.get("type") != "token_count":
            continue
        info = payload.get("info")
        if not isinstance(info, dict):
            continue
        last = info.get("last_token_usage")
        used = last.get("total_tokens") if isinstance(last, dict) else None
        window = integer(info.get("model_context_window"))
        if type(used) is int and 0 < used <= 100000000 and window is not None:
            return used, window
        return None
    return None


def codex_threshold(home, window):
    """min(top-level model_auto_compact_token_limit, 9/10 of the window), as Codex resolves it; None when unreadable."""
    from compact_setup import read_settings
    default = window * 9 // 10
    path = home / "config.toml"
    if not os.path.lexists(path):
        return default
    raw = read_settings(path)
    if raw is None:
        return None
    try:
        import tomllib
        data = tomllib.loads(raw.decode("utf-8"))
    except (ImportError, ValueError, UnicodeError, RecursionError):
        return None
    configured = data.get("model_auto_compact_token_limit")
    if configured is None:
        return default
    configured = integer(configured) if type(configured) is int else None
    if configured is None:
        return None
    return min(configured, default)


def used_tokens(tail):
    """(used, model) of the latest assistant entry with valid usage, else None.

    `used` sums its four usage counts; `model` is its `message.model` when that fully matches
    MODEL, else None. No other field is kept, and the model id stays in memory only."""
    lines = tail.split(b"\n")
    if not tail.endswith(b"\n"):
        lines = lines[:-1]  # only complete lines
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(entry, dict) or entry.get("type") != "assistant":
            continue
        message = entry.get("message")
        usage = message.get("usage") if isinstance(message, dict) else None
        if not isinstance(usage, dict):
            continue
        values = [usage.get(key) for key in USAGE]
        if all(type(v) is int and 0 <= v <= 100000000 for v in values) and sum(values) > 0:
            model = message.get("model")
            return sum(values), model if isinstance(model, str) and MODEL.fullmatch(model) else None
    return None


def integer(value):
    if type(value) is int:
        return value if TOKENS[0] <= value <= TOKENS[1] else None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,9}", value.strip()):
        number = int(value.strip())
        return number if TOKENS[0] <= number <= TOKENS[1] else None
    return None


def truthy(value):
    return isinstance(value, str) and value.strip().lower() in {"1", "true", "yes", "on"}


def settings_files(environ, cwd):
    """(label, path) most precedent first: managed, local, project, user."""
    from compact_setup import managed_settings
    files = list(managed_settings())
    if isinstance(cwd, str) and os.path.isabs(cwd):
        here = Path(cwd)
        root = next((p for p in (here, *here.parents) if os.path.lexists(p / ".git")), here)
        files += [("local", root / ".claude/settings.local.json"), ("project", root / ".claude/settings.json")]
    files.append(("user", config_dir(environ) / "settings.json"))
    return files


def window_value(value):
    """A valid integer window, AUTO for "auto" (the host's own tuned window: no user threshold), else None."""
    if value == AUTO:
        return AUTO
    return value if type(value) is int and integer(value) is not None else None


def settings_values(files, model=None):
    """(autoCompactEnabled, window) from each readable file, in the given order.

    The window is the file's `modelSettings[model].autoCompactWindow` when `model` is set and that value
    is a valid integer or "auto", else its top-level `autoCompactWindow`. `model` is only an exact
    dictionary key, tried as given and then without a `[1m]` suffix (Claude Code matches the canonical
    name against its [1m] spelling)."""
    keys = [model] if model is not None else []
    if model is not None and model.endswith(ONE_MILLION) and len(model) > len(ONE_MILLION):
        keys.append(model[:-len(ONE_MILLION)])
    from compact_setup import read_settings
    values = []
    for _, path in files:
        raw = read_settings(path)
        if raw is None:
            continue
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            continue
        if isinstance(data, dict):
            window = window_value(data.get("autoCompactWindow"))
            models = data.get("modelSettings")
            for key in keys if isinstance(models, dict) else ():
                entry = models.get(key)
                value = window_value(entry.get("autoCompactWindow")) if isinstance(entry, dict) else None
                if value is not None:
                    window = value
                    break
            values.append((data.get("autoCompactEnabled"), window))
    return values


def threshold(environ, values):
    """The user's own auto-compact threshold in tokens, else None (none set, or "auto" applies first)."""
    window = integer(environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"))
    if window is None:
        window = next((w for _, w in values if w is not None), None)
    return window if type(window) is int else None


def base(environ, values, window, used):
    """(tokens, THRESHOLD, ASSUMED or WINDOW) the bands are measured against, or None when off or unresolved.

    The user's own threshold, else the context window `window` (None when unknown); a valid
    CLAUDE_AUTOCOMPACT_PCT_OVERRIDE lowers either to that share, which is then a user threshold.
    With neither a threshold nor a percent, ASSUMED_AUTO replaces a larger or unknown window until
    `used` reaches it: a session that got there was not compacted at that size."""
    if truthy(environ.get("DISABLE_AUTO_COMPACT")):
        return None
    enabled = next((e for e, _ in values if type(e) is bool), None)
    if enabled is False:
        return None
    override = environ.get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE")
    percent = int(override) if isinstance(override, str) and re.fullmatch(r"[0-9]{1,3}", override.strip()) else 0
    limit, kind = threshold(environ, values), THRESHOLD
    if limit is None:
        limit, kind = window, WINDOW
        if not 1 <= percent <= 100 and used < ASSUMED_AUTO and (window is None or window > ASSUMED_AUTO):
            limit, kind = ASSUMED_AUTO, ASSUMED
    if limit is None:
        return None
    if 1 <= percent <= 100:
        limit, kind = limit * percent // 100, THRESHOLD
    return (limit, kind) if limit > 0 else None


def context_window(session, model):
    """This session's window from its own fresh context snapshot, else 1M for a `[1m]` model id, else None."""
    try:
        import context_snapshot
        reading = context_snapshot.read(session)
    except Exception:
        reading = None
    if isinstance(reading, dict) and type(reading.get("window")) is int and integer(reading["window"]) is not None:
        return reading["window"]
    return 1000000 if model is not None and model.endswith(ONE_MILLION) else None


def size(tokens):
    """700000 -> 700K, 1000000 -> 1M, 1500000 -> 1.5M."""
    if tokens >= 1000000 and tokens % 100000 == 0:
        return f"{tokens / 1000000:g}M"
    return f"{round(tokens / 1000)}K" if tokens >= 1000 else str(tokens)


def safe_mark(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1 and info.st_size <= MARK_LIMIT)


def decide(session, used, limit):
    """Return the percent to print after the mark (the last band) is written, else None."""
    import data_root as dr
    from compaction_bands import configured
    name = hashlib.sha256(session.encode()).hexdigest()[:16]
    first, second = configured()
    percent = used * 100 // limit
    current = second if percent >= second else first if percent >= first else 0
    try:
        with dr.data_folder(FOLDER, private=True) as folder:
            fcntl.flock(folder, fcntl.LOCK_SH)
            info = os.stat(name, dir_fd=folder, follow_symlinks=False)
            if not safe_mark(info):
                return None
            raw = dr.read_file(folder, name, MARK_LIMIT).decode("ascii")
            if not re.fullmatch(r"0|[5-9][0-9]", raw):
                return None
            last = int(raw)
    except FileNotFoundError:
        last = None
    # A lower band than the stored one means a compaction or a larger base: reset to 0.
    stored = 0 if last is None or current < last else last
    if current <= stored and (last is None or last == stored):
        return None
    with dr.data_folder(FOLDER, create=True, private=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX)
        if last is None:
            marks = []
            for entry in os.listdir(folder):
                if re.fullmatch(r"[0-9a-f]{16}", entry) and entry != name:
                    marks.append((os.stat(entry, dir_fd=folder, follow_symlinks=False).st_mtime_ns, entry))
            # Evict before writing so the folder never holds more than MAX_MARKS.
            for _, entry in sorted(marks)[:max(0, len(marks) - MAX_MARKS + 1)]:
                os.unlink(entry, dir_fd=folder)
        dr.atomic_write(folder, name, str(current if current > stored else stored).encode("ascii"))
    return percent if current > stored else None


def main(argv=()):
    try:
        argv = list(argv)
        if argv not in ([], ["--host", "codex"]):
            return 0
        host = "codex" if argv else "claude"
        environ = os.environ
        if environ.get("FNL_COMPACT_NUDGE", "").strip().lower() == "off":
            return 0
        from run_env import worker_mode
        if worker_mode(environ):
            return 0  # a delegated run's context is its coordinator's to manage (docs/specs/worker-mode.md)
        raw = sys.stdin.buffer.read(INPUT_LIMIT + 1)
        if len(raw) > INPUT_LIMIT:
            return 0
        event = json.loads(raw)
        if not isinstance(event, dict):
            return 0
        session = event.get("session_id")
        if (not isinstance(session, str) or not 0 < len(session) <= 128
                or not isinstance(event.get("transcript_path"), str)):
            return 0
        if host == "codex":
            home = codex_home(environ)
            tail = transcript_tail(event.get("transcript_path"), home / "sessions")
            found = codex_usage(tail) if tail is not None else None
            if found is None:
                return 0
            used, window = found
            limit, kind = codex_threshold(home, window), THRESHOLD
            if limit is None or limit <= 0:
                return 0
        else:
            tail = transcript_tail(event.get("transcript_path"), config_dir(environ) / "projects")
            found = used_tokens(tail) if tail is not None else None
            if found is None:
                return 0
            used, model = found
            values = settings_values(settings_files(environ, event.get("cwd")), model)
            window = context_window(session, model) if threshold(environ, values) is None else None
            found = base(environ, values, window, used)
            if found is None:
                return 0
            limit, kind = found
        percent = decide(session, used, limit)
        if percent is not None:
            os.write(1, MESSAGE.format(percent, size(limit), kind).encode("ascii"))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except BaseException:
        pass
    raise SystemExit(0)
