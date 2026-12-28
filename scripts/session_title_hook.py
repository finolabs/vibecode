#!/usr/bin/env python3
"""Apply one pending title to its Claude Code session, then forget it."""
import json
import os
from pathlib import Path
import signal
import sys

INPUT_LIMIT = 64 * 1024
TITLE_LIMIT = 80
REQUEST_BYTES = 512
REQUEST_AGE = 24 * 60 * 60
REQUESTS = "state/session-titles"

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))


def disabled():
    return os.environ.get("FNL_SESSION_TITLE", "").strip().lower() == "off"


def request_name(session):
    import hashlib
    import re

    if not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session):
        raise ValueError("invalid session id")
    return hashlib.sha256(session.encode("ascii")).hexdigest()


def valid_title(title):
    import re

    if not 1 <= len(title) <= TITLE_LIMIT:
        return False
    # Allow a joiner only between emoji symbols, with an optional emoji
    # variation selector and skin tone on the left.
    emoji = r"[©®‼⁉™ℹ\u2194-\u21ff\u2300-\u27ff\u2934-\u2935\u2b00-\u2bff\u3030\u303d\u3297\u3299\U0001f000-\U0001faff]"
    title = re.sub(rf"(?<={emoji})\ufe0f", "", title)
    title = re.sub(rf"({emoji})[\U0001f3fb-\U0001f3ff]?\u200d(?={emoji})", r"\1", title)
    # str.isprintable excludes control and format characters. Also exclude
    # default-ignorable marks and fillers that Python considers printable.
    invisible = r"[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]"
    return title.isprintable() and re.search(invisible, title) is None


def write_request(session, title):
    import fcntl
    import time
    import data_root

    name = request_name(session)
    if not valid_title(title):
        raise ValueError("expected a title of 1 to 80 printable characters on one line")
    with data_root.data_folder(REQUESTS, create=True, private=True) as folder:
        # Serialize replacement with consumption without leaving a lock file.
        fcntl.flock(folder, fcntl.LOCK_EX)
        request = json.dumps([int(time.time()), title], ensure_ascii=False).encode("utf-8")
        data_root.atomic_write(folder, name, request)


def consume_request(name):
    import fcntl
    import stat
    import time
    import data_root

    with data_root.data_folder(REQUESTS, private=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX)
        entry = os.stat(name, dir_fd=folder, follow_symlinks=False)
        if stat.S_ISDIR(entry.st_mode):
            return None
        try:
            if (not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.getuid()
                    or stat.S_IMODE(entry.st_mode) != 0o600 or entry.st_nlink != 1
                    or entry.st_size > REQUEST_BYTES or time.time() - entry.st_mtime > REQUEST_AGE):
                return None
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(fd, "rb") as stream:
                if os.fstat(stream.fileno()) != entry:
                    return None
                raw = stream.read(REQUEST_BYTES + 1)
            if len(raw) <= REQUEST_BYTES:
                saved, title = json.loads(raw.decode("utf-8"))
                # The saved time survives a data-root copy, which resets mtime.
                if (type(saved) is int and 0 <= int(time.time()) - saved <= REQUEST_AGE
                        and isinstance(title, str) and valid_title(title)):
                    return title
        finally:
            # Unlink the entry itself, including a bad link, before any output.
            os.unlink(name, dir_fd=folder)


def main():
    try:
        signal.signal(signal.SIGALRM, lambda *_: os._exit(0))
        signal.alarm(2)
        if disabled():
            return 0
        from run_env import worker_mode

        if worker_mode():
            return 0
        raw = sys.stdin.buffer.read(INPUT_LIMIT)
        if len(raw) == INPUT_LIMIT:
            return 0
        event = json.loads(raw)
        title = consume_request(request_name(event.get("session_id")))
        if title is not None:
            output = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "sessionTitle": title}}
            os.write(1, (json.dumps(output) + "\n").encode("ascii"))
    except Exception:
        pass
    finally:
        signal.alarm(0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
