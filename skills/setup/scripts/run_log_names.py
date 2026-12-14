#!/usr/bin/env python3
"""Saved headless forms and the run-name gate's log check (docs/specs/run-names.md part D).

check            list each form in `## Claude Code`, `## Codex` and `## Antigravity` of the canonical host config
                 whose dispatch has no literal stdout redirect to `<log stem>.json` or `.log`, by section and line
migrate          preview the change of each listed form's stdout redirect; nothing is written
migrate --apply  write the previewed changes after a backup, then the readiness line when no listed form remains
"""
import argparse
from datetime import date
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr

SECTIONS = ("Claude Code", "Codex", "Antigravity")
# A redirect starts after white space, so the `>` that closes a `<placeholder>` never reads as one.
MIGRATED = re.compile(r'(?:(?<=\s)|(?<=\s1))>\s*"<log stem>\.(?:json|log)"')
STDOUT = re.compile(r'(?:(?<=\s)|(?<=\s1))>(?![&>|])\s*("[^"]*"|[^\s;&|]+)')
READINESS = re.compile(r"- Run log names: migrated \([0-9]{4}-[0-9]{2}-[0-9]{2}\)")
BACKUP = "host.md.bak-run-log-names"


def forms(lines):
    """[(section, first line index, last line index)] of each form that names `delegate_env.py`."""
    found, section, index = [], None, 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("## "):
            section = line[3:].strip()
        last = index
        while lines[last].rstrip().endswith("\\") and last + 1 < len(lines):
            last += 1
        if section in SECTIONS and any("delegate_env.py" in lines[n] for n in range(index, last + 1)):
            found.append((section, index, last))
        index = last + 1
    return found


def migrated(lines, first, last):
    return bool(MIGRATED.search("\n".join(lines[first:last + 1])))


def rewrite(lines, section, first, last):
    """The changed lines of one form, or None when it cannot be parsed with certainty (left for the user)."""
    text = "\n".join(lines[first:last + 1])
    ext = "json" if section in ("Claude Code", "Antigravity") and "--output-format json" in text else "log"
    target = f'"<log stem>.{ext}"'
    redirects = list(STDOUT.finditer(text))
    if len(redirects) > 1:
        return None
    if redirects:
        found = redirects[0]
        if "$" not in found.group(1):
            return None  # a literal target the user chose
        text = text[:found.start(1)] + target + text[found.end(1):]
    elif text.count("< /dev/null") == 1:
        text = text.replace("< /dev/null", f"< /dev/null > {target}")
    else:
        return None
    return text.split("\n")


def read_host():
    return dr.read_data("host.md").decode("utf-8").split("\n")


def listed(lines):
    return [(section, first, last) for section, first, last in forms(lines) if not migrated(lines, first, last)]


def with_readiness(lines):
    if any(READINESS.fullmatch(line.strip()) for line in lines):
        return lines
    try:
        start = lines.index("## Dispatch marker")
    except ValueError:
        return None
    end = next((n for n in range(start + 1, len(lines)) if lines[n].startswith("## ")), len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    stamp = f"- Run log names: migrated ({date.today().isoformat()})"
    return [*lines[:end], "", stamp, *lines[end:]] if end == start + 1 else [*lines[:end], stamp, *lines[end:]]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    migrate = sub.add_parser("migrate")
    migrate.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        lines = read_host()
    except FileNotFoundError:
        print("run_log_names: no host config")
        return 0
    except (OSError, ValueError, UnicodeError):
        print("run_log_names: host config unreadable", file=sys.stderr)
        return 1
    if args.cmd == "check":
        for section, first, _ in listed(lines):
            print(f"{section}: line {first + 1}")
        return 0
    changed, manual = list(lines), []
    for section, first, last in reversed(listed(lines)):
        new = rewrite(lines, section, first, last)
        if new is None:
            manual.append(f"{section}: line {first + 1}")
            continue
        changed[first:last + 1] = new
        print(f"{section}: line {first + 1} becomes:")
        print("\n".join(new))
    for entry in reversed(manual):
        print(f"edit by hand: {entry}")
    if not manual:
        ready = with_readiness(changed)
        if ready is None:
            print("edit by hand: no ## Dispatch marker section for the readiness line")
        else:
            if ready != changed:
                print("readiness line added under ## Dispatch marker")
            changed = ready
    if not args.apply or changed == lines:
        return 0
    data = "\n".join(changed).encode("utf-8")
    with dr.data_folder() as folder:
        dr.atomic_write(folder, BACKUP, "\n".join(lines).encode("utf-8"))
        dr.atomic_write(folder, "host.md", data)
    print(f"written; the previous file is kept as {BACKUP} in the data root")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
