#!/usr/bin/env python3
"""Shorten eligible tool results. Every failure leaves the original."""
import os
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import json
import re
import shlex
import signal
from collections import deque
from contextlib import ExitStack, contextmanager
from itertools import groupby
from pathlib import Path

import data_root as dr
from output_store import COUNTERS, MAX_BYTES, THRESHOLD, counter_bytes
from secret_patterns import ANSI

MAX_INPUT = 6 * MAX_BYTES + 65536
HOST_PREVIEW_BYTES = 2048
EDGE_LINE, EDGE_BYTES = 160, 512
WARNING = "Token saver unavailable ({error}).\n"
AGY_STATUS = re.compile(r"Command exited with code (-?[0-9]{1,3})\.\r?\n"
                        r"(?:[ \t]*\r?\n|(?:There were sandbox errors [^\r\n]*?)?"
                        r"If you think the failure is because of running in the sandbox, [^\r\n]+\r?\n)*"
                        r"[ \t]*Command output:\r?\n")
AGY_SAVED = re.compile(r"(?m)^The tool's output was truncated due to being too long\. "
                       r"You can find the full output in a file at file:///[A-Za-z0-9._~%/-]+\.(?=\r?$)")
AGY_PREVIEW = re.compile(r"\r?\n\r?\nHere is a preview with the middle of the output truncated:\r?\n")

FAILURE_WORDS = (
    # Plain words.
    "fail", "failed", "fails", "failing", "failure", "failures", "errors", "fatal", "panic", "panicked",
    "traceback", "assert", "assertion", "denied", "refused", "refusing", "blocked", "blocker", "missing", "stop",
    "stopped", "timeout", "timed out", "cannot", "can't", "could not", "couldn't", "did not", "didn't", "won't",
    "unable to", "critical", "conflict", "conflicts", "rejected", "unauthorized", "forbidden", "invalid", "err!",
    "unsuccessful", "unsuccessfully", "unexpected", "unexpectedly", "undefined", "undeclared", "unresolved",
    "unknown", r"unrecogni[sz]ed", "unsupported", "unsatisfied", "unmet", "unterminated", "unbound", "uncaught",
    "unhealthy", "unavailable", "unreachable", "bad", "illegal", "malformed", "incompatible", "incorrect", "wrong",
    "broken", "corrupt", "corrupted", r"mismatch(?:e[ds])?", "expired", "deadlock", "overflow", "ambiguous",
    "circular", "diverged", "prohibited", "disallowed", r"violat(?:e[ds]|ions?)", r"duplicated?", "expected",
    "expects", "warn", r"warnings?", "deprecated", "lost", "ran 0 tests?", r"sc[0-9]{4}", r"cancell?ed", "giving up", "gave up", "evicted", "crashloopbackoff",
    # A process that ends early.
    "abort", "aborted", "aborting", r"crash(?:e[ds])?", "killed", "terminated", "interrupted", "keyboardinterrupt",
    "core dumped", "segmentation fault", "segfault", "illegal instruction", r"sig(?:kill|segv|term|abrt|bus|ill|int)",
    "out of memory", r"oom(?:killed)?", "heap limit",
    r"(?:exit(?:ed|ing)?|return(?:ed|s)?|terminated)[^\n]{0,30}?(?:code|status)[ :=]*[1-9][0-9]*",
    r"exit [1-9][0-9]*", r"non-?zero",
    # What is not there or not allowed.
    r"no (?:[\w.'-]+ ){0,3}(?:found|matched|specified|provided|named|ran|available|exists?)",
    r"no (?:such|matching|rule to|tests? ran|module|space|route to|version|candidate)",
    r"(?:not|[a-z]+n't) (?:ok|run|found|a|an|in|installed|allowed|permitted|supported|recogni[sz]ed|defined|match|"
    r"matched|exist|empty|valid|available|open|read|write|connect|load|resolve|parse|compile|satisf\w+|import\w*|"
    r"assignable|callable|ready|responding|implemented|authori[sz]ed|authenticated|logged in|equal|work\w*)",
    # The system's and the network's own messages.
    "file exists", "is a directory", "reset by peer", r"connection (?:reset|closed|aborted)", "already in use",
    "resource busy", "read-only file system", r"too (?:many|long|large|few|old|big)",
    r"e(?:conn(?:refused|reset|aborted)|timedout|noent|acces|perm|exist|addrinuse|pipe|mfile|nospc|notfound|ai_again|"
    r"hostunreach|netunreach|lifecycle|resolve|jsonparse|badengine|integrity|usage|target|isdir|notdir|notempty|"
    r"inval|io|busy|rofs|again|intr|opnotsupp)", r"err_[a-z_]+",
    r"(?:http(?:/[0-9.]+)?|status(?: code)?)[ :=]+[45][0-9]{2}",
)
# A class name ends in the word (`KeyError`, `java.lang.IllegalStateException`), so these two need no start. A shell
# names itself and the line (`zsh: line 3: `, `(eval):1: `), and a command line tool its name, some with a number
# (`curl: (52) Empty reply from server`, `make: *** [all] Stop`).
DIAGNOSTIC = (
    r"(?:ba|z|da|k|fi)?sh|awk|cat|chmod|chown|cp|curl|cut|date|dd|df|diff|docker|du|find|g?awk|gh|git|grep|head|jq|kill|"
    r"kubectl|ld|ln|ls|lsof|make|mkdir|mktemp|mv|node|npm|open|perl|pip3?|pnpm|ps|psql|python3?|readlink|realpath|rg|rm|"
    r"rmdir|rsync|ruby|scp|sed|sftp|sort|ssh|stat|sudo|tail|tar|tee|terraform|touch|tr|ugrep|uniq|unzip|uv|wc|wget|"
    r"xargs|xcrun|yarn|zip"
)
FAILURE = re.compile(
    r"(?:(?<![a-z0-9])(?:" + "|".join(FAILURE_WORDS) + r")|error|exception)(?![a-z0-9])|unhandled|vulnerabilit|"
    r"[1-9][0-9]* problems?(?![a-z0-9])|[\u2716\u2717\u2718\u274c\u2a2f]|^\s*(?:\u00d7|usage:|received:)|"
    r"^(?:\(eval\)|[\w./+-]+): ?(?:line )?[0-9]+: |^[\w.+-]+: (?:\([0-9]+\)|\*\*\*) |"
    r"^(?:\S*/)?(?:" + DIAGNOSTIC + r")(?:\[[0-9]+\])?: \S", re.I)
TEST_COMMAND = re.compile(
    r"(?:^|[ /\n])(?:pytest|unittest|jest|vitest|mocha|ctest|(?:go|cargo|uv) test|"
    r"(?:npm|pnpm|yarn) (?:run )?test)(?:[ \n]|$)")
TEST_TOTAL = re.compile(
    r"^\s*(?:Ran \d+ tests?\b|OK(?: \(|$)|FAILED(?: \(|$)|(?:PASS|FAIL)$|(?:ok|FAIL)\s+\S|"
    r"(?:Test (?:Files|Suites)|Tests|Snapshots|Time):?\s|# (?:tests|suites|pass|fail|cancelled|skipped|todo|duration_ms)\b|"
    r"\d+\.\.\d+$|test result:|Total Test time|.*\btests? passed, \d+ tests? failed|"
    r"=+ .*\b\d+ (?:passed|failed|errors?|skipped|deselected|xfailed|xpassed|warnings?)\b)", re.I)
TEST_BANNER = re.compile(r"^={3,} (.+?) ={3,}$")
TEST_FAILURE = re.compile(r"^\s*(?:FAIL[: ]|ERROR[: ]|--- FAIL:|not ok\b|● )")
COMMIT = re.compile(r"^commit [0-9a-f]{7,64}(?: |$)")
ONELINE = re.compile(r"^[0-9a-f]{4,64} .*")
LOG_COMMAND = re.compile(r"(?:^|[ /\n])(?:journalctl|dmesg|log show|kubectl logs|docker logs)(?:[ \n]|$)")
LOG_LINE = re.compile(r"^(?:\[)?(?:\d{4}-\d\d-\d\d[T ]|\d\d:\d\d:\d\d|TRACE\b|DEBUG\b|INFO\b|WARN\b|ERROR\b|FATAL\b)")
ERROR_CLASSES = (TimeoutError, PermissionError, OSError, ValueError, RuntimeError, TypeError)
COUNT_KEYS = ("judged", "cut", "errors", "consecutive_errors")


def configuration():
    if os.environ.get("FNL_OUTPUT_CUT", "").lower() == "off":
        return None
    import settings
    if settings.LEGACY_ONLY:
        return None
    try:
        root = dr.consent_root()
        raw, info = dr.read_settings_file(settings.MAX_BYTES)
        data = settings.check(raw, info, ignore_unknown=True)
        area = data.get("output_cut", {})
        if (area.get("enabled") is True and root is not None
                and settings.collision(root) == settings.NO_COLLISION and root == dr.consent_root()):
            return area
    except (OSError, ValueError):
        pass
    return None


def bytes_used(text):
    return len(text.encode("utf-8"))


def lines_of(text):
    return text.removesuffix("\n").split("\n") if text else []


def valid_context(session, cwd):
    return (isinstance(session, str) and 0 < len(session) <= 256
            and all(ord(c) >= 32 and ord(c) != 127 for c in session)
            and isinstance(cwd, str) and os.path.isabs(cwd) and "\0" not in cwd)


def candidate(event, protected_servers=()):
    if not isinstance(event, dict) or event.get("hook_event_name") != "PostToolUse":
        return None
    tool = event.get("tool_name")
    inputs, response = event.get("tool_input"), event.get("tool_response")
    session, cwd = event.get("session_id"), event.get("cwd")
    if (not isinstance(tool, str) or not isinstance(inputs, dict)
            or not valid_context(session, cwd)
            # Claude Code Code Mode: the calling script reads this result, not the model.
            or str(event.get("tool_use_id", "")).startswith(("repl_", "toolu_cc_"))):
        return None
    cwd = Path(cwd)
    words, paths = "", ()
    if tool == "Read" and isinstance(response, dict):
        file, path = response.get("file"), inputs.get("file_path")
        if (response.get("type") != "text" or not isinstance(file, dict) or not isinstance(path, str)
                or not path or not isinstance(file.get("filePath"), str) or not file["filePath"]
                or not isinstance(file.get("content"), str)
                or any(key in inputs for key in ("offset", "limit", "pages"))
                or any(type(file.get(key)) is not int for key in ("numLines", "startLine", "totalLines"))
                or file["startLine"] != 1 or file["numLines"] != file["totalLines"] or file["totalLines"] < 1):
            return None
        paths = path, file["filePath"]
        content = file["content"]
    elif tool == "Bash" and isinstance(response, dict):
        command = inputs.get("command")
        out, err = response.get("stdout"), response.get("stderr")
        if (not isinstance(command, str) or not command or len(command) > 65536 or "\0" in command
                or response.get("interrupted") is not False or response.get("isImage") is not False
                or response.get("exitCode", 0) != 0 or inputs.get("run_in_background", False) is not False
                or "backgroundTaskId" in response
                or not isinstance(out, str) or not isinstance(err, str)):
            return None
        if "persistedOutputPath" in response or "persistedOutputSize" in response:
            path, size = response.get("persistedOutputPath"), response.get("persistedOutputSize")
            if (not isinstance(path, str) or not os.path.isabs(path) or re.search(r"[\x00-\x1f\x7f-\x9f]", path)
                    or type(size) is not int or size <= 0):
                return None
        content = out + err
    elif tool == "WebFetch" and isinstance(response, dict):
        if (any(not isinstance(response.get(key), str) for key in ("result", "codeText", "url"))
                or any(type(response.get(key)) is not int for key in ("bytes", "code", "durationMs"))):
            return None
        content = response["result"]
    elif tool.startswith("mcp__") and isinstance(response, list):
        server, _, name = tool[5:].partition("__")
        if (not server or not name or any(tool.startswith(f"mcp__{entry}__") for entry in protected_servers)
                or not response
                or any(not isinstance(part, dict) or part.get("type") != "text"
                       or not isinstance(part.get("text"), str) for part in response)):
            return None
        content = "".join(part["text"] for part in response)
    else:
        return None
    if len(content) > MAX_BYTES or not THRESHOLD < bytes_used(content) <= MAX_BYTES or "\0" in content:
        return None
    from output_bash import bash_words, protected
    if any(protected(path, cwd) for path in paths):
        return None
    if tool == "Bash":
        try:
            words = bash_words(command, cwd)
        except (OSError, ValueError, RuntimeError):
            return None
        if words is None:
            return None
    return tool, response, content, words, session, cwd


def antigravity_candidate(event):
    if not isinstance(event, dict) or event.get("hookEventName") != "PostToolUse":
        return None
    call, result, session = event.get("toolCall"), event.get("result"), event.get("conversationId")
    if (not isinstance(call, dict) or call.get("name") != "run_command" or not isinstance(result, str)
            or len(result) > MAX_BYTES or "\0" in result):
        return None
    args = call.get("args")
    if (not isinstance(args, dict)
            or any(args.get(key, False) is not False for key in ("IsDaemon", "RunPersistent"))):
        return None
    command, cwd = args.get("CommandLine"), args.get("Cwd", event.get("cwd"))
    if (not isinstance(command, str) or not 0 < len(command) <= 65536 or "\0" in command
            or not valid_context(session, cwd)):
        return None

    cwd = Path(cwd)
    saved = AGY_SAVED.search(result)
    start = 0
    if saved and saved.start() == 0:
        preview = AGY_PREVIEW.match(result, saved.end())
        if preview is None:
            return None
        start = preview.end()
    status = AGY_STATUS.match(result, start)
    if status is None or int(status[1]):
        return None  # as on Claude Code, the output of a failed command stays whole
    end = len(result)
    if saved and saved.start() >= status.end():
        if result[saved.end():].strip():
            return None
        end = saved.start()
    content = result[status.end():end]
    if not THRESHOLD < bytes_used(content) <= MAX_BYTES:
        return None

    from output_bash import bash_words
    words = bash_words(command, cwd)
    if words is None:
        return None
    return "Antigravity", (result[:status.end()], result[end:], saved is not None), content, words, session, cwd


def unstyled(line):
    return ANSI.sub("", line) if "\x1b" in line else line


def failure_lines(lines, fragments):
    def failed(line):
        return FAILURE.search(unstyled(line))

    hits = {line for line, _, _, text in fragments if failed(text)}
    index = 0
    for line, group in groupby(lines):
        end = index + sum(1 for _ in group)
        if failed(line):
            hits.update(range(index, end))
        index = end
    return hits


def join_fragments(parts):
    """Scan both sides of a join where two text streams share a stored line."""
    offset = line = 0
    left = ""
    for part in parts:
        if not part:
            continue
        if left:
            right = part.split("\n", 1)[0]
            yield line, offset - len(left), offset, left
            if right:
                yield line, offset, offset + len(right), right
        left = part.rsplit("\n", 1)[-1]
        offset += len(part)
        line += part.count("\n")


def numbered(lines, indexes):
    return [f"{i + 1}: {lines[i]}" for i in sorted(indexes)]


def test_summary(lines, failures):
    block = False
    kept = set(failures)
    for i, source in enumerate(lines):
        line = unstyled(source)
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


def json_summary(lines, failures, value):
    if isinstance(value, dict):
        shape = "Keys: " + ", ".join(f"{json.dumps(key)} ({json_type(item)})" for key, item in value.items())
        sample = dict([next(iter(value.items()))]) if value else {}
    else:
        types = ", ".join(sorted({json_type(item) for item in value}))
        shape = f"Array length: {len(value)}, element types: {types}"
        sample = value[0] if value else []
    return [shape, "Example: " + json.dumps(sample)] + numbered(lines, failures)


PAGE_HEADING = re.compile(r"^\s{0,3}(?:#{1,6}\s|<h[1-6](?:\s|>))", re.I)
PAGE_UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)\s*$")


def page_summary(lines, failures):
    headings = {i for i, line in enumerate(lines) if PAGE_HEADING.match(line)
                or line.strip() and i + 1 < len(lines) and PAGE_UNDERLINE.fullmatch(lines[i + 1])}
    return (fitting(numbered(lines, headings - failures), THRESHOLD // 2)
            + fitting(numbered(lines, set(range(min(len(lines), 8))) - headings - failures), THRESHOLD // 2)
            + numbered(lines, failures))


def edge(rows):
    """Context lines only: a failure line never comes here, so it is never shortened."""
    return fitting([row if len(row) <= EDGE_LINE else row[:EDGE_LINE] + " …" for row in rows], EDGE_BYTES)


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
    # The end is filled backwards, so the last line, often the verdict, is the last to go.
    return edge(first) + edge(reversed(last))[::-1] + numbered(lines, failures)


SUMMARIES = {"test": test_summary, "diff": diff_summary, "git-log": git_log_summary,
             "page": page_summary, "log": edge_summary, "other": edge_summary}


def command_kind(words):
    if TEST_COMMAND.search(words):
        return "test"
    if re.search(r"(?:^|[ /\n])git diff(?:[ \n]|$)", words):
        return "diff"
    if re.search(r"(?:^|[ /\n])git log(?:[ \n]|$)", words):
        return "git-log"
    return "log" if LOG_COMMAND.search(words) else "other"


def output_kind(tool, hint, lines, content):
    if tool == "WebFetch":
        return "page", None
    if hint == "test":
        return ("test" if any(TEST_TOTAL.match(line) or TEST_FAILURE.match(line) for line in map(unstyled, lines))
                else "other"), None
    if hint == "diff":
        return ("diff" if any(line.startswith("diff --git ") for line in lines) else "other"), None
    if hint == "git-log":
        return ("git-log" if COMMIT.match(lines[0]) or all(ONELINE.fullmatch(line) for line in lines)
                else "other"), None
    if content.lstrip().startswith(("{", "[")):
        try:
            return "json", json.loads(content)
        except (ValueError, RecursionError):
            pass
    if LOG_LINE.match(lines[0]) or (hint == "log" and any(LOG_LINE.match(line) for line in lines)):
        return "log", None
    return "other", None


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


def cut(item, directory=None, number=1, *, hint=None, temporary=False):
    from output_secrets import scan, mask
    from output_store import STORE, find_command, parent_path, record_name, session_name
    tool, response, content, words, session, cwd = item
    size = bytes_used(content)
    raw_lines = lines_of(content)
    parts = ()
    if tool == "Bash":
        parts = (response["stdout"], response["stderr"])
    elif tool.startswith("mcp__"):
        parts = (part["text"] for part in response)
    fragments = list(join_fragments(parts))
    failures = failure_lines(raw_lines, fragments)
    failure_bytes = sum(bytes_used(raw_lines[i]) + (i + 1 < len(raw_lines) or content.endswith("\n"))
                        for i in failures)
    if failure_bytes * 4 > size * 3:
        return None
    try:
        hits = scan(content, ((start, end) for _, start, end, _ in fragments))
    except ValueError:
        return None  # the scan refuses this text or reached a limit: it stays whole and is not a fault of the hook
    masked, masked_count = mask(content, hits)
    lines = lines_of(masked) if content.endswith("\n") else masked.split("\n")
    if tool == "Read":
        note = f"Output: {size} bytes, {len(raw_lines)} lines."
        if masked_count:
            note += f" Masked values: {masked_count}."
        continuation = " Continue reading with offset {} and limit."
        budget = THRESHOLD - bytes_used(note + continuation.format(len(lines))) - 1
        label = "Failure lines below use original file line numbers."
        tail = {i: f"Original line {i + 1}: {lines[i]}" for i in sorted(failures)}
        if tail:
            budget -= bytes_used(label) + 1 + sum(bytes_used(row) + 1 for row in tail.values())
        head = []
        for i in range(len(lines) - 1):
            line = lines[i]
            cost = bytes_used(line) + 1
            if i in tail:
                cost -= bytes_used(tail[i]) + 1
            elif cost > budget:
                break
            budget -= cost
            head.append(line)
            tail.pop(i, None)
        excerpt = "\n".join([*head, *tail.values()])
        failure_section = [label, *tail.values()] if tail else []
        text = "\n".join([*head, *failure_section, note + continuation.format(len(head) + 1)])
        if short_enough(text, size):
            return (dict(response, file=dict(response["file"], content=text)), None,
                    (size - bytes_used(excerpt), 0, bytes_used(text) - bytes_used(excerpt)))
        return None

    kind, value = output_kind(tool, hint if hint is not None else command_kind(words), raw_lines, content)
    if kind == "json":
        rows = json_summary(lines, failures, value)
        summary = "\n".join(rows)
        if not short_enough(summary, size):
            return None
        summary, extra = mask(summary, scan(summary))
        masked_count = max(masked_count, extra)
    else:
        summary = "\n".join(SUMMARIES[kind](lines, failures))
    if not short_enough(summary, size):
        return None
    if tool == "Antigravity":
        before, after, host_saved = response
        envelope = bytes_used(before) + bytes_used(after)
        if host_saved:
            header = f"Output preview: {size} bytes, {len(raw_lines)} lines. Checked only the host preview."
            if masked_count:
                header += f" Masked values: {masked_count}."
            text = before + header + "\n" + summary + ("\n" + after if after else "")
            if short_enough(text, size + envelope):
                return text, None, (size - bytes_used(summary), 0, bytes_used(header) + 1 + bool(after))
            return None
    if tool == "Bash" and "persistedOutputPath" in response:
        updated = dict(response, stderr="")
        path = updated.pop("persistedOutputPath")
        full_size = updated.pop("persistedOutputSize")
        header = f"Output: {full_size} bytes. Checked the first 30,000 characters. Read this file for the rest: {path}"
        if masked_count:
            header += f" | Masked values: {masked_count}."
        text = header + "\n" + summary
        if not short_enough(text, size):
            return None
        updated["stdout"] = text
        return updated, None, (0, 0, max(0, bytes_used(text) - HOST_PREVIEW_BYTES))
    if directory is None:
        directory = parent_path() / STORE / session_name(cwd, session)
    path = directory / record_name(number, kind)
    if any(ord(char) < 32 or ord(char) == 127 for char in str(path)):
        raise ValueError("unprintable output path")
    search = find_command(session)
    if temporary:
        script = shlex.quote(str(Path(__file__).absolute().with_name("output.py")))
        search = f"python3 -I {script} show --match WORDS < {shlex.quote(str(path))}"
    header = f"Output: {size} bytes, {len(raw_lines)} lines. Full output: {path}"
    header += f" | Search: {search} | Masked values: {masked_count}."
    text = header + "\n" + summary
    if not short_enough(text, size):
        return None
    if tool == "Bash":
        updated = dict(response, stdout=text, stderr="")
    elif tool == "Antigravity":
        updated = before + text
        if not short_enough(updated, size + envelope):
            return None
    elif tool == "WebFetch":
        updated = dict(response, result=text)
    else:
        updated = [dict(part, text=text if i == 0 else "") for i, part in enumerate(response)]
    return updated, (path, masked.encode()), (size - bytes_used(summary), 0, bytes_used(header) + 1)


def read_counters(state):
    try:
        raw = counter_bytes(state, COUNTERS, 1024)
    except FileNotFoundError:
        return dict.fromkeys(COUNT_KEYS, 0) | {"last_error": ""}
    counts = json.loads(raw)
    if (not isinstance(counts, dict) or counts.keys() != set(COUNT_KEYS) | {"last_error"}
            or any(type(counts[key]) is not int or counts[key] < 0 for key in COUNT_KEYS)
            or counts["last_error"] not in ("", *(cls.__name__ for cls in ERROR_CLASSES), "Exception")):
        raise ValueError("invalid output counters")
    return counts


def error_class(error):
    return next((cls.__name__ for cls in ERROR_CLASSES if isinstance(error, cls)), "Exception")


def count(state, counts, *, changed=False, error=""):
    if counts is None:
        return
    counts["judged"] += 1
    if changed:
        counts["cut"] += 1
    if error:
        counts["errors"] += 1
        counts["consecutive_errors"] += 1
        counts["last_error"] = error
    else:
        counts["consecutive_errors"] = 0
    try:
        dr.atomic_write(state, COUNTERS, json.dumps(counts).encode())
    except (OSError, ValueError):
        pass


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


def process(item, *, sample=False, hint=None, temporary=False):
    import output_store as store
    with store.open_parent(create=True, lock=True, temporary=temporary) as (path, parent), ExitStack() as stack:
        scoped = store.run_scoped()
        output, files, directory, number = None, [], None, 1
        if scoped or item[0] != "Read":
            try:
                output = stack.enter_context(store.open_store(path, parent, create=scoped))
            except FileNotFoundError:
                if scoped:
                    raise
        counters = store.counter_folder(parent, output)
        try:
            counts = read_counters(counters)
        except (OSError, ValueError, RecursionError):
            if sample:
                raise
            counts = None
        if item[0] != "Read":
            if output is not None:
                files = store.inventory(output)
                if sample:
                    store.trim(output, files, expire_only=True)
                    files = store.inventory(output)
            session = store.session_name(item[5], item[4])
            directory = path / store.STORE / session
            number += max((n for folder, _, n, _ in files if folder == session), default=0)
        result = cut(item, directory, number, hint=hint, temporary=temporary)
        if result is None:
            if sample:
                raise RuntimeError("sample did not cut")
            count(counters, counts)
            store.add_savings(counters, {store.session_digest(item[4]): store.ZERO_SAVINGS})
            return None, counts
        updated, stored, saving = result
        if stored is not None:
            record, data = stored
            if output is None:
                output = stack.enter_context(store.open_store(path, parent, create=True))
            store.trim(output, files, len(data))
            with store.new_record(output, session, record.name, data, sample=sample):
                pass
        if not sample:
            count(counters, counts, changed=True)
            store.add_savings(counters, {store.session_digest(item[4]): saving})
        return updated, counts


def health_line():
    import output_store as store
    active = False
    try:
        with deadline(0.75):
            if store.run_scoped():
                try:
                    with store.open_parent():
                        pass
                except (OSError, ValueError):
                    return ""
            active = configuration() is not None
            if not active:
                with store.open_parent(lock=True) as (path, parent), store.open_store(path, parent) as output:
                    store.trim(output, store.inventory(output), expire_only=True)
                return ""
            sample = "Output cutting sample.\n" * 240
            item = ("Bash", {"stdout": sample, "stderr": ""}, sample, "printf sample",
                    "output-cut-self-test", Path.cwd())
            _, counts = process(item, sample=True)
            if counts["consecutive_errors"] >= 5:
                return WARNING.format(error=counts["last_error"])
    except Exception as error:
        if active:
            return WARNING.format(error=error_class(error))
    return ""


def main(*, antigravity=False):
    import output_store as store
    judged = False
    try:
        with deadline(4):
            area = configuration()
            if area is None:
                return 0
            if store.run_scoped():
                with store.open_parent():
                    pass  # Validate the wrapper's directory before reading input.
            raw = sys.stdin.buffer.read(MAX_INPUT + 1)
            if len(raw) > MAX_INPUT:
                return 0
            event = json.loads(raw)
            item = antigravity_candidate(event) if antigravity else candidate(event, area.get("protected_servers", ()))
            if item is None:
                return 0
            judged = True
            updated, _ = process(item)
            if updated is not None:
                answer = ({"overwriteResult": updated} if antigravity else
                          {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": updated}})
                print(json.dumps(answer))
    except Exception as error:
        if judged:
            try:
                with deadline(0.15), store.open_parent(create=True, lock=True) as (path, parent), ExitStack() as stack:
                    output = stack.enter_context(store.open_store(path, parent, create=True)) if store.run_scoped() else None
                    counters = store.counter_folder(parent, output)
                    count(counters, read_counters(counters), error=error_class(error))
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main(antigravity=sys.argv[1:] == ["--antigravity"]))
