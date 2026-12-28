#!/usr/bin/env python3
"""Route code then security reviews. With --pr, read the pull request's review rounds through gh.

Output starts with '<family> <form> <reason>' per requested kind, followed by '<install> <model> effort=<effort>' for a
review that stays with a higher model of the author's family; a level-bound matrix assignment also names its install,
model, effort, requested level, selected level and effective pick kind. Exit 0 means routed, 1 needs a user decision (a draft
pull request, a review stop, the round cap or security-trigger same-family), 2 is unavailable or invalid input. With
--pr, a draft routes nothing (`draft: ...`), and a counted owner exception at the head (docs/specs/review-scope.md D)
takes its kind to the family it names where no independent reviewer with quota exists (reason
`owner-exception-<comment id>`), an author family included. With --pr, a due stop at the current head (`stop: ...`) or the round cap (`round cap: ...`) routes
nothing until an --owner-scope continuation names its checkpoint; --rounds only reads (docs/specs/review-rounds.md). Quota uses quota_probe's status implementation only, in process.
The coordinator starts any due quota reading before invoking this script.

build_packet builds an in-memory reviewer packet from local git objects plus
coordinator-supplied criteria, decisions and known consumers. It is not an event
or receipt and is never persisted by this script.
"""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import zlib
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import cache

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_output import LIMIT as REPORT_LIMIT, bounded_lines
import data_root as dr
import assignments as am
import quota_probe
import review_config as config
from review_limits import rework_limit, routing_host_text
import decision_matrix as dm
from run_choice import independent_review, below_floor, install_labels, model_state, quota_pool  # noqa: F401
import review_pr
import review_carry
import git_metadata as metadata

# ZCode reviews headless in `plan` mode (owner decision, 17/11/2026); Antigravity headless with the model the resolver
# names, never through the desktop transport (owner decision 09/12/2026, replacing that of 28/11/2026; decision-matrix
# spec decision 39); a family missing here never reviews or authors.
# A ZCode-authored range does not route yet: `author_families` accepts no ZCode trailer, so it fails closed.
FORMS = {"claude": "agent", "codex": "headless", "antigravity": "headless", "zcode": "headless"}
ORDER = tuple(f for f in config.FAMILIES if f in FORMS)
KINDS = ("code", "security", "docs", "ui")
SHARED_KINDS = review_pr.SHARED_KINDS
OID = re.compile(r"[0-9a-f]{40}")
MAX_OBJECT = 16 * 1024 * 1024
# Cumulative work of every object lookup in one process (the bind and independence paths walk up to 10,000 commits):
# bytes read from loose objects, pack indexes and packs, and pack indexes listed per lookup. Past it a lookup refuses.
MAX_LOOKUP_BYTES = 1024 * 1024 * 1024
MAX_INDEXES = 256
MAX_PACK_ENTRIES = 4 * MAX_INDEXES  # each pack has an .idx, a .pack and at most a few sidecar files
MAX_PARENTS = 64
spent = {"bytes": 0}
indexes_read = {}  # pack index path: its bytes, read once per process (an index's name is its content's hash)


def charge(count):
    spent["bytes"] += count
    if spent["bytes"] > MAX_LOOKUP_BYTES:
        raise ValueError("object lookup budget")


def bounded(path, cap=MAX_OBJECT):
    data = metadata.bounded(path, cap)
    charge(len(data))
    return data


git_dirs = metadata.git_dirs


def resolve_ref(git, common, ref="HEAD", depth=0):
    if depth > 5:
        raise ValueError("ref cycle")
    if OID.fullmatch(ref):
        return ref
    if ref != "HEAD" and not re.fullmatch(r"refs/[A-Za-z0-9_/.-]+", ref):
        raise ValueError("invalid ref")
    if ".." in ref or ref.endswith("/"):
        raise ValueError("invalid ref")
    for directory in (git, common):
        try:
            value = bounded(directory / ref, 4096).decode().strip()
        except FileNotFoundError:
            continue
        if value.startswith("ref: "):
            return resolve_ref(git, common, value[5:], depth + 1)
        if OID.fullmatch(value):
            return value
        raise ValueError("invalid ref")
    try:
        for line in bounded(common / "packed-refs").decode().split("\n"):
            if line[40:] == " " + ref and OID.fullmatch(line[:40]):
                return line[:40]
    except FileNotFoundError:
        pass
    raise ValueError("unknown ref")


def inflate(data):
    unpacker = zlib.decompressobj()
    result = unpacker.decompress(data, MAX_OBJECT + 1)
    charge(len(result))
    if len(result) > MAX_OBJECT or not unpacker.eof:
        raise ValueError("oversized or incomplete object")
    return result


def delta(base, patch):
    cursor = 0
    def variable():
        nonlocal cursor
        value = shift = 0
        while True:
            byte = patch[cursor]
            cursor += 1
            value |= (byte & 127) << shift
            if not byte & 128:
                return value
            shift += 7
            if shift > 35:
                raise ValueError("delta size")
    if variable() != len(base):
        raise ValueError("delta base")
    size = variable()
    if size > MAX_OBJECT:
        raise ValueError("delta size")
    result = bytearray()
    while cursor < len(patch):
        opcode = patch[cursor]
        cursor += 1
        if opcode & 128:
            offset = length = 0
            for bit in range(4):
                if opcode & (1 << bit):
                    offset |= patch[cursor] << (8 * bit)
                    cursor += 1
            for bit in range(3):
                if opcode & (1 << (bit + 4)):
                    length |= patch[cursor] << (8 * bit)
                    cursor += 1
            length = length or 65536
            if offset + length > len(base):
                raise ValueError("delta copy")
            result.extend(base[offset:offset + length])
        elif opcode:
            result.extend(patch[cursor:cursor + opcode])
            cursor += opcode
        else:
            raise ValueError("delta opcode")
        if len(result) > size:
            raise ValueError("delta overflow")
    if len(result) != size:
        raise ValueError("delta size")
    charge(len(result))  # reconstruction work counts toward the lookup budget too
    return bytes(result)


def packed_object(common, pack, offset, depth):
    if depth > 50:
        raise ValueError("delta depth")
    with metadata.opened(pack) as fd, os.fdopen(os.dup(fd), "rb") as stream:
        stream.seek(offset)
        byte = stream.read(1)[0]
        kind, size, shift = (byte >> 4) & 7, byte & 15, 4
        while byte & 128:
            byte = stream.read(1)[0]
            size |= (byte & 127) << shift
            shift += 7
            if shift > 35:
                raise ValueError("pack size")
        base_offset = base_oid = None
        if kind == 6:
            byte = stream.read(1)[0]
            distance, length = byte & 127, 1
            while byte & 128:
                # Git encodes at most a 64-bit offset: ten bytes.
                length += 1
                if length > 10:
                    raise ValueError("pack offset header")
                byte = stream.read(1)[0]
                distance = ((distance + 1) << 7) | (byte & 127)
            base_offset = offset - distance
            if base_offset < 12 or base_offset >= offset:
                raise ValueError("pack offset")
        elif kind == 7:
            base_oid = stream.read(20).hex()
        # Inflate in chunks, so a small object reads a little of the pack, not the object cap.
        unpacker, data, read = zlib.decompressobj(), bytearray(), 0
        while not unpacker.eof:
            chunk = stream.read(65536)
            if not chunk:
                raise ValueError("incomplete object")
            charge(len(chunk))
            read += len(chunk)
            out = unpacker.decompress(chunk, MAX_OBJECT + 1 - len(data))
            charge(len(out))
            data += out
            if len(data) > MAX_OBJECT or unpacker.unconsumed_tail or read > MAX_OBJECT + 65536:
                raise ValueError("oversized object")
        data = bytes(data)
    if len(data) != size:
        raise ValueError("pack size")
    if kind in {6, 7}:
        base_kind, base = (packed_object(common, pack, base_offset, depth + 1) if kind == 6
                           else git_object(common, base_oid, depth + 1))
        return base_kind, delta(base, data)
    if kind not in {1, 2, 3, 4}:
        raise ValueError("pack kind")
    return {1: "commit", 2: "tree", 3: "blob", 4: "tag"}[kind], data


def git_object(common, oid, depth=0):
    if not OID.fullmatch(oid):
        raise ValueError("invalid object")
    try:
        raw = inflate(bounded(common / "objects" / oid[:2] / oid[2:]))
        header, data = raw.split(b"\0", 1)
        kind, size = header.decode().split(" ")
        if int(size) != len(data) or hashlib.sha1(raw).hexdigest() != oid:
            raise ValueError("invalid object")
        return kind, data
    except FileNotFoundError:
        pass
    target = bytes.fromhex(oid)
    try:
        with metadata.opened(common / "objects/pack", directory=True) as fd:
            indexes, entries = [], 0
            with os.scandir(fd) as listing:
                for entry in listing:
                    # Bounded while listing: never more than MAX_PACK_ENTRIES names are read.
                    entries += 1
                    if entries > MAX_PACK_ENTRIES:
                        raise ValueError("too many pack entries")
                    if entry.name.endswith(".idx"):
                        indexes.append(entry.name)
            indexes.sort()
    except FileNotFoundError:
        indexes = []
    if len(indexes) > MAX_INDEXES:
        raise ValueError("too many pack indexes")
    charge(len(indexes) * 64)
    for name in indexes:
        index = common / "objects/pack" / name
        raw = indexes_read.get(index)
        if raw is None:
            raw = indexes_read[index] = bounded(index, 64 * 1024 * 1024)
        if raw[:8] != b"\xfftOc\0\0\0\2" or len(raw) < 1032:
            raise ValueError("unsupported pack index")
        count = struct.unpack_from(">I", raw, 1028)[0]
        if 1032 + count * 28 + 40 > len(raw):
            raise ValueError("invalid pack index")
        lo, hi = 0, count
        while lo < hi:
            mid = (lo + hi) // 2
            candidate = raw[1032 + mid * 20:1052 + mid * 20]
            if candidate < target:
                lo = mid + 1
            else:
                hi = mid
        if lo == count or raw[1032 + lo * 20:1052 + lo * 20] != target:
            continue
        offset = struct.unpack_from(">I", raw, 1032 + count * 24 + lo * 4)[0]
        if offset & 0x80000000:
            offset = struct.unpack_from(">Q", raw, 1032 + count * 28 + (offset & 0x7fffffff) * 8)[0]
        kind, data = packed_object(common, index.with_suffix(".pack"), offset, depth)
        header = f"{kind} {len(data)}\0".encode()
        if hashlib.sha1(header + data).hexdigest() != oid:
            raise ValueError("invalid packed object")
        return kind, data
    raise ValueError("missing object")


def unique_keys(pairs):
    """`object_pairs_hook` refusing a repeated key: an ambiguous ledger line is corrupt, never read either way."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def read_ledger():
    """The local ledger's text, read once, so every check of one decision sees the same snapshot."""
    try:
        return dr.read_data("ledger.jsonl", MAX_OBJECT).decode()
    except FileNotFoundError:
        return ""


def ledger_records(ledger_text=None):
    """The local ledger's JSON objects, in file order. A line that does not parse, repeats a key or is not an object
    makes the ledger corrupt: authorship and posting evidence are then uncertain, so this raises."""
    if ledger_text is None:
        ledger_text = read_ledger()
    records = []
    # `ledger.py` writes one JSON object per "\n" line with ensure_ascii=False, so a label may hold U+2028 or other
    # characters `splitlines` would also break on: split on "\n" only (round 16 of PR 418).
    for line in ledger_text.split("\n"):
        if not line.strip():
            continue
        record = json.loads(line, object_pairs_hook=unique_keys)
        if not isinstance(record, dict):
            raise ValueError("corrupt ledger")
        records.append(record)
    return records


# The ledger's agent names (`ledger.py` AGENTS) and the family each counts for.
AGENT_FAMILY = {"claude": "claude", "claude-session": "claude", "subagent": "claude", "codex": "codex",
                "antigravity": "antigravity", "zcode": "zcode"}


def ledger_family(agent):
    family = AGENT_FAMILY.get(agent) if isinstance(agent, str) else None
    return family if family in ORDER else None


def ledger_index(records):
    """`records`, unchanged, once every start carries a usable id; a malformed start id is corrupt. A start id that
    repeats is not corrupt here (one old repeated id must not block every pull request): `ledger_pairs` pairs no finish
    of it, so that dispatch binds no head and backs no review, while its records stay as doubtful evidence."""
    for record in records:
        ident = record.get("id")
        if record.get("event") == "start" and (not isinstance(ident, str) or not ident):
            raise ValueError("corrupt ledger")
    return records


def ledger_pairs(records):
    """{position of a finish: its start record} for every finish that is the only finish of a dispatch with one start
    and comes after that start in file order, as `ledger.py` writes them; a finish without an entry (its start
    repeats, is missing or comes later, or the dispatch has two finishes) is doubtful evidence."""
    starts, counts, opened, pairs = {}, {}, {}, {}
    for position, record in enumerate(records):
        ident = record.get("id")
        if not isinstance(ident, str) or not ident:
            continue
        if record.get("event") == "start":
            starts[ident] = (position, record)
            opened[ident] = opened.get(ident, 0) + 1
        elif record.get("event") == "finish":
            counts[ident] = counts.get(ident, 0) + 1
    for position, record in enumerate(records):
        ident = record.get("id")
        if record.get("event") != "finish" or not isinstance(ident, str) or not ident:
            continue
        found = starts.get(ident)
        if (found and opened[ident] == 1 and found[0] < position and counts[ident] == 1
                and well_formed(found[1], record)):
            pairs[position] = found[1]
    return pairs


# The finish outcomes `ledger.py` writes (its OUTCOMES).
OUTCOMES = {"accepted", "rejected", "timeout", "stalled", "error", "blocked", "needs-permission", "quota",
            "cancelled", "deferred"}


def well_formed(start, finish):
    """Whether a start and its finish carry the fields `ledger.py` always writes: ISO times with an offset, the finish
    no earlier than the start, a kind and a known outcome."""
    if not (aware_time(start.get("ts")) and aware_time(finish.get("ts"))):
        return False
    if datetime.fromisoformat(finish["ts"]) < datetime.fromisoformat(start["ts"]):
        return False
    return isinstance(start.get("kind"), str) and finish.get("outcome") in OUTCOMES


def aware_time(value):
    """Whether `value` is an ISO 8601 time with a UTC offset, as `ledger.py` writes `ts`."""
    try:
        return isinstance(value, str) and datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def bound_heads(records):
    """({head: {family}}, {heads whose binding record is malformed}) from the ledger (routing-resolver.md 7-8).

    A head is bound by a `bind` line (an ISO `ts` with its offset, `head`, a known `agent`) or by the `finish` of an
    `implement` dispatch whose start comes before it and names the same agent, when it is that dispatch's only finish.
    Any other record carrying a head is doubtful: a range that holds a doubtful head refuses, because its authorship
    cannot be told."""
    bound, doubtful = bindings(records)
    return {oid: {family for family, _ in found} for oid, found in bound.items()}, doubtful


# docs/specs/decision-matrix.md part E9: the bounded id type of every evidence surface, and a gateway id's opaque key.
EVIDENCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}")
HOST_SUBAGENT = "host-subagent"


def host_subagent(start):
    return start.get("agent") == "subagent" and start.get("kind") == "review"


def dispatch_family(start):
    if host_subagent(start):
        family = start.get("coordinator", "claude")
        return family if family in ORDER else None
    return ledger_family(start.get("agent"))


# An implementation dispatch whose evidence model is unknown: an author model not recorded that no other binding of
# the head completes (part E8; security review B1 of PR 529). A `bind` line without a model stays None, which a later
# `bind-head --model` of the same head completes.
UNRECORDED = "unknown"


def start_install(start):
    """(install, quota family) of a start whose agent, install and recorded quota family agree as one identity, else
    (None, None): an inconsistent start establishes no family (security review B2 of PR 529)."""
    family = dispatch_family(start)
    install = start.get("install")
    if install is None:
        install = family
    if family is None or not isinstance(install, str) or not install.startswith(family):
        return None, None
    if start.get("quota") is not None and start.get("quota") != family:
        return None, None
    return install, family


def derive_evidence(start, actual):
    """(evidence family, evidence model) of a dispatch as `ledger.py finish` stores them (part E8), from the trusted
    start and the observed model `actual` (None when the run reported none); None when they prove nothing. An observed
    model is the evidence: its catalog family (`decision_matrix.catalog_family`), or `unknown` for a gateway, an
    opaque key or an id the install's catalog does not list, since a grammar match alone is no evidence (security
    review B2 of PR 529). Without one the model is `unknown`, and the family is the transport's own only on a program
    the catalog marks single-family (a non-gateway Claude or Codex program, never a host subagent), else `unknown`. A
    start whose agent, install and quota family do not agree (`start_install`), or an observed id outside the E9
    grammar, gives None."""
    install, quota = start_install(start)
    if quota not in dm.FAM:
        return None
    gateway = start.get("gateway") is True
    if actual is not None:
        if not isinstance(actual, str) or not EVIDENCE_ID.fullmatch(actual) or (
                gateway and not re.fullmatch(rf"gw-{re.escape(install)}-[0-9a-f]{{12}}", actual)):
            return None
        family = "unknown" if gateway else dm.catalog_family(quota, actual)
        if host_subagent(start) and family != quota:
            family = "unknown"
        return family, actual
    single = not gateway and start.get("agent") != "subagent" and dm.FAM.get(quota, {}).get("single_family") is True
    return (quota if single else "unknown"), "unknown"


def dispatch_evidence(start, finish):
    """(evidence family, evidence model or None) of one dispatch (docs/specs/decision-matrix.md part E8), derived at
    read time by `derive_evidence` from the trusted start and the model the finish observed (`actual_model`), never
    from the requested model and never from the stored evidence fields alone. A derivation that proves nothing, a
    finish whose stored evidence fields disagree with it, or an evidence family outside the catalog gives
    (`unknown`, None). It is the one reviewer-evidence function: `posted_reviews` (the merge gate and the round
    baseline) and `binding_entries` (author evidence) read it."""
    derived = derive_evidence(start, finish.get("actual_model"))
    if derived is None:
        return "unknown", None
    stored = (finish.get("evidence_family"), finish.get("evidence_model"))
    if stored != (None, None) and stored != derived:
        return "unknown", None
    family, model = derived
    if family not in dm.FAM:
        return "unknown", None
    return family, None if model == "unknown" else model


def binding_entries(record, start):
    """[(family, model or None)] one valid binding counts for (part E8): its quota family and, when known and
    different, the evidence family of its dispatch. A `bind` line's own model is the session's statement; an
    implementation finish counts its evidence model only (`dispatch_evidence`), never the model its start requested.
    A `bind` line with no model gives None (an author model not recorded, which a later bind of the head may complete);
    an implementation finish with no evidence model, or whose evidence family is `unknown`, gives `UNRECORDED`, which
    nothing completes (part E8)."""
    if record.get("event") == "bind":
        # The session's own statement (`bind-head --model`) stays its family's author model as given, so an alias or
        # an id no ladder ranks keeps that family's evidence incomplete; a model of another family adds that family.
        quota = ledger_family(record.get("agent"))
        model = record.get("model") if isinstance(record.get("model"), str) and record.get("model") else None
        family = dm.model_family(quota, model) if model else quota
        return [(quota, model)] + ([(family, model)] if family in ORDER and family != quota else [])
    else:
        quota = ledger_family(start.get("agent"))
        family, model = dispatch_evidence(start, record)
        model = model or UNRECORDED
    if family not in ORDER:
        return [(quota, UNRECORDED)]
    entries = [(quota, model if quota == family else None)]
    if family != quota:
        entries.append((family, model))
    return entries


def bindings(records):
    """`bound_heads` with the model each binding recorded: ({head: {(family, model or None)}}, doubtful heads). Each
    valid binding counts for its quota family and its dispatch's evidence family (`binding_entries`, part E8)."""
    records = ledger_index(records)
    pairs = ledger_pairs(records)
    bound, doubtful = {}, set()
    for position, record in enumerate(records):
        oid = record.get("head")
        if oid is None or record.get("event") == "keep":
            continue  # a keep line names a route, not a family (docs/specs/route-evidence.md part C)
        if not isinstance(oid, str) or not OID.fullmatch(oid):
            raise ValueError("corrupt ledger")
        event, family = record.get("event"), ledger_family(record.get("agent"))
        start = pairs.get(position) if event == "finish" else None
        valid = (event == "bind" and aware_time(record.get("ts")) and family is not None) or (
            event == "finish" and start is not None and start.get("kind") == "implement"
            and start.get("agent") == record.get("agent") and family is not None)
        if valid:
            bound.setdefault(oid, set()).update(binding_entries(record, start))
        else:
            doubtful.add(oid)
    return bound, doubtful


TRAILER = re.compile(r"Co-Authored-By: (Codex|Claude(?: [A-Za-z0-9.-]+)*|Antigravity)(?: \([A-Za-z0-9. -]{1,40}\))? <[^<>\s]+>", re.I)
# Any line that looks like a co-author trailer, whatever its spelling: each in the trailer block must be a TRAILER of
# a bound family.
COAUTHOR = re.compile(r"\s*co[-_ ]?authored[-_ ]?by\s*:", re.I)
# A line of a trailer block: `Token: value` (any separator spacing) or a continuation line.
TRAILER_LINE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*\s*:|[ \t]+\S")


def trailer_block(message):
    """The lines of a commit message's trailer block, as git reads it: the last paragraph after the subject, when
    every line is a trailer or a continuation; [] when there is none. A co-author line elsewhere is prose and never
    counts. A last paragraph that mixes a co-author line with other text is ambiguous and raises."""
    paragraphs = [part for part in re.split(r"\n[ \t]*\n", message.strip("\n")) if part.strip()]
    if len(paragraphs) < 2:
        return []
    lines = paragraphs[-1].split("\n")
    if all(TRAILER_LINE.match(line) for line in lines):
        # A continuation line is part of the trailer before it, so the whole value is validated.
        trailers = []
        for line in lines:
            if line[:1] in (" ", "\t") and trailers:
                trailers[-1] += "\n" + line
            else:
                trailers.append(line)
        return trailers
    if any(COAUTHOR.match(line) for line in lines):
        raise ValueError("unverified or conflicting trailers")
    return []


def commit_parents(commit):
    """A commit's parents, read from a header block in git's order: one `tree` line first, then every `parent` line,
    then `author` and `committer`, then a blank line before the message. At most MAX_PARENTS, each listed once and well
    formed; a misplaced or extra `tree` or `parent` line, a missing tree, author or committer, or no message separator
    refuses, so a malformed commit never passes as a merge (round 18 of PR 418)."""
    if b"\n\n" not in commit:
        raise ValueError("malformed commit parents")
    lines = commit.split(b"\n\n", 1)[0].split(b"\n")
    if not re.fullmatch(rb"tree [0-9a-f]{40}", lines[0]):
        raise ValueError("malformed commit parents")
    parents, position = [], 1
    while position < len(lines) and lines[position].startswith(b"parent"):
        line = lines[position]
        # Checked as each line is read, so the cap holds before any list grows past it.
        if not re.fullmatch(rb"parent [0-9a-f]{40}", line) or len(parents) >= MAX_PARENTS:
            raise ValueError("malformed commit parents")
        parent = line[7:].decode("ascii")
        if parent in parents:
            raise ValueError("malformed commit parents")
        parents.append(parent)
        position += 1
    rest = lines[position:]
    # Identity lines as git writes them: `<name> <<email>> <seconds> <+|-hhmm>`. Later headers (optional ones such as
    # gpgsig, mergetag or encoding, and continuation lines) are free, except another `tree` or `parent` header or a
    # NUL byte, which git never writes in a header (round 20 of PR 418).
    person = rb" [^<>\n\x00]+ <[^<>\n\x00]*> [0-9]{1,19} [+-][0-9]{4}"
    if (len(rest) < 2 or not re.fullmatch(rb"author" + person, rest[0])
            or not re.fullmatch(rb"committer" + person, rest[1])
            or any(line.split(b" ", 1)[0] in (b"tree", b"parent") or b"\x00" in line for line in rest)):
        raise ValueError("malformed commit parents")
    return parents


def commit_trailer_ranks(commit):
    """The families and highest ranks named by a commit's co-author trailers."""
    body = commit.split(b"\n\n", 1)[1].decode("utf-8", "replace").replace("\r\n", "\n").rstrip()
    ranks = {}
    for line in trailer_block(body):
        if not COAUTHOR.match(line):
            continue
        match = TRAILER.fullmatch(line)
        if not match:
            raise ValueError("unverified or conflicting trailers")
        family = match[1].split()[0].lower()
        ranks[family] = max(ranks.get(family, 0), named_rank(family, line.split("<", 1)[0]))
    return ranks


@cache
def _commit_evidence(common, oid):
    """Parsed evidence shared by author walks in this process and Git common folder."""
    kind, commit = git_object(common, oid)
    if kind != "commit":
        raise ValueError("not a commit")
    parents = tuple(commit_parents(commit))
    try:
        trailers = commit_trailer_ranks(commit)
    except ValueError:
        trailers = None  # refuse only if the range counts this commit
    return parents, trailers


def author_families(checkout, ledger_text=None, *, base=None, head="HEAD"):
    """Every verified family that wrote base..head, in `ORDER` (`author_evidence`)."""
    return author_evidence(checkout, ledger_text, base=base, head=head)[0]


class UnboundHead(ValueError):
    def __init__(self, head):
        super().__init__("unverified ledger author")
        self.head = head


def author_evidence(checkout, ledger_text=None, *, base=None, head="HEAD", carried=None):
    """(families, ranks): every verified family that wrote base..head (docs/specs/routing-resolver.md decision 8), in
`ORDER`, and {family: (highest model rank known, complete)} (docs/specs/higher-model-reviews.md). `complete` means every
binding of that family in the range names a ranked model. An alias or a trailer can only raise the rank.

A family counts only when the local ledger binds it to a counted commit inside the range: an implementation finish
with `--head` or a `ledger.py bind-head` line. A malformed binding of any commit in the range refuses. Every counted
commit except a merge commit needs at least one `Co-Authored-By` trailer in its
trailer block (`trailer_block`); every co-author line of that block, merges included, must be a recognized trailer of a
bound family. Trailers are corroboration only: repository authors cannot choose their family.

By default run `review_carry.carried_heads` without needing a verdict. A caller can pass that walk as `carried`, or
an empty sequence to disable the exemption. The walk starts at the head, then names each earlier head behind a
base merge that changes nothing of the pull request. Those merges (every entry but the last) count toward no
family, neither by binding nor by trailer, and the last head of the walk (the newest commit that is not such a merge)
must be bound in their place; a binding on one of those merges never stands in for it (owner decision, 09/12/2026;
docs/specs/review-carry.md). A walk that does not start at the head is ignored.
"""
    git, common = git_dirs(checkout)
    head = resolve_ref(git, common, head)
    bound, doubtful = bindings(ledger_records(ledger_text))
    if base is None:
        raise ValueError("review base required")
    base = resolve_ref(git, common, base)

    def ancestry(start):
        seen, pending = set(), [start]
        while pending:
            oid = pending.pop()
            if oid in seen:
                continue
            if len(seen) >= 10000:
                raise ValueError("oversized commit range")
            seen.add(oid)
            parents, _ = _commit_evidence(common, oid)
            pending.extend(p for p in parents if p not in seen)
            if len(pending) > 10000:
                raise ValueError("oversized commit range")
        return seen

    excluded = ancestry(base)
    reviewed = ancestry(head) - excluded
    if carried is None and len(_commit_evidence(common, head)[0]) == 2:
        import review_carry
        carried, _ = review_carry.carried_heads(checkout, head, base, review_pr.carry_path_is_docs)
    chain = list(carried or ())
    if not chain or chain[0] != head:
        chain = [head]
    if not reviewed:
        raise ValueError("empty review range")
    if reviewed & doubtful or chain[-1] in doubtful:
        raise ValueError("unverified ledger author")
    if chain[-1] not in bound:
        raise UnboundHead(chain[-1])
    counted = reviewed.difference(chain[:-1])
    families = {family for oid in counted for family, _ in bound.get(oid, ())}
    if not families:
        raise ValueError("unverified ledger author")
    ranks = {family: (0, True) for family in families}
    for oid in counted:
        for family in {family for family, _ in bound.get(oid, ())}:
            # A head bound again with its model completes an earlier binding that had none.
            named = [model for other, model in bound[oid] if other == family and model is not None]
            top, complete = ranks[family]
            ranks[family] = (max([top, *(named_rank(family, model) for model in named)]),
                             complete and bool(named) and all(model_rank(family, model) for model in named))
    for oid in counted:
        # A merge commit (two or more parents, such as syncing the base branch into the pull request) needs no
        # trailer; one it carries must still lie inside the bound set (routing-resolver.md decision 8).
        parents, found = _commit_evidence(common, oid)
        merge = len(parents) >= 2
        if found is None or (not found and not merge) or not found.keys() <= families:
            raise ValueError("unverified or conflicting trailers")
        for family, rank in found.items():
            top, complete = ranks[family]
            ranks[family] = (max(top, rank), complete)
    return tuple(f for f in ORDER if f in families), ranks


def author_family(checkout, ledger_text=None, *, base=None, head="HEAD"):
    """The one verified family that wrote base..head; a range several families wrote refuses here."""
    families = author_families(checkout, ledger_text, base=base, head=head)
    if len(families) != 1:
        raise ValueError("several author families")
    return families[0]


def posted_reviews(head, ledger_text=None):
    """{(comment id, evidence family): (evidence model, dispatch id)} of the posted reviews at `head`: each review
    comment a posted, accepted review dispatch recorded (`ledger.py finish --review-url`, stored as
    `review_comments`), the evidence `merge_check.py` and the round baseline tie each counted marker to
    (routing-resolver.md decision 9). Family and model are the dispatch's evidence (`dispatch_evidence`, part E8),
    never the launch agent or the requested model, so a review whose evidence family is `unknown` matches no
    `Reviewer: <family>` marker. A comment two dispatches claim is corrupt and raises; a finish with no recorded
    comment backs no marker."""
    records = ledger_records(ledger_text)
    records = ledger_index(records)
    pairs, reviews = ledger_pairs(records), {}
    # Every finish at any head that records a comment claims it, paired or not, so a comment another dispatch also
    # claims (at this head or an older one) backs no marker: the check below refuses it as corrupt.
    claims = {}
    for position, record in enumerate(records):
        comments = record.get("review_comments") if record.get("event") == "finish" else None
        if isinstance(comments, list):
            for comment in comments:
                if type(comment) is int:
                    claims.setdefault(comment, set()).add(position)
    for position, record in enumerate(records):
        if record.get("event") != "finish" or record.get("reviewed_head") != head:
            continue
        start = pairs.get(position)
        family = dispatch_family(start) if start else None
        if start is None or start.get("kind") != "review" or family is None:
            raise ValueError("corrupt ledger")
        # An explicitly unverified finish (`--accept-unverified`) is accepted anyway, never review credit.
        if (record.get("outcome") != "accepted" or record.get("review_posted") is not True
                or record.get("accept_unverified") is True):
            continue
        comments = record.get("review_comments", [])
        # `ledger.py` writes at most eight distinct comment numbers (its `--review-url` limit).
        if (not isinstance(comments, list) or len(comments) > 8 or len(set(map(repr, comments))) != len(comments)
                or any(type(c) is not int or c < 1 for c in comments)):
            raise ValueError("corrupt ledger")
        if not isinstance(start.get("model"), str):
            raise ValueError("corrupt ledger")  # `ledger.py start` always writes the model, possibly empty
        evidence, model = dispatch_evidence(start, record)
        for comment in comments:
            if claims.get(comment, set()) != {position}:
                raise ValueError("corrupt ledger")
            reviews[(comment, evidence)] = (model, record["id"])
    return reviews


def dispatch_is_host_subagent(dispatch, ledger_text=None):
    """Whether the dispatch was started as a review by an in-session subagent."""
    return any(record.get("id") == dispatch and record.get("event") == "start" and host_subagent(record)
               for record in ledger_records(ledger_text))


def dispatch_exception(dispatch, ledger_text=None):
    """The owner exception comment id a review dispatch's start recorded (`ledger.py start --exception`), or None."""
    for record in ledger_records(ledger_text):
        if record.get("event") == "start" and record.get("id") == dispatch:
            value = record.get("exception")
            return value if type(value) is int and value > 0 else None
    return None


def dispatch_kinds(dispatch, ledger_text=None):
    """The review kinds a review dispatch was routed for (`review_pr.routed_kinds` of its start record): None for a
    dispatch that recorded none, an empty set when its start is missing or malformed (docs/specs/review-scope.md I6)."""
    for record in ledger_records(ledger_text):
        if record.get("event") == "start" and record.get("id") == dispatch:
            return review_pr.routed_kinds(record)
    return frozenset()


def posted_reviewers(head, ledger_text=None):
    """Families with a posted, accepted review dispatch at `head`: the posting record `merge_check.py --independent`
    pairs with a marker's `Reviewer: <family>` line (routing-resolver.md decision 9).

    It counts a `finish` with `outcome: accepted`, `reviewed_head` == head and `review_posted: true` (recorded by
    `--review-url`) whose start is a `review` dispatch of a known agent. A finish at that head that does not pair with
    one earlier review start, or that repeats its dispatch's finish, is corrupt and raises; one without the posting
    flag counts for no family."""
    records = ledger_records(ledger_text)
    records = ledger_index(records)
    pairs, families = ledger_pairs(records), set()
    for position, record in enumerate(records):
        if record.get("event") != "finish" or record.get("reviewed_head") != head:
            continue
        start = pairs.get(position)
        family = dispatch_family(start) if start else None
        if start is None or start.get("kind") != "review" or family is None:
            raise ValueError("corrupt ledger")
        if (record.get("outcome") == "accepted" and record.get("review_posted") is True
                and record.get("accept_unverified") is not True):
            families.add(family)
    return families


def blocked_families(lines, current=None, configured=None):
    """Families out of quota as a whole; a stale or missing reading gives no proof of depletion."""
    configured = configured or {}
    return {f for f in ORDER if model_state(lines, f, None, current, configured=configured.get(f)) == "out"}


def model_blocked(lines, family, model, current=None):
    """Whether `model` of `family` is out of quota. Only Antigravity has a reading per model pool (`assignments.pool`);
    its `app`, unset or default model is out only when every pool is."""
    return model_state(lines, family, model, current) == "out"


def model_rank(family, model):
    """The rank of a full model id inside its family, or None: the catalog's ladder (`decision_matrix.model_rank`;
    owner decision, 03/12/2026, docs/specs/higher-model-reviews.md)."""
    return dm.model_rank(family, model)


def named_rank(family, text):
    """The highest rank of a model line that free text names (an alias, a trailer), or 0, on the catalog's ladder. It
    can raise what is known about an author and never proves a reviewer."""
    ladder = dm.FAM.get(family, {}).get("ranks") or {}
    return max((ladder.get(word, 0) for word in re.findall(r"[a-z]+", text.lower())), default=0)


def higher_model(family, model, ranks=None):
    """Whether a review by `model` counts although its own family wrote the change (`decision_matrix.higher_model`):
    it ranks above every model of the family that `author_evidence` found, and that evidence is complete. Claude Fable
    and Mythos count without complete evidence too, unless Fable or Mythos is known to have written part of it."""
    return dm.higher_model(family, model, ranks)


def source_of(text, source=None):
    """The resolver's source state (part E7) for this host text: the one given (`decision_matrix.load_source`), else
    the host text alone, so a caller holding only a synthetic text reads no matrix file."""
    return source or dm.source_state(text, None)


def candidates(text, source, kind, level=None):
    """A confirmed matrix's configured candidates of `review.<kind>` (`code`, `security`, ...) at `level`, or at every
    level without one (`decision_matrix.py configured`): the entries, each with its install, model, effort, `quota`,
    `family` and `pin` (part E8)."""
    ctx = dm.Context(text, source.data, source.state)
    found = []
    for at in [level] if level else dm.all_levels(f"review.{kind}"):
        found += dm.configured_entries(ctx, source, f"review.{kind}", at)[0]
    return found


def role_family(text, source, kind, level=None):
    """The family holding a review kind's role: in a confirmed matrix the install family of the row's first candidate
    at `level` (a review role holder reviews at every level, decision B14), else the legacy role holder's family."""
    if source.state != "matrix":
        return config.read_roles(text, source).get(kind + " review")
    found = candidates(text, source, kind, level or 1)
    return found[0].quota if found else None


class Seat:
    """One install a confirmed matrix's review row runs on, in the shape review routing reads (`decision_matrix`
    `legacy_runs` gives the legacy reader's): `pinned` is an explicit candidate, `first` the first explicit candidate
    of its model family in the row (decision B21)."""

    def __init__(self, entry, first):
        self.agent, self.family, self.model, self.effort = entry.install, entry.quota, entry.model, entry.effort
        self.evidence = entry.family  # the model family a review by it counts for (part E8)
        self.pinned, self.first = entry.pin == "explicit", first
        self.listed = entry.model if self.pinned else None
        self.drop = None


def matrix_runs(text, source, lines, kind, level, dispatcher=None, open_runs=dict, authors=None, configured=None):
    """The installs a review of `kind` at `level` would run on in a confirmed matrix or the default rows (states
    `matrix` and `none`): the resolver's one answer for `review.<kind>` (`decision_matrix.answer`, what `resolve`
    prints) for `dispatcher`, each a `Seat`. With `authors` the resolver applies the author rule of part E8 while it
    selects among each family's runnable entries (so an entry of an author's model family never hides a later entry of
    the same install or family), as the picker `ledger.py start` checks does; without them the seats are what each
    family would run after the quota and reach filters, which the role-pin test reads (decision B21)."""
    ctx = dm.Context(text, source.data, source.state, dispatcher, lines, open_runs,
                     authors={family: None for family in authors} if authors else None, configured=configured)
    entries, _ = dm.answer(ctx, source, f"review.{kind}", level)
    firsts = {}
    for _, cands, _ in dm.configured_phases(ctx, f"review.{kind}", level, None, False):
        for cand in cands:
            if cand.drop is None and cand.pin == "explicit":
                for member in cand.members:
                    entry = dm.entry_of(cand, member, "run", None, data=ctx.data)
                    firsts.setdefault(entry.family, entry.tuple())
    return [Seat(entry, entry.family == entry.quota and firsts.get(entry.family) == entry.tuple()) for entry in entries]


review_states = dm.review_states


def effective_kind(text, lines, kind, authors, level=None, current=None, configured=None, source=None,
                   dispatcher=None, open_runs=dict, recorded_drops=None):
    """The kind whose route a review of `kind` takes (routing-resolver.md decision 6): a ui or docs review goes to its
    role's owner when that family is present, none of `authors` and eligible for that kind, else it is
    routed as a code review. Routing and the merge check's fallback evidence both read this; `route` passes its
    `dispatcher`, so the owner's seat is the one the dispatching coordinator can reach (code review B1 of PR 529)."""
    if kind not in ("ui", "docs"):
        return kind
    source = source_of(text, source)
    owner = role_family(text, source, kind, level)
    if owner is None or owner in authors or owner not in config.review_families(text, source):
        return "code"
    if review_states(text, lines, kind + "-review", level, current, configured, source, recorded_drops).get(owner) == "out":
        return "code"
    if source.state == "matrix" and level is not None:
        # The owner reviews only through a runnable seat of its row whose model family is neither an author's nor
        # unknown (part E8).
        run = family_run(matrix_runs(text, source, lines, kind, level, dispatcher, open_runs, authors), owner)
        if run is None or run.drop is not None or run.evidence in set(authors) | {"unknown"}:
            return "code"
    return kind


def review_pools(text, family, kind, level=None, source=None):
    """The quota pools a review of `kind` by `family` at `level` could spend, one per model the resolver's review row
    may run there (in the legacy reader the line's rule, else `then`, else the matrix cell); [None] for a family judged
    as a whole (every family but Antigravity, and Antigravity's `app`, unset or default model). The merge check's live
    evidence reads these."""
    source = source_of(text, source)
    if family != "antigravity":
        return [None]
    if source.state == "matrix":
        pools = [quota_pool(family, entry.model) for entry in candidates(text, source, kind, level)
                 if entry.quota == family]
        return list(dict.fromkeys(pools)) or [None]
    matrix = am.parse(text)
    entries = matrix.agents if config.usable(matrix) else {}
    if "antigravity" not in entries:
        return [None]
    return [quota_pool(family, option.model)
            for option in dm.legacy_options(family, entries["antigravity"], kind + "-review", level)]


def review_blocked(text, lines, kind, level=None, current=None):
    """Families out of quota for one review kind (`code-review` or `security-review`)."""
    return {f for f, state in review_states(text, lines, kind, level, current).items() if state == "out"}


class NoFallbackFamily(ValueError):
    """No one author family can take every review that stays with the authors."""


class UnreadReviewQuota(NoFallbackFamily):
    """The review is unavailable while candidates lack fresh quota readings."""


def family_run(found, family):
    """The first runnable install the picker lists for the family."""
    return next((run for run in found if run.family == family and run.drop is None), None)


def one_run(code, security):
    """Whether one run can be both reviews: the same install and the same model. Two pins are one run only when they are
    the same pin, whatever effort the level leaves them; its effort may come from the table. When neither model comes from a pin, the table's
    security model runs both (owner decision, 04/12/2026)."""
    if code is None or security is None:
        return code is security
    if code.agent != security.agent:
        return False
    if code.pinned and security.pinned:
        return code.listed == security.listed
    return code.model == security.model or not (code.pinned or security.pinned)


class UnassignedReview(ValueError):
    """The effective review role has no approved assignment."""


COUNT_WORDS = {2: "two", 3: "three"}
# Which kind's run carries a shared dispatch: security first, as when only code and security combined.
LEAD_ORDER = ("security", "code", "docs")


def lead_kind(kinds):
    """The kind whose route a dispatch carrying `kinds` runs and is recorded against (`ledger.py start`)."""
    return next(kind for kind in LEAD_ORDER + tuple(kinds) if kind in kinds)


def host_subagent_run(ctx, kind, level):
    """A catalogued host model on the family's default install with corroborated, above-threshold quota."""
    family = ctx.coordinator
    if family not in ORDER or family in ctx.authors or dm.gateway(ctx.data, family):
        return None
    model, effort, _, _ = dm.legacy_choice(family, None, kind + "-review", level or 3)
    if (dm.catalog_family(family, model) != family
            or not dm.serves(ctx.data, family, dm.base_model(family, model), effort, ctx.allowed)
            or dm.recent_block_drop(ctx.lines, family)
            or dm.offered_model_drop(family, model) or dm.blocked_quota_drop(ctx.lines, family, model)):
        return None
    if dm.quota_of(ctx.lines, family, model, ctx.configured.get(family)) != "ok":
        return None
    qp = quota_probe
    labels = dm.install_labels(family) or ("default",)
    verified = {match.groups() for line in ctx.lines if (match := qp.FRESH_CACHED.fullmatch(line))}
    current = qp.now()
    for line in ctx.lines:
        reading = qp.READING.fullmatch(line)
        if reading is None or reading[1] != qp._agent(family) or reading[2] not in labels:
            continue
        if reading.groups()[:3] not in verified or qp.timestamp(reading[3]) < current - qp.FRESH_EVIDENCE:
            continue
        pool = quota_pool(family, model)
        if qp.install_state(reading[4], reading[3], family, pool, current) != "ok":
            continue
        body, threshold, floor = qp.reading_thresholds(reading[4])
        spent = [p for part in body.split("; ") if (p := qp.POOL.fullmatch(part))
                 and (family != "claude" or p[1] in qp.CLAUDE_POOLS) and (pool is None or p[1] == pool)]
        if spent and all(float(p[3]) > qp.routing_limit(p[2], threshold, floor) for p in spent):
            run = dm.Run(family)
            run.model, run.effort = model, effort
            return run
    return None


class ReviewAssignment:
    """One kind's route: the family, its reason, the run it names and, for a level-bound independent review, the
    resolver cell it took, whose selected level may be a nearest approved level (review-merge-throughput.md B)."""

    def __init__(self, kind, effective, level, family, reason, run=None, cell=None):
        self.kind, self.effective, self.level, self.cell = kind, effective, level, cell
        self.family, self.reason, self.run = family, reason, run
        self.selected = cell.selected if cell else level
        self.borrowed = self.selected != level
        # The kinds one dispatch of this family carries, this one included, when it carries more than one
        # (docs/specs/review-scope.md I6); empty for a dispatch of its own.
        self.group = ()

    @property
    def combined(self):
        return len(self.group) > 1

    def row(self, details=False):
        if self.reason == HOST_SUBAGENT:
            return "subagent", self.family, f"model={self.run.model}"
        reason = self.reason + (f"-one-run-{COUNT_WORDS[len(self.group)]}-comments" if self.combined else "")
        row = (self.family, FORMS[self.family], reason)
        if self.run and (details or self.borrowed or self.reason == "assigned-higher-model"):
            row += (self.run.agent, self.run.model, f"effort={self.run.effort}")
            if self.borrowed or details:
                row += (f"requested-level={self.level}", f"selected-level={self.selected}",
                        f"pick-kind={self.effective}-review")
        return row


def with_unread_quota(text, source, lines):
    """Add dispatch-only drops from the same freshness check as route_pick and ledger start."""
    assigned = source.data["installs"] if source.state == "matrix" else am.parse(text).agents
    present = config.present_families(text)
    installs = dict.fromkeys(install for install in (*assigned, *ORDER) if dm.family_of(install) in present)
    unread = dm.unread_quota(lines, installs)
    return [*(dm.QUOTA_UNREAD_PREFIX + install for install in unread), *lines] if unread else lines


def resolve_reviews(author, text, quota_lines, *, lane=False, kinds=("code", "security"), level=None, configured=None,
                    ranks=None, dispatcher=None, source=None, open_runs=dict, answer=None, exceptions=None,
                    retry=False, recorded_drops=None, quota_enabled=False):
    """Assignments for each kind (`ReviewAssignment`). `author` is one family or every author family (`author_families`). None of them reviews
    independently, except through the install that holds that review's own role with a pinned model ranking above the
    family's authors (`ranks` from `author_evidence`; docs/specs/higher-model-reviews.md part F): its row also names the
    install, the model and the effort. Each family's install is the one `route_pick.py` would list first, so two reviews are one run
    only when the picker sends both there.

    Every answer comes from the resolver (`decision_matrix.py`, part G2) for its source state (`source`, from
    `decision_matrix.load_source`; without it the host text alone decides). The legacy reader keeps its line levels
    (decision B11). In a confirmed matrix a review role is its row: the row's first candidate at the level holds it
    at every level (decision B14), and for each author family only its first `pin=explicit` candidate of the row,
    when it is what that family would run at the level after the quota and reach filters, keeps a same-family review
    with a higher model if no independent seat can run that kind at that level (decision B21, `CLAUDE.md` "Reviews").
    With neither file nor section (state `none`) the
    owner-marked review pins of the default rows (decision 37) are the role pins, and every other choice keeps the
    legacy order. A family other than the authors' reviews through the resolver's answer with the author rule applied
    while it selects among that family's entries (code review B3 of PR 529).

    `answer`, a dict when given, receives what `ledger.py start` checks the dispatch against, so no caller derives it
    again: `effective` ({kind: the kind whose route it took, for the same dispatcher}).

    `exceptions` ({kind: (family, comment id)}, counted owner exceptions at the head, an author family included) takes a
    kind to its named family only where no independent reviewer with quota exists (docs/specs/review-scope.md D1)."""
    authors = {author} if isinstance(author, str) else set(author or ())
    if not authors or authors - set(ORDER):
        raise ValueError("unverified author")
    source = source_of(text, source)
    if quota_enabled:
        quota_lines = with_unread_quota(text, source, quota_lines)
    unread = {line.removeprefix(dm.QUOTA_UNREAD_PREFIX) for line in quota_lines
              if line.startswith(dm.QUOTA_UNREAD_PREFIX)}
    confirmed = source.state == "matrix"
    # Part E7 state `none`: the default rows hold the owner-marked review pins (decision 37), read for the role-pin
    # test only, so the deferred family order of the default rows is not activated (code review B7 of PR 529).
    defaults = dm.Source("none", dm.default_data(text)) if source.state == "none" else None
    matrix = config.matrix_state(text, source)
    if matrix == "unset":
        raise ValueError("assignment matrix unset")
    present = set(config.review_families(text, source))
    if not present:
        raise ValueError("no present family")
    posting = config.posting_states(text)
    holders = am.parse(text).roles if matrix == "valid" and not confirmed else {}
    open_runs = cache(open_runs)  # One pool-load snapshot across review kinds and candidate levels.
    listed, independent, pinned = {}, {}, {}
    effective, cells, host_runs = {}, {}, {}
    pin_source = defaults or source
    ctx = dm.Context(text, pin_source.data, source.state, dispatcher, quota_lines, open_runs,
                     authors=dict.fromkeys(authors), configured=configured)

    def runs(kind, at):
        if (kind, at) not in listed:
            listed[kind, at] = matrix_runs(text, source, quota_lines, kind, at, dispatcher, open_runs,
                                           configured=configured) if confirmed \
                else dm.legacy_runs(text, quota_lines, kind + "-review", at, dispatcher=dispatcher, configured=configured,
                                    retry=retry, model_drops=recorded_drops)
        return listed[kind, at]

    def chosen(kind, at):
        """The runs another family reviews through: in a confirmed matrix the resolver's answer with the author rule
        applied at selection, else `runs`."""
        if not confirmed:
            return runs(kind, at)
        if (kind, at) not in independent:
            independent[kind, at] = matrix_runs(text, source, quota_lines, kind, at, dispatcher, open_runs, authors,
                                                configured)
        return independent[kind, at]

    def seat(kind, at, family):
        return family_run(runs(kind, at) if family in authors else chosen(kind, at), family)

    def pin_runs(kind, at):
        """The runs the role-pin test reads: the confirmed matrix's, or in state `none` the default rows'."""
        if defaults is None:
            return runs(kind, at)
        if (kind, at) not in pinned:
            pinned[kind, at] = matrix_runs(text, defaults, quota_lines, kind, at, dispatcher, open_runs)
        return pinned[kind, at]

    def higher(kind):
        """The run of this review role's own holder (in a confirmed matrix or the default rows, of an author family's
        first explicit pin) when it counts although its family wrote the change, else None."""
        if level is None:
            return None
        if confirmed or defaults is not None:
            # The role pin is tested after selection: the run each author family would get at this level.
            found = [run for family in authors if (run := family_run(pin_runs(kind, level), family))]
            found.sort(key=pin_runs(kind, level).index)
            return next((run for run in found if run.drop is None and run.first and run.family in present
                         and higher_model(run.family, run.model, ranks)), None)
        run = next((run for run in runs(kind, level) if run.agent == holders.get(kind + "-review")), None)
        held = run is not None and run.drop is None and run.pinned and run.family in authors and run.family in present
        return run if held and higher_model(run.family, run.model, ranks) else None

    @cache
    def host_run(kind):
        return host_subagent_run(ctx, kind, level)

    @cache
    def unread_for(kind, families, at=None, *, independent=False):
        """Reachable candidates with an unread install, checked before offering any author or owner exception."""
        families = families & present - ctx.unreached
        if not unread or not families:
            return False
        if confirmed:
            installs = [entry.install for entry in candidates(text, source, kind, at)
                        if entry.quota in families and (not independent or entry.family not in authors | {"unknown"})
                        and dm.offered_model_drop(entry.install, entry.model) is None]
        elif matrix == "valid":
            listed = dm.legacy_review_installs(text, kind + "-review", at)
            installs = [install for family, entries in listed.items() if family in families for install, _ in entries]
        else:
            installs = [family for family in ORDER if family in families]
        drops = dict.fromkeys(install for install in installs if install in unread)
        if recorded_drops is not None:
            recorded_drops.extend((install, dm.QUOTA_UNREAD) for install in drops)
        return bool(drops)

    others = frozenset(present - authors)
    own_families = frozenset(present & authors)

    def alternatives_out(kind):
        """Reachable independent candidates must be out, even at a level the matrix could borrow."""
        reachable = present - authors - ctx.unreached
        if confirmed:
            return all(dm.recorded_quota_drop(quota_lines, entry.install, entry.model)
                       or dm.quota_of(quota_lines, entry.install, entry.model, ctx.configured.get(entry.quota)) == "out"
                       for entry in candidates(text, source, kind)
                       if entry.quota in reachable and entry.family not in authors | {"unknown"})
        states = review_states(text, quota_lines, kind + "-review", level, configured=configured, source=source,
                               ignore_recent_blocks=True)
        return all(states[family] == "out" for family in reachable)

    def choose(kind):
        # A ui review (ui-review-gate) goes to its own role's owner when that family is available, else it is
        # routed as a code review (owner decision, 28/11/2026).
        # A docs review (docs/specs/review-kinds.md decision 5) works the same way with the docs-review role.
        if kind in ("ui", "docs"):
            effective[kind] = effective_kind(text, quota_lines, kind, authors, level, configured=configured,
                                             source=source, dispatcher=dispatcher, open_runs=open_runs,
                                             recorded_drops=recorded_drops)
        route_kind = effective.get(kind, kind)
        host = host_run(route_kind)
        if host and route_kind in ("docs", "ui") and role_family(text, source, route_kind, level) in ctx.unreached:
            route_kind = effective[kind] = "code"
            host = host_run(route_kind)
        if level is not None and matrix == "valid":
            # An independent review at the requested level, else at the nearest approved level of the same row
            # (review-merge-throughput.md B): the resolver applies the author rule while it selects each seat.
            cell = dm.independent_review(ctx, source, "review." + route_kind, level, retry=retry,
                                         recorded_drops=recorded_drops)
            if cell:
                cells[kind] = cell
                return cell.entry.quota, "independence-level-band" if cell.borrowed else cell.reason
            alternatives = config.facts(text, source)[0]["lined"] - authors
            if alternatives:
                if role_family(text, source, route_kind, level) is None:
                    raise UnassignedReview("review role unassigned")
                if not dm.review_alternatives_out(ctx, source, "review." + route_kind, alternatives, configured):
                    raise NoFallbackFamily(route_kind)
        if kind in ("ui", "docs"):
            if route_kind == "code":
                return choose("code")
            return role_family(text, source, kind, level), "assigned"
        states = review_states(text, quota_lines, kind + "-review", level, configured=configured, source=source,
                               recorded_drops=recorded_drops)
        other = [f for f in ORDER if f in present and f not in authors and states[f] != "out"]
        if host:
            other = [family for family in other if family not in ctx.unreached]
        # Posting is only a tie-break between otherwise valid independent fallbacks.
        other.sort(key=lambda f: posting.get(f) != "yes")
        assigned = role_family(text, source, kind, level)
        if matrix == "valid" and assigned is None:
            raise UnassignedReview("review role unassigned")
        if confirmed and level is not None:
            # The independent review search already walked the confirmed row at every approved level.
            other = []
        if assigned in other:
            return assigned, "assigned"
        if other:
            return other[0], "capability"
        same = [f for f in ORDER if f in authors and f in present and states[f] != "out"]
        if same:
            return same[0], "same-family"
        raise NoFallbackFamily(kind)
    def excepted(kind):
        """The owner exception's family where the route would stay with the authors or find no family at all."""
        granted = (exceptions or {}).get(kind)
        try:
            found = choose(kind)
        except NoFallbackFamily as error:
            found = (None, "same-family")
            missing = error
        else:
            missing = None
        if found[1] == "same-family":
            route_kind = effective.get(kind, kind)
            if unread_for(kind, others, independent=True) or unread_for(route_kind, others, independent=True):
                raise UnreadReviewQuota(dm.QUOTA_UNREAD)
            run = host_run(route_kind)
            if run and alternatives_out(route_kind):
                host_runs[kind] = run
                return run.family, HOST_SUBAGENT
        if missing is not None and granted is None:
            if unread_for(route_kind, own_families, level):
                raise UnreadReviewQuota(dm.QUOTA_UNREAD)
            raise missing
        # Q7 (owner decision 10/12/2026): the named family may be an author family.
        if granted is not None and found[1] == "same-family":
            if unread_for(route_kind, frozenset((granted[0],)), level) and review_states(
                    text, quota_lines, route_kind + "-review", level, configured=configured,
                    source=source).get(granted[0]) == "out":
                raise UnreadReviewQuota(dm.QUOTA_UNREAD)
            return granted[0], f"owner-exception-{granted[1]}"
        return found
    # The low-risk lane folded into the docs kind (docs/specs/review-kinds.md decision 6): `lane` is one docs review.
    kinds = ("docs",) if lane else kinds
    own, picks = {}, {}
    for kind in kinds:
        pin = higher(kind)
        if pin is None:
            picks[kind] = excepted(kind)
            continue
        # Check this kind's own row before a docs/UI code fallback or a search of neighboring levels.
        cell = dm.independent_review(ctx, pin_source, "review." + kind, level, retry=retry,
                                     recorded_drops=recorded_drops, same_level=True)
        if cell:
            cells[kind] = cell
            picks[kind] = cell.entry.quota, cell.reason
        elif unread_for(kind, others, level, independent=True):
            picks[kind] = excepted(kind)
        else:
            own[kind] = pin
            picks[kind] = pin.family, "assigned-higher-model"
    if any(reason == "same-family" for _, reason in picks.values()):
        # The merge check accepts one fallback family for the whole pull request and no higher-model review beside it, so
        # every kind that stays with an author family becomes the fallback of one family that can run them all.
        staying = [kind for kind in kinds if picks[kind][1] in ("same-family", "assigned-higher-model")]
        # A ui or docs review that stays with the authors is run as a code review (`effective_kind`), on that run's pool.
        taken = {"code" if kind in ("ui", "docs") else kind for kind in staying}
        states = [review_states(text, quota_lines, kind + "-review", level, configured=configured, source=source)
                  for kind in taken]
        lined = config.facts(text, source)[0]["lined"] if matrix == "valid" else set()

        def runnable(family):
            """Whether the picker has an install for every kind; a family without a line is judged on its quota alone."""
            return level is None or family not in lined or all(family_run(runs(kind, level), family) for kind in taken)
        usable = [f for f in ORDER if f in authors and f in present and all(state[f] != "out" for state in states) and runnable(f)]
        if not usable:
            raise NoFallbackFamily(", ".join(staying))
        own = {}
        picks.update({kind: (usable[0], "same-family") for kind in staying})
    assignments = {}
    for kind in kinds:
        family, reason = picks[kind]
        cell = cells.get(kind)
        # A ui or docs review that stays with the authors runs as a code review (`effective_kind`).
        route_kind = kind if kind not in ("ui", "docs") else "code" if reason == "same-family" \
            else effective.get(kind, kind)
        run = own.get(kind) or host_runs.get(kind)
        if cell:
            # Keep the actual resolver tuple, including which model came from a pin.
            entry = cell.entry
            run = dm.Run(entry.install)
            run.model, run.effort = entry.model, entry.effort
            run.pinned, run.listed = entry.pin == "explicit", entry.listed or entry.model
        elif level is not None and matrix == "valid" and not run:
            run = seat(route_kind, level, family)
            if run is None and not reason.startswith("owner-exception"):
                raise NoFallbackFamily(kind)
        assignments[kind] = ReviewAssignment(kind, route_kind, level, family, reason, run, cell)
        if answer is not None:
            answer.setdefault("effective", {})[kind] = route_kind

    def joins(lead, other):
        """Whether one run can carry both reviews (`one_run`)."""
        if lead.borrowed or other.borrowed:
            # There is one selected level and one executable tuple on a borrowed dispatch.
            return (lead.selected == other.selected and lead.run is not None and other.run is not None
                    and one_run(lead.run, other.run)
                    and (lead.run.model, lead.run.effort) == (other.run.model, other.run.effort))
        # Without a level one run must do at every level, because a pin may hold at some of them only.
        return all(one_run(seat(lead.effective, at, lead.family), seat(other.effective, at, other.family))
                   for at in ([level] if level else range(1, 6)))

    # One pass, several kinds (docs/specs/review-scope.md I6): the code, security and docs reviews one family takes
    # share one dispatch when one run can carry them; ui stays its own pass, and an owner exception its own route.
    shared = [assignments[kind] for kind in SHARED_KINDS if kind in assignments
              and assignments[kind].reason != HOST_SUBAGENT
              and not assignments[kind].reason.startswith("owner-exception")]
    for family in dict.fromkeys(a.family for a in shared):
        members = {a.kind: a for a in shared if a.family == family}
        while members:  # kinds the lead's run cannot carry may still share a run of their own
            lead = members[lead_kind(members)]
            group = [a for a in members.values() if a is lead or joins(lead, a)]
            for member in group:
                del members[member.kind]
            if len(group) > 1:
                names = tuple(kind for kind in SHARED_KINDS if kind in {a.kind for a in group})
                for member in group:
                    member.group = names
                    # A higher-model review counts only for the model it names; the lead's choice runs every review.
                    member.run = lead.run
    return [assignments[kind] for kind in kinds]


def dispatch_lines(assignments):
    """One line per shared dispatch (docs/specs/review-scope.md I6): `dispatch <family> review-kind=<kinds>`, the value
    `ledger.py start --review-kind` takes for it."""
    seen = []
    for assignment in assignments:
        if assignment.combined and assignment.group not in seen:
            seen.append(assignment.group)
            yield f"dispatch {assignment.family} review-kind={','.join(assignment.group)}"


def route(author, text, quota_lines, *, details=False, dispatches=None, **query):
    """Rows for each kind (`resolve_reviews`); `details` names every level-bound run's tuple and levels. A list given as
    `dispatches` receives the `dispatch_lines` of the shared dispatches."""
    assignments = resolve_reviews(author, text, quota_lines, **query)
    if dispatches is not None:
        dispatches.extend(dispatch_lines(assignments))
    return [assignment.row(details) for assignment in assignments]


def build_packet(checkout, base, head, criteria, decisions, known_consumers):
    """Script-built git facts; supplied text stays in memory, outside telemetry."""
    git, common = git_dirs(checkout)
    base, head = resolve_ref(git, common, base), resolve_ref(git, common, head)
    def files(commit):
        kind, data = git_object(common, commit)
        if kind != "commit":
            raise ValueError("not a commit")
        root = re.match(rb"tree ([0-9a-f]{40})\n", data)
        if not root:
            raise ValueError("missing tree")
        found = {}
        def walk(oid, prefix="", depth=0):
            if depth > 40 or len(found) > 10000:
                raise ValueError("oversized tree")
            kind, data = git_object(common, oid)
            if kind != "tree":
                raise ValueError("not a tree")
            cursor = 0
            while cursor < len(data):
                end = data.index(b"\0", cursor)
                mode, name = data[cursor:end].split(b" ", 1)
                name = name.decode("utf-8", "replace")
                if name in {".", ".."} or "/" in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
                    raise ValueError("unsafe tree name")
                child = data[end + 1:end + 21].hex()
                cursor = end + 21
                path = prefix + name
                if mode == b"40000":
                    walk(child, path + "/", depth + 1)
                else:
                    found[path] = (mode.decode(), child)
        walk(root[1].decode())
        return found
    before, after = files(base), files(head)
    stat = []
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) == after.get(name):
            continue
        versions = []
        for tree in (before, after):
            entry = tree.get(name)
            versions.append(git_object(common, entry[1])[1] if entry and entry[0] != "160000" else b"")
        if any(b"\0" in v for v in versions):
            stat.append({"file": name, "binary": True})
        else:
            lines = [v.decode("utf-8", "replace").splitlines() for v in versions]
            if any(len(v) > 256 * 1024 for v in versions) or any(len(v) > 1000 for v in lines):
                raise ValueError("oversized text diff")
            added = removed = 0
            for line in difflib.ndiff(*lines):
                added += line.startswith("+ ")
                removed += line.startswith("- ")
            stat.append({"file": name, "added": added, "removed": removed})
    return {"base": base, "head": head, "diff_stat": stat, "known_consumers": known_consumers,
            "acceptance_criteria": criteria, "decisions": decisions}


# Review rounds (docs/specs/review-rounds.md 3.2, 5.2, 6): the baseline, record D and the routing stop.
# A marker's reviewing family and model are read as `merge_check.py` reads them (`reviewer_family`, `marker_model`).
RECORDED_REVIEWER = re.compile(r"Reviewer: (claude|codex|antigravity|zcode)(?=$|[ ;,(])")
MARKER_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}")
MODEL_FIELD = re.compile(r"(?<![A-Za-z0-9_.:-])model=([^\s;,()]*)")
CHECKPOINT = re.compile(r"(code|security|docs|ui):[1-9][0-9]{0,19}")
# Settings that would let a fetch rewrite the clone's packs or reach an unexpected transport.
FETCH = ("-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "fetch.writeCommitGraph=false",
         "-c", "protocol.allow=never", "-c", "protocol.file.allow=always", "-c", "protocol.https.allow=always",
         "-c", "protocol.ssh.allow=always", "-c", "protocol.git.allow=always")


class Whole(Exception):
    """The round is reviewed whole at round 1's threshold; the text is the fixed reason."""


def marker_second(report):
    return (review_pr.body_lines(report["body"]) + ["", ""])[1]


def marker_family(second):
    """The family a marker's second line names as its reviewer, or None (`merge_check.reviewer_family`)."""
    if not isinstance(second, str) or not second.isascii():
        return None
    match = RECORDED_REVIEWER.match(second)
    return match[1] if match else None


def marker_tied(reviews, cid, family, second):
    """Whether the marker's comment was recorded by an accepted, posted review dispatch whose evidence family is
    `family` at its head (`posted_reviews`, part E8), and whose evidence model is the marker's when the marker names
    one: `merge_check.tied` without the two-model rule, so a marker that earns no merge credit never qualifies a
    baseline (security review B3 of PR 529)."""
    record = reviews.get((cid, family)) if cid is not None else None
    if record is None:
        return False
    fields = MODEL_FIELD.findall(second)
    if len(fields) > 1 or (fields and not MARKER_MODEL.fullmatch(fields[0])):
        return False
    named = fields[0].casefold() if fields else None
    recorded = record[0].casefold() if isinstance(record[0], str) and record[0] else None
    return not (named and recorded != named)


def history_eligibility(checkout, ledger, base, head, reviews_at=None):
    """`eligible(report, literal kind, named head)` for `review_pr`'s history walk: one mode-independent filter that the
    brief, posting, the round baseline and `merge_check.py` (as `walk=`) share, so the open ids a reviewer is told to
    rule on are the ones every merge check requires (owner decision, 11/12/2026). True for an owner exception marker,
    or a marker whose comment an accepted, posted review dispatch of its known evidence family recorded at the named
    head (`posted_reviews`), with the marker's model when it names one (`marker_tied`); "pending" with no such
    dispatch, which `review_pr.admitted` lets in for a REWORK only; else False. Independence, the same-family
    fallback, the higher-model exception and routing for the kind do not matter here: they filter only the deciding
    choice in `merge_check.py`. An unreadable record is left eligible. `reviews_at(named)` gives the posting records
    (merge_check passes its own); without it they come from `ledger`, and the answer is None when the ledger is missing
    or does not parse. Posting records that cannot be read for a named head count as none, so its markers are "pending"
    (as `merge_check.at_head` does): an earlier APPROVE never retires ids there. `checkout`, `base` and `head` are not
    read."""
    if reviews_at is None:
        try:
            if ledger is None:
                return None
            ledger_records(ledger)
        except Exception:  # noqa: BLE001 - an unreadable ledger, no filter; the caller decides what that means
            return None

        def reviews_at(named):
            return posted_reviews(named, ledger)
    at = {}

    def eligible(report, literal, named):
        try:
            second = marker_second(report)
            if review_pr.exception_field(second) != (None, None):
                return True
            family = marker_family(second)
            if family is None:
                return False
            if named not in at:
                try:
                    at[named] = reviews_at(named)
                except (KeyError, TypeError, ValueError):  # unreadable posting records: none, as merge_check reads them
                    at[named] = {}
            reviews = at[named]
            if report["cid"] is None or reviews.get((report["cid"], family)) is None:
                return "pending"
            return marker_tied(reviews, report["cid"], family, second)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            return True
    return eligible


def local_ledger():
    """The local ledger's text, None when there is none; a ledger that does not parse raises."""
    try:
        text = dr.read_data("ledger.jsonl", MAX_OBJECT).decode()
    except FileNotFoundError:
        return None
    ledger_records(text)
    return text


def has_commit(git, oid):
    return git.run("rev-parse", "--verify", "--quiet", "--end-of-options", oid + "^{commit}", codes=(0, 1))[0] == 0


def fetch_once(git, common, oid):
    """Fetch one commit by SHA from the checkout's `origin` URL, read from its config file alone and passed explicitly,
    into the clone's own object store; a failure leaves the object missing."""
    try:
        code, out = git.run("config", "--file", str(common / "config"), "--get", "remote.origin.url", codes=(0, 1))
        url = out.decode("utf-8").strip()
        if code or not url or url.startswith("-") or any(ord(c) < 32 for c in url):
            return
        saved, git.env = git.env, {**git.env, "GIT_OBJECT_DIRECTORY": str(common / "objects")}
        try:
            git.run(*FETCH, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
                    url, oid)
        finally:
            git.env = saved
    except (review_carry.Unreadable, UnicodeError):
        return


@contextmanager
def private_folder():
    """An empty, owner-only folder under the data root's `tmp`, removed afterwards (as `quota_probe` makes one)."""
    name = "rounds-" + os.urandom(16).hex()
    with dr.data_folder("tmp", create=True, private=True) as parent:
        os.mkdir(name, 0o700, dir_fd=parent)
        try:
            yield dr.consent_root() / "tmp" / name
        finally:
            shutil.rmtree(name, dir_fd=parent)


def record_d(checkout, h0, h1, tip, fetch=True):
    """(shared base B, `git diff --find-renames --function-context H0 H1` bytes) from review carry's isolated Git
    (docs/specs/review-rounds.md 5.2); raises Whole with `missing-object`, `base-moved` or `error`."""
    try:
        if not all(isinstance(oid, str) and OID.fullmatch(oid) for oid in (h0, h1, tip)):
            raise Whole("error")
        _, common = git_dirs(checkout)
        common = Path(common)
        with private_folder() as folder:
            git = review_carry.Objects(Path(folder).resolve(), common / "objects")
            if fetch and not has_commit(git, h0):
                fetch_once(git, common, h0)
            if not all(has_commit(git, oid) for oid in (h0, h1, tip)):
                raise Whole("missing-object")
            bases = [git.run("merge-base", "--all", head, tip, codes=(0, 1))[1].decode("ascii").split()
                     for head in (h0, h1)]
            if len(bases[0]) != 1 or bases[0] != bases[1] or not OID.fullmatch(bases[0][0]):
                raise Whole("base-moved")
            diff = git.run("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--find-renames",
                           "--function-context", h0, h1)[1]
            return bases[0][0], diff
    except Whole:
        raise
    except Exception:  # noqa: BLE001 - any failure of a step means a whole review
        raise Whole("error") from None


def round_eligibility(ledger, reviews, authors):
    """Apply the baseline's posting, route and independence rules to a report."""
    def eligible(report, literal, named):
        second = marker_second(report)
        family = marker_family(second)
        if family is None:
            return False
        if reviews.get((report["cid"], family)) is None:
            return "pending"
        if not marker_tied(reviews, report["cid"], family, second):
            return False
        dispatch = reviews[(report["cid"], family)][1]
        try:
            excepted = dispatch_exception(dispatch, ledger)
            routed = dispatch_kinds(dispatch, ledger)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Whole("no-ledger") from None
        return (review_pr.exception_field(second) == (None, None) and excepted is None
                and review_pr.routed_for(routed, literal) and family not in authors())
    return eligible


def version_fix_round(comments, can_write, previous_head):
    """An unsplit version security report after a split or REWORK needs a qualified base."""
    previous = review_pr.decide(comments, can_write, "security", [previous_head])
    return bool(previous and (previous.get("part") or previous["verdict"] == "REWORK"))


def kind_round(comments, can_write, kind, h1, tip, checkout, ledger, fetch=True, *, version=False, author=None):
    """One kind's round view: {next, latest, count, baseline, base, scope, diff, open, unresolved}. `ledger` is the
    local ledger's text or None. A head already reviewed keeps its round, ordered by its first attempt, and only a
    round before it can be the baseline. The baseline is the marker `review_pr.decide` selects at that earlier head,
    as the merge check does, after filtering out every marker today's ledger tie does not qualify (a family that did
    not write that head, a dispatch routed for its kind, no owner exception); a REWORK no dispatch recorded yet still
    decides and leaves the round whole. The open ids and the baseline's history walk use the merge check's own tie
    (`history_eligibility`), unfiltered when it cannot be read. `fetch=False` (the read-only
    brief) never fetches a missing object; the round is then whole."""
    walk = history_eligibility(checkout, ledger, tip, h1) if ledger is not None else None
    history = review_pr.attempts(comments, can_write, kind)
    rounds = review_pr.review_rounds(comments, can_write, kind)
    earlier = rounds[:rounds.index(h1)] if h1 in rounds else rounds
    state = review_pr.kind_state(comments, can_write, kind, walk)
    view = {"next": len(earlier) + 1, "latest": history[-1]["head"] if history else None,
            "count": history[-1]["count"] if history else None, "known": bool(history), "baseline": None,
            "base": None, "diff": None, "open": sorted(state["open"]),
            "unresolved": sorted(state["unresolved"], key=lambda cid: (cid is None, cid or 0))}
    version_code = version and kind == "code"
    version = version and kind == "security"

    def qualified(h0, h1):
        try:
            reviews = posted_reviews(h0, ledger)
        except (ValueError, KeyError, TypeError, AttributeError):
            view["unreadable"] = True
            raise Whole("no-ledger") from None
        evidence = []

        def authored():
            """(base, diff, author families at h0), read once and only for a marker that passed its ledger tie."""
            if not evidence:
                base, diff = record_d(checkout, h0, h1, tip, fetch)
                try:
                    authors = author_evidence(checkout, ledger, base=base, head=h0)[0]
                except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error, zlib.error):
                    raise Whole("no-baseline") from None
                evidence.append((base, diff, authors))
            return evidence[0]

        tied_report = round_eligibility(ledger, reviews, lambda: authored()[2])

        def eligible(report, literal, named):
            return (version or not report.get("part")) and tied_report(report, literal, named)

        kept, _ = review_pr.candidates(comments, can_write, kind, [h0], eligible, walk or (lambda *_: True))
        marker = review_pr.latest_review(kept)
        if (marker is None or eligible(marker, marker["kind"], h0) is not True
                or (version and not marker["ruled"])):
            raise Whole("no-baseline")
        if part := marker.get("part"):
            for i in range(1, part[1] + 1):
                chosen = review_pr.latest([report for report in kept if report.get("part") == (i, part[1])])
                if chosen is None or not chosen["ruled"] or eligible(chosen, kind, h0) is not True:
                    raise Whole("no-baseline")
        base, diff, _ = authored()
        return marker, base, diff

    try:
        if not earlier:
            raise Whole("first-round")
        if ledger is None:
            raise Whole("no-ledger")
        h0 = earlier[-1]
        if version_code:
            gate = version_gate()
            if gate is None:
                raise Whole("error")
            pr = {"comments": comments, "author": author, "baseRefOid": tip, "headRefOid": h1}
            try:
                with gate.release_objects(checkout) as git:
                    h0 = gate.version_review_base(git, checkout, pr, can_write, ledger_text=ledger)
            except gate.Unknown:
                raise Whole("error") from None
            if h0 is None:
                raise Whole("no-baseline")
            base, diff = record_d(checkout, h0, h1, tip, fetch=False)
            view.update(baseline=h0, base=base, diff=diff, scope="narrowed")
            return view
        marker, base, diff = qualified(h0, h1)
        if version:
            # An unsplit fix round can serve as a baseline only if its own base qualified.
            reviewed = h0
            for previous in reversed(earlier[:-1]):
                if marker.get("part") or not version_fix_round(comments, can_write, previous):
                    break
                marker, _, _ = qualified(previous, reviewed)
                reviewed = previous
        view.update(baseline=h0, base=base, diff=diff, scope="narrowed")
    except Whole as whole:
        view["scope"] = f"whole:{whole}"
    return view


def round_lines(kind, view, urls):
    count = "none" if not view["known"] else "unknown" if view["count"] is None else str(view["count"])
    lines = [f"round {kind}: next={view['next']} latest={(view['latest'] or 'none')[:12]} count={count} "
             f"baseline={view['baseline'] or 'none'} base={view['base'] or 'none'} scope={view['scope']}"]
    lines += [f"open {kind}: {cid}#B{k} {urls.get(cid, 'none')}" for cid, k in view["open"]]
    lines += [f"unresolved {kind}: {cid if cid is not None else 'unknown'} {urls.get(cid, 'none')}"
              for cid in view["unresolved"]]
    return lines


def latest_rework(comments, can_write):
    """`<marker kind>:<comment id>` of the latest counted REWORK across kinds, by creation time then comment order."""
    found = [(report["created"], report["index"], kind, report["cid"]) for kind in KINDS
             for report in review_pr.kind_history(comments, can_write, kind)[0] if report["verdict"] == "REWORK"]
    if not found:
        return None
    _, _, kind, cid = max(found)
    return f"{kind}:{cid}" if cid is not None else None


def checkpoint_arg(value):
    if not CHECKPOINT.fullmatch(value):
        raise argparse.ArgumentTypeError("<kind>:<comment id>")
    return value


def pull_request(args, fields):
    pr = review_pr.read_pull_request(args.pr, args.repo, fields, review_pr.gh)
    comments = pr.get("comments")
    review_pr.check_review_pages(comments)
    for field in set(fields.split(",")) & {"headRefOid", "baseRefOid"}:
        if not isinstance(pr.get(field), str) or not OID.fullmatch(pr[field]):
            raise review_pr.Unknown("the pull request's head or base is unknown")
    return pr, comments


def at_pull_request_head(checkout, head):
    """The authorship walk for a pull request must start at its current head."""
    try:
        return resolve_ref(*git_dirs(checkout)) == head
    except (OSError, ValueError):
        return False


def show_rounds(args, kinds):
    """`--rounds`: read-only, routes nothing; 0 when everything could be read, else 2."""
    try:
        gate = version_gate() if {"code", "security"}.intersection(kinds) else None
        context = gate.release_context(args.repo) if gate else None
        fields = "comments,headRefOid,baseRefOid"
        if context is not None:
            fields += ",baseRefName,headRefName,isCrossRepository,author"
        pr, comments = pull_request(args, fields)
        version = context is not None and gate.version_mode(pr, args.repo, context) == "version"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, review_pr.Unknown):
        print("cannot read the pull request's review rounds", file=sys.stderr)
        return 2
    can_write, complete = review_pr.writer_check(args.repo), True
    try:
        ledger = local_ledger()
    except (OSError, ValueError, UnicodeError):
        ledger, complete = None, False
    urls = {review_pr.comment_id(comment): comment.get("url") for comment in comments}
    urls.pop(None, None)
    views, lines, deltas = {}, [], []
    try:
        for kind in kinds:
            options = {"version": True, "fetch": False} if version and kind in {"code", "security"} else {}
            if options and kind == "code":
                options["author"] = pr.get("author")
            views[kind] = kind_round(comments, can_write, kind, pr["headRefOid"], pr["baseRefOid"],
                                     context[0] if options else Path.cwd(), ledger, **options)
            complete = complete and views[kind]["scope"] != "whole:error" and not views[kind].get("unreadable")
            lines.extend(round_lines(kind, views[kind], urls))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, review_pr.Unknown):
        for line in lines:
            print(line)
        print("cannot read the pull request's review rounds", file=sys.stderr)
        return 2
    if args.diff:
        for kind, view in views.items():
            if view["scope"] == "narrowed":
                deltas.append((f"delta {kind}: {view['baseline']}..{pr['headRefOid']}",
                               view["diff"].decode("utf-8", "replace")))
    report = "".join(line + "\n" for line in lines)
    report += "".join(header + "\n" + diff for header, diff in deltas)
    if args.full or len(report.encode()) <= REPORT_LIMIT:
        sys.stdout.write(report)
    else:
        items = [(line, True) for line in lines]
        for header, diff in deltas:
            items.append((header, True))
            items.extend((line, False) for line in diff.removesuffix("\n").split("\n") if diff)
        for line in bounded_lines(items):
            print(line)
    return 0 if complete else 2


# One advisory line after a routing stop or the round cap (docs/specs/advisor-goal-and-verify.md I.5): the host runs the
# proportion check by judgment; nothing else in the output, routing or exit status changes.
PROPORTION_LINE = ("advisory: before another round, run the /advisor goal proportion check "
                   "(coding-router \"Over signals\"): continue, narrow or stop")


def held_lines(args, kinds, text, pr, comments):
    """(held, lifted): the routing stops (6.1, 6.2) and the round cap (6.3) that no `--checkpoint` of this continuation
    names, and the kinds a named checkpoint actually lifted a current stop of (every kind when it lifted the cap)."""
    can_write, named, held, lifted = review_pr.writer_check(args.repo), set(args.checkpoint), [], set()
    for kind in kinds:
        for stop in review_pr.due_stops(comments, can_write, kind, pr["headRefOid"]):
            if stop["checkpoint"] not in named:
                held.append("stop:" + review_pr.stop_line(kind, stop)[len("stop due:"):])
            else:
                lifted.add(kind)
    count, limit = review_pr.rework_rounds(comments, can_write), rework_limit(text)
    if count >= limit:
        latest = latest_rework(comments, can_write)
        if latest is None or latest not in named:
            held.append(f"round cap: {count}/{limit} checkpoint={latest or 'unknown'}")
        else:
            lifted.update(kinds)
    return held, lifted


DRAFT_LINE = "draft: the pull request is a draft; mark it ready before any review (review-scope.md C1 rule 3)"


def head_exceptions(comments, head, kinds):
    """{kind: (family, comment id)}: the latest counted owner exception for each kind at `head`, read once per run with
    the login the user's own host CLI reports; none when that login cannot be read (docs/specs/review-scope.md D)."""
    found = {}
    for cid, (kind, at, family) in review_pr.counted_exceptions(comments).items():
        if at == head and kind in kinds:
            found[kind] = (family, cid)
    return found


def kind_list(value):
    """`--kind`: one kind, `both` (code and security) or a comma list of distinct kinds, in the order rows are printed."""
    names = ["code", "security"] if value == "both" else value.split(",")
    if not set(names) <= set(KINDS) or len(set(names)) != len(names):
        raise argparse.ArgumentTypeError("one or more of " + ", ".join(KINDS) + ", or both")
    return tuple(kind for kind in KINDS if kind in names)


def version_gate():
    """Load the gate beside this script or in the review-gate skill of this installation."""
    here = Path(__file__).resolve().parent
    for folder in (here, here.parent.parent / "review-gate" / "scripts", here.parent / "skills/review-gate/scripts"):
        if (folder / "merge_check.py").is_file():
            sys.path.insert(0, str(folder))
            try:
                import merge_check
                return merge_check
            except ImportError:
                continue
            finally:
                sys.path.remove(str(folder))
    return None


def version_route(gate, repo, context, pr, kinds):
    """Return a stage refusal and the code review's uncovered commits, if any."""
    refusal, uncovered, _ = pull_request_route(gate, repo, context, pr, kinds)
    return refusal, uncovered


def pull_request_route(gate, repo, context, pr, requested):
    """A stage refusal, code coverage gaps, and the kinds to route."""
    mode = gate.version_mode(pr, repo, context)
    kinds = requested or ("code", "security")
    if mode == "unit":
        from project_progress import unit_review

        root = context[0]
        added = gate.added_kinds(pr.get("body"))
        if unit_review(root)[0] == "light":
            can_write = gate.writer_check(repo, gate.permission)
            with gate.release_objects(root) as git:
                level = gate.unit_level(git, pr, can_write, history=gate.ledger_walk(repo))
            if level == "Tiny" and set(kinds) - added:
                return ("unit-merge: route this unit at the version review. "
                        "For an owner-requested early review, add `Unit review level: Large` to the pull request body."), [], kinds
        if "security" in kinds and "security" not in added:
            if pr.get("isDraft") is True:
                return "build: mark the unit pull request ready for review. Security is at the version.", [], kinds
            return "unit-review: check `merge_check.py --kinds` for reviews due. Security is at the version.", [], kinds
    if mode != "version":
        return None, [], kinds
    root, hosted = context
    try:
        can_write, history = gate.writer_check(repo, gate.permission), gate.ledger_walk(repo)
        units = gate.open_pulls(repo, pr["headRefName"])
        if any(not gate.security_fix_unit(unit, pr["headRefName"]) for unit in units):
            return "build: finish and merge the open units before running the full suite.", [], kinds
        missing, rework = gate.security_progress(pr, can_write, root, history)
        if units and not missing:
            if rework:
                return "security-fix: finish and merge the security fixes before requesting another review.", [], kinds
            return "build: finish and merge the open units before running the full suite.", [], kinds
        with gate.release_objects(root) as git:
            files, base = gate.local_compare(git, pr)
            state, _ = gate.version_tests(root, hosted, pr, files, base)
            if state != "clean":
                return {"failed": "test-fix: fix the test failures and run the full suite at the new head.",
                        "missing": "version-test: get a clean full run at this head before requesting review.",
                        "unknown": "unknown: establish the full test result before requesting review."}[state], [], kinds
            if pr.get("isDraft") is True:
                return "version-security: mark the release pull request ready before requesting review.", [], kinds
            uncovered, _ = gate.version_coverage(git, root, repo, pr, can_write, history=history)
            static_diagrams = gate.changes_diagrams(files) and gate.diagram_policy_at(pr["baseRefOid"], git=git)
            file_kinds, _ = gate.local_floor(git, files, static_diagrams=static_diagrams)
        required = gate.review_kinds(pr, gate.version_floor(file_kinds, uncovered), True, version=True)
        not_due = set(requested or ()) - required
        if not_due:
            if missing and "code" in not_due:
                return f"version-security: {missing}. Request the remaining security review at this head.", [], kinds
            available = ", ".join(kind for kind in KINDS if kind in required)
            return f"version-security: review kinds required at this head: {available}.", [], kinds
        kinds = requested or tuple(kind for kind in KINDS if kind in required)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, review_pr.Unknown):
        return "unknown: establish the release evidence before requesting a review.", [], kinds
    return None, uncovered if "code" in kinds else [], kinds


def base_refusal(with_pr):
    accepted = "a full commit SHA" if with_pr else "a full commit SHA or a full ref name"
    print(f"cannot route: --base needs {accepted}. Run `git rev-parse <reviewed-base-ref>` and "
          "rerun with the resulting SHA as --base.", file=sys.stderr)


def argument_refusal(args):
    """The first argument that does not fit the others and what it needs, or None."""
    if args.lane and args.security_trigger:
        return "--lane cannot be combined with --security-trigger"
    if args.pr is not None:
        if not re.fullmatch(r"[1-9][0-9]*", args.pr):
            return "--pr needs a pull request number"
        if args.repo is None:
            return "--pr needs --repo <owner/name>"
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
            return "--repo needs the form <owner/name>"
    else:
        for name, given in (("--repo", args.repo is not None), ("--owner-scope", args.owner_scope is not None),
                            ("--rounds", args.rounds)):
            if given:
                return f"{name} needs --pr <number>"
    if args.checkpoint and args.owner_scope is None:
        return "--checkpoint needs --owner-scope <delta|bar>"
    if args.diff and not args.rounds:
        return "--diff needs --rounds"
    if args.rounds and args.owner_scope is not None:
        return "--rounds cannot be combined with --owner-scope"
    return None


def main(argv=None):
    from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
    refuse_in_worker_mode()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--kind", type=kind_list,
                        help="comma-separated review kinds; both is code and security. Defaults to the required "
                             "kinds for a release pull request, and to both otherwise")
    parser.add_argument("--base", help="reviewed base commit SHA (a full ref name also works without --pr)")
    parser.add_argument("--lane", action="store_true", help="alias of --kind docs (the former low-risk lane)")
    parser.add_argument("--security-trigger", action="store_true")
    parser.add_argument("--level", type=int, choices=range(1, 6),
                        help="the reviewed work's level; picks the model of a level-bound `models` rule, and without it no "
                             "review stays with a higher model of the author's family")
    parser.add_argument("--coordinator", choices=config.FAMILIES,
                        help="the agent dispatching, as in route_pick.py; default: the one recorded on this machine")
    parser.add_argument("--pr", help="pull request number for the review stops and the rework round cap")
    parser.add_argument("--repo", help="owner/name of the repository for --pr")
    parser.add_argument("--owner-scope", choices=("delta", "bar"),
                        help="owner's decision to continue past the stops and the round cap its --checkpoint values name")
    parser.add_argument("--checkpoint", action="append", default=[], type=checkpoint_arg,
                        help="<kind>:<comment id> of a stop or of the round cap this --owner-scope continuation covers; "
                             "repeatable")
    parser.add_argument("--rounds", action="store_true",
                        help="with --pr: print each kind's round, baseline, scope and open earlier findings; routes nothing")
    parser.add_argument("--diff", action="store_true", help="with --rounds: print the delta of each narrowed kind")
    parser.add_argument("--full", action="store_true", help="print the complete review delta with --rounds --diff")
    args = parser.parse_args(argv)
    refusal = argument_refusal(args)
    if refusal:
        print(f"cannot route: {refusal}", file=sys.stderr)
        return 2
    requested = ("docs",) if args.lane else args.kind
    kinds = requested or ("code", "security")
    if args.rounds:
        if requested is None:
            print("--rounds uses code and security by default. Use --kind to select kinds.", file=sys.stderr)
        return show_rounds(args, kinds)
    if args.base is not None and not (OID.fullmatch(args.base) or
                                      (args.pr is None and re.fullmatch(r"refs/[A-Za-z0-9_/.-]+", args.base))):
        base_refusal(args.pr is not None)
        return 2
    checkout = Path.cwd()
    recorded_drops = []
    try:
        text = routing_host_text()
        # One resolver snapshot for the whole command (part E7): a rejected file with no usable legacy section is the
        # resolver's own refusal line, never a generic error (code review B7 of PR 529).
        source = dm.load_source(text)
        if source.state in ("invalid", "unsupported") and not source.legacy:
            print(source.note)
            return 2
        lifted, exceptions, uncovered = set(), {}, []
        if args.pr is not None:
            gate = version_gate()
            context = gate.release_context(args.repo) if gate else None
            fields = "comments,headRefOid,isDraft"
            if context is not None:
                fields += gate.PR_SCOPE + ",author,body,statusCheckRollup,isCrossRepository"
            pr, comments = pull_request(args, fields)
            if not at_pull_request_head(checkout, pr["headRefOid"]):
                print(f"cannot route: this checkout is outside the pull request's worktree at head {pr['headRefOid']}. "
                      "Run `git worktree list` in the repository, then `cd <pull-request-worktree>` and rerun.",
                      file=sys.stderr)
                return 2
            if context is not None:
                refusal, uncovered, kinds = pull_request_route(gate, args.repo, context, pr, requested)
                if refusal:
                    print(refusal)
                    return 2 if refusal.startswith("unknown:") else 1
            # Reviews run on ready pull requests only (docs/specs/review-scope.md C1 rule 3).
            if pr.get("isDraft") is True:
                print(DRAFT_LINE)
                return 1
            held, lifted = held_lines(args, kinds, text, pr, comments)
            if held:
                print("\n".join(held))
                print(PROPORTION_LINE)
                return 1
            exceptions = head_exceptions(comments, pr["headRefOid"], kinds)
        if args.base is None:
            base_refusal(args.pr is not None)
            return 2
        authors, ranks = author_evidence(checkout, base=args.base)
        lines, labels = quota_probe.routing_evidence(snap=config.settings.snapshot_for(text), include_expired=True)
        lines = dm.with_recorded_quota(lines)
        dispatches = []
        rows = route(authors, text, lines, lane=args.lane, kinds=kinds, level=args.level,
                     configured=labels, ranks=ranks, dispatcher=args.coordinator,
                     source=source, open_runs=dm.ledger_counts, exceptions=exceptions, details=True,
                     dispatches=dispatches, recorded_drops=recorded_drops, quota_enabled=bool(quota_probe.config()))
        for oid in uncovered:
            print(f"uncovered commit: {oid[:12]}", file=sys.stderr)
        # The continuation's scope applies only where a named checkpoint lifted a current stop or the cap (6.2).
        for kind, row in zip(kinds, rows):
            scope = f"-scope={args.owner_scope}" if args.owner_scope and kind in lifted else ""
            if row[0] == "subagent":
                print(" ".join((*row, f"scope={args.owner_scope}")) if scope else " ".join(row))
            else:
                print(" ".join((*row[:2], row[2] + scope, *row[3:])))
        # One dispatch per family carries every kind it reviews in one pass (docs/specs/review-scope.md I6).
        for line in dispatches:
            print(line)
        for install, reason in dm.dedupe_drops(recorded_drops):
            print(f"drop {install}: {reason}")
        return 1 if args.security_trigger and any("same-family" in row[2] for row in rows) else 0
    except NoFallbackFamily as error:
        reason = ("review unavailable: quota unread" if isinstance(error, UnreadReviewQuota) else
                  f"no one author family can run every same-family review: {error}")
        print(f"{reason}; dispatch nothing", file=sys.stderr)
        for install, reason in dm.dedupe_drops(recorded_drops):
            print(f"drop {install}: {reason}")
        if wait := dm.recorded_wait(recorded_drops):
            print(wait)
        return 2
    except UnboundHead as error:
        print("cannot route: the reviewed head has no bound writer in the ledger. "
              f"At {error.head}, run `ledger.py bind-head --agent <writer-agent>` and rerun.", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, UnicodeError, struct.error, zlib.error,
            review_pr.Unknown) as error:
        reason = str(error) if isinstance(error, review_pr.Unknown) and str(error) else (
            "the range's authors, the host config or the pull request could not be established")
        print(f"cannot route: {reason}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
