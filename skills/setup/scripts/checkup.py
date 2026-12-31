#!/usr/bin/env python3
"""Read-only setup evidence; no host commands, network, or credential files.

With the auto gate on, it starts the hook launcher's Python once to see whether the gate loads there."""

import datetime
import json
import os
import re
import shutil
import shlex
import stat
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import data_root as dr
    from instructions_write import Refusal, companion_imports, section_bounds, unfenced
except ImportError as error:  # native Windows: one plain line, no traceback (issue 193)
    sys.exit(str(error))

PLUGIN = "finolabs-vibecode"
PRINCIPLE = "A file that says something is on is not proof that it runs."
# Required sections; Effort preference, Delegation mode, Routing and ZCode are optional, and the `## Limits` section
# retired in 0.2.5 (nothing reads it) is optional too, so a host config that dropped it stays complete.
# Machine sections are not required (settings-file spec parts 5 and 8.2): absent, their areas read as defaults, so a
# prose-only host config is complete; the machine settings row reports each area's state.
HEADINGS = {"Briefs folder", "Dispatch marker", "Claude Code", "Codex", "Antigravity"}
MACHINE_HEADINGS = {"Coordinators and reach", "Instruction check", "Review posting", "Delegate environment"}
MAX_BYTES = 262144
# Skills that lost the fnl- prefix in 0.2.5; the old names were removed in 0.3.2 and no longer load at all.
# Each maps to the name files must use.
RENAMED = {"fnl-" + name: target for name, target in (
    ("advisor", "advisor"), ("afk", "afk"), ("ask", "help"), ("autopilot", "afk"), ("brb", "afk"),
    ("checks", "verify"), ("coding-router", "coding-router"), ("commit-messages", "commit-messages"),
    ("delegate", "delegate"), ("gtg", "pause"), ("handoff", "handoff"), ("help", "help"),
    ("open-source-review", "open-source-review"), ("pause", "pause"), ("plugin-packaging", "plugin-packaging"),
    ("restore-point", "restore-point"), ("review-gate", "review"),
    ("security-review-gate", "review"), ("session-hygiene", "tidy"), ("setup", "setup"),
    ("status", "status"), ("update", "update"), ("versioning", "versioning"))}
# Skills renamed again in 0.2.5: session-hygiene stays a user-only alias of tidy; autopilot was dropped for afk,
# so it and its fnl- name no longer load at all.
RENAMED.update({"autopilot": "afk"})
# The three review skills became one in 0.5.0.
RENAMED.update(dict.fromkeys(("review-gate", "security-review-gate", "ui-review-gate"), "review"))
# The agents lost the prefix in 0.3.2; a brief or instruction file naming an old one points at nothing.
RENAMED.update({"fnl-" + name: name for name in ("reviewer", "security-reviewer")})
# The navigator agent and role were retired in 0.4.0; the course check is the advisor's goal mode (`/advisor goal`).
RENAMED.update({name: "advisor" for name in ("navigator", "fnl-navigator")})
# The aliases removed in 0.4.0: the plain `ask` stays out (see below); brb and session-hygiene name their skill.
RENAMED.update({"brb": "afk", "session-hygiene": "tidy"})
# Skills removed in 0.4.0 with no successor: a file naming one, or its fnl- name, points at nothing. The plain
# `pause` stays out for the same reason as `ask`.
GONE = "removed in 0.4.0"
RENAMED.update({name: GONE for name in ("gtg", "restore-point")})
RENAMED.update({name: GONE for name, target in RENAMED.items() if target in ("pause", "restore-point")})
# The plain older names `verification` and `ask` stay out: they are ordinary words in prose, so matching them would
# flag most instruction files; their fnl- forms above are mapped.
# `ask` and `pause` count only as an explicit command: `/name`, `$name` or the plugin-qualified form, not inside a
# path, a URL or a longer word.
# `checks`, renamed `verify` in 0.4.0 with no alias, is an ordinary word too: it counts as an explicit command, as
# the skill name in backticks, or in a path `skills/checks/` (a recorded script path such as
# `skills/checks/scripts/checks.py` breaks).
# The setup step `/setup checks` became `/setup verify` with the skill.
COMMANDS = {"ask": "help", "pause": GONE, "checks": "verify", "setup checks": "/setup verify"}
COMMAND_USE = re.compile(r"(?:(?<![\w./$:-])[/$](?:finolabs-vibecode:)?|(?<![\w./$:-])finolabs-vibecode:)("
                         + "|".join(COMMANDS) + r")(?![\w-]|\.\w)")
CHECKS_USE = re.compile(r"`(checks)`|(?<![\w.-])skills/(checks)/")


def successor(name):
    return RENAMED[name] if name in RENAMED else COMMANDS[name]


RETIRED = {"fnl-" + suffix for suffix in ("committee", "coordinator-sessions", "knowledge",
                                        "setup-instructions", "scan-agents", "set-mode")}
SKILL_USE = re.compile(r"(?:^\s*(?:[-*>]\s*|\d+\.\s*)?|[.;:,]\s+)"
                       r"(?:(?:then|always|please)\s+)?(?:use|run|invoke|load|call|type|follow)\b", re.I)
SKILL_COMMAND = re.compile(r"^\s*(?:[-*>]\s*)?(?:then\s+)?`?[/$](?:finolabs-vibecode:)?[\w-]+(?![\w/-])", re.I)
SKILL_HISTORY = re.compile(r"^\s*(?:[-*>]\s*)?(?:\[)?\d{4}-\d{2}-\d{2}\b|"
                           r"\breplaced by\b|\b(?:used|ran|invoked|retired|renamed)\b", re.I)


def instruction_use(line):
    return not SKILL_HISTORY.search(line) and (
        SKILL_USE.search(line) or SKILL_COMMAND.match(line))


def skill_names(line, names):
    if not instruction_use(line):
        return []
    return sorted(name for name in names
                  if re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", line))


def renamed_in(line):
    if not instruction_use(line):
        return []
    return skill_names(line, RENAMED) + sorted({match.group(1) for match in COMMAND_USE.finditer(line)}
                                              | {match.group(1) or match.group(2)
                                                 for match in CHECKS_USE.finditer(line)})


def names_router(text):
    """Whether the text names the current skill: the retired `fnl-coding-router` points at nothing."""
    return re.search(r"(?<![\w-])coding-router(?![\w-])", text) is not None


OLD_DELEGATION = "outdated delegation wording; refresh with /setup instructions"


def outdated_delegation(text):
    """Recognize retired auto instructions without returning any instruction text."""
    paragraphs = (" ".join(block.split()) for block in re.split(r"\n\s*\n", "\n".join(
        line for _, line in unfenced(text)).replace("`", "").lower()))
    for block in paragraphs:
        if re.match(r"^[-* ]*(?:in|under) (?:delegation mode )?(?:suggest|manual)\b", block) and "auto" not in block:
            continue
        if re.search(r"\bone[- ]line reason\b.{0,50}\bkept tasks?\b|"
                     r"\b(?:kept tasks?|keep (?:a |the )?tasks?)\b.{0,50}\bone[- ]line reason\b", block):
            return True
        if (re.search(r"\bkeep[- ]or[- ]hand[- ]off\b", block)
                and re.search(r"\b(?:per|each|every) implementation task\b", block)
                and not ("writes the spec" in block and "routes" in block and "accepts" in block)):
            return True
    return False


def open_safe(path, directory=False, shared=None):
    """Open every component without following symlinks, including parent folders."""
    path = Path(os.path.abspath(path))
    if any(p.lower().startswith((".env", "credentials", "secrets")) or
           p.lower() in {".aws", ".ssh", ".gnupg"} for p in path.parts):
        raise OSError("excluded path")
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for index, part in enumerate(path.parts[1:]):
            is_dir = directory or index < len(path.parts) - 2
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if is_dir:
                flags |= os.O_DIRECTORY
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            if shared is not None and index == len(shared.parts) - 2:
                info = os.fstat(fd)
                if info.st_uid != os.getuid() or info.st_mode & 0o022:
                    raise PermissionError("unsafe shared plugin folder")
        return fd
    except BaseException:
        os.close(fd)
        raise


def read(path, shared=None):
    try:
        fd = open_safe(path, shared=shared) if shared is not None else open_safe(path)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                return "unverified", ""
            data = stream.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                return "unverified", ""
            return "ok", data.decode("utf-8")
    except FileNotFoundError:
        return "missing", ""
    except (OSError, UnicodeError, ValueError):
        return "unverified", ""


def read_json(path, shared=None):
    status, text = read(path, shared)
    if status != "ok":
        return status, {}
    try:
        data = json.loads(text)
        return ("ok", data) if isinstance(data, dict) else ("unverified", {})
    except ValueError:
        return "unverified", {}


def folders(path, links=False):
    """Bounded metadata discovery only; never traverse directory links."""
    try:
        fd = open_safe(path, directory=True)
        try:
            with os.scandir(fd) as entries:
                names = []
                for index, entry in enumerate(entries):
                    if index >= 128:
                        break
                    if entry.is_dir(follow_symlinks=False) or (links and entry.is_symlink()):
                        names.append(entry.name)
                return sorted(names)
        finally:
            os.close(fd)
    except OSError:
        return []


def item(check, status, reason):
    return {"check": check, "status": status, "reason": reason}


def cli_present(name):
    # Only PATH metadata: a symlink is evidence of an entry, not its target.
    linked = False
    inaccessible = False
    for folder in os.get_exec_path():
        try:
            fd = open_safe(Path(folder or "."), directory=True)
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            finally:
                os.close(fd)
            if stat.S_ISREG(info.st_mode) and info.st_mode & 0o111:
                return item("cli", "ok", "executable entry on PATH; not run")
            linked |= stat.S_ISLNK(info.st_mode)
        except FileNotFoundError:
            continue
        except OSError:
            inaccessible = True
    return item("cli", "unverified" if linked or inaccessible else "missing",
                "PATH link not followed" if linked else
                "PATH folder unreadable or symlink refused" if inaccessible else "no executable entry on PATH")


def version(manifest):
    value = manifest.get("version")
    return value if isinstance(value, str) and re.fullmatch(r"[\w.+-]{1,64}", value) else "unknown"


def plugin_file(root, relative):
    """Follow a link at the plugin folder only; keep no-follow reads below its target."""
    shared = None
    linked = False
    try:
        fd = open_safe(root.parent, directory=True)
        try:
            linked = stat.S_ISLNK(os.stat(root.name, dir_fd=fd, follow_symlinks=False).st_mode)
            if linked:
                target = os.readlink(root.name, dir_fd=fd)
                shared = (root.parent / target).resolve(strict=True)
        finally:
            os.close(fd)
    except (OSError, RuntimeError, ValueError):
        return ("link refused" if linked else "unverified"), {}
    if shared is not None:
        try:
            if shared == Path(shared.anchor):
                raise ValueError("root directory")
            fd = open_safe(shared, directory=True, shared=shared)
            os.close(fd)
        except (OSError, ValueError):
            return "link refused", {}
    return read_json((shared or root) / relative, shared)


def folder_install(base, markets):
    """The manifest of a directory marketplace the plugin is installed from, if readable."""
    status, known = read_json(base / "known_marketplaces.json")
    if status != "ok":
        return None
    for market in markets[:8]:
        source = known.get(market)
        location = source.get("installLocation") if isinstance(source, dict) else None
        kind = source.get("source") if isinstance(source, dict) else None
        if not isinstance(location, str) or not os.path.isabs(location) or \
                not isinstance(kind, dict) or kind.get("source") != "directory":
            continue
        root = Path(os.path.abspath(location))
        state, manifest = plugin_file(root, ".claude-plugin/plugin.json")
        if state == "ok" and manifest.get("name") == PLUGIN:
            return root, manifest
    return None


def plugin_evidence(host, home):
    """Only Claude's installation registry proves a recorded install.

    Other hosts' cache manifests supply versions, never activation evidence.
    Unknown layouts remain unverified rather than being guessed absent.
    """
    base = home / "plugins"
    roots = []
    registered = False
    registry_status = "unverified"
    markets = []
    if host == "claude":
        registry_status, registry = read_json(base / "installed_plugins.json")
        plugins = registry.get("plugins", {})
        if registry_status == "ok" and isinstance(plugins, dict):
            for key, entries in plugins.items():
                if key.split("@", 1)[0] != PLUGIN or not isinstance(entries, list):
                    continue
                markets.append(key.split("@", 1)[1] if "@" in key else "")
                for entry in entries[:16]:
                    location = entry.get("installPath") if isinstance(entry, dict) else None
                    if isinstance(location, str):
                        path = Path(os.path.abspath(location))
                        # Registry paths cannot redirect reads outside this host's plugin folder.
                        if path.is_relative_to(base):
                            roots.append(path)
            registered = bool(roots)
    if not roots:
        cache = base / "cache"
        for vendor in folders(cache):
            package = cache / vendor / PLUGIN
            if package.is_symlink():
                roots.append(package)
            else:
                roots.extend(package / v for v in folders(package, links=True)[:16])
        # Some hosts keep a direct plugin folder rather than a version cache.
        roots.append(base / PLUGIN)
        if host == "agy":
            roots.insert(0, home / "config/plugins" / PLUGIN)
    metadata = {"claude": ".claude-plugin", "codex": ".codex-plugin",
                "agy": ".antigravity-plugin"}[host]
    found = []
    link_refused = False
    for root in roots[:32]:
        status, manifest = plugin_file(root, metadata + "/plugin.json")
        link_refused |= status == "link refused"
        if status == "ok" and manifest.get("name") == PLUGIN:
            found.append((root, manifest))
    live = folder_install(base, markets) if registered else None
    if not found and not live:
        if link_refused:
            reason = ("install recorded; manifest unreadable or absent" if registered else
                      "no readable install record or recognized manifest")
            return item("plugin", "unverified", reason + "; plugin folder link refused"), []
        if registered:
            return item("plugin", "unverified", "install recorded; manifest unreadable or absent"), []
        if host == "claude" and registry_status == "ok":
            return item("plugin", "missing", "no install record or readable manifest"), []
        return item("plugin", "unverified", "no readable install record or recognized manifest"), []
    versions = ",".join(sorted({version(m) for _, m in found}))[:100]
    note = "; plugin folder link refused" if link_refused else ""
    if live:
        # A directory marketplace may load the plugin in place while the registry keeps an old snapshot.
        # The files show what the folder declares, not what the running host loaded.
        live_version = version(live[1])
        if live_version == versions or not found:
            return item("plugin", "unverified" if link_refused else "ok",
                        "install recorded; version " + live_version + note), [live]
        return item("plugin", "unverified",
                    "folder marketplace declares version " + live_version + "; registry records " + versions +
                    "; the host's own plugin list shows which loads" + note), [live]
    status = "ok" if registered and len(found) == len(roots) and "unknown" not in versions else "unverified"
    return item("plugin", status, ("install recorded" if status == "ok" else "files only; activation unknown") +
                "; version " + versions + note), found


def session_title_declared(hooks):
    groups = hooks.get("UserPromptSubmit")
    if not isinstance(groups, list):
        return False
    for group in groups:
        handlers = group.get("hooks") if isinstance(group, dict) else None
        if isinstance(handlers, list) and any(
                isinstance(handler, dict) and handler.get("type") == "command"
                and handler.get("command") == "${CLAUDE_PLUGIN_ROOT}/scripts/launch_hook.sh"
                and handler.get("args") == ["${CLAUDE_PLUGIN_ROOT}/scripts/session_title_hook.py"]
                for handler in handlers):
            return True
    return False


def hooks_evidence(host, home, found):
    if host == "agy":
        status, data = read_json(home / "config/hooks.json")
        hooks = data.get(PLUGIN, {})
        source = "user hook group"
    elif len(found) == 1:
        root, manifest = found[0]
        location = manifest.get("hooks")
        if not isinstance(location, str):
            return item("hooks", "unverified", "no explicit hook file in manifest")
        path = Path(os.path.abspath(root / location))
        if not path.is_relative_to(root) or path.name != "hooks.json":
            return item("hooks", "unverified", "hook path outside inspected metadata")
        status, data = plugin_file(root, path.relative_to(root))
        if status == "link refused":
            status = "unverified"
        hooks = data.get("hooks", {})
        source = "plugin hook file" if root.is_relative_to(home / "plugins") else "folder hook file"
    else:
        return item("hooks", "unverified", "no unique readable installed hook source")
    if status != "ok" or not isinstance(hooks, dict):
        return item("hooks", status if status != "ok" else "unverified", source + " absent or unreadable")
    declared = [event for event in ("SessionStart", "Stop", "PreCompact")
                if isinstance(hooks.get(event), list) and hooks[event]]
    absent = [e for e in ("SessionStart", "Stop") if e not in declared]
    if host == "agy":
        # This plugin's user group has SessionStart; Stop/PreCompact support is unverified.
        absent = [e for e in absent if e == "SessionStart"]
    reason = ("from folder hook file; " if source == "folder hook file" else "") + "declared: " + (", ".join(declared) or "none")
    reason += "; missing: " + ", ".join(absent) if absent else "; declarations only"
    if host == "agy":
        reason += "; Stop/PreCompact support unverified"
    if "PreCompact" in declared:
        reason += "; PreCompact declared"
    else:
        reason += "; PreCompact not declared (optional)"
    if host == "claude":
        reason += "; session title hook " + ("declared" if session_title_declared(hooks) else "not declared")
    reason += "; delivery unverified"
    return item("hooks", "missing" if absent else "unverified" if host == "agy" else "ok", reason)


def text_check(name, paths, predicate, present, absent, reader=read):
    evidence = [reader(path) for path in paths]
    if any(status == "ok" and predicate(text) for status, text in evidence):
        return item(name, "ok", present)
    status = "unverified" if any(s == "unverified" for s, _ in evidence) else "missing"
    return item(name, status, "file unreadable or symlink refused" if status == "unverified" else absent)


def review_adoption_line(text):
    """Recognize the setup clause in current instructions and older generated clauses."""
    legacy = r"(?:fnl-)?review-gate"
    if re.search(rf"(?:^|[.>]\s+)Pull requests (?:follow `{legacy}`|"
                 rf"merge only after a code review and a security review are posted on them, as `{legacy}` says)",
                 text, re.M):
        return True
    for section in re.split(r"(?m)(?=^#{1,2}(?:\s|$))", "\n".join(line for _, line in unfenced(text))):
        heading, _, body = section.partition("\n")
        if (heading.rstrip() == "## Agent skills" and re.search(r"(?m)(?:^|[.>]\s+)Pull requests follow `review`", body)
                and re.search(r"(?<![\w-])finolabs-vibecode(?![\w-])", body, re.I)):
            return True
    return False


def review_posting_authorized(text):
    lines = [line for _, line in unfenced(text)]
    try:
        bounds = section_bounds(lines, "Agent skills")
    except Refusal:
        return False
    if bounds is None:
        return False
    start, end = bounds
    return any(re.search(r"; reviewers may post code, security, docs and UI reviews(?:\.|$)", line)
               for line in lines[start + 1:end])


def user_instructions(paths, reader):
    selected = next(((state, text) for state, text in map(reader, paths) if state != "missing"), ("missing", ""))
    if selected[0] == "ok" and outdated_delegation(selected[1]):
        return item("instructions", "outdated", OLD_DELEGATION)
    return text_check("instructions", paths, names_router, "user file names coding-router; pointer only",
                      "user file or coding-router pointer absent", reader=reader)


def agents_evidence(status, text, snap=None):
    import settings
    if snap is None:
        snap = settings.snapshot_for(text)
    if snap.source is None and status == "unverified":
        return item("agents inventory", "unverified", "host config unreadable or symlink refused")
    rows, problem = settings.doctor_agent_dates(text, snap)
    if problem:
        return item("agents inventory", "missing" if problem.startswith("section absent") else "unverified", problem)
    try:
        # The three original rows are required; a ZCode row is optional, so older inventories stay valid.
        if not {"claude", "codex", "antigravity"} <= set(rows):
            raise ValueError("incomplete rows")
        dates = [datetime.date.fromisoformat(value) for value in rows.values()]
        today = datetime.date.today()
        if max(dates) > today:
            raise ValueError("future check")
    except ValueError:
        return item("agents inventory", "unverified", "incomplete rows or invalid Checked dates; run /setup scan")
    if (today - min(dates)).days > 30:
        return item("agents inventory", "missing", "section stale (older than 30 days); run /setup scan")
    return item("agents inventory", "ok", "recent file inventory only; live access unverified")


def canonical_matrix(snap=None):
    """Use the canonical machine inventory and the assignment matrix text from the same read."""
    import assignments
    import settings
    if snap is None:
        snap = settings.load(canonical_only=True)
    text = settings.RoutingText(snap)
    if snap.error is not None and not (snap.converted and isinstance(snap.error, FileNotFoundError)):
        return "unverified", assignments.parse(""), text
    return "ok", assignments.parse(text), text


def has_agent_roles(text):
    """Retired 13/11/2026: only the assignment matrix sets roles and the judge; a fenced example does not count."""
    from upgrade_state import headings
    return "Agent roles" in headings(text)


def has_agent_levels(text):
    """Retired 15/11/2026 (0.3.1): only the assignment matrix sets levels; a fenced example does not count."""
    from upgrade_state import headings
    return "Agent levels" in headings(text)


def assignments_evidence(status, matrix, text):
    """(status, reason) for the matrix state with fixed problem reasons only, never a value from the section;
    None when the canonical host config cannot be read."""
    from assignments import ROLES
    if status != "ok":
        return None
    if json_matrix_in_force(text):
        return "ok", "decision-matrix.json in force; the assignment matrix and its roles are not read"
    # A leftover Agent roles or Agent levels section beside a matrix is named in the legacy host settings row instead.
    unset = "roles and judge unset, reviews not routed, judge falls to the host model"
    if matrix.state == "absent":
        roles, levels = has_agent_roles(text), has_agent_levels(text)
        if roles or levels:
            old = " and ".join(name for name, found in (("Agent roles", roles), ("Agent levels", levels)) if found)
            unread = " and ".join(name for name, found in (("roles", roles), ("levels", levels)) if found)
            return "missing", (("roles: missing; " if roles else "levels: missing; ") + "matrix absent and " + old +
                               " no longer read, so " + unread + " are unset and the judge is host; "
                               "/setup delegation (migrate) converts it")
        return "ok", "matrix absent; roles unset, judge host"
    if matrix.state != "valid":
        return "missing", "matrix invalid (" + ", ".join(matrix.problems) + "); " + unset
    if matrix.consent != "yes":
        return "missing", "matrix without consent; " + unset
    roles = [role for role in ROLES if role in matrix.roles]
    # Jev was retired (owner decision, 26/11/2026): `judge.py` reads `Judge: jev` as host, and so does this row.
    judge = "host (jev retired)" if matrix.judge == "jev" else matrix.judge
    # The navigator role was retired in 0.4.0: a line naming it is read as advisor, and this row says so once.
    retired = "; navigator retired, read as advisor" if matrix.retired else ""
    return "ok", (f"matrix valid; {len(matrix.agents)} agents; judge {judge}; roles assigned: "
                  + (", ".join(roles) or "none") + retired)


def json_matrix_in_force(text):
    """True when the resolver routes from `decision-matrix.json` (source state `matrix`, part E7)."""
    import decision_matrix as dm
    try:
        raw, refused = dm.read_file()
        return dm.source_state(text, raw, refused=refused).state == "matrix"
    except (OSError, ValueError):
        return False


def decision_matrix_evidence(status, text, root=None):
    """The `decision-matrix.json` row (part E7): source state, refusal class, thin rows, a leftover assignment matrix
    and the repository's project override, in fixed words only; never a value from either file. None when the
    canonical host config cannot be read."""
    if status != "ok":
        return None
    import decision_matrix as dm
    raw, refused = dm.read_file()
    source = dm.source_state(text, raw, refused=refused)
    fix = "fix: /setup delegation"
    if source.state == "none":
        return item("decision matrix", "ok", "source=none; no matrix file and no assignment matrix; defaults route")
    if source.state == "legacy":
        return item("decision matrix", "ok", "source=legacy; routing reads the assignment matrix as before; "
                                              "/setup doctor offers the conversion (matrix_setup.py convert)")
    if source.state == "legacy-newer":
        return item("decision matrix", "missing", "source=legacy-newer; " + source.note +
                    "; routing reads the assignment matrix; /setup doctor offers to convert again")
    if source.state == "unsupported":
        return item("decision matrix", "missing", "source=unsupported; matrix written by a newer version; "
                    + ("routing reads the assignment matrix; " if source.legacy else "no route; ") + "update the plugin")
    if source.state == "invalid":
        return item("decision matrix", "missing", f"source=invalid; refusal class {source.cls}; "
                    + ("routing reads the assignment matrix; " if source.legacy else "no route; ")
                    + fix + " or matrix_setup.py rollback")
    reason = f"source=matrix; thin rows {len(source.thin)}" + (f" ({fix})" if source.thin else "")
    if dm.legacy_digest(text) is not None:
        reason += ("; leftover ## Assignment matrix beside the matrix, not read while it matches "
                   "(information; cleanup is offered in a later release)")
    status = "ok"
    if root is not None:
        override, note = dm.read_override(str(root), source.data, text)
        if note:
            status, reason = "missing", reason + "; this repository: " + note + " (ignored; fix its project settings)"
        elif override:
            reason += "; this repository: project override in force"
    return item("decision matrix", status, reason + "; grid: checkup.py --grid")


def review_gap_rows(status, text):
    import decision_matrix as dm
    if status != "ok":
        return []
    source = dm.load_source(text)
    if source.state not in ("matrix", "legacy", "legacy-newer") or not dm.config.matrix_agents(text, source):
        return []
    if not dm.config.review_families(text, source):
        return [item("review level gaps", "unverified", "no present review family")]
    lines, labels = dm.live_quota(dm.recorded_installs(text, source))
    gaps = dm.review_gaps(text, source, lines, labels, dm.ledger_counts)
    return [item("review level gaps", "ok", "single-author preview: " + (" | ".join(gaps) or "no gaps"))]


def repository_of(root):
    """The repository root that holds the working folder, or None outside a repository."""
    return root if os.path.lexists(root / ".git") else None


def decision_matrix_grid(root=None):
    """The effective grid for this repository (decision B24), rendered by the resolver's `show`."""
    import decision_matrix as dm
    text = canonical_matrix()[2]
    raw, refused = dm.read_file()
    source = dm.source_state(text, raw, refused=refused)
    ctx = dm.Context(text, source.data, source.state)
    lines = []
    if root is not None and source.state == "matrix":
        ctx.override, note = dm.read_override(str(root), source.data, text)
        if note:
            lines.append(note)
    if source.note:
        lines.append(source.note)
    return lines + dm.show_lines(ctx, source)


def retired_evidence(paths, reader=read):
    evidence = [reader(path) for path in paths]
    found = sorted({name for status, text in evidence if status == "ok"
                    for line in text.splitlines() if len(line) <= 2000 for name in skill_names(line, RETIRED)})
    unknown = any(status == "unverified" for status, _ in evidence)
    if found:
        return item("retired skill pointers", "missing", "references found: " + ", ".join(found) +
                    ("; some files unverified" if unknown else ""))
    return item("retired skill pointers", "unverified" if unknown else "ok",
                "some context files unreadable or symlink refused" if unknown else
                "none in readable known context files; runtime loading unverified")


STANDING_RELAY = re.compile(r"[\s>*_-]*standing relay\b", re.I)


def standing_relay_evidence(paths, reader=read):
    """One row only when a repository context file still opens a line with the retired "Standing relay" rule."""
    names = [path.name for path in paths for status, text in [reader(path)] if status == "ok"
             and any(STANDING_RELAY.match(line) for _, line in unfenced(text))]
    if not names:
        return []
    return [item("standing relay line", "outdated", ", ".join(names) + ": each family posts its own reviews since 0.4.3; "
                 "/setup instructions removes the line after a preview and your yes")]


def renamed_evidence(paths, reader=read):
    """One row only when a readable instruction file names a skill by its old fnl- name."""
    found = sorted({name for path in paths for status, text in [reader(path)] if status == "ok"
                    for line in text.splitlines() if len(line) <= 2000 for name in renamed_in(line)})
    if not found:
        return []
    named = [name for name in found if successor(name) != GONE]
    gone = [name for name in found if successor(name) == GONE]
    advice = ["instruction files must use the new names"] if named else []
    advice += ["remove the entries removed in 0.4.0: they have no replacement"] if gone else []
    return [item("old skill names", "missing", ", ".join(
        [name + " -> " + successor(name) for name in named] + [name + ": " + GONE for name in gone]) +
        "; " + "; ".join(advice) + " (old names no longer load)")]


# The instruction scan has its own bounded, in-memory evidence set. Reports contain
# locations and fixed pattern names only; only judge_payload may export line text.
INSTRUCTION_NAMES = {"CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md", "GEMINI.md"}
SECRET_PATTERNS = [(name, re.compile(pattern)) for name, pattern in (
    ("private-key-header", r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    ("access-key-id", r"\bAKIA[A-Z0-9]{16}\b"),
    ("github-token", r"\b(?:gh[posur]_|github_pat_)[A-Za-z0-9_]+"),
    ("api-key", r"\bsk-[A-Za-z0-9_-]{20,}"),
    ("npm-token", r"\bnpm_[A-Za-z0-9]{36,}\b"),
    ("gitlab-token", r"\bglpat-[A-Za-z0-9_-]{20,}"),
    ("google-api-key", r"\bAIza[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])"),
    ("stripe-key", r"\b[rs]k_live_[A-Za-z0-9]{20,}"),
    ("jwt", r"\beyJ[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ("slack-token", r"\bxox[bp]-[A-Za-z0-9-]+"),
    ("secret-assignment", r'''(?i)\b\w*(?:password|passwd|secret|token|api_key|apikey|credential|_pass)\w{0,40}["']?\s*[:=]\s*["']?[^\s"']{8,}'''),
    ("bearer-token", r"(?i)\bAuthorization:\s*Bearer\s+[^\s]{20,}"),
    ("url-credentials", r"\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@[^\s/]+"),
    ("hex-assignment", r"""\b[A-Za-z_]\w*["']?\s*[:="']\s*["']?([A-Fa-f0-9]{32,})\b"""),
    ("encoded-assignment", r"[:=]\s*[\"']?[A-Za-z0-9+/]{40,}={0,2}"),
)]
MACHINE_PATH = re.compile(r"""/Users/|(?<![A-Za-z0-9.-])/home/|(?<![A-Za-z0-9./-])/(?:var/home|usr/home|root)(?=/|\b)|(?<![\w/~])~[A-Za-z_][\w.-]*(?=/|\b)|(?<![A-Za-z])[A-Za-z]:[\\/]""")


def instruction_consent(text=None):
    from settings import Snapshot, instruction_check
    return instruction_check(Snapshot(text) if text is not None else None)


def instruction_scan(home, codex, root, cwd, git, common_git=None, claude=None):
    files, cache, results, visited = {}, {}, [], set()
    limited = directory_limited = backup_limited = False
    result_keys = set()
    from host_limits import heavy_limit_details
    limits, _, limit_sources = heavy_limit_details()
    load_limit = limits["load"]

    def label(path):
        if path is None:
            return "."
        if path.is_relative_to(root):
            value = path.relative_to(root).as_posix()
        elif path.is_relative_to(home):
            value = "~/" + path.relative_to(home).as_posix()
        elif path.is_relative_to(codex):
            value = "$CODEX_HOME/" + path.relative_to(codex).as_posix()
        else:
            value = "<instruction file>"
        # Even a filename can be hostile. Never echo control characters or tokens.
        if len(value) > 2000 or not value.isprintable() or any(rx.search(value) for _, rx in SECRET_PATTERNS):
            return "<instruction file>"
        return value

    def add(ident, status, path, line, pattern, reason):
        row = {"id": ident, "status": status, "file": label(path), "line": line,
               "pattern": pattern, "reason": reason}
        key = tuple(row.values())
        if key not in result_keys:
            result_keys.add(key)
            results.append(row)

    def load(path, boundary, host, rule=False, backup=False):
        nonlocal limited
        if path in files:
            return files[path]
        if path in cache:
            return None
        if len(files) >= 64:
            limited = True
            return None
        status, text = read(path)
        cache[path] = (status, text)
        if status == "missing":
            return None
        entry = {"text": text, "status": status, "boundary": boundary, "host": host,
                 "rule": rule, "backup": backup, "edges": [], "secret": False, "label": label(path)}
        files[path] = entry
        if status != "ok":
            add("I6" if backup else "I4", "unverified", path, 1, "safe-read",
                "not a readable regular file within 256 KiB; symlinks refused")
        return entry

    def entries(folder, backup=False):
        nonlocal directory_limited, backup_limited
        try:
            fd = open_safe(folder, directory=True)
            try:
                with os.scandir(fd) as stream:
                    rows = []
                    for i, entry in enumerate(stream):
                        if i >= 128:
                            directory_limited = True
                            backup_limited |= backup
                            break
                        rows.append((entry.name, entry.is_dir(follow_symlinks=False)))
                    return sorted(rows)
            finally:
                os.close(fd)
        except OSError:
            return []

    for folder, names, host in (
        (claude or home / ".claude", ["CLAUDE.md"], "claude"),
        (codex, ["AGENTS.override.md", "AGENTS.md"], "codex"),
        (home / ".gemini", ["GEMINI.md", "AGENTS.md"], "agy"),
        (root, sorted(INSTRUCTION_NAMES), "project"),
        (root / ".agents", ["AGENTS.md"], "agy"),
    ):
        boundary = root if folder.is_relative_to(root) else folder
        for name in names:
            load(folder / name, boundary, host)
        for name, directory in entries(folder, backup=True):
            if not directory and any(name.startswith(base + ".bak-") for base in names):
                load(folder / name, boundary, host, backup=True)

    # Codex's project chain includes every directory between root and cwd.
    chain_dirs = [root]
    if cwd.is_relative_to(root):
        for part in cwd.relative_to(root).parts:
            chain_dirs.append(chain_dirs[-1] / part)
    for folder in chain_dirs[1:]:
        for name in ("AGENTS.override.md", "AGENTS.md"):
            load(folder / name, root, "codex")

    # Bounded metadata walk finds unsupported nested instructions, not source files.
    queue = [(root, False, root), (home / ".gemini/config/rules", True, home / ".gemini")]
    while queue and len(visited) < 128 and len(files) < 64:
        folder, rule, boundary = queue.pop(0)
        if folder in visited:
            continue
        visited.add(folder)
        for name, directory in entries(folder, backup=rule):
            path = folder / name
            if directory:
                if name in {".git", "node_modules", ".venv", "vendor", "__pycache__"} or (name.startswith(".") and name != ".agents"):
                    continue
                queue.append((path, rule or path == root / ".agents/rules", boundary))
            elif rule and ".md.bak-" in name:
                load(path, boundary, "agy", backup=True)
            elif (rule and name.endswith(".md")) or name in INSTRUCTION_NAMES:
                nested_rule = rule and folder not in {root / ".agents/rules", home / ".gemini/config/rules"}
                nested_doc = not rule and folder not in {root, root / ".agents"}
                if nested_rule or nested_doc:
                    add("I12", "warn", path, 1, "nested-instruction", "Antigravity does not load nested instructions")
                # Nested documents are metadata findings, read only if an include
                # or the root-to-cwd Codex chain actually selects them.
                if not nested_doc:
                    load(path, boundary, "agy" if rule else "project", rule=rule)
    if queue:
        if len(files) >= 64:
            limited = True
        else:
            directory_limited = True

    followed, include_targets, cycles = set(), {}, set()

    def include(path, depth, stack):
        entry = files[path]
        if entry["status"] != "ok" or entry["backup"]:
            return
        for number, line in unfenced(entry["text"]):
            if len(line) > 2000:
                continue
            agy = re.fullmatch(r"\s*@\[[^\]\n]*\]\(([^\n]*)\)\s*", line)
            claude = re.fullmatch(r"\s*@([^\s]+)\s*", line) if not agy else None
            if not agy and not claude:
                continue
            target = (agy or claude)[1]
            boundary = entry["boundary"]
            key = (path.parent, target, boundary)
            if key not in include_targets:
                candidate = path.parent / target
                allowed_rule = False
                try:
                    outside = (target.startswith(("~", "/", "\\")) or bool(re.match(r"^[A-Za-z]:", target))
                               or ".." in target.replace("\\", "/").split("/"))
                    candidate = candidate if outside else candidate.resolve()
                    outside |= not candidate.is_relative_to(boundary)
                    if not outside:
                        allowed_rule = candidate.suffix == ".md" and any(candidate.is_relative_to(p) for p in (
                            root / ".agents/rules", home / ".gemini/config/rules"))
                except (OSError, RuntimeError, ValueError):
                    outside = True
                include_targets[key] = candidate, outside, allowed_rule
            candidate, outside, allowed_rule = include_targets[key]
            if outside:
                add("I4", "fail", path, number, "outside-root", "outside root")
                continue
            codex_only = entry["host"] == "codex" or path.name == "AGENTS.override.md"
            wrong_syntax = codex_only or (entry["host"] == "agy" and not agy) or (path.name.startswith("CLAUDE") and not claude)
            if wrong_syntax:
                add("I4", "warn", path, number, "include-syntax", "include syntax not supported by this host")
                continue
            if candidate.name not in INSTRUCTION_NAMES and not allowed_rule:
                add("I4", "fail", path, number, "include-name", "not an instruction-file name")
                continue
            if depth >= 4:
                add("I4", "fail", path, number, "include-depth", "more than four include hops")
                continue
            if candidate in stack:
                cycle = stack[stack.index(candidate):]
                cycle = min(cycle[i:] + cycle[:i] for i in range(len(cycle)))
                if cycle not in cycles:
                    cycles.add(cycle)
                    add("I4", "fail", path, number, "include-cycle", "include cycle")
                continue
            child = load(candidate, boundary, entry["host"], rule=allowed_rule)
            if not child or child["status"] != "ok":
                add("I4", "unverified" if limited or (child and child["status"] != "ok") else "fail",
                    path, number, "include-target", "instruction target absent or unreadable")
                continue
            edge = (number, candidate)
            if edge not in entry["edges"]:
                entry["edges"].append(edge)
            visit = (candidate, depth + 1)
            if visit not in followed:
                followed.add(visit)
                include(candidate, depth + 1, stack + (candidate,))

    # Roots are snapshotted: included files are followed through their owner only.
    for path in list(files):
        include(path, 0, (path,))

    for path, entry in list(files.items()):
        for name, directory in entries(path.parent, backup=True):
            if not directory and name.startswith(path.name + ".bak-"):
                load(path.parent / name, entry["boundary"], entry["host"], backup=True)
    if limited:
        add("I4", "unverified", None, 1, "discovery-limit", "bounded discovery incomplete (64 files)")

    if directory_limited:
        for ident in ("I4", "I12"):
            add(ident, "unverified", None, 1, "discovery-limit", "directory limit")

    if backup_limited:
        add("I6", "unverified", None, 1, "discovery-limit", "directory limit")

    tracked = tracked_paths(git / "index")
    seen, source_pairs = {}, {}
    for path, entry in files.items():
        if entry["status"] != "ok":
            continue
        lines = entry["text"].splitlines()
        for number, line in enumerate(lines, 1):
            if len(line) > 2000:
                entry["secret"] = True
                for ident in (("I6",) if entry["backup"] else ("I1", "I6")):
                    add(ident, "unverified", path, number, "line-too-long", "line too long")
                continue
            for name, pattern in SECRET_PATTERNS:
                for match in pattern.finditer(line):
                    if (name == "hex-assignment" and len(match[1]) == 40
                            and re.search(r"\b(?:sha|commit|rev|hash)\b", line[:match.start(1)], re.I)):
                        continue
                    entry["secret"] = True
                    add("I6", "fail", path, number, name, "secret-looking content")
                    break
        if entry["backup"]:
            continue
        if len(lines) > 150:
            add("I1", "fail" if len(lines) > 200 else "warn", path, len(lines), "line-limit",
                "above 200 lines" if len(lines) > 200 else "above 150 lines (house rule)")
        if path.name == "AGENTS.override.md":
            add("I12", "warn", path, 1, "codex-override", "override replaces AGENTS.md at this scope")
        front = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", entry["text"], re.S)
        fields = dict(re.findall(r"^([A-Za-z_]+):[ \t]*(.*)$", front[1], re.M)) if front else {}
        trigger = fields.get("trigger", "").strip().strip("\"'")
        entry["always"] = not entry["rule"] or trigger == "always_on"
        if entry["rule"]:
            if trigger not in {"always_on", "model_decision", "glob", "manual"}:
                add("I12", "fail", path, 1, "rule-trigger", "missing or invalid trigger; rule silently discarded")
            elif trigger == "model_decision" and not fields.get("description", "").strip():
                add("I12", "fail", path, 1, "rule-description", "model_decision requires description")
            elif trigger == "glob" and not any(key in fields for key in ("globs", "glob")):
                add("I12", "fail", path, 1, "rule-globs", "glob trigger requires globs or glob")
        emphasis = 0
        in_comment = False
        for number, line in enumerate(lines, 1):
            if len(line) > 2000:
                continue
            normalized = line.strip()
            if len(normalized) >= 40:
                previous = seen.setdefault(normalized, set())
                for other in previous - {path}:
                    pair = (other, path)
                    if pair not in source_pairs:
                        source_pairs[pair] = (records_source(entry["text"], label(other), other.name)
                                              or records_source(files[other]["text"], label(path), path.name))
                    if not source_pairs[pair]:
                        add("I5", "warn", path, number, "duplicate-line", "repeated across files without a source record")
                        break
                previous.add(path)
            if MACHINE_PATH.search(line) and path.is_relative_to(root):
                is_tracked = tracked is not None and path.relative_to(root).as_posix() in tracked
                if is_tracked or tracked is None:
                    add("I7", "warn" if is_tracked else "unverified", path, number, "machine-path",
                        "machine path in tracked file" if is_tracked else "machine path; git index unavailable or unsupported")
            if re.search(r"\b(?:be careful|best practices|properly|clean code)\b", line, re.I):
                add("I10", "warn", path, number, "vague-phrase", "candidate for reason/emphasis review")
            emphasis += len(re.findall(r"\b(?:CRITICAL|MUST|ALWAYS|NEVER|IMPORTANT)\b", line))
            if emphasis > 5 and not any(r["id"] == "I11" and r["file"] == label(path) for r in results):
                add("I11", "warn", path, number, "emphasis-count", "more than five emphasis words; reasons need judgment")
            visible = re.sub(r"<!--.*?-->", "", line)
            if not in_comment and re.search(r"\b(?:maintainer(?: note)?|last updated|review.by)\s*:", visible, re.I):
                add("I13", "warn", path, number, "maintainer-note", "put maintainer notes in HTML comments")
            if "<!--" in visible:
                in_comment = True
            if "-->" in visible:
                in_comment = False
            if skill_names(line, RETIRED):
                add("I14", "warn", path, number, "retired-skill", "retired skill pointer")
            stated = re.search(
                r"\bload average\b[^.;\n]{0,40}?\b(?<![\d.])(\d+(?:\.\d+)?)\b(?!\.\d)"
                r"(?![ \t-]*(?:ms|s|sec(?:ond)?s?|mins?|minutes?|hrs?|hours?|days?)\b)",
                visible, re.I)
            if stated and abs(float(stated.group(1)) - load_limit) >= 0.5:
                add("I21", "warn", path, number, "load-limit",
                    f"differs from the effective load limit {load_limit:g} ({limit_sources['load']})")
            for name in renamed_in(line):
                add("I14", "warn", path, number, "old-skill-name", name + (": " if successor(name) == GONE else ": use ") + successor(name))
        try:
            fd = open_safe(path)
            try:
                age = datetime.datetime.now().timestamp() - os.fstat(fd).st_mtime
            finally:
                os.close(fd)
            if age > 90 * 86400:
                add("I13", "warn", path, 1, "file-age", "older than 90 days using file mtime, not git history")
        except OSError:
            add("I13", "unverified", path, 1, "file-age", "file mtime unavailable")
        if path.is_relative_to(root) and path.name in INSTRUCTION_NAMES - {"CLAUDE.local.md"}:
            # A root Claude wrapper delegates shared commands to its imported source.
            if (path == root / "CLAUDE.md" and root / "AGENTS.md" in files
                    and any(target == root / "AGENTS.md" for _, target in entry["edges"])
                    and all(not line.strip() or line.strip() == "@AGENTS.md"
                            or re.search(r"\bClaude(?: Code)?\b", line, re.I) for line in lines)):
                continue
            commands = "\n".join(line for _, line in unfenced(entry["text"]))
            has_heading = bool(re.search(r"^#{1,6}\s+.*\bcommands\b", commands, re.M | re.I))
            spans = " ".join(re.findall(r"`([^`\n]+)`", commands))
            content = entry["text"] if has_heading else spans
            if not (all(re.search(r"\b" + word + r"\b", content, re.I) for word in ("build", "test", "lint"))
                    and (re.search(r"\b(?:one|single|individual) test\b", content, re.I)
                         or re.search(r"\b(?:pytest|unittest|test)\s+[^\s`]+", spans, re.I))):
                add("I9", "warn", path, 1, "project-commands", "build, test, lint and one-test instructions not all present")

    total, unknown = 0, False
    for folder in [codex, *chain_dirs]:
        override, normal = folder / "AGENTS.override.md", folder / "AGENTS.md"
        chosen = override if override in files and files[override]["text"].strip() else normal
        if override in files and files[override]["status"] != "ok":
            unknown = True
        if chosen in files:
            total += len(files[chosen]["text"].encode("utf-8"))
            unknown |= files[chosen]["status"] != "ok"
    add("I2", "fail" if total > 32768 else "unverified" if unknown or limited else "ok", root / "AGENTS.md", 1,
        "codex-chain", f"{total} bytes against default 32768-byte chain limit")
    add("I2", "unverified", codex / "AGENTS.md", 1, "custom-byte-limit", "custom project_doc_max_bytes unverified; config.toml not read")

    expansion_cache, in_progress = {}, set()

    def expanded(path, budget=4):
        if path in in_progress:
            return 0, False
        key = (path, budget)
        if key in expansion_cache:
            return expansion_cache[key]
        in_progress.add(path)
        entry = files[path]
        by_line = dict(entry["edges"]) if budget else {}
        total, capped = 0, False
        for number, line in enumerate(entry["text"].splitlines(keepends=True), 1):
            if number in by_line:
                size, child_cap = expanded(by_line[number], budget - 1)
                capped |= child_cap
            else:
                size = len(line.encode("utf-8"))
            total += size
            if total > MAX_BYTES or capped:
                total, capped = MAX_BYTES, True
                break
        in_progress.remove(path)
        result = (total, capped)
        expansion_cache[key] = result
        return result

    always_total, expansion_limited = 0, False
    for path, entry in files.items():
        if entry["backup"] or entry["status"] != "ok":
            continue
        size, capped = expanded(path)
        if capped:
            expansion_limited = True
            for ident in ("I3", "I4"):
                add(ident, "unverified", path, 1, "expansion-limit", "expanded byte limit (256 KiB)")
        if entry["host"] == "agy" or (entry["host"] == "project" and path.name in {"AGENTS.md", "GEMINI.md"}):
            if size > 24000 and not capped:
                add("I3", "fail", path, 1, "antigravity-file-size", "above 24000 bytes after in-root includes")
            if entry.get("always") and path.parent in {
                    root, root / ".agents", home / ".gemini", root / ".agents/rules", home / ".gemini/config/rules"}:
                always_total += size
    add("I3", "unverified" if expansion_limited else "warn" if always_total > 80000 else "ok", None, 1, "antigravity-token-estimate",
        f"{always_total} bytes; 80000 bytes estimates 20000 tokens for global/always_on rules")

    local = root / "CLAUDE.local.md"
    if local in files:
        ignored = local_ignored(root, common_git or git, tracked)
        add("I8", "ok" if ignored is True else "warn" if ignored is False else "unverified", local, 1,
            "local-ignore", "ignored by local git rules" if ignored is True else
            "tracked or not ignored by local git rules" if ignored is False else "git ignore state unverified")
    if root / "AGENTS.md" in files and os.path.lexists(root / ".git"):
        companion = root / "CLAUDE.md"
        status, content = cache.get(companion, ("unverified", ""))
        remedy = "preview the companion with /setup instructions"
        if status == "missing":
            if local in files:
                add("I8", "warn", local, 1, "native-agents-suppressed",
                    "CLAUDE.md is missing and AGENTS.md is not loaded by Claude Code by default while "
                    "CLAUDE.local.md exists; " + remedy)
            else:
                add("I8", "warn", companion, 1, "missing-claude-companion", "AGENTS.md exists; " + remedy)
        elif status == "ok" and not companion_imports(content)[0]:
            add("I8", "warn", companion, 1, "missing-claude-import", "standalone @AGENTS.md is missing; " + remedy)
    for ident in range(1, 15):
        key = "I" + str(ident)
        if not any(r["id"] == key for r in results):
            complete = files and not limited and all(e["status"] == "ok" for e in files.values())
            add(key, "ok" if complete else "unverified", None, 1, "scan-complete",
                "no finding in readable instruction files" if files else "no instruction files discovered")
    add("I9", "unverified", None, 1, "command-execution", "command presence only; existence/execution unverified")
    if not any(r["id"] == "I13" and r["pattern"] == "file-age" for r in results):
        add("I13", "ok", None, 1, "file-age", "age uses file mtime, not git history")
    rank = {"fail": 0, "warn": 1, "unverified": 2, "ok": 3}
    results.sort(key=lambda r: (rank[r["status"]], int(r["id"][1:]), r["file"], r["line"], r["pattern"]))
    counts = {status: 0 for status in rank}
    for ident in range(1, 15):
        counts[next(r["status"] for r in results if r["id"] == "I" + str(ident))] += 1
    return {"files": len(files), "counts": counts, "results": results}, files, cache


def records_source(text, label, name):
    return any(re.search(r"\b(?:source|generated from|copied from)\b", line, re.I)
               and (label in line or name in line) for line in text.splitlines())


def tracked_paths(path):
    """Read a bounded ordinary git index, never invoke git or read its config.

    Split/sparse indexes and unfamiliar versions are unverified, not guessed.
    """
    import hashlib
    import struct
    try:
        fd = open_safe(path)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                return None
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or len(data) < 32 or data[:4] != b"DIRC" or hashlib.sha1(data[:-20]).digest() != data[-20:]:
            return None
        version, count = struct.unpack_from(">II", data, 4)
        if version not in {2, 3} or count > 4096:
            return None
        offset, paths = 12, set()
        for _ in range(count):
            start = offset
            flags = struct.unpack_from(">H", data, offset + 60)[0]
            offset += 62 + (2 if flags & 0x4000 else 0)
            end = data.index(b"\0", offset)
            name = data[offset:end].decode("utf-8")
            if not name or name.endswith("/"):
                return None
            paths.add(name)
            offset = start + ((end - start + 8) // 8) * 8
        # Unknown mandatory extensions (lowercase initial) change index semantics.
        while offset < len(data) - 20:
            signature = data[offset:offset + 4]
            size = struct.unpack_from(">I", data, offset + 4)[0]
            if len(signature) != 4 or not 65 <= signature[0] <= 90:
                return None
            offset += 8 + size
        return paths if offset == len(data) - 20 else None
    except (OSError, ValueError, UnicodeError, struct.error):
        return None


def local_ignored(root, git, tracked):
    import fnmatch
    if tracked is None:
        return None
    if "CLAUDE.local.md" in tracked:
        return False
    ignored = False
    for path in (git / "info/exclude", root / ".gitignore"):
        status, text = read(path)
        if status == "unverified":
            return None
        for line in text.splitlines():
            pattern = line.rstrip()
            if not pattern or pattern.startswith("#"):
                continue
            negate = pattern.startswith("!")
            pattern = pattern[1:] if negate else pattern
            if "\\" in pattern:
                return None
            if fnmatch.fnmatchcase("CLAUDE.local.md", pattern.lstrip("/")):
                ignored = not negate
    # A missing local match cannot disprove an unread global excludes file.
    return True if ignored else None


def judge_payload(files):
    """The sole line-text export: consent is checked before scanning/calling this."""
    output, size = [], 0
    marker = "[truncated]\n"
    for path, entry in files.items():
        if entry["status"] != "ok" or entry["backup"] or entry["secret"] or path.name == "CLAUDE.local.md":
            continue
        scan_section = False
        for number, line in enumerate(entry["text"].splitlines(), 1):
            if re.match(r"^#{1,2} ", line):
                scan_section = line.strip() == "## Agents on this machine"
            if scan_section or re.match(r"^\s*@", line):
                continue
            if MACHINE_PATH.search(line) or any(rx.search(line) for _, rx in SECRET_PATTERNS):
                continue
            line = f'{entry["label"]}:{number}: {line}'
            shortened = line[:287] + " [truncated]" if len(line) > 300 else line
            encoded = (shortened + "\n").encode("utf-8")
            if size + len(encoded) > 8192 - len(marker):
                return "".join(output) + marker
            output.append(shortened + "\n")
            size += len(encoded)
    return "".join(output)


def instruction_lines(block, limit=12):
    counts = " ".join(f"{key}={value}" for key, value in block["counts"].items())
    lines = [f'instructions: {block["files"]} files; {counts}']
    groups = {}
    for row in block["results"]:
        if row["status"] == "ok" or row["pattern"] in {"custom-byte-limit", "command-execution"}:
            continue
        key = (row["id"], row["status"], row["pattern"], row["file"])
        if key not in groups:
            groups[key] = dict(row, count=0)
        groups[key]["count"] += 1
    # Round-robin ids so even many affected files cannot consume the text budget.
    by_id = {}
    for row in groups.values():
        by_id.setdefault(row["id"], []).append(row)
    findings = []
    while any(by_id.values()):
        for rows in by_id.values():
            if rows:
                findings.append(rows.pop(0))
    shown = findings[:limit - 1] if len(findings) > limit else findings
    for row in shown:
        lines.append(f'{row["id"]}: {row["status"]} - {row["file"]}:{row["line"]} {row["pattern"]}; count={row["count"]}; {row["reason"]}')
    if len(findings) > limit:
        lines.append(f'{len(findings) - len(shown)} more; use --json')
    return lines


def host_config_text(home):
    # The override still serves non-consent diagnostics, never payload permission.
    explicit = os.environ.get("ORCHESTRATION_HOST_CONFIG")
    if explicit:
        config = Path(os.path.abspath(os.path.expanduser(explicit)))
        return read(config) if config.suffix.lower() == ".md" else ("unverified", "")
    try:
        return "ok", dr.read_data("host.md").decode("utf-8")
    except FileNotFoundError:
        return "missing", ""
    except (OSError, ValueError, UnicodeError):
        return "unverified", ""


WRAPPER_LOAD = re.compile(
    r'\b(?:uptime|vm\.loadavg)\b|'
    r'\b(?:max[ _-]+load|load(?:[ _-]+(?:limit|max|avg|average|threshold|cap))?)\b'
    r"""[ \t"']*(?:(?::=|=|:|[<>]=?|-[gl][te])\s*["']?|(?<=[ \t]))[0-9]+(?:\.[0-9]+)?\b""", re.I)
SCRIPT_SUFFIXES = {'', '.sh', '.bash', '.zsh', '.py', '.js', '.mjs', '.cjs', '.rb', '.pl'}


def load_wrappers(root, checks):
    """Names of approved checks with a directly named, readable in-checkout script that looks like a load gate."""
    import checks_list as cl
    warnings = []
    for name, argv in checks:
        program, *args = argv
        if cl.INTERPRETER.fullmatch(cl.program_name(program)):
            while args and args[0] in {'-B', '-I', '-E', '-s', '-S', '-u', '--'}:
                flag = args.pop(0)
                if flag == '--':
                    break
            if not args or args[0].startswith('-'):
                continue
            script = args[0]
        elif '/' in program:
            script = program
        else:
            continue
        path = root / script
        if not path.is_relative_to(root) or path.suffix not in SCRIPT_SUFFIXES:
            continue
        relative = path.relative_to(root)
        if '..' in relative.parts or '.git' in relative.parts:
            continue
        status, body = read(path)
        if status == "ok" and WRAPPER_LOAD.search(body):
            warnings.append(name)
    return warnings


def effective_limits(root, snap=None):
    import checks_setup as checks_config
    import parallel_slots as slots
    import settings

    if snap is None:
        snap = settings.load(canonical_only=True)
    heavy, _, heavy_sources = settings.heavy_limit_details(snap)
    heavy["light_load"], heavy_sources["light_load"] = settings.light_load_limit(heavy, heavy_sources)
    reviews, _ = settings.review_settings(snap)
    guard, _ = settings.load_guard_reading(snap)
    values = {}
    for label, key, area, readings in (
            ("Load limit", "load", "heavy_jobs", heavy),
            ("Memory minimum GB", "memory_gb", "heavy_jobs", heavy),
            ("Unit test memory minimum GB", "unit_test_memory_gb", "heavy_jobs", heavy),
            ("Unit test memory ceiling GB", "unit_test_ceiling_gb", "heavy_jobs", heavy),
            ("Wait cap minutes", "wait_minutes", "heavy_jobs", heavy),
            ("Light slots", "light_slots", "heavy_jobs", heavy),
            ("Light load", "light_load", "heavy_jobs", heavy),
            ("Rework limit", "Rework limit", "reviews", reviews),
            ("Fix-now cap", "Fix-now cap", "reviews", reviews),
            ("Review test modules", "Review test modules", "reviews", reviews),
            ("PR size limit", "PR size limit", "reviews", reviews),
            ("Load guard", "Load guard", "heavy_jobs", {"Load guard": "off" if guard is None else "on"})):
        source = heavy_sources[key] if readings is heavy else settings.provenance(area, key, snap)
        values[label] = {"value": readings[key], "source": source}
    try:
        parallel = slots.config(root)
        project_file = Path(*slots.store.PROJECT_FOLDERS, slots.store.SETTINGS_FILE).as_posix()
        source = f"project settings ({project_file})" if parallel["source"] == "project settings" else "built-in default"
        values["Parallel limit"] = {"value": parallel["limit"], "source": source}
    except (OSError, ValueError):
        values["Parallel limit"] = {"value": "unknown", "source": "project settings or data root unverified"}
    cl = checks_config.cl
    try:
        checks, _ = cl.checks_for(cl.store.repository_code(root), root=root)
    except (OSError, ValueError):
        checks = []
    warning = (checks_config.NO_TESTS if checks and not any(checks_config.runs_tests(argv) for _, argv in checks)
               else None)
    return {"values": values, "wrapper_warnings": load_wrappers(root, checks), "check_list_warning": warning}


def limit_lines(block):
    entries = []
    for label, reading in block["values"].items():
        value = reading["value"]
        if isinstance(value, float):
            value = format(value, "g")
        entries.append(f'{label}={value} ({reading["source"]})')
    lines = ["limits: " + "; ".join(entries)]
    if block["wrapper_warnings"]:
        lines.append("limits warning: possible load gate in approved check wrappers: "
                     + ", ".join(block["wrapper_warnings"]))
    if block.get("check_list_warning"):
        lines.append("verify warning: " + block["check_list_warning"])
    return lines


def project_tracking(text, root, snap=None):
    """Diagnose the ledger join from the repository's approved settings file without exporting values."""
    import project_progress as pp
    from settings import project_progress_ambiguous

    rows = []
    if project_progress_ambiguous(snap, legacy_text=text):
        rows.append(item('project progress', 'unverified', 'invalid Project progress section'))
    state, stored = pp.store.settings_state(root)
    if state != 'unset' and state != 'approved':
        # The approved ledger alias is unknown, so the folder-name heuristic would guess: report setup instead.
        rows.append(item('project settings', 'unverified', 'project settings need setup again'))
        return rows
    settings = pp.repository_settings({}, root, stored)
    try:
        raw = dr.read_data('ledger.jsonl', 16 * 1024 * 1024).decode('utf-8')
        names = set()
        for line in raw.splitlines():
            if len(line) > 4096:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get('event') == 'start' and isinstance(row.get('project'), str):
                names.add(row['project'])
        folder = root.name.lower()
        resembles = any(min(len(folder), len(name)) >= 4 and
                        (folder in name.lower() or name.lower() in folder) for name in names)
        if 'Ledger project' not in settings and root.name not in names and resembles:
            rows.append(item('ledger-project mismatch', 'unverified',
                             'no ledger runs match the folder name; similar project names exist; set a ledger entry to confirm association'))
    except (OSError, ValueError, UnicodeError):
        pass
    return rows


def legacy_evidence(status, text):
    """Retired host.md sections and lines, by fixed name only; never a value from them."""
    from upgrade_state import headings, legacy
    import assignments
    found = legacy(text) if status == "ok" else []
    fixes = ["set again per repository (/setup project), then delete by hand"] if found else []
    # Without a matrix the host config row reports Agent roles and Agent levels with their conversion instead.
    if status == "ok" and has_agent_roles(text) and assignments.parse(text).state != "absent":
        found.append("## Agent roles beside the matrix")
        fixes.append("the matrix holds roles and the judge, so delete Agent roles by hand")
    if status == "ok" and has_agent_levels(text) and assignments.parse(text).state != "absent":
        found.append("## Agent levels beside the matrix")
        fixes.append("the matrix holds levels, so delete Agent levels by hand")
    # Retired 0.3.2: the instruction-check consent lives in its own section; migrate moves it.
    if status == "ok" and "Route judgment" in headings(text):
        found.append("## Route judgment")
        fixes.append("/setup delegation (migrate) moves its Instruction check line and removes it")
    if not found:
        return []
    return [item("legacy host settings", "missing", "no longer read: " + ", ".join(found) + "; " + "; ".join(fixes))]


def quota_config():
    """(reason, broken) for the selected quota programs, checked without running any."""
    import quota_probe as qp
    import settings as machine_settings
    try:
        snap = machine_settings.load(canonical_only=True)
        agents = machine_settings.quota_doctor(snap)
        qp.canonical_config(snap=snap, strict=True)
    except (OSError, ValueError, UnicodeError):
        return "config: unreadable; run /setup quota again", True
    if agents is None:
        return None
    if not agents:
        return "config: no selected command; run /setup quota again", True
    rows, broken = [], False
    for agent in agents:
        try:
            qp.checked_executable(agent)
            rows.append(f"{agent} ok")
        except qp.ProgramRefused as refusal:
            rows.append(f"{agent} {refusal}")
            broken = True
    return "config: " + ", ".join(rows), broken


def sandbox_evidence():
    """(on or off, its row) for the shared sandbox; path checks only, so `srt` does not run here."""
    import sandbox_policy as sp
    from quota_setup import package_opt
    import settings as machine_settings
    snap = machine_settings.load(canonical_only=True)
    settings = machine_settings.sandbox(snap)
    if settings is None:
        if not sp.switched_off() and machine_settings.sandbox_malformed(snap):
            return "off", [item("shared sandbox", "missing", "the Sandbox section is not valid, so delegated runs "
                                "start without it; /setup delegation")]
        return "off", []
    if sys.platform not in sp.PLATFORMS:
        return "on", [item("shared sandbox", "missing", "covered delegated runs are refused on this platform; "
                           "/setup delegation removes the section")]
    runs = "real runs: " + ", ".join(f"{family} {sp.RECORDED_RUNS.get(family, 'unverified')}" for family in sp.PROVIDER_HOSTS)
    writable, search = sp.every_writable(settings, dr.account_home(), dr.consent_root()), os.environ.get("PATH", "")
    tied = [name for name, path in [("srt", settings["srt"]),
            *zip(("Antigravity desktop Node", "Antigravity desktop runner"), settings["desktop"])]
            if package_opt(path)]
    for name, test in (("srt", lambda: sp.check_srt(settings["srt"], writable, search)),
                       ("Antigravity desktop command", lambda: settings["desktop"] and
                        sp.check_desktop(settings["desktop"], writable, search))):
        try:
            test()
        except (OSError, ValueError):
            return "on", [item("shared sandbox", "missing", f"the recorded {name} is missing or no longer passes its path "
                               f"checks, so its runs are refused; /setup delegation; {runs}")]
    version_note = (f"; versioned paths are expected for {', '.join(tied)}; "
                    "run /setup delegation after a package update moves it" if tied else "")
    return "on", [item("shared sandbox", "unverified", f"srt {settings['version']} recorded and its path checks pass; not run: "
                       f"sandbox_setup.py check compares its version and dry-runs the policy; {runs}{version_note}")]


def compaction_evidence(claude_home, root):
    """Contradictory Claude Code compaction settings, by key and variable name only."""
    import compact_setup as cs
    files = [("user", claude_home / "settings.json"), ("project", root / ".claude/settings.json"),
             ("local", root / ".claude/settings.local.json"), *cs.managed_settings()]
    window, findings = cs.auto_compact_conflicts(
        [(label, text.encode()) for label, path in files for status, text in [read(path)] if status == "ok"],
        os.environ)
    if not window or not findings:
        return []
    return [item("compaction settings", "missing", "a compaction window is set, but " + "; ".join(findings) +
                 "; turn auto-compaction on or remove the window")]


def claude_home_names(home, stem=".claude"):
    """Directory names shaped like Claude config homes among up to 4096 entries, no links followed."""
    try:
        fd = open_safe(home, directory=True)
        try:
            with os.scandir(fd) as entries:
                names, seen = [], 0
                for entry in entries:
                    seen += 1
                    if seen > 4096:
                        return sorted(names), True
                    if (entry.name == stem or re.fullmatch(re.escape(stem) + r"-[\w.-]{1,40}", entry.name)) \
                            and entry.is_dir(follow_symlinks=False):
                        names.append(entry.name)
                return sorted(names), False
        finally:
            os.close(fd)
    except OSError:
        return [], False


def other_claude_homes(home, active):
    """Names only: sibling Claude config folders that hold plugins, and the version each records."""
    names, truncated = claude_home_names(home)
    rows = []
    for name in names:
        folder = home / name
        if os.path.abspath(folder) == os.path.abspath(active) or not folders(folder) or \
                "plugins" not in folders(folder):
            continue
        _, found = plugin_evidence("claude", folder)
        rows.append(name + ": " + ("version " + ",".join(sorted({version(m) for _, m in found}))[:60]
                                   if found else "no install record"))
    if not rows:
        return []
    notes = ("; more than 4096 home entries; list may be incomplete" if truncated else "") + \
        ("; more homes not shown" if len(rows) > 8 else "")
    return [item("other claude homes", "unverified" if truncated or any("no install" in r for r in rows) else "ok",
                 "; ".join(rows[:8]) + notes + "; launch commands are not inspected")]


def version_precedence(value):
    match = re.fullmatch(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)(-dev)?(?:\+[0-9A-Za-z.-]+)?", value)
    return (*map(int, match.group(1, 2, 3)), not match[4]) if match else None


def install_rows(home, active, snap):
    """Compare local plugin evidence for recorded homes and discovered plugin copies."""
    import settings as machine_settings

    def detected(row, found):
        return bool(found) or row["reason"].startswith("install recorded") or "link refused" in row["reason"]

    installs = {key: (found, key[1].name, detected(row, found))
                for key, (row, found) in active.items()}
    for host, stem in (("claude", ".claude"), ("codex", ".codex")):
        for name in claude_home_names(home, stem)[0]:
            folder = home / name
            key = host, folder
            if key not in installs:
                row, found = plugin_evidence(host, folder)
                installs[key] = found, name, detected(row, found)
    for host, entry in machine_settings.quota_probe(snap, inventory=True).items():
        for label, path in entry["configs"].items():
            folder = Path(path) if path else next(folder for kind, folder in active if kind == host)
            key = host, folder
            if key not in installs:
                _, found = plugin_evidence(host, folder) if folder.is_absolute() else ({}, [])
            else:
                found = installs[key][0]
            installs[key] = found, folder.name if label == "default" else label, True

    _, current = read_json(Path(__file__).resolve().parents[3] / ".claude-plugin/plugin.json")

    baseline = version_precedence(version(current))
    versions, different, gates = [], 0, []
    for (host, folder), (found, label, recorded) in installs.items():
        if recorded:
            declared = sorted({version(manifest) for _, manifest in found})
            release = version_precedence(declared[0]) if len(declared) == 1 else None
            state = ("unknown" if baseline is None or release is None else
                     "behind" if release < baseline else "ahead" if release > baseline else "same")
            different += state in {"ahead", "behind"}
            label = re.sub(r"[^\w.-]", "?", label)
            versions.append(f"{label}: {','.join(declared) or 'unknown'} ({state})")
        if host == "claude":
            gates.extend(heavy_gate_evidence(folder, found))
    result = []
    if versions:
        if different == 1:
            versions.append("1 install differs; run /update in that install")
        elif different > 1:
            versions.append(f"{different} installs differ; run /update in each")
        result.append(item("install versions", "unverified" if any("(unknown)" in v for v in versions) else "ok",
                           "; ".join(versions)))
    if gates:
        result.append(item("heavy-job gate", "missing", "; ".join(gates) +
                           "; run /setup delegation to reinstall (heavy_gate_setup.py preview --on)"))
    return result


# The interpreters scripts/launch_hook.sh tries, in its order, and its macOS exception: the system Python is a stub
# that can prompt to install the Command Line Tools when they are absent.
SYSTEM_PYTHON = "/usr/bin/python3"
HOOK_PYTHONS = ("/opt/homebrew/bin/python3", "/usr/local/bin/python3", SYSTEM_PYTHON)
MACOS_FOLDER = "/System/Library/CoreServices"
TOOLS_PYTHON = "/Library/Developer/CommandLineTools/usr/bin/python3"
GATE_SECONDS = 2
# Imports only: the hook decides nothing until its main() runs.
GATE_LOAD = ("import sys; print('%d.%d.%d' % sys.version_info[:3], flush=True); sys.path.insert(0, sys.argv[1]); "
             "import auto_gate_hook, auto_gate, auto_gate_bash, shell_writes, host_write_policy, settings; print('loaded')")


def hook_python():
    """The interpreter launch_hook.sh would run hooks with, or None."""
    for path in HOOK_PYTHONS:
        if path == SYSTEM_PYTHON and os.path.isdir(MACOS_FOLDER) and not os.access(TOOLS_PYTHON, os.X_OK):
            continue
        if os.access(path, os.X_OK):
            return path
    return None


def auto_gate_evidence(setting, scripts=Path(__file__).resolve().parents[3] / "scripts"):
    """With the setting on, whether the gate's modules import under the launcher's Python; runs no hook."""
    if setting != "on":
        return []
    if not (scripts / "auto_gate_hook.py").is_file():
        return [item("auto gate", "unverified", "on; the plugin's hook scripts are not beside this skill, so not checked")]
    python = hook_python()
    if python is None:
        return [item("auto gate", "missing", "on, but the hook launcher finds no Python, so the gate makes no decision; "
                     "install Python 3.9 or later")]
    try:
        result = subprocess.run([python, "-I", "-B", "-c", GATE_LOAD, str(scripts)], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=GATE_SECONDS, cwd="/",
                                env={"HOME": str(dr.account_home()), "PATH": "/usr/bin:/bin"})
        lines = result.stdout.split()
    except subprocess.TimeoutExpired:
        return [item("auto gate", "unverified", f"on; loading it with {python} did not finish in {GATE_SECONDS} seconds")]
    except (OSError, UnicodeError):
        lines = []
    if not lines or not re.fullmatch(r"\d+\.\d+\.\d+", lines[0]):
        return [item("auto gate", "missing", f"on, but {python} does not run, so the gate makes no decision")]
    if result.returncode or lines[1:] != ["loaded"]:
        return [item("auto gate", "missing", f"on, but it does not load on Python {lines[0]} ({python}), so the gate "
                     "makes no decision; run /update")]
    return [item("auto gate", "ok", f"on; loads on Python {lines[0]} ({python}); decisions not exercised")]


def heavy_gate_evidence(folder, found):
    import heavy_gate_setup as gate

    _, settings = read_json(folder / "settings.json")
    hooks = settings.get("hooks")
    groups = hooks.get("PreToolUse") if isinstance(hooks, dict) else None
    if not isinstance(groups, list):
        return []
    roots = {os.path.realpath(root) for root, _ in found}
    releases = {version_precedence(version(manifest)) for _, manifest in found} - {None}
    issues = set()
    for group in groups:
        if not gate.ours(group):
            continue
        hook = group["hooks"][0]
        args = hook.get("args")
        paths = [hook["command"], args[0]] if args else [shlex.split(hook["command"])[2]]
        if any(not Path(path).is_file() for path in paths):
            issues.add("file missing")
        hook_root = Path(paths[-1]).parents[1]
        release = version_precedence(hook_root.name) if len(hook_root.name) <= 64 else None
        if releases and release is not None and release not in releases and os.path.realpath(hook_root) not in roots:
            issues.add("different plugin copy (version mismatch)")
    name = re.sub(r"[^\w.-]", "?", folder.name)
    return [f"{name}: {', '.join(sorted(issues))}"] if issues else []


def other_home_instructions(home, claude, codex):
    """Other installs that have this plugin, by folder name, and whether their own user file names coding-router."""
    names = {".claude": ("CLAUDE.md",), ".codex": ("AGENTS.override.md", "AGENTS.md")}
    homes = [(stem, home / name) for stem in names for name in claude_home_names(home, stem)[0]]
    known = {folder / name for stem, folder in homes for name in names[stem]}
    rows, states = [], set()
    for stem, folder in homes:
        if os.path.abspath(folder) in {os.path.abspath(claude), os.path.abspath(codex)}:
            continue
        if stem == ".claude":
            row, found = plugin_evidence("claude", folder)
            installed = bool(found) or row["reason"].startswith("install recorded")
        else:  # the cache entry may be a link to one shared build
            cache = folder / "plugins/cache"
            installed = (os.path.lexists(folder / "plugins" / PLUGIN) or
                         any(os.path.lexists(cache / vendor / PLUGIN) for vendor in folders(cache)))
        if not installed:
            continue
        state = "no user file"
        for name in names[stem]:
            path = folder / name
            if path.is_symlink() and path.resolve() in known:  # one shared file, linked into each install
                path = path.resolve()
            status, text = read(path)
            if status == "missing":
                continue
            state = ("unread" if status != "ok"
                     else "names retired skills" if any(renamed_in(line) for line in text.splitlines()
                                                        if len(line) <= 4096)
                     else "outdated delegation wording" if outdated_delegation(text)
                     else "ok" if names_router(text) else "no coding-router line")
            break
        states.add(state)
        rows.append(folder.name + ": " + state)
    if not rows:
        return []
    status = "outdated" if "outdated delegation wording" in states else "ok" if states == {"ok"} else "missing"
    return [item("other installs' instructions", status, "; ".join(rows[:8]) +
                 ("; more not shown" if len(rows) > 8 else "") +
                 ("; refresh with /setup instructions" if status != "ok" else ""))]


def claude_plugin_enablement(home, active):
    """Inert settings facts only: home labels and this plugin's boolean state."""
    names, truncated = claude_home_names(home)
    homes = [(".claude", home / ".claude")]
    if active != home / ".claude":
        label = active.name if active.parent == home and active.name in names else "selected home"
        homes.append((label, active))
    homes.extend((name, home / name) for name in names
                 if home / name not in {folder for _, folder in homes}
                 and "plugins" in folders(home / name))
    rows, unverified = [], truncated
    for label, folder in homes:
        status, settings = read_json(folder / "settings.json")
        plugins = settings.get("enabledPlugins", {})
        state = "unverified"
        if status == "ok" and isinstance(plugins, dict):
            values = [value for key, value in plugins.items()
                      if key.startswith(PLUGIN + "@") and key[len(PLUGIN) + 1:]]
            if not values:
                state = "absent"
            elif all(value is True for value in values):
                state = "enabled"
            elif all(value is False for value in values):
                state = "disabled"
        unverified |= state == "unverified"
        rows.append(label + ": " + state)
    if truncated:
        rows.append("more than 4096 home entries; list may be incomplete")
    return [item("claude plugin enablement", "unverified" if unverified else "ok", "; ".join(rows))]


POSTING_PATH = re.compile(r"/[^\s()'\"]*post_review\.py")


def posting_rule_evidence(home):
    """Antigravity allow-rules naming `post_review.py`, as counts only: no rule text, path or other rule is shown.

    Reads `permissions.allow` of the Antigravity CLI settings and never writes it; a rule counts as current only
    when its absolute script path resolves to a `post_review.py` of this install. The fix is the review posting step
    of `/setup project`, with its preview and yes."""
    status, data = read_json(home / ".gemini/antigravity-cli/settings.json")
    if status == "missing":
        return []
    permissions = data.get("permissions", {}) if status == "ok" else None
    allow = permissions.get("allow", []) if isinstance(permissions, dict) else None
    if not isinstance(allow, list):
        return [item("antigravity posting rule", "unverified", "Antigravity settings unreadable")]
    rules = [rule for rule in allow if isinstance(rule, str) and "post_review.py" in rule]
    if not rules:
        return []
    root = Path(__file__).resolve().parents[3]
    current = {os.path.realpath(path) for path in (root / "skills/review/scripts/post_review.py",
                                                   root / "scripts/post_review.py") if path.is_file()}
    stale = sum(1 for rule in rules if not any(os.path.realpath(found) in current
                                               for found in POSTING_PATH.findall(rule)))
    if stale:
        return [item("antigravity posting rule", "warn",
                     f"{stale} post_review.py {'rule points' if stale == 1 else 'rules point'} to no script of this "
                     f"install; /setup project, review posting, replaces {'it' if stale == 1 else 'them'}")]
    count = len(rules)
    return [item("antigravity posting rule", "ok",
                 f"{count} post_review.py {'rule points' if count == 1 else 'rules point'} to this install")]


OLD_REVIEW_PATH = "skills/review-gate/scripts/"
NEW_REVIEW_PATH = "skills/review/scripts/"


def review_path_evidence(config_text, allow_files, rule_files=()):
    """Report the location and corrected path fragment, never the surrounding command or file contents."""
    current = Path(__file__).resolve().parents[3] / NEW_REVIEW_PATH
    replacements = {p.name for p in current.iterdir() if p.is_file()} if current.is_dir() else set()
    def rows(scope, label, lines):
        for index, line in enumerate(lines, start=1):
            if not isinstance(line, str) or OLD_REVIEW_PATH not in line:
                continue
            names = set(re.findall(re.escape(OLD_REVIEW_PATH) + r"([\w.-]+)", line)) & replacements
            proposed = ", ".join(NEW_REVIEW_PATH + name for name in sorted(names)) or NEW_REVIEW_PATH
            yield item("moved review script", "warn", f"{scope} {label} {index}: use {proposed}; offer after approval")

    result = list(rows("host config", "line", config_text.splitlines()))
    for scope, path in allow_files:
        status, data = read_json(path)
        permissions = data.get("permissions", {})
        allow = permissions.get("allow") if isinstance(permissions, dict) else None
        if status == "ok" and isinstance(allow, list):
            result.extend(rows(scope, "allow rule", allow))
    for scope, path in rule_files:
        status, text = read(path)
        if status == "ok":
            result.extend(rows(scope, "line", text.splitlines()))
    return result


def dispatch_rule_evidence(claude_home, sandbox):
    import claude_rules_setup as setup
    try:
        with dr.relocated_folder(claude_home) as folder:
            raw, _ = setup.cs.read_target(folder, 'settings.json')
        data, allow = setup.settings(raw)
    except FileNotFoundError:
        data, allow = {}, []
    except (OSError, ValueError, RecursionError):
        return [item('claude dispatch rules', 'unverified', 'settings unreadable')]
    by_family = {}
    for rule in allow:
        family = setup.dispatch_family(rule)
        if family:
            by_family.setdefault(family, []).append(rule)
    try:
        auto = [rule for rule in setup.auto_allow(data) or [] if setup.is_auto_rule(rule)]
    except ValueError:
        auto = None
    if not by_family and not auto and sandbox != 'on':
        return []
    present = {family for family, (name, _) in setup.FAMILIES.items()
               if sandbox == 'on' and shutil.which(name) is not None}
    current = stale = 0
    missing = []
    for family in sorted(present | by_family.keys()):
        found = by_family.get(family, ())
        expected = []
        if sandbox == 'on':
            try:
                expected = setup.rules([family])
            except (OSError, ValueError, RuntimeError):
                pass  # No current grant can be generated for this family.
        matches = sum(rule in expected for rule in found)
        current += matches
        stale += len(found) - matches
        if family in present and not matches:
            missing.append(family)
    auto_rule = None
    if auto is not None and sandbox == 'on':
        try:
            auto_rule = setup.auto_rule(plugin=Path(os.path.abspath(__file__)).parents[3])
        except (OSError, ValueError, RuntimeError):
            pass  # No current rule can be generated, as for a wrapper that a delegated run could change.
    auto_current = (auto or []).count(auto_rule)
    auto_stale = len(auto or ()) - auto_current
    reason = f'{current} current, {stale} stale'
    if auto:
        reason += f'. Auto mode rule: {auto_current} current, {auto_stale} stale'
    elif auto is None:
        reason += '. Auto mode rule: unverified (invalid settings)'
    elif sandbox == 'on':
        how = ('only a protected installed release can add it, not this folder' if auto_rule is None else
               '/setup delegation adds it, except for a gateway')
        reason += f'. Auto mode rule: missing (optional; {how})'
    if stale or auto_stale:
        reason += '. Preview removal with claude_rules_setup.py remove (add --install <name> for a listed install).'
    if missing:
        reason += '. No current rule for ' + ', '.join(missing) + '. Run /setup delegation.'
    status = 'warn' if stale or auto_stale or missing else 'unverified' if auto is None else 'ok'
    return [item('claude dispatch rules', status, reason)]


def heading_check(status, text, snap):
    import settings

    if snap.source is not None:
        status = ("ok" if snap.error is None else
                  "missing" if isinstance(snap.error, FileNotFoundError) else "unverified")
    present = settings.doctor_headings(text, snap)
    missing = sorted(HEADINGS - present)
    # Posting has its own setup step, so only the delegation template's sections show it ran.
    never = not ((HEADINGS | MACHINE_HEADINGS) - {"Review posting"}) & present
    return item("host config", status if status != "ok" else ("missing" if missing and not never else "ok"),
                ("delegation not set up; /setup delegation sets it up" if never else
                 "required headings present; values not validated" if not missing else
                 "required headings absent: " + ", ".join(missing)) if status == "ok" else
                "host config absent or unreadable")


def settings_evidence(snap):
    import settings
    # A valid file without these two is complete: the snapshot is retired, the other holds only declined features.
    unused = {"agent_snapshot", "setup_features"} if snap.source == "settings" else set()
    unused = {area for area in unused | {"release_flow"} if snap.state(area) == "missing"}
    quiet = {line for area in unused for line in (f"{area} source=missing", f"settings missing: {area}")}
    lines = [line for line in settings.show(snap) if line not in quiet]
    states = {snap.state(area) for area in settings.AREAS if area not in unused}
    if snap.coinciding:
        lines.append("repository settings at the data root; move the data root through /setup")
    elif snap.collision == settings.INDETERMINATE:
        lines.append("data root repository identity unknown; repair the git metadata around the data root")
    elif snap.source == "missing":
        # Only the fixed backup filename is evidence here. Doctor never loads a backup's values.
        from settings_writer import BACKUPS, conversion_backup_name
        try:
            with dr.data_folder(BACKUPS, private=True) as folder:
                name = conversion_backup_name(folder)
        except (OSError, ValueError):
            name = None
        if name:
            lines.append("host backup: " + name + "; preview rollback through /setup")
    if states & {"missing", "invalid"}:
        lines.append("recover through /setup rollback or /setup <feature>")
    elif "legacy" in states:
        lines.append("conversion available through /setup")
    status = "unverified" if states & {"invalid", "unsupported"} else "missing" if "missing" in states else "ok"
    return item("machine settings", status, " | ".join(lines))


def repo_registry_evidence():
    import repo_registry

    try:
        entries = repo_registry.snapshot()
    except (OSError, ValueError):
        return item("repository registry", "unverified", "repositories.json unreadable; inspect it locally")
    stale = [f"{entry['name']} ({state})" for key, entry in entries.items()
             if (state := repo_registry.checkout_state(key, entry["checkout"])) != "ready"]
    reason = f"{len(entries)} repositories"
    if stale:
        reason += "; stale checkouts: " + ", ".join(stale)
    return item("repository registry", "unverified" if stale else "ok", reason)


def git_rows(root):
    from git_setup import Repository, doctor_rows
    from git_metadata import NoCheckout
    from project_progress import budget, ProgressTimeout

    try:
        with budget():
            return [item(*row) for row in doctor_rows(Repository(root, seconds=0.9))]
    except NoCheckout:
        return []
    except (OSError, ValueError, ProgressTimeout) as error:
        return [item('Git', 'unverified', f'Review /setup project: inspection failed ({type(error).__name__})')]


def collect(payload=False):
    # A local copy keeps this skill usable when installed alone, including under -I.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from mode import effective
    settings = effective()
    home = dr.account_home()
    configured = os.environ.get("CODEX_HOME", "")
    codex = Path(configured) if os.path.isabs(configured) else home / ".codex"
    selected = os.environ.get("CLAUDE_CONFIG_DIR", "")
    claude_home = Path(os.path.abspath(selected)) if os.path.isabs(selected) else home / ".claude"
    config_status, config_text = host_config_text(home)
    if payload and not instruction_consent():
        return ""
    cwd = Path.cwd()
    root = next((p for p in (cwd, *cwd.parents) if os.path.lexists(p / ".git")), cwd)
    git = root / ".git"
    status, pointer = read(git)
    if status == "ok" and pointer.startswith("gitdir: "):
        git = Path(os.path.abspath(root / pointer[8:].strip()))
    index_git = git
    status, common = read(git / "commondir")
    if status == "ok":
        git = Path(os.path.abspath(git / common.strip()))
    instruction_block, files, cache = instruction_scan(home, codex, root, cwd, index_git, git, claude=claude_home)
    if payload:
        return judge_payload(files)
    def context_read(path):
        return cache.get(path, ("unverified", ""))
    hosts, active_installs = {}, {}
    user_context = []
    for host, folder, instructions in (
        ("claude", claude_home, [claude_home / "CLAUDE.md"]),
        ("codex", codex, [codex / "AGENTS.override.md", codex / "AGENTS.md"]),
        ("agy", home / ".gemini", [home / ".gemini/GEMINI.md", home / ".gemini/AGENTS.md"]),
    ):
        user_context.extend(instructions)
        plugin, found = plugin_evidence(host, folder)
        active_installs[host, folder] = (plugin, found)
        hosts[host] = [cli_present(host), plugin, hooks_evidence(host, folder, found),
                       user_instructions(instructions, context_read),
                       item("runtime", "unverified", "hook trust/execution and approval policy not exercised"),
                       item("compaction", "unverified", "host threshold enforcement not exercised")]
        enforcement = {
            "claude": "agent judgment; Claude Code hooks can add continuation reminders; execution unverified",
            "codex": "agent judgment; Codex hooks require user trust; trust/execution unverified",
            "agy": "agent judgment; no enforcement hook relied on; static always-on rule ignores Routing",
        }[host]
        hosts[host].append(item("mode enforcement", "unverified", enforcement + "; auto is never 100%"))
    status, text = config_status, config_text
    import settings as machine_settings
    snap = machine_settings.load(canonical_only=True)
    host_config = heading_check(status, text, snap)
    # Folded into this row so the report stays within forty lines.
    matrix_status, _, matrix_text = canonical = canonical_matrix(snap)
    found = assignments_evidence(*canonical)
    if found:
        if found[0] == "missing" and host_config["status"] == "ok":
            host_config["status"] = "missing"
        host_config["reason"] += "; assignments: " + found[1]
    inventory = agents_evidence(status, text, snap)
    context = [root / "CLAUDE.md", root / "CLAUDE.local.md", root / "AGENTS.override.md",
               root / "AGENTS.md", root / "GEMINI.md"]
    repository = [
        text_check("local exclude", [git / "info/exclude"],
                   lambda t: any(line.strip() in {".finolabs/", "/.finolabs/"} for line in t.splitlines()),
                   ".finolabs/ exclude line present", ".finolabs/ exclude line absent"),
        text_check("agent skills", context, lambda t: bool(re.search(r"^## Agent skills\s*$", t, re.M)),
                   "Agent skills heading present", "Agent skills block absent", reader=context_read),
        text_check("review adoption", context,
                   review_adoption_line,
                   "review adoption line present", "review adoption line absent", reader=context_read),
        text_check("review posting authority", context, review_posting_authorized,
                   "Agent skills posting clause present", "Agent skills posting clause absent", reader=context_read),
        item("workflow", "unverified", "files cannot prove agents follow routing or review gates"),
    ]
    repository.extend(project_tracking(config_text, root, snap))
    if os.path.lexists(root / '.git'):
        repository.extend(git_rows(root))
    data_path, data_source = dr.data_root()
    from quota_probe import status_lines
    quota = item("quota", "unverified", "asked now; " + " | ".join(status_lines()))
    configured = quota_config()
    if configured:
        quota["reason"] += " | " + configured[0]
        quota["status"] = "missing" if configured[1] else quota["status"]
    if matrix_status == "ok":
        import decision_matrix as dm
        from quota_probe import canonical_config
        source = dm.load_source(matrix_text)
        installs = source.data["installs"] if source.state == "matrix" else dm.recorded_installs(matrix_text, source)
        configs = canonical_config(inventory=True, snap=snap)
        missing = []
        for install in sorted(installs):
            family = dm.family_of(install)
            if family in ("claude", "codex") and install != family:
                folders = configs.get(family, {}).get("configs", {})
                if not any(folders.get(label) for label in dm.install_labels(install)):
                    missing.append(install)
        if missing:
            quota["status"] = "missing"
            quota["reason"] += " | no recorded config folder: " + ", ".join(missing) + "; run /setup quota"
    from load_guard_config import configuration as load_guard_configuration
    from compaction_bands import configured as nudge_bands
    band = nudge_bands()[0]
    load_guard = "on" if load_guard_configuration() is not None else "off"
    sandbox, sandbox_rows = sandbox_evidence()
    return {"principle": PRINCIPLE, "hosts": hosts, "instructions": instruction_block,
            "limits": effective_limits(root, snap), "setup": [
            item("data root", data_source, str(data_path)), host_config, settings_evidence(snap), inventory, quota,
            repo_registry_evidence(),
            *legacy_evidence(config_status, config_text),
            *[row for row in [decision_matrix_evidence(matrix_status, matrix_text, repository_of(root))] if row],
            *review_gap_rows(matrix_status, matrix_text),
            *install_rows(home, active_installs, snap), *sandbox_rows, *compaction_evidence(claude_home, root),
            *other_claude_homes(home, claude_home), *other_home_instructions(home, claude_home, codex),
            *claude_plugin_enablement(home, claude_home),
            *review_path_evidence(config_text, [
                ("Claude user settings", claude_home / "settings.json"),
                ("Claude project settings", root / ".claude/settings.json"),
                ("Claude local settings", root / ".claude/settings.local.json"),
                ("Antigravity settings", home / ".gemini/antigravity-cli/settings.json"),
            ], [("Codex default rules", codex / "rules/default.rules")]),
            *posting_rule_evidence(home), *dispatch_rule_evidence(claude_home, sandbox),
            retired_evidence([*user_context, *context], reader=context_read),
            *renamed_evidence([*user_context, *context], reader=context_read),
            *standing_relay_evidence(context, reader=context_read),
            *auto_gate_evidence(settings["auto_gate"]),
            item("effective settings", "ok", "delegation mode=" + settings["delegation_mode"] +
                 "; routing=" + settings["routing"] + "; auto gate=" + settings["auto_gate"] +
                 "; load guard=" + load_guard + "; shared sandbox=" + sandbox +
                 f"; Codex handover band={band}%; selected values only, not runtime proof"), *repository]}


REASON_LIMIT = 160  # characters of a reason in the short report


def main():
    try:
        if any(arg not in {"--json", "--judge-payload", "--grid", "--full"} for arg in sys.argv[1:]) or len(sys.argv[1:]) > 1:
            result = {"principle": PRINCIPLE, "hosts": {},
                      "setup": [item("arguments", "unverified", "usage: checkup.py [--full | --json | --judge-payload | --grid]")]}
        elif "--grid" in sys.argv[1:]:
            cwd = Path.cwd()
            root = next((p for p in (cwd, *cwd.parents) if os.path.lexists(p / ".git")), None)
            print("\n".join(decision_matrix_grid(root)))
            return 0
        else:
            result = collect(payload=True) if "--judge-payload" in sys.argv[1:] else collect()
    except Exception:
        result = {"principle": PRINCIPLE, "hosts": {},
                  "setup": [item("checkup", "unverified", "inspection unavailable; nothing changed")]}
    try:
        if "--judge-payload" in sys.argv[1:]:
            if isinstance(result, str):
                print(result, end="")
        elif "--json" in sys.argv[1:]:
            print(json.dumps(result, ensure_ascii=True))
        else:
            full = "--full" in sys.argv[1:]
            print(result["principle"])
            printed, fine = 1, []
            for host, rows in [*result["hosts"].items(), ("setup", result["setup"])]:
                for row in rows:
                    if host != "setup" and row["check"] in {"runtime", "compaction"}:
                        continue  # Keep the combined report within forty lines.
                    reason = row["reason"]
                    if not full and row["status"] == "ok" and row["check"] != "effective settings":
                        fine.append(f'{host} / {row["check"]}')
                        continue
                    if not full and row["status"] != "ok" and len(reason) > REASON_LIMIT:
                        reason = reason[:REASON_LIMIT].rstrip() + "... (--full)"
                    print(f'{host} / {row["check"]}: {row["status"]} - {reason}')
                    printed += 1
            if fine:
                print(f'ok ({len(fine)}; reasons with --full): ' + "; ".join(fine))
                printed += 1
            limits = limit_lines(result["limits"]) if "limits" in result else []
            for line in limits:
                print(line)
            # The instruction block (its header plus at most `budget` lines) gets what is left of forty lines.
            instruction_budget = max(1, min(12, 40 - printed - len(limits) - 1))
            for line in instruction_lines(result["instructions"], instruction_budget) if "instructions" in result else []:
                print(line)
    except (OSError, UnicodeError):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
