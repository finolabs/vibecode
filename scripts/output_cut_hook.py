#!/usr/bin/env python3
"""Shorten eligible Claude Code Bash and Read results. Every failure leaves the original."""
import os
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fcntl
import hashlib
import json
import re
import shlex
import signal
import stat
import time
from collections import deque
from contextlib import contextmanager
from itertools import groupby
from pathlib import Path

import data_root as dr

THRESHOLD = 4096
MAX_OUTPUT = 8 * 1024 * 1024
MAX_STORE = 256 * 1024 * 1024
MAX_INPUT = 6 * MAX_OUTPUT + 65536
MAX_AGE = 7 * 86400
COUNTERS = "output-cut-health.json"
WARNING = "Output cutting unavailable ({error}).\n"

PROTECTED_NAMES = (
    "skills", "skill.md", "references", "reference.md", "rules", "rule.md", "agents", "agent.md",
    "instructions.md", "instructions_write.py", "claude.md", "claude.local.md", "gemini.md",
    "host.md", "host-template.md", "settings.json", "config.toml", "constitution", "brief",
    "notes", "note.md", "handover", "memory", "memories", "state/output", "session_start.py", "precompact.py",
)
PROTECTED = re.compile("|".join(map(re.escape, PROTECTED_NAMES)), re.I)
EXPANSION = re.compile(r"[$`*?\[\]{}~]|[<>]\(")
FAILURE_WORDS = (
    "fail", "failed", "fails", "failing", "failure", "failures", "error", "errors", "fatal", "panic",
    "traceback", "exception", "assert", "assertion", "assertionerror", "runtimeerror", "valueerror", "typeerror",
    "permissionerror", "filenotfounderror", "oserror", "denied", "refused", "blocked", "blocker", "missing", "stop",
    "stopped", "timeout", "timed out", "not ok", "not run", "no such", "cannot", "could not", "unable to",
    "not found", "aborted", "segmentation fault", "killed",
)
FAILURE = re.compile(r"(?<![a-z0-9])(?:" + "|".join(FAILURE_WORDS) + r")(?![a-z0-9])", re.I)
TEST_COMMAND = re.compile(
    r"(?:^|[ /])(?:pytest|unittest|jest|vitest|mocha|ctest|(?:go|cargo|uv) test|"
    r"(?:npm|pnpm|yarn) (?:run )?test)(?: |$)")
TEST_TOTAL = re.compile(
    r"^\s*(?:Ran \d+ tests?\b|OK(?: \(|$)|FAILED(?: \(|$)|(?:PASS|FAIL)$|(?:ok|FAIL)\s+\S|"
    r"(?:Test (?:Files|Suites)|Tests|Snapshots|Time):?\s|# (?:tests|suites|pass|fail|cancelled|skipped|todo|duration_ms)\b|"
    r"\d+\.\.\d+$|test result:|Total Test time|.*\btests? passed, \d+ tests? failed|"
    r"=+ .*\b\d+ (?:passed|failed|errors?|skipped|deselected|xfailed|xpassed|warnings?)\b)", re.I)
TEST_BANNER = re.compile(r"^={3,} (.+?) ={3,}$")
TEST_FAILURE = re.compile(r"^\s*(?:FAIL[: ]|ERROR[: ]|--- FAIL:|not ok\b|● )")
COMMIT = re.compile(r"^commit [0-9a-f]{7,64}(?: |$)")
ONELINE = re.compile(r"^[0-9a-f]{4,64} .*")
LOG_COMMAND = re.compile(r"(?:^|[ /])(?:journalctl|dmesg|log show|kubectl logs|docker logs)(?: |$)")
LOG_LINE = re.compile(r"^(?:\[)?(?:\d{4}-\d\d-\d\d[T ]|\d\d:\d\d:\d\d|TRACE\b|DEBUG\b|INFO\b|WARN\b|ERROR\b|FATAL\b)")
SESSION_DIR = re.compile(r"[0-9a-f]{64}")
OUTPUT_FILE = re.compile(r"[0-9]+-(?:test|diff|git-log|json|log|other)\.txt")
ERROR_CLASSES = (TimeoutError, PermissionError, OSError, ValueError, RuntimeError, TypeError)
COUNT_KEYS = ("judged", "cut", "errors", "consecutive_errors")


def enabled():
    if os.environ.get("FNL_OUTPUT_CUT", "").lower() == "off":
        return False
    from run_env import worker_mode
    if worker_mode():
        return False
    import settings
    if settings.LEGACY_ONLY:
        return False
    try:
        # This area has no legacy section. A missing file is off even if host.md has a conversion marker.
        root = dr.consent_root()
        raw, info = dr.read_settings_file(settings.MAX_BYTES)
        data = settings.check(raw, info)
        return (data.get("output_cut", {}).get("enabled") is True and root is not None
                and settings.collision(root) == settings.NO_COLLISION and root == dr.consent_root())
    except (OSError, ValueError):
        return False


def bytes_used(text):
    return len(text.encode("utf-8"))


def lines_of(text):
    return text.removesuffix("\n").split("\n") if text else []


def protected(path, cwd):
    return bool(PROTECTED.search(path) or PROTECTED.search(str((cwd / path).resolve())))


def bash_words(command, cwd):
    # Never expand or run shell text. When an operand could expand, its file is unknown.
    if PROTECTED.search(command) or EXPANSION.search(command) or "\\\n" in command or protected(".", cwd):
        return None
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    words = list(lexer)
    for word in words:
        if (word in ("cd", "pushd", "popd", "-C") or word.startswith("file:")
                or Path(word).name in ("sh", "bash", "dash", "zsh", "ksh", "fish", "eval", "source")
                or protected(word, cwd)):
            return None
        if "=" in word and protected(word.split("=", 1)[1], cwd):
            return None
    return " ".join(words)


def candidate(event):
    if not isinstance(event, dict) or event.get("hook_event_name") != "PostToolUse":
        return None
    tool = event.get("tool_name")
    inputs, response = event.get("tool_input"), event.get("tool_response")
    session, cwd = event.get("session_id"), event.get("cwd")
    if (tool not in ("Bash", "Read") or not isinstance(inputs, dict) or not isinstance(response, dict)
            or not isinstance(session, str) or not session or not isinstance(cwd, str)
            or not os.path.isabs(cwd)):
        return None
    if tool == "Read":
        file = response.get("file")
        path = inputs.get("file_path")
        if (response.get("type") != "text" or not isinstance(file, dict) or not isinstance(path, str)
                or not path or not isinstance(file.get("filePath"), str) or not file["filePath"]
                or not isinstance(file.get("content"), str)
                or any(key in inputs for key in ("offset", "limit", "pages"))
                or any(type(file.get(key)) is not int for key in ("numLines", "startLine", "totalLines"))
                or file["startLine"] != 1 or file["numLines"] != file["totalLines"] or file["totalLines"] < 1):
            return None
        content = file["content"]
        if (THRESHOLD < bytes_used(content) and "\0" not in content
                and not protected(path, Path(cwd)) and not protected(file["filePath"], Path(cwd))):
            return tool, response, content, "", session
        return None
    command = inputs.get("command")
    out, err = response.get("stdout"), response.get("stderr")
    if (not isinstance(command, str) or not command or len(command) > 65536
            or response.get("interrupted") is not False or response.get("isImage") is not False
            or inputs.get("run_in_background", False) is not False
            or "backgroundTaskId" in response or "persistedOutputPath" in response
            or not isinstance(out, str) or not isinstance(err, str)):
        return None
    content = out + err
    if THRESHOLD < bytes_used(content) <= MAX_OUTPUT and "\0" not in content:
        words = bash_words(command, Path(cwd))
        if words:
            return tool, response, content, words, session
    return None


def failure_lines(lines, boundary=None):
    from secret_patterns import ANSI
    hits = {i for i, line in enumerate(lines) if FAILURE.search(ANSI.sub("", line) if "\x1b" in line else line)}
    if boundary is not None:
        # stdout and stderr are stored without inserting bytes at their join.
        index, left, right = boundary
        for part in (left, right):
            if FAILURE.search(ANSI.sub("", part) if "\x1b" in part else part):
                hits.add(index)
    return hits


def numbered(lines, indexes):
    return [f"{i + 1}: {lines[i]}" for i in sorted(indexes)]


def test_summary(lines, failures):
    block = False
    kept = set(failures)
    for i, line in enumerate(lines):
        banner = TEST_BANNER.fullmatch(line)
        if banner:
            heading = banner[1].lower()
            block = heading in ("failures", "errors", "short test summary info")
        elif TEST_FAILURE.match(line) or (line.startswith("===") and set(line) == {"="}):
            block = True
        elif TEST_TOTAL.match(line) or line.startswith("--- PASS:"):
            block = False
        if block or TEST_TOTAL.match(line):
            kept.add(i)
    return numbered(lines, kept)


def diff_summary(lines, failures):
    summary, hunks = [], []
    for line in lines:
        if line.startswith("diff --git "):
            summary.append([line.removeprefix("diff --git "), 0, 0])
            in_hunk = False
        elif summary:
            if line.startswith("@@"):
                hunks.append(line)
                in_hunk = True
            elif in_hunk and line.startswith("+"):
                summary[-1][1] += 1
            elif in_hunk and line.startswith("-"):
                summary[-1][2] += 1
    return [f"{path} (+{added} -{removed})" for path, added, removed in summary] + fitting(hunks) + numbered(lines, failures)


def git_log_summary(lines, failures):
    oneline = bool(ONELINE.fullmatch(lines[0]))
    commits = [i for i, line in enumerate(lines) if (ONELINE if oneline else COMMIT).match(line)]
    sample_end = commits[3] if len(commits) > 3 else len(lines)
    return [f"{len(commits)} commits"] + fitting(numbered(lines, range(sample_end))) + numbered(lines, failures)


def json_type(value):
    return {dict: "object", list: "array", str: "string", int: "number", float: "number",
            bool: "boolean", type(None): "null"}[type(value)]


def json_summary(lines, failures):
    value = json.loads("\n".join(lines))
    if isinstance(value, dict):
        shape = "Keys: " + ", ".join(f"{json.dumps(key)} ({json_type(item)})" for key, item in value.items())
        sample = dict([next(iter(value.items()))]) if value else {}
    else:
        types = ", ".join(sorted({json_type(item) for item in value}))
        shape = f"Array length: {len(value)}, element types: {types}"
        sample = value[0] if value else []
    return [shape, "Example: " + json.dumps(sample, ensure_ascii=False)] + numbered(lines, failures)


def edge_summary(lines, failures):
    first, last = [], deque(maxlen=6)
    i = 0
    for line, run in groupby(lines):
        count = sum(1 for _ in run)
        if i not in failures:
            entry = f"{i + 1}: {line}" + (f" (repeated {count} times)" if count > 1 else "")
            if len(first) < 6:
                first.append(entry)
            else:
                last.append(entry)
        i += count
    return fitting(first, THRESHOLD // 2) + fitting(last, THRESHOLD // 2) + numbered(lines, failures)


SUMMARIES = {"test": test_summary, "diff": diff_summary, "git-log": git_log_summary,
             "json": json_summary, "log": edge_summary, "other": edge_summary}


def output_kind(words, lines, content):
    if TEST_COMMAND.search(words):
        return "test" if any(TEST_TOTAL.match(line) or TEST_FAILURE.match(line) for line in lines) else "other"
    if re.search(r"(?:^|[ /])git (?:--no-pager )?diff(?: |$)", words):
        return "diff" if any(line.startswith("diff --git ") for line in lines) else "other"
    if re.search(r"(?:^|[ /])git (?:--no-pager )?log(?: |$)", words):
        return "git-log" if COMMIT.match(lines[0]) or all(ONELINE.fullmatch(line) for line in lines) else "other"
    if content.lstrip().startswith(("{", "[")):
        try:
            json.loads(content)
            return "json"
        except ValueError:
            pass
    if LOG_LINE.match(lines[0]) or (LOG_COMMAND.search(words) and any(LOG_LINE.match(line) for line in lines)):
        return "log"
    return "other"


def fitting(rows, budget=THRESHOLD):
    kept = []
    for row in rows:
        budget -= bytes_used(row) + 1
        if budget < 0:
            break
        kept.append(row)
    return kept


def short_enough(text, size):
    return bytes_used(text) * 4 <= size * 3


def cut(item):
    from secret_patterns import findings
    tool, response, content, words, session = item
    if findings(content):
        return None
    lines = lines_of(content)
    size = bytes_used(content)
    boundary = None
    if tool == "Bash" and response["stdout"] and response["stderr"] and not response["stdout"].endswith("\n"):
        out, err = response["stdout"], response["stderr"]
        boundary = out.count("\n"), out.rsplit("\n", 1)[-1], err.split("\n", 1)[0]
        if findings(boundary[1]) or findings(boundary[2]):
            return None
    failures = failure_lines(lines, boundary)
    if tool == "Read":
        note = f"Output: {size} bytes, {len(lines)} lines. Continue reading with offset and limit."
        budget = THRESHOLD - bytes_used(note) - 1
        budget -= sum(bytes_used(row) + 1 for row in numbered(lines, failures))
        head = []
        for i, line in enumerate(lines):
            if i in failures:
                head.append(f"{i + 1}: {line}")
                continue  # already reserved
            budget -= bytes_used(line) + 1
            if budget < 0:
                break
            head.append(line)
        tail = numbered(lines, {i for i in failures if i >= len(head)})
        text = "\n".join([*head, *tail, note])
        if short_enough(text, size):
            return dict(response, file=dict(response["file"], content=text)), None
        return None

    kind = output_kind(words, lines, content)
    digest = hashlib.sha256(session.encode()).hexdigest()
    name = f"{time.time_ns()}-{kind}.txt"
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid data root")
    path = root / "state" / "output" / digest / name
    if any(ord(char) < 32 for char in str(path)):
        raise ValueError("unprintable output path")
    header = f"Output: {size} bytes, {len(lines)} lines. Full output: {path}"
    text = "\n".join([header, *SUMMARIES[kind](lines, failures)])
    if not short_enough(text, size) or (kind == "json" and findings(text)):
        return None
    return dict(response, stdout=text, stderr=""), (root, digest, name, content.encode())


def save_output(state, stored, counts=None):
    root, digest, name, data = stored
    if len(data) > min(MAX_OUTPUT, MAX_STORE):
        raise ValueError("output store full")
    if not os.path.samestat(os.fstat(state), os.stat(root / "state", follow_symlinks=False)):
        raise ValueError("data root changed")
    with dr.descend(state, "output", create=True, private=True) as output:
        files = []
        for session in os.listdir(output):
            if not SESSION_DIR.fullmatch(session):
                raise ValueError("unknown output folder")
            with dr.descend(output, session, private=True) as folder:
                for entry in os.listdir(folder):
                    info = os.stat(entry, dir_fd=folder, follow_symlinks=False)
                    if (not OUTPUT_FILE.fullmatch(entry) or not stat.S_ISREG(info.st_mode)
                            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
                            or info.st_nlink != 1 or info.st_size > MAX_OUTPUT):
                        raise ValueError("unsafe stored output")
                    files.append((info.st_mtime_ns, session, entry, info.st_size))
        total = sum(info[3] for info in files)
        oldest = time.time_ns() - MAX_AGE * 10**9
        for modified, session, entry, size in sorted(files):
            if modified >= oldest and total + len(data) <= MAX_STORE:
                break
            with dr.descend(output, session, private=True) as folder:
                os.unlink(entry, dir_fd=folder)
                empty = not os.listdir(folder)
            if empty:
                os.rmdir(session, dir_fd=output)
            total -= size
        with dr.descend(output, digest, create=True, private=True) as folder:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
            try:
                with os.fdopen(fd, "wb") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                if counts is not None:
                    count(state, counts, changed=True)
            except BaseException:
                os.unlink(name, dir_fd=folder)
                raise
            if counts is None:
                os.unlink(name, dir_fd=folder)
                if not os.listdir(folder):
                    os.rmdir(digest, dir_fd=output)


@contextmanager
def locked_state():
    with dr.data_folder("state", create=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX)
        yield state


def read_counters(state):
    try:
        raw, info = dr.read_file_stat(state, COUNTERS, 1024)
    except FileNotFoundError:
        return dict.fromkeys(COUNT_KEYS, 0) | {"last_error": ""}
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or len(raw) > 1024):
        raise ValueError("unsafe output counters")
    counts = json.loads(raw)
    if (not isinstance(counts, dict) or counts.keys() != set(COUNT_KEYS) | {"last_error"}
            or any(type(counts[key]) is not int or counts[key] < 0 for key in COUNT_KEYS)
            or counts["last_error"] not in ("", *(cls.__name__ for cls in ERROR_CLASSES), "Exception")):
        raise ValueError("invalid output counters")
    return counts


def error_class(error):
    return next((cls.__name__ for cls in ERROR_CLASSES if isinstance(error, cls)), "Exception")


def count(state, counts, *, changed=False, error=""):
    counts["judged"] += 1
    if changed:
        counts["cut"] += 1
        counts["consecutive_errors"] = 0
    if error:
        counts["errors"] += 1
        counts["consecutive_errors"] += 1
        counts["last_error"] = error
    dr.atomic_write(state, COUNTERS, json.dumps(counts).encode())


def timed_out(_number, _frame):
    raise TimeoutError("output cutting timed out")


@contextmanager
def deadline(seconds):
    old = signal.signal(signal.SIGALRM, timed_out)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def health_line():
    active = False
    try:
        with deadline(0.25):
            if not enabled():
                return ""
            active = True
            sample = "Output cutting sample.\n" * 240
            item = ("Bash", {"stdout": sample, "stderr": ""}, sample, "printf sample", "output-cut-self-test")
            result = cut(item)
            if result is None:
                raise RuntimeError("sample did not cut")
            with locked_state() as state:
                save_output(state, result[1])
                counts = read_counters(state)
            if counts["consecutive_errors"] >= 5:
                return WARNING.format(error=counts["last_error"])
    except Exception as error:
        if active:
            return WARNING.format(error=error_class(error))
    return ""


def main():
    judged = False
    try:
        with deadline(4):
            if not enabled():
                return 0
            raw = sys.stdin.buffer.read(MAX_INPUT + 1)
            if len(raw) > MAX_INPUT:
                return 0
            item = candidate(json.loads(raw))
            if item is None:
                return 0
            judged = True
            updated, stored = cut(item) or (None, None)
            with locked_state() as state:
                counts = read_counters(state)
                if stored is not None:
                    save_output(state, stored, counts)
                else:
                    count(state, counts, changed=updated is not None)
            if updated is not None:
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": updated}}))
    except Exception as error:
        if judged:
            try:
                with deadline(0.15), locked_state() as state:
                    count(state, read_counters(state), error=error_class(error))
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
