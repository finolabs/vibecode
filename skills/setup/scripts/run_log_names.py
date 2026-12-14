#!/usr/bin/env python3
"""Saved headless forms and the run-name gate's log check (docs/specs/run-names.md part D).

check                            list each form in `## Claude Code`, `## Codex`, `## Antigravity` and `## ZCode` of
                                 the canonical host config whose dispatch has no literal stdout redirect to
                                 `<log stem>.json` or `.log`, by section and line
migrate                          preview the change of each listed form's stdout redirect and print the digest of the
                                 file it read; nothing is written
migrate --apply --expect <hex>   write the previewed changes after a backup, then the readiness line when no listed
                                 form remains; refused when the file no longer has the previewed digest
"""
import argparse
from datetime import date
import fcntl
import hashlib
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import run_name_gate as gate  # the gate's own tokenizer, so both read a dispatch the same way

SECTIONS = ("Claude Code", "Codex", "Antigravity", "ZCode")
# A `<placeholder>` becomes a word of the same length, so offsets in the read text match the saved text.
PLACEHOLDER = re.compile(r"<[A-Za-z][^<>\n]*>")
STEMS = ("<log stem>.json", "<log stem>.log")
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


def command_end(text, start, statement=False):
    """The end of the command that starts at `start`: a closing backtick when a backtick opened it, else the first
    unquoted `;` (unless `statement`), or `,` or `.` that ends a sentence. None when it cannot be read."""
    opened, index = start > 0 and text[start - 1] == "`", start
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
        elif char == "'":
            end = text.find("'", index + 1)
            if end < 0:
                return None
            index = end + 1
        elif char == '"':
            index = gate.read_double(text, index + 1)[0]
        elif char == "`":
            if opened:
                return index
            index = gate.skip_nested(text, index + 1, "`")
        elif char == "$" and text[index + 1:index + 2] in ("(", "{"):
            index = gate.skip_nested(text, index + 2, ")" if text[index + 1] == "(" else "}")
        elif (char == ";" and not statement) or (char in ",." and text[index + 1:index + 2] in ("", " ", "\t", "\n")
                             and text[index - 1] != "."):
            return index
        else:
            index += 1
    return None if opened else len(text)


def dispatch(text):
    """(start, words, redirects, piped) of the form's one `delegate_env.py` command, offsets into `text`; None when
    the form cannot be read with certainty."""
    clean = PLACEHOLDER.sub(lambda match: "_" * len(match.group()), text)
    script = clean.find("delegate_env.py")
    if script < 0 or clean.count("delegate_env.py") != 1:
        return None
    ticks = [index for index, char in enumerate(clean) if char == "`"]
    if len(ticks) % 2:
        return None
    spans = list(zip(ticks[::2], ticks[1::2]))  # inline code spans; the prose around them is not shell text
    for opening, closing in spans:
        if opening < script < closing:  # a form inside backticks is the whole span
            try:
                words, redirects, piped, _ = gate.dispatch_command(clean[opening + 1:closing])
            except (gate.Uncertain, IndexError, StopIteration):
                return None
            return opening + 1, words, redirects, piped
    for start in range(script):
        if start and clean[start - 1] not in " \t\n":
            continue
        before = clean[:start].split()
        if before and (before[-1] in gate.RESERVED or before[-1][-1] in ";&|(){}"):
            continue  # a conditional, loop, group or subshell may open before the dispatch
        try:
            end = command_end(clean, start, statement=True)
            if end is None or end <= script:
                continue
            words, redirects, piped, _ = gate.dispatch_command(clean[start:end])
        except (gate.Uncertain, IndexError, StopIteration):
            # Prose may follow a `;`: read up to it, and only when nothing after it closes a compound command.
            try:
                cut = command_end(clean, start)
                if cut is None or cut <= script or clean[cut:cut + 1] != ";":
                    continue
                rest = clean[cut + 1:end if end is not None else len(clean)].split()
                if rest and (rest[0] in gate.RESERVED or any(word in ("fi", "done", "esac", "}") or ")" in word
                                                             for word in rest)):
                    continue
                words, redirects, piped, _ = gate.dispatch_command(clean[start:cut])
            except (gate.Uncertain, IndexError, StopIteration):
                continue
        return start, words, redirects, piped
    return None


def stdout(text):
    """(start, words, target) of the dispatch's effective stdout (a Word, None or Ellipsis), or None."""
    found = dispatch(text)
    if found is None:
        return None
    start, words, redirects, piped = found
    return start, words, redirects, (Ellipsis if piped else gate.stdout_target(redirects))


def written(text, start, word):
    raw = text[start + word.start:start + word.start + len(word.raw)]
    return raw[1:-1] if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"" else raw


def migrated(lines, first, last):
    text = "\n".join(lines[first:last + 1])
    found = stdout(text)
    if found is None or found[3] in (None, Ellipsis):
        return False
    start, _, _, target = found
    return written(text, start, target) in STEMS


def rewrite(lines, section, first, last):
    """The changed lines of one form, or None when it cannot be parsed with certainty (left for the user)."""
    text = "\n".join(lines[first:last + 1])
    found = stdout(text)
    if found is None or found[3] is Ellipsis:
        return None
    start, words, redirects, target = found
    json = any(word.text == "--output-format" and following.text == "json" for word, following in zip(words, words[1:]))
    new = f'"<log stem>.{"json" if section in ("Claude Code", "Antigravity", "ZCode") and json else "log"}"'
    if target is None:
        end = start + max(word.start + len(word.raw) for word in [*words, *(item[2] for item in redirects)])
        text = text[:end] + " > " + new + text[end:]
    elif "$" in target.raw:
        begin = start + target.start
        text = text[:begin] + new + text[begin + len(target.raw):]
    else:
        return None  # a literal target the user chose
    return text.split("\n")


def read_host():
    return dr.read_data("host.md")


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
    migrate.add_argument("--expect", help="the digest the preview printed")
    args = parser.parse_args(argv)
    try:
        raw = read_host()
        lines = raw.decode("utf-8").split("\n")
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
    digest = hashlib.sha256(raw).hexdigest()
    if args.apply and args.expect != digest:
        print("run_log_names: refused: the host config differs from the previewed one; run migrate again",
              file=sys.stderr)
        return 1
    if not args.apply:
        print(f"preview digest: {digest}")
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
    with dr.root_folder() as folder:
        try:  # the lock the other setup writers hold across their check, backup and replacement
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("run_log_names: refused: another setup writer is changing the data root; try again",
                  file=sys.stderr)
            return 1
        if hashlib.sha256(dr.read_file(folder, "host.md", 262144)).hexdigest() != args.expect:
            print("run_log_names: refused: the host config changed during the migration", file=sys.stderr)
            return 1
        dr.atomic_write(folder, BACKUP, raw)
        dr.atomic_write(folder, "host.md", data)
    print(f"written; the previous file is kept as {BACKUP} in the data root")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
