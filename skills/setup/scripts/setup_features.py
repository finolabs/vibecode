#!/usr/bin/env python3
"""Show, record or clear a declined setup feature in the `## Setup features` section of host.md.

A `declined` line only stops a bare `/setup` from offering that feature again. It is not a consent,
grants nothing, and `/setup <feature>` always asks again. Written only by setup.
"""
import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr

FEATURES = ("delegation", "roles", "quota", "afk", "metrics", "compaction", "companions", "project", "verify",
            "auto-merge", "release")
HEADING = "## Setup features"
# Read the old name only; CLI choices and rendered records stay canonical.
ALIASES = {"review-tools": "companions", "autopilot": "afk", "checks": "verify"}
LINE = re.compile(r"- (" + "|".join((*FEATURES, *ALIASES)) + r"): declined")
CAP = 262144


def split(text):
    """Return (headings as (offset, line), fenced) for the level-one and level-two headings outside code fences."""
    headings, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and line.strip() == token:
                fence = None  # a line with an info string after the run does not close a fence
        elif fence is None and re.match(r"^#{1,2} ", line):
            headings.append((offset, line.strip()))
        offset += len(line)
    return headings, fence


def parse(text):
    """Strict parse: the declined features, or None when the section is absent, duplicated or malformed."""
    headings, fence = split(text)
    indexes = [i for i, (_, heading) in enumerate(headings) if heading == HEADING]
    if len(indexes) != 1 or fence is not None:
        return None
    index = indexes[0]
    end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
    body = text[headings[index][0]:end].splitlines()[1:]
    lines = [line.rstrip() for line in body if line.strip()]
    if len(lines) > len(FEATURES):
        return None
    found = []
    for line in lines:
        match = LINE.fullmatch(line)
        if not match:
            return None
        name = ALIASES.get(match[1], match[1])
        if name in found:
            return None
        found.append(name)
    return found


def read_host():
    try:
        return dr.read_data("host.md", CAP).decode()
    except FileNotFoundError:
        return ""


def declined():
    """Declined features from the machine settings; an unreadable section means none."""
    from settings import setup_features
    return setup_features()


def render(features):
    return HEADING + "\n\n" + "".join("- %s: declined\n" % name for name in FEATURES if name in features) + "\n"


def checked_headings(text):
    headings, fence = split(text)
    indexes = [i for i, (_, heading) in enumerate(headings) if heading == HEADING]
    if fence is not None or len(indexes) > 1 or (indexes and parse(text) is None):
        raise ValueError("malformed Setup features section; repair it before changing the record")
    return headings, indexes


def write(feature, decline, dry_run, token):
    from settings_writer import simple_feature

    def wanted(previous):
        choices = set(previous)
        if decline:
            choices.add(feature)
        else:
            choices.discard(feature)
        return [name for name in FEATURES if name in choices]

    def legacy(raw):
        text = raw.decode()
        chosen = wanted(parse(text) or [])
        rendered = render(chosen) if chosen else ""
        headings, indexes = checked_headings(text)
        newline = "\r\n" if "\r\n" in text else "\n"
        section = rendered.replace("\n", newline)
        if indexes:
            index = indexes[0]
            end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
            text = text[:headings[index][0]] + section + text[end:]
        elif section:
            text += (newline * 2 if text and not text.endswith(newline) else newline if text and not text.endswith(newline * 2) else "") + section
        return text.encode(), rendered or "(section removed)"

    return simple_feature("setup_features", lambda old: {"declined": wanted(old.get("declined", []))},
                          legacy, dry_run=dry_run, token=token)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("show")
    for name in ("decline", "clear"):
        sub = commands.add_parser(name)
        sub.add_argument("feature", choices=FEATURES)
        sub.add_argument("--yes", action="store_true")
        sub.add_argument("--token")
        sub.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "show":
            current = declined()
            print("declined: " + (", ".join(current) or "none"))
            return 0
        if not args.yes and not args.dry_run:
            raise ValueError("confirmation required")
        if dr.consent_root() is None:
            raise ValueError("root")
        result = write(args.feature, args.action == "decline", args.dry_run, args.token)
        print(result if args.dry_run else "Setup feature record saved (%s %s); nothing else was changed." % (args.action, args.feature))
        return 0
    except (OSError, ValueError, UnicodeError) as error:
        from settings_writer import diagnostic
        detail = " malformed Setup features section; repair it first;" if str(error).startswith("malformed Setup features") else ""
        print(diagnostic(error) or "Setup feature record refused;" + detail + " nothing saved.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
