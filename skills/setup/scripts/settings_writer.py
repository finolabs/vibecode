#!/usr/bin/env python3
"""Preview and publish one machine settings transaction under the data root lock."""
import copy
import datetime
import difflib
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
from contextlib import contextmanager
from dataclasses import dataclass

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import settings

BACKUPS = "state/settings/backups"
BACKUP = re.compile(r"[0-9]{8}T[0-9]{12}Z-(host\.md|settings\.json)")
PLACEHOLDER = "0001-01-01T00:00:00.000000Z"


class SettingsWriteError(ValueError):
    """A writer refusal whose message is fixed, apart from a checked schema class."""
    MESSAGES = {
        "stale": "preview stale",
        "moved": "data root moved; run again",
        "unsupported": "settings written by a newer version; update the plugin or run /setup doctor",
        "consent": "separate consent required; run the preview",
        "busy": "settings busy; run again",
    }

    def __init__(self, reason, word=None):
        if reason == "invalid" and word in settings.CLASSES:
            message = f"settings invalid: {word}; run /setup doctor"
        else:
            message = self.MESSAGES[reason]
        super().__init__(message)


def diagnostic(error):
    """A value-free user diagnostic, or None for the calling feature's generic fallback."""
    if isinstance(error, SettingsWriteError):
        return str(error)
    if isinstance(error, settings.Refused) and error.word in settings.CLASSES:
        return str(SettingsWriteError("invalid", error.word))
    if isinstance(error, settings.Unsupported):
        return str(SettingsWriteError("unsupported"))
    if isinstance(error, BlockingIOError):
        return str(SettingsWriteError("busy"))
    if not isinstance(error, ValueError) or isinstance(error, UnicodeError):
        return None
    message = str(error)
    if message in ("data root changed", "data root moved; run again"):
        return str(SettingsWriteError("moved"))
    if message in ("preview stale", "afk digest changed", "already converted", "no rollback target", "host too large", "unsafe host file",
                   "invalid data root", "quota cache refused", "data root inside a repository", "data root identity unknown",
                   "not converted: data root inside a repository", "rollback refused: ambiguous marker",
                   "rollback refused: effective settings changed", "not converted; offer conversion or preview the legacy change"):
        return message
    lines = message.splitlines()
    if 0 < len(lines) <= len(settings.AREAS):
        for line in lines:
            parts = line.split(" ")
            if (len(parts) != 4 or parts[:2] != ["not", "converted:"] or parts[2] not in settings.AREAS
                    or parts[3] not in ("rejected", "ambiguous", "views", "size")):
                break
        else:
            return "\n".join(lines)
    return None


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def encode(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


@contextmanager
def locked_root(expected):
    if expected is None:
        raise ValueError("invalid data root")
    with dr.root_folder(create=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_root(folder, expected)
        yield folder


def private_bytes(folder, name):
    raw, info = dr.read_file_stat(folder, name, settings.MAX_BYTES)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600):
        raise SettingsWriteError("invalid", "file")
    if len(raw) > settings.MAX_BYTES or info.st_size > settings.MAX_BYTES:
        raise SettingsWriteError("invalid", "size")
    return raw


def source(folder, *, conversion_day=None):
    try:
        host, info = dr.read_file_stat(folder, "host.md", settings.MAX_BYTES)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("unsafe host file")
        if len(host) > settings.MAX_BYTES or info.st_size > settings.MAX_BYTES:
            if conversion_day is not None and len(host) > settings.MAX_BYTES:
                settings.build_conversion(host, conversion_day)  # emits the per-area size refusal
            raise ValueError("host too large")
    except FileNotFoundError:
        host = None
    try:
        raw, file_info = dr.read_file_stat(folder, "settings.json", settings.MAX_BYTES)
    except FileNotFoundError:
        raw = file_info = None
    except OSError:
        raise SettingsWriteError("invalid", "file") from None
    if file_info is not None:
        # A same-owner bounded regular file can be preserved in a private backup even when
        # its original mode fails check. Never follow or normalize another kind of entry.
        if not stat.S_ISREG(file_info.st_mode) or file_info.st_uid != os.getuid():
            raise SettingsWriteError("invalid", "file")
        if file_info.st_size > settings.MAX_BYTES or len(raw) > settings.MAX_BYTES:
            raise SettingsWriteError("invalid", "size")
    try:
        snap = settings.Snapshot((host or b"").decode("utf-8"))
    except UnicodeError:
        if conversion_day is not None:
            raise ValueError("not converted: project_progress rejected") from None
        raise ValueError("unsafe host file") from None
    snap.consent = True
    snap.converted = raw is not None or settings.has_marker(snap.text)
    if raw is not None:
        try:
            snap.data = settings.check(raw, file_info)
            snap.source = "settings"
        except settings.Unsupported:
            snap.source = "unsupported"
        except settings.Refused as error:
            snap.source, snap.word = "invalid", error.word
    elif snap.converted:
        snap.source = "missing"
    return host, raw, snap


def stored(document):
    snap = settings.Snapshot()
    snap.data, snap.source, snap.converted, snap.consent = document, "settings", True, True
    return snap


def quota_views(snap):
    try:
        strict = settings.quota_probe(snap, strict=True)
    except ValueError:
        strict = "refused"
    return (settings.quota_probe(snap, inventory=True), settings.quota_probe(snap),
            strict, settings.weekly_floors(snap, environment=False), settings.quota_threshold(snap))


def bindings(snap):
    inventory, executable = quota_views(snap)[:2]
    result = {}
    for agent, entry in inventory.items():
        command = {k: v for k, v in executable.get(agent, {}).items() if k != "configs"}
        for label, folder in entry["configs"].items():
            result[(agent, label)] = (folder, command)
    return result


def opt_ins(data):
    """Consent transitions use canonical values, independent of process switches."""
    found = set()
    for name in ("agent_snapshot", "quota_probe", "sandbox", "compaction_stop",
                 "instruction_check", "project_progress", "output_cut"):
        if name in data and data[name].get("enabled", name == "project_progress"):
            found.add(name + ".enabled")
    if data.get("checks", {}).get("automatic"):
        found.add("checks.automatic")
    if data.get("delegation", {}).get("auto_gate") == "on":
        found.add("delegation.auto_gate")
    for key, on in (("auto_merge", "on"), ("same_family_security_fallback", "yes")):
        if data.get("reviews", {}).get(key, {}).get("value") == on:
            found.add("reviews." + key)
    for key in ("gate", "load_guard"):
        if data.get("heavy_jobs", {}).get(key, {}).get("enabled"):
            found.add("heavy_jobs." + key + ".enabled")
    for family, row in data.get("review_posting", {}).items():
        if row["state"] == "yes":
            found.add("review_posting." + family)
    for family, entries in data.get("delegate_environment", {}).items():
        if family in settings.FAMILIES:
            found.update("delegate_environment." + family + "." + entry["name"] for entry in entries)
    if data.get("delegate_environment", {}).get("codex_home_row"):
        found.add("delegate_environment.codex_home_row")
    if data.get("afk", {}).get("excerpts_leave_the_machine") == "yes":
        found.add("afk.excerpts_leave_the_machine")
    for key in ("default_branch", "third_party_instructions"):
        if data.get("afk", {}).get(key) == "open":
            found.add("afk." + key)
    sandbox = data.get("sandbox", {})
    if sandbox.get("enabled") and "github.com" in sandbox.get("network", []):
        found.add("sandbox.network.github.com")
    return found


def marker(day, newline):
    return newline.join((settings.MARKER_HEADING, "", settings.MARKER_LINE.format(date=day), ""))


def repair(host, day):
    text = (host or b"").decode()
    if settings.has_marker(text):
        return host
    nl = "\r\n" if "\r\n" in text else "\n"
    sep = "" if not text or text.endswith(nl * 2) else nl if text.endswith(nl) else nl * 2
    return (text + sep + marker(day, nl)).encode()


def host_restore(current, backup, day):
    # Strip only the generated marker lines. Extra prose under its heading stays live.
    text = (current or b"").decode()
    pattern = re.escape(settings.MARKER_LINE).replace(re.escape("{date}"), r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
    marker_pattern = re.compile(r"(?m)^## Machine settings(?:\r?\n|$)(?:(?:\r?\n)?"
                                + pattern + r"\r?(?:\n|$))?")
    marks = list(marker_pattern.finditer(text))
    if len(marks) > 1:
        raise ValueError("rollback refused: ambiguous marker")
    # Keep the marker as a section boundary while validating stale sections. Removing it first
    # could make the next paragraph look like part of a machine section.
    settings.build_conversion(marker_pattern.sub("## Restored\n", text).encode(), day)
    old = backup.decode()
    # A backup taken just before a previous host rollback can contain the marker too.
    target, _ = settings.build_conversion(marker_pattern.sub("## Restored\n", old).encode(), day)
    parts = []
    for start, body, end, _, area in settings._conversion_spans(old, {}):
        section = old[start:end]
        if area == "project_progress":
            section = old[start:body] + "".join(line for line in old[body:end].splitlines(keepends=True)
                                                if not settings._RETIRED_PROGRESS.fullmatch(line.rstrip("\r\n")))
        parts.append(section)
    nl = "\r\n" if "\r\n" in text else "\n"
    replacement = "".join(parts)
    if replacement and not replacement.endswith(("\n", "\r")):
        replacement += nl
    edits = []
    for start, body, end, _, area in settings._conversion_spans(text, {}):
        kept = ""
        if area == "project_progress":
            kept = "".join(line for line in text[body:end].splitlines(keepends=True)
                           if settings._RETIRED_PROGRESS.fullmatch(line.rstrip("\r\n")))
        edits.append((start, end, kept))
    if marks:
        edits.append((marks[0].start(), marks[0].end(), replacement))
    elif edits:
        start, end, kept = edits[0]
        edits[0] = (start, end, kept + replacement)
    elif replacement:
        sep = "" if not text or text.endswith(nl * 2) else nl if text.endswith(nl) else nl * 2
        edits.append((len(text), len(text), sep + replacement))
    for start, end, content in sorted(edits, reverse=True):
        text = text[:start] + content + text[end:]
    result = text.encode()
    effective, _ = settings.build_conversion(result, day)
    if json.loads(effective) != json.loads(target):
        raise ValueError("rollback refused: effective settings changed")
    return result, json.loads(target)


def backup_names(folder, suffix):
    return sorted(name for name in os.listdir(folder) if BACKUP.fullmatch(name) and name.endswith("-" + suffix))


def conversion_backup_name(backups, *, legacy_preview=False):
    """Doctor only reads the reference. A requested preview may inspect pre-reference backups."""
    try:
        name = private_bytes(backups, "conversion-host").decode("ascii")
    except FileNotFoundError:
        names = backup_names(backups, "host.md")
        if legacy_preview:
            for candidate in reversed(names):
                if not settings.has_marker(private_bytes(backups, candidate).decode()):
                    return candidate
        elif len(names) == 1:
            return names[0]
        return None
    if BACKUP.fullmatch(name) and name.endswith("-host.md") and name in backup_names(backups, "host.md"):
        return name
    return None


def read_backup(folder, name):
    try:
        with dr.descend(folder, BACKUPS, private=True) as backups:
            if name == "host":
                candidate = conversion_backup_name(backups, legacy_preview=True)
                if candidate:
                    return candidate, private_bytes(backups, candidate)
            elif BACKUP.fullmatch(name or ""):
                return name, private_bytes(backups, name)
    except FileNotFoundError:
        pass
    raise ValueError("no rollback target")


def backup(folder, name, raw, *, conversion=False):
    if raw is None and not conversion:
        return
    with dr.descend(folder, BACKUPS, create=True, private=True) as backups:
        if raw is None:
            dr.atomic_write(backups, "conversion-host", b"none")
            return
        stamp = now()
        existing = set(os.listdir(backups))
        while True:
            filename = stamp.strftime("%Y%m%dT%H%M%S%fZ-") + name
            if filename not in existing:
                break
            stamp += datetime.timedelta(microseconds=1)
        dr.atomic_write(backups, filename, raw)
        if conversion:
            dr.atomic_write(backups, "conversion-host", filename.encode("ascii"))
        # Overlay file systems cache a descriptor's listing: a new one sees the file just written.
        fresh = os.open(".", os.O_RDONLY | os.O_DIRECTORY, dir_fd=backups)
        try:
            for old in backup_names(fresh, name)[:-5]:
                os.unlink(old, dir_fd=backups)
        finally:
            os.close(fresh)
        os.fsync(backups)


@dataclass
class Plan:
    operation: str
    old_host: bytes
    old_file: bytes
    host: bytes
    file: bytes
    before: dict
    after: dict
    consent: list
    refresh: bool
    old_bindings: dict
    new_bindings: dict
    token: str
    target: str
    area: str


def prepare(folder, root, operation, *, area=None, value=None, target=None, day=None, edit=None, host_edit=None,
            expected_inputs=None):
    """Build every prospective byte. edit, when supplied by a feature writer, receives the current area."""
    day = day or datetime.date.today()
    found = settings.collision(root)
    if found == settings.CONFIRMED:
        raise ValueError("not converted: data root inside a repository")
    if found != settings.NO_COLLISION:
        raise ValueError("data root identity unknown")  # E6: an unknown identity never permits a write
    host, raw, snap = source(folder, conversion_day=day if operation == "convert" else None)
    if expected_inputs is not None and (host, raw) != expected_inputs:
        raise SettingsWriteError("stale")
    before = snap.data or {}
    if operation != "rollback" and snap.source in ("invalid", "unsupported"):
        raise SettingsWriteError(snap.source, snap.word)
    new_host = host
    if operation == "convert":
        if snap.converted:
            raise ValueError("already converted")
        new_file, new_host = settings.build_conversion(host or b"", day)
        after = settings.check(new_file, today=day)
        if host is None:
            # An absent host disables progress; a readable host with no progress section enables it.
            after["project_progress"]["enabled"] = False
            new_file = encode(after)
        if snap.has_section("afk") or "afk" in after:
            # Compare the lease digest input and notices without reading a live lease.
            try:
                same_lease = settings.afk(snap) == settings.afk(stored(after))
            except ValueError:
                same_lease = False
            if not same_lease:
                raise ValueError("afk digest changed")
        before = after  # Conversion preserves each canonical consent.
    elif not snap.converted:
        if operation == "rollback":
            raise ValueError("no rollback target")
        raise ValueError("not converted; offer conversion or preview the legacy change")
    elif operation == "set":
        if area not in settings.AREAS:
            raise ValueError("unknown area")
        after = copy.deepcopy(before) if before else {"schema": 1, "converted": day.isoformat()}
        after[area] = edit(after.get(area, {})) if edit is not None else copy.deepcopy(value)
        new_file = encode(after)
        settings.check(new_file, today=day)
        new_host = repair(host, day)
    elif operation == "rollback":
        target, saved = read_backup(folder, target or "host")
        if target.endswith("-host.md"):
            new_host, after = host_restore(host, saved, day)
            new_file = None
        else:
            after = settings.check(saved, today=day)
            new_host, new_file = repair(host, day), saved
    else:
        raise ValueError("unknown operation")
    if host_edit is not None:
        new_host = host_edit(new_host)
    if new_host is not None and len(new_host) > settings.MAX_BYTES:
        raise ValueError("host too large")
    effective = stored(after)
    refresh = (operation == "convert" or quota_views(snap) != quota_views(effective))
    if new_file is not None and "quota_probe" in after:
        quota = after["quota_probe"]
        quota.pop("changed", None)
        if refresh:
            quota["changed"] = PLACEHOLDER
        elif settings.quota_revision(snap):
            quota["changed"] = settings.quota_revision(snap)
        new_file = encode(after)
        settings.check(new_file, today=day)
    consent = sorted(opt_ins(after) - opt_ins(before))
    token = digest(encode([str(root), operation, area, target, consent, digest(host), digest(raw),
                           digest(new_host), digest(new_file)]))
    return Plan(operation, host, raw, new_host, new_file, before, after, consent, refresh,
                bindings(snap), bindings(effective), token, target, area)


def invalidate(folder, before, after):
    import quota_probe as qp
    for filename in ("quota.json", "backoff.json"):
        try:
            rows = qp.read_json(folder, filename)
        except FileNotFoundError:
            continue
        if not isinstance(rows, dict):
            raise ValueError("quota cache refused")
        kept = {}
        for agent, labels in rows.items():
            if not isinstance(labels, dict):
                raise ValueError("quota cache refused")
            remaining = {label: entry for label, entry in labels.items()
                         if (agent, label) in before and before[(agent, label)] == after.get((agent, label))}
            if remaining:
                kept[agent] = remaining
        if kept != rows:
            qp.write_json(folder, filename, kept)


def publish(folder, plan):
    if plan.operation == "convert" or plan.file is None:
        backup(folder, "host.md", plan.old_host, conversion=plan.operation == "convert")
    backup(folder, "settings.json", plan.old_file)
    if plan.host != plan.old_host:
        dr.atomic_write(folder, "host.md", plan.host)
    if plan.file is None:
        if plan.old_file is not None:
            os.unlink("settings.json", dir_fd=folder)
            os.fsync(folder)
    else:
        raw = plan.file
        if plan.refresh and "quota_probe" in plan.after:
            data = copy.deepcopy(plan.after)
            data["quota_probe"]["changed"] = now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            raw = encode(data)
        if raw != plan.old_file or plan.operation == "rollback":
            dr.atomic_write(folder, "settings.json", raw)


def authorize(plan, token, approvals):
    if token != plan.token:
        raise SettingsWriteError("stale")
    if set(plan.consent) - set(approvals):
        raise SettingsWriteError("consent")


def transact(operation, *, token=None, approvals=(), root=None, **kwargs):
    root = dr.consent_root() if root is None else root
    def rebuild(folder):
        try:
            return prepare(folder, root, operation, **kwargs)
        except ValueError as error:
            if token is not None and str(error) in (
                    "already converted", "no rollback target", "not converted; offer conversion or preview the legacy change"):
                raise SettingsWriteError("stale") from None
            raise

    with locked_root(root) as folder:
        plan = rebuild(folder)
        if token is None:
            return plan
        authorize(plan, token, approvals)
        if plan.old_bindings == plan.new_bindings:
            publish(folder, plan)
            return plan
    # Quota setup and in-flight readings acquire the quota lock first. Rebuild and authorize under both locks.
    import quota_probe
    with quota_probe.state_folder(create=True, writer=True) as state, locked_root(root) as folder:
        plan = rebuild(folder)
        authorize(plan, token, approvals)
        invalidate(state, plan.old_bindings, plan.new_bindings)
        publish(folder, plan)
    return plan


def rollback_answers(document):
    """Render the machine's effective answers, including defaults for absent areas."""
    snap = stored(document)
    policy = settings.sandbox(snap, environment=False)
    if policy:
        policy = {**policy, "srt": str(policy["srt"])}
    away = settings.afk(snap) if snap.state("afk") == "settings" else "afk setup is missing"
    release_flow = settings.release_flow(snap)
    output_cut = document.get("output_cut", {})
    return {
        "delegation": settings.delegation_canonical(snap),
        "agents": {"coordinator": settings.coordinator(snap), "inventory": settings.agents(snap, inventory=True)},
        "reach": {family: sorted(settings.reach(snap, family)[1]) for family in settings.FAMILIES},
        "delegate_environment": {family: settings.delegate_environment(family, snap) for family in settings.FAMILIES},
        "review_posting": settings.review_posting(snap),
        "reviews": {"rework_limit": settings.rework_limit(snap), "fix_now_cap": settings.fix_now_cap(snap),
                    "review_test_modules": settings.review_test_modules(snap),
                    "pr_size_limit": settings.pr_size_limit(snap),
                    "auto_merge": settings.auto_merge(snap), "same_family_security_fallback": settings.security_fallback(snap)},
        "quota_probe": {"inventory": settings.quota_probe(snap, inventory=True), "executable": settings.quota_probe(snap),
                        "weekly_floors": settings.weekly_floors(snap, environment=False)},
        "heavy_jobs": {"limits": settings.heavy_limits(snap)[0], "gate": settings.heavy_gate(snap),
                       "load_guard": settings.load_guard(snap)},
        "sandbox": policy, "afk": away,
        "agent_snapshot": {"pause": settings.agent_snapshot(snap)},
        "project_progress": settings.project_progress(snap) is not None,
        "compaction_stop": {"limit_bytes": settings.compaction_stop(snap), "nudge_bands": settings.nudge_bands(snap)},
        "setup_features": settings.setup_features(snap),
        "instruction_check": settings.instruction_check(snap),
        **({"release_flow": release_flow} if release_flow else {}),
        "output_cut": {"enabled": output_cut.get("enabled", False),
                       "protected_servers": output_cut.get("protected_servers", [])},
        "checks": {"automatic": settings.automatic_checks(snap)},
    }


def display(plan, approvals):
    for key in plan.consent:
        transition = "guard -> open" if key in ("afk.default_branch", "afk.third_party_instructions") else "off -> on"
        print(f"{key}: {transition}" + (f" from {plan.target}" if plan.target else ""))
    if plan.host != plan.old_host:
        print("".join(difflib.unified_diff((plan.old_host or b"").decode().splitlines(True),
                                           (plan.host or b"").decode().splitlines(True),
                                           fromfile="host.md", tofile="proposed host.md")), end="")
    if plan.operation == "rollback":
        current, restored = rollback_answers(plan.before), rollback_answers(plan.after)
        print("Effective machine settings by area:")
        for area in settings.AREAS:
            if area not in current and area not in restored:
                continue
            print(area + ": " + json.dumps(current.get(area, {}), ensure_ascii=False)
                  + " -> " + json.dumps(restored.get(area, {}), ensure_ascii=False))
    shown = copy.deepcopy(plan.after)
    if plan.refresh and "quota_probe" in shown and plan.file is not None:
        shown["quota_probe"]["changed"] = "set at apply"
    if plan.operation == "set" and plan.old_file is not None:
        print("Current " + plan.area + ":", encode(plan.before.get(plan.area)).decode(), sep="\n")
        print("Proposed " + plan.area + ":", encode(shown[plan.area]).decode(), sep="\n")
    else:
        print("Proposed settings:", encode(shown).decode(), sep="\n")
    missing = set(plan.consent) - set(approvals)
    if missing:
        for key in sorted(missing):
            print(f"Enable {key}? Ask separately, then preview with --approve {key} only after yes.")
    else:
        print("Token: " + plan.token)


def section_value(area, section):
    data, _ = settings.build_conversion(section.encode(), datetime.date.today())
    return json.loads(data)[area]


def check_root(folder, root):
    if root != dr.consent_root() or not os.path.samestat(os.fstat(folder), root.stat()):
        raise SettingsWriteError("moved")


def feature_plan(folder, root, area, edit):
    """Under the caller's root lock, build the JSON transaction or select the unconverted writer."""
    check_root(folder, root)
    found = settings.collision(root)
    if found == settings.CONFIRMED:
        if settings.has_marker(settings.load(canonical_only=True).host()):
            raise ValueError("data root inside a repository")
        return None
    if found != settings.NO_COLLISION:
        raise ValueError("data root identity unknown")  # never fall back to the legacy host.md writer
    _, _, snap = source(folder)
    return prepare(folder, root, "set", area=area, edit=edit) if snap.converted else None


def feature_preview(root, area, edit):
    with locked_root(root) as folder:
        return feature_plan(folder, root, area, edit)


def feature_apply(folder, root, area, edit, token, approvals=()):
    plan = feature_plan(folder, root, area, edit)
    if plan is None:
        if token is not None:
            raise SettingsWriteError("stale")
    else:
        authorize(plan, token, approvals)
    return plan


def legacy_token(root, host, new_host):
    return digest(encode(["host.md", str(root), digest(host), digest(new_host)]))


def simple_feature(area, edit, legacy, *, dry_run, token, approvals=(), save_legacy=None):
    """A single-file setup step, including its independent preview after a declined conversion."""
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid data root")
    try:
        root.lstat()
    except FileNotFoundError:
        changed, summary = legacy(b"")
        expected = legacy_token(root, None, changed)
        if len(changed) > settings.MAX_BYTES:
            raise ValueError("host too large")
        if dry_run:
            return summary.rstrip() + "\nToken: " + expected
        if token != expected:
            raise SettingsWriteError("stale")
        if not changed:
            return ""
        # A confirmed write creates the root, then rebuilds the plan under its lock.
    with locked_root(root) as folder:
        plan = feature_plan(folder, root, area, edit)
        if plan is not None:
            if dry_run:
                return encode(plan.after[area]).decode() + "Token: " + plan.token
            authorize(plan, token, approvals)
            publish(folder, plan)
            return ""
        try:
            old = dr.read_file(folder, "host.md", settings.MAX_BYTES)
        except FileNotFoundError:
            old = None
        changed, summary = legacy(old or b"")
        if len(changed) > settings.MAX_BYTES:
            raise ValueError("host too large")
        expected = legacy_token(root, old, changed)
        if dry_run:
            return summary.rstrip() + "\nToken: " + expected
        if token != expected:
            raise SettingsWriteError("stale")
        if changed != (old or b""):
            if save_legacy and old is not None:
                save_legacy(folder, old)
            dr.atomic_write(folder, "host.md", changed)
        return ""
