#!/usr/bin/env python3
"""Preview and apply the canonical host's Assignment matrix section, and discover, propose, preview, apply, convert,
roll back and check drift of `decision-matrix.json` beside it; run no command, make no network call."""
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import datetime
import fnmatch
import json
import os
from pathlib import Path
import re
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments as am
import data_root as dr
import compact_setup as cs
import model_table as mt
import setup_features as sf
import settings
import settings_writer as writer

CAP = sf.CAP
STATE = 'state/matrix-setup'
ROLES_HEADING = '## Agent roles'
LEVELS_HEADING = '## Agent levels'
LEGACY = (ROLES_HEADING, LEVELS_HEADING)
# `## Route judgment` (retired 0.3.2) held only the instruction-check consent; `migrate` moves it to its own section.
ROUTE_HEADING = '## Route judgment'
INSTRUCTION_HEADING = '## Instruction check'
INSTRUCTION_LINE = re.compile(r'- Instruction check: (on|off)(?:[ .].*)?')
INSTRUCTION_DATE = re.compile(r'\b(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})\b')
# The navigator role was retired in 0.4.0: a legacy line naming it migrates to advisor.
LEGACY_ROLE = {'code review': 'code-review', 'security review': 'security-review', 'navigator': 'advisor'}
ROLE_LINE = re.compile(r'- (code review|security review|navigator): (.*)')
JUDGE_LINE = re.compile(r'- judge: (.*)')
PLAN_KEYS = {'kind', 'values', 'dropped', 'root', 'created', 'sha256', 'mode', 'backup', 'instruction', 'route', 'settings_digest', 'write_token', 'approve_instruction'}
# `## Agent levels` is no longer read for routing (0.3.1); only `migrate` reads it, to carry the levels over.
LEVELS_ENTRY = re.compile(r'- (claude|codex|antigravity|claude[a-z0-9]{1,24}): levels ([1-5])-([1-5])')
LEVELS_CONSENT = re.compile(r'- Consent: (?:yes \((\d{4}-\d{2}-\d{2})\)|(no))')
LEVELS_MAX = 8


class Dropped(ValueError):
    """Unmapped legacy lines remain unacknowledged."""


def today():
    return time.strftime('%Y-%m-%d')


def validate(values):
    am.validate(values)


def sections(text, title):
    """Offsets (start, end) of every real section with this title; refuse an open fence."""
    found, unclosed = am.headings(text)
    if unclosed:
        raise ValueError('ambiguous host section')
    spans = []
    for index, (start, name) in enumerate(found):
        if name == title:
            spans.append((start, found[index + 1][0] if index + 1 < len(found) else len(text)))
    return spans


def transform(raw, values, remove=(), instruction=None):
    """Rewrite the matrix (when values is given), drop the `remove` sections and append the instruction section."""
    text = raw.decode('utf-8') if raw is not None else ''
    newline = '\r\n' if '\r\n' in text else '\n'
    own = sections(text, am.HEADING) if values is not None else []
    edits = []
    for title in remove:
        spans = sections(text, title)
        if len(spans) > 1:
            raise ValueError('legacy section')
        edits.extend((start, end, '') for start, end in spans)
    if len(own) > 1:
        raise ValueError('ambiguous host section')
    if own:
        edits.append((own[0][0], own[0][1], am.render(values).replace('\n', newline)))
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    added = [] if own else [am.render(values)] if values is not None else []
    if instruction is not None:
        if sections(text, INSTRUCTION_HEADING):
            raise ValueError('instruction section exists')
        added.append(f'{INSTRUCTION_HEADING}\n\n{instruction}\n')
    for section in added:
        separator = newline * (2 if not text.endswith(newline) else 1) if text and not text.endswith(newline * 2) else ''
        text = text + separator + section.replace('\n', newline)
    encoded = text.encode('utf-8')
    if len(encoded) > CAP:
        raise ValueError('host too large')
    return encoded


def read_host(folder):
    raw, mode = cs.read_target(folder, 'host.md')
    if raw is not None and len(raw) > CAP:
        raise ValueError('host too large')
    return raw, mode


def build_values(lines, judge, consent):
    if len(lines) > am.MAX_AGENTS or judge not in ('jev', 'host') or consent not in ('yes', 'no'):
        raise ValueError('values')
    if any(not isinstance(line, str) or '\n' in line or '\r' in line for line in lines):
        raise ValueError('values')
    first = f'- Consent: yes ({today()})' if consent == 'yes' else '- Consent: no'
    text = f'{am.HEADING}\n{first}\n- Judge: {judge}\n' + ''.join(f'- {line}\n' for line in lines)
    matrix = am.parse(text)
    if matrix.state != 'valid':
        raise ValueError('values')
    return matrix.to_values()


def legacy_section_lines(text, title):
    spans = sections(text, title)
    if len(spans) > 1:
        raise ValueError('legacy section')
    if not spans:
        return None
    return [line for line in text[spans[0][0]:spans[0][1]].splitlines()[1:] if line.strip()]


def legacy_levels(text):
    """Strictly read the legacy Agent levels entries for `migrate`; None when absent, ValueError when unreadable."""
    headings, fence = sf.split(text)
    indexes = [i for i, (_, title) in enumerate(headings) if title == LEVELS_HEADING]
    if fence is not None or len(indexes) > 1:
        raise ValueError('ambiguous section')
    if not indexes:
        return None
    index = indexes[0]
    end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
    consent, installs = None, []
    for line in text[headings[index][0]:end].splitlines()[1:]:
        if not line.strip():
            continue
        match = LEVELS_CONSENT.fullmatch(line)
        if match:
            if consent is not None:
                raise ValueError('duplicate consent')
            consent = 'yes' if match[1] else 'no'
            if match[1]:
                time.strptime(match[1], '%Y-%m-%d')
            continue
        match = LEVELS_ENTRY.fullmatch(line)
        if not match:
            raise ValueError('unknown line')
        name, low, high = match[1], int(match[2]), int(match[3])
        if not low <= high or any(name == item[0] for item in installs):
            raise ValueError('levels')
        installs.append((name, low, high))
    if consent is None or len(installs) > LEVELS_MAX or (consent == 'yes') != bool(installs):
        raise ValueError('consent')
    return installs


def build_migration(text):
    """Map the legacy sections to matrix values (consent left for a new yes); return values, dropped lines and notes."""
    roles = legacy_section_lines(text, ROLES_HEADING)
    levels_lines = legacy_section_lines(text, LEVELS_HEADING)
    if roles is None and levels_lines is None:
        raise ValueError('nothing to migrate')
    dropped, notes, agents, judge = [], [], {}, None
    if levels_lines is not None:
        try:
            legacy = legacy_levels(text) or []
        except ValueError:
            legacy = []
            dropped.append('dropped: Agent levels section unreadable')
        for name, low, high in legacy:
            agents[name] = {'levels': (low, high), 'works': [], 'model': None, 'roles': []}
    assigned = set()
    for number, line in enumerate(roles or [], 1):
        where = f'dropped: Agent roles line {number}'
        role = ROLE_LINE.fullmatch(line)
        verdict = JUDGE_LINE.fullmatch(line)
        if role:
            name, key = role[2], LEGACY_ROLE[role[1]]
            if key in assigned:
                dropped.append(f'{where}: duplicate role')
            elif not am.NAME.fullmatch(name):
                dropped.append(f'{where}: agent not accepted')
            elif name not in agents and len(agents) >= am.MAX_AGENTS:
                dropped.append(f'{where}: too many agents')
            else:
                if name not in agents:
                    agents[name] = {'levels': (1, 5), 'works': [], 'model': None, 'roles': []}
                    notes.append(f'{name}: no levels recorded; levels 1-5 shown, edit them if wrong')
                agents[name]['roles'].append(key)
                assigned.add(key)
        elif verdict and judge is None and verdict[1] in ('jev', 'host'):
            judge = verdict[1]
        else:
            dropped.append(f'{where}: unrecognized or repeated line')
    values = {'consent': 'no', 'date': '', 'judge': judge or 'host', 'agents': agents}
    validate(values)
    return values, dropped, notes


def build_route(text):
    """Read the retired `## Route judgment` for `migrate`: (instruction line or None, dropped, notes), or None when
    absent. Only a normalized `on`/`off` and its date carry over, so no other text of the section reaches the plan."""
    lines = legacy_section_lines(text, ROUTE_HEADING)
    if lines is None:
        return None
    dropped, notes, found = [], [], []
    # A comment anywhere in the file can span headings, so any comment marker carries nothing over.
    fenced = ('<!--' in text or '-->' in text or any(line.lstrip().startswith(('```', '~~~')) for line in lines))
    for number, line in enumerate(lines, 1):
        where = f'dropped: Route judgment line {number}'
        match = INSTRUCTION_LINE.fullmatch(line)
        if match and not fenced:
            found.append((number, match))
        elif re.fullmatch(r'- [Jj]udge: .*', line):
            notes.append(f'Route judgment line {number}: the judge line is not read; the matrix holds the judge')
        else:
            dropped.append(f'{where}: unrecognized line')
    instruction = None
    if len(found) == 1 and not sections(text, INSTRUCTION_HEADING):
        match = found[0][1]
        date = INSTRUCTION_DATE.search(match[0][len('- Instruction check: '):])
        instruction = f'- Instruction check: {match[1]}' + (f' ({date[1]})' if match[1] == 'on' and date else '')
    else:
        reason = 'Instruction check section exists' if found and sections(text, INSTRUCTION_HEADING) else 'repeated line'
        dropped.extend(f'dropped: Route judgment line {number}: {reason}' for number, _ in found)
    return instruction, dropped, notes


def write_plan(plan, shown):
    value = cs.digest(plan)
    root = dr.consent_root()
    with dr.data_folder(STATE, create=True, private=True) as state:
        try:
            cs.read_plan(state)
        except FileNotFoundError:
            pass
        dr.atomic_write(state, 'preview.json', json.dumps({'plan': plan, 'digest': value}).encode())
    print('Target: ' + str(root / 'host.md'))
    print(shown, end='')
    print('Backup: ' + str(root / plan['backup']))
    print('Digest: ' + value)
    print('Preview expires in 60 minutes; host configuration unchanged.')


def removed(kind, route):
    return (LEGACY if kind == 'migrate' else ()) + ((ROUTE_HEADING,) if route else ())


def migration_update(folder, root, kind, values, remove, instruction, approved):
    """The retired route's value may fill an absent JSON area. A recorded JSON off always wins."""
    if instruction is None:
        return None
    writer.check_root(folder, root)
    found = settings.collision(root)
    if found == settings.CONFIRMED:
        return None
    if found != settings.NO_COLLISION:
        raise Refusal("data root identity unknown; run /setup doctor")
    host, raw, snap = writer.source(folder)
    if not snap.converted:
        return None
    if snap.source in ("invalid", "unsupported"):
        state = snap.source + (": " + snap.word if snap.word else "")
        raise Refusal("settings " + state + "; run /setup doctor")
    present = (snap.data or {}).get("instruction_check")
    value = present if present is not None else writer.section_value(
        "instruction_check", INSTRUCTION_HEADING + "\n" + instruction + "\n")
    final = dict(values, consent="yes", date=today()) if kind == "migrate" else values
    # Write the value against the very bytes it was derived from, so a newer JSON off is never replaced.
    update = writer.prepare(folder, root, "set", area="instruction_check", value=value,
                            host_edit=lambda repaired: transform(repaired, final, remove, None),
                            expected_inputs=(host, raw))
    if "instruction_check.enabled" in update.consent and not approved:
        raise Refusal("Enable instruction check? Preview again with --approve-instruction-check only after yes.")
    return update


def preview(kind, values, dropped=(), notes=(), instruction=None, route=False, approve_instruction=False, expected_host=None):
    if values is not None:
        validate(values)
    root = dr.consent_root()
    if root is None:
        raise ValueError('invalid data root')
    with dr.root_folder(create=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        writer.check_root(folder, root)
        raw, mode = read_host(folder)
        if expected_host is not None and (raw or b"") != expected_host:
            raise ValueError("preview stale")
        update = migration_update(folder, root, kind, values, removed(kind, route), instruction, approve_instruction)
        if update is None:
            transform(raw, values, removed(kind, route), instruction)
        plan = {'kind': kind, 'values': values, 'dropped': list(dropped), 'root': str(root), 'created': time.time(),
                'sha256': cs.content_hash(raw), 'mode': mode, 'backup': cs.backup_name(folder, 'host.md'),
                'instruction': instruction, 'route': route, 'approve_instruction': approve_instruction,
                'write_token': update.token if update else None,
                'settings_digest': discovery_digest(settings.load(canonical_only=True))}
    shown = am.render(values) if values is not None else ''
    if kind == 'migrate':
        shown += 'Consent is not inherited: a new yes is needed, so apply requires --consent yes and then writes the Consent line.\n'
        shown += 'The Agent roles and Agent levels sections are removed in the same write; the backup keeps them.\n'
    if update:
        shown += 'Instruction check in settings.json: ' + ('on' if update.after['instruction_check'].get('enabled') else 'off') + '\n'
        shown += 'The retired Route judgment section is removed in the same transaction.\n'
    elif route:
        shown += (f'{INSTRUCTION_HEADING}\n\n{instruction}\n' if instruction is not None else
                  'No Instruction check line carries over; record it again through setup if you want it on.\n')
        shown += 'The Route judgment section is removed in the same write; the backup keeps it.\n'
    shown += ''.join(f'Note: {note}\n' for note in notes) + ''.join(f'{line}\n' for line in dropped)
    if dropped:
        shown += 'Unmapped legacy lines are listed above; apply refuses (exit 3) until you acknowledge them with --ack-dropped.\n'
    write_plan(plan, shown)


def apply(value, consent, acknowledged):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{12,64}', value):
        raise ValueError('at least 12 hex digits of the preview digest required')
    with dr.data_folder(STATE, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = json.loads(cs.read_plan(state))
        if not isinstance(saved, dict) or set(saved) != {'plan', 'digest'}:
            raise ValueError('invalid preview')
        plan = saved['plan']
        digest = cs.digest(plan)
        if saved['digest'] != digest or not digest.startswith(value):
            raise ValueError('digest mismatch; preview again')
        if not isinstance(plan, dict) or set(plan) != PLAN_KEYS or plan['kind'] not in ('set', 'migrate', 'route'):
            raise ValueError('invalid plan')
        route, instruction = plan['route'], plan['instruction']
        if type(plan['approve_instruction']) is not bool or type(route) is not bool or (plan['kind'] == 'route') != (plan['values'] is None) or \
                (plan['kind'] == 'route' and not route) or (plan['kind'] == 'set' and route):
            raise ValueError('invalid plan')
        if instruction is not None and not (route and isinstance(instruction, str) and
                                            re.fullmatch(r'- Instruction check: (?:on(?: \([0-9/-]{10}\))?|off)', instruction)):
            raise ValueError('invalid plan')
        if plan['values'] is not None:
            validate(plan['values'])
        dropped = plan['dropped']
        if not isinstance(dropped, list) or any(not isinstance(item, str) for item in dropped):
            raise ValueError('invalid plan')
        if plan['root'] != str(dr.consent_root()):
            raise ValueError('data root changed; preview again')
        if type(plan['created']) not in (int, float) or not 0 <= time.time() - plan['created'] <= 3600:
            raise ValueError('preview expired; preview again')
        if not isinstance(plan['backup'], str) or not re.fullmatch(r'host\.md\.bak-\d{8}(?:-[1-9][0-9]*)?', plan['backup']):
            raise ValueError('invalid backup')
        values, remove = plan['values'], removed(plan['kind'], route)
        if plan['kind'] == 'migrate':
            if consent != 'yes' or values['consent'] != 'no':
                raise ValueError('a new consent is required')
            values = dict(values, consent='yes', date=today())
        if plan['kind'] != 'set' and dropped and not acknowledged:
            raise Dropped('unmapped legacy lines')
        with dr.root_folder() as folder:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            raw, mode = read_host(folder)
            if discovery_digest(settings.load(canonical_only=True)) != plan['settings_digest']:
                raise writer.SettingsWriteError('stale')
            if cs.content_hash(raw) != plan['sha256'] or mode != plan['mode']:
                raise ValueError('host changed; preview again')
            if plan['kind'] == 'migrate' and raw is not None and sections(raw.decode('utf-8'), am.HEADING):
                raise ValueError('matrix exists')
            writer.check_root(folder, Path(plan['root']))
            update = migration_update(folder, Path(plan['root']), plan['kind'], plan['values'], remove,
                                      instruction, plan['approve_instruction'])
            if (update.token if update else None) != plan['write_token']:
                raise ValueError('preview stale')
            if update:
                writer.authorize(update, plan['write_token'], ['instruction_check.enabled'] if plan['approve_instruction'] else [])
            result = update.host if update else transform(raw, values, remove, instruction)
            if result != raw:
                if raw is not None:
                    fd = os.open(plan['backup'], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
                    with os.fdopen(fd, 'wb') as stream:
                        os.fchmod(stream.fileno(), mode)
                        stream.write(raw)
                        stream.flush()
                        os.fsync(stream.fileno())
                if update is None:
                    cs.write_target(folder, 'host.md', result, mode)
            if update:
                writer.publish(folder, update)
        os.unlink('preview.json', dir_fd=state)
        os.fsync(state)
    print('Assignment matrix saved; no command was run.' if plan['kind'] != 'route' else
          'Instruction check moved and Route judgment removed; no command was run.')


def unfenced(body):
    """Lines of a section body outside code fences; only a bare closing fence closes one, as in `assignments.py`."""
    fence = None
    for line in body.splitlines():
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and line.strip() == token:
                fence = None
        elif fence is None:
            yield line


def allowed_models(text):
    return settings.matrix_allowed_models(settings.snapshot_for(text))


def posting_summary(text):
    return settings.matrix_posting_summary(settings.snapshot_for(text))


def proven_posting(summary):
    """The recorded words, with `yes` for a family whose accepted review in the ledger has a posted comment."""
    from review_config import posted_families
    states = dict(entry.split(' ') for entry in summary.split(', ')) if summary != 'not recorded' else {}
    states.update({family: 'yes' for family in sorted(posted_families() - {'zcode'}) if states.get(family) != 'no'})
    return ', '.join(f'{family} {state}' for family, state in states.items()) or 'not recorded'


def table(matrix):
    lines = ['| Agent | Levels | Works on | Model | Roles |', '| --- | --- | --- | --- | --- |']
    for name, entry in matrix.agents.items():
        low, high = entry['levels']
        lines.append(f"| {name} | {low}-{high} | {', '.join(entry['works'])} | {entry['model'] or ''} | {', '.join(entry['roles']) or 'none'} |")
    return lines


def rules(matrix):
    """The `models` rules of each agent, one per line in order (first match wins), and where `then` cannot apply."""
    lines = []
    for name, entry in matrix.agents.items():
        for number, rule in enumerate(entry['models'], 1):
            lines.append(f'Models {name} {number}: {am.render_rule(rule)}')
        if name != 'antigravity' and any(rule['then'] for rule in entry['models']):
            lines.append(f'Note: {name} has one quota reading for the whole install, so its then never applies')
    return lines


def file_source(text):
    """The resolver's part E7 source for this host config and the current `decision-matrix.json`."""
    raw, refused = dm.read_file()
    return dm.source_state(text, raw, today_date(), refused=refused)


def json_source(text):
    """The resolver's source when `decision-matrix.json` is in force (state `matrix`), else None."""
    source = file_source(text)
    return source if source.state == 'matrix' else None


def show():
    try:
        try:
            snap = settings.load(canonical_only=True)
            if snap.error is not None and snap.source is None:
                raise snap.error
            text = settings.RoutingText(snap)
        except FileNotFoundError:
            text = ''
    except (OSError, ValueError, UnicodeError):
        print('unreadable')
        return 3
    source = file_source(text)
    if source.state == 'matrix':
        # Part E7: the resolver routes from `decision-matrix.json`; the assignment matrix and its roles are not read.
        print('\n'.join(dm.show_lines(dm.Context(text, source.data, source.state), source)))
        return 0
    if source.state in ('invalid', 'unsupported', 'legacy-newer'):
        # Part E7: a rejected or stale file is never shown as an unset assignment matrix. Without a usable section
        # there is no route; with one, the legacy reader routes and its lines follow.
        if source.state != 'legacy-newer' and not source.legacy:
            print(f'source={source.state}; {source.note}')
            return 3
        print(f'source={source.state}; {source.note}; routing reads the assignment matrix below')
    matrix = am.parse(text)
    if matrix.state == 'absent':
        print('The assignment matrix is not set: no review roles, judge host; Agent roles is no longer read, and migrate converts it.')
        return 0
    if matrix.state == 'invalid':
        for reason in matrix.problems:
            print(f'Problem: {reason}')
        return 3
    print('\n'.join(table(matrix) + rules(matrix)))
    print(f'Judge: {matrix.judge}')
    print(f'Review posting: {proven_posting(posting_summary(text))}')
    if matrix.retired:
        # Reported once per reading (0.4.0); applying the matrix again writes `advisor` in its place.
        print('Retired: navigator role, read as advisor')
    allowed = allowed_models(text)
    for name, entry in matrix.agents.items():
        models = [entry['model']] if entry['model'] else []
        models += [m for rule in entry['models'] for m in (rule['model'], rule['then']) if m]
        for model in dict.fromkeys(models):
            if not any(fnmatch.fnmatchcase(model, item) for item in allowed):
                print(f"Unverified: {name} model {model} is not among the allowed models on this machine")
    return 0


# A Codex suffix is at most 20 characters, the length of a quota label, so every helper has its own quota key, and
# `codexdefault` is reserved: the quota label `default` belongs to the default install.
CANDIDATE = re.compile(r'claude[a-z0-9]{1,24}|codex(?!default$)[a-z0-9]{1,20}')
FOLDER = re.compile(r'\.claude-([a-z0-9]{1,24})')
CODEX_FOLDER = re.compile(r'\.codex-((?!default$)[a-z0-9]{1,20})')
LISTED = 20


def candidates():
    """Names only: claude* and codex* programs on an absolute PATH and ~/.claude-* and ~/.codex-* folders; runs nothing."""
    commands = []
    for entry in os.get_exec_path():
        if not os.path.isabs(entry) or len(commands) >= LISTED:
            continue
        try:
            with os.scandir(entry) as items:
                for item in items:
                    if (CANDIDATE.fullmatch(item.name) and item.name not in commands
                            and item.is_file() and os.access(item.path, os.X_OK)):
                        commands.append(item.name)
        except OSError:
            continue
    return {'commands': sorted(commands)[:LISTED], 'folders': config_folders(),
            'codex_folders': config_folders(CODEX_FOLDER)}


def config_folders(pattern=FOLDER):
    """Suffixes of ~/.claude-* folders, or ~/.codex-* with CODEX_FOLDER (names only, never a path)."""
    folders = []
    try:
        with os.scandir(dr.account_home()) as items:
            for item in items:
                match = pattern.fullmatch(item.name)
                if match and item.is_dir(follow_symlinks=False) and match[1] not in folders:
                    folders.append(match[1])
    except OSError:
        pass
    return sorted(folders)[:LISTED]


# Display names of `## Agents on this machine`, as `agent_scan.py` writes them (AGENTS there; a test keeps them equal).
FAMILIES = {'Claude Code': 'claude', 'Codex': 'codex', 'Antigravity': 'antigravity', 'ZCode': 'zcode'}
STALE_DAYS = 30
SCAN_ADVICE = 'Run /setup scan to refresh the list of AI helpers before choosing.'


def inventory_rows(text):
    return settings.matrix_inventory(settings.snapshot_for(text))


def choices(snap=None):
    """Every helper name the matrix accepts, with family, presence and the coordinator mark; reads only host.md."""
    state, coordinator, rows = 'current', None, {}
    try:
        try:
            snap = settings.load(canonical_only=True) if snap is None else snap
            if snap.error is not None and snap.source is None:
                raise snap.error
            text = settings.RoutingText(snap)
        except FileNotFoundError:
            text = ''
        coordinator, rows = inventory_rows(text)
    except (OSError, ValueError, UnicodeError):
        state, rows = 'unreadable', {}
    if state == 'current' and not rows:
        state, rows = 'missing', {}
    if state == 'current':
        now = datetime.date.fromisoformat(today())
        for _, checked in rows.values():
            try:
                age = (now - datetime.date.fromisoformat(checked or '')).days
            except ValueError:
                age = None
            if age is None or not 0 <= age <= STALE_DAYS:
                state = 'stale'
    return helpers_of(state, coordinator, rows)


def detected_choices(spec):
    """`choices()` from the scan preview, before it is saved: `<host>:<family>,<family>` names the coordinator's
    family and the present families. Reads no file beyond the folder names `choices()` lists; refuses unknown names.
    The coordinator need not be present: a scan records the running host apart from the programs on PATH."""
    host, separator, names = spec.partition(':')
    present = [name.strip() for name in names.split(',')] if names else []  # `<host>:` is no family on PATH
    known = set(FAMILIES.values())
    if not separator or host not in known or len(set(present)) != len(present) or not set(present) <= known:
        raise ValueError('detected families')
    return helpers_of('detected', host, {family: (family in present, None) for family in known})


def helpers_of(state, coordinator, rows):
    helpers = []
    for family in FAMILIES.values():
        present = rows.get(family, ('unverified', None))[0]
        helpers.append({'name': family, 'family': family, 'present': present, 'coordinator': family == coordinator})
    claude = helpers[0]['present']
    for folder in config_folders():
        helpers.append({'name': 'claude' + folder, 'family': 'claude', 'present': claude,
                        'coordinator': coordinator == 'claude'})
    codex = helpers[1]['present']
    for folder in config_folders(CODEX_FOLDER):
        helpers.append({'name': 'codex' + folder, 'family': 'codex', 'present': codex,
                        'coordinator': coordinator == 'codex'})
    result = {'inventory': state, 'coordinator': coordinator, 'roles': list(am.ROLES), 'helpers': helpers}
    if state not in ('current', 'detected'):
        result['advice'] = SCAN_ADVICE
    return result


DEFAULT_KEEP = 'Current routing is kept. To change it, use `/setup delegation`.'
REVIEW_ROLES = ('code-review', 'security-review', 'advisor', 'ui-review', 'docs-review')


def parse_works(entries, helpers):
    """{helper: [types]} from repeated `<helper>=<type>,<type>` answers; only a present helper the matrix accepts."""
    works = {}
    names = {h['name'] for h in helpers if h['present'] is True}
    for entry in entries or ():
        name, _, types = entry.partition('=')
        items = [t.strip() for t in types.split(',') if t.strip()]
        if name not in names or name in works or not items or any(t not in am.TYPES for t in items):
            raise ValueError('works')
        works[name] = items
    return works


def recommend(table=None, works_entries=(), detected=None, *, default=False):
    """Read-only: matrix lines for the present families (never an extra install unless the user gave it work types),
    the review roles to the strongest family other than the coordinator's and plan to the strongest planner, by the
    plugin's tier table, and the work types the user named (none by default). `detected` takes the families from the
    scan preview instead of the saved inventory. Default only proposes an initial assignment."""
    picked = choices() if detected is None else detected_choices(detected)
    works = parse_works(works_entries, picked['helpers'])
    table = mt.load() if table is None else table
    present = [h['family'] for h in picked['helpers'] if h['name'] == h['family'] and h['present'] is True]
    coordinator = picked['coordinator']
    result = {'inventory': picked['inventory'], 'coordinator': coordinator, 'recommend': False}
    if 'advice' in picked:
        result['advice'] = picked['advice']
    ranked = sorted((mt.rank(table, f), f) for f in present if mt.rank(table, f) is not None)
    reviewers = [f for _, f in ranked if f != coordinator]
    try:
        text = dr.read_data('host.md', CAP).decode('utf-8')
    except FileNotFoundError:
        text = ''
    except (OSError, ValueError, UnicodeError):
        if default:
            result['screen'] = DEFAULT_KEEP
            return result
        text = ''
    source = file_source(text)
    if source.state in ('invalid', 'unsupported', 'legacy-newer'):
        result['source'] = source.state
        result['note'] = source.note
    if default and source.state != 'none':
        result['reason'] = 'Saved routing takes precedence in Default setup.'
    elif source.state == 'matrix':
        result['reason'] = ('decision-matrix.json is in force, so assignment matrix lines and roles would not be read; '
                            '/setup delegation proposes its cells (matrix_setup.py propose).')
    elif source.state in ('invalid', 'unsupported') and not source.legacy:
        # Part E7's refusal line comes first: no route until the file is fixed, rolled back or the plugin updated.
        result['reason'] = source.note
    elif picked['inventory'] not in ('current', 'detected'):
        result['reason'] = 'The list of AI helpers is missing, stale or unreadable; run /setup scan before a recommendation.'
    elif not table:
        result['reason'] = 'The plugin tier table is not available; ask one question per role.'
    elif coordinator is None:
        result['reason'] = 'The list of AI helpers names no coordinator, so there is nothing to recommend.'
    elif not reviewers:
        result['reason'] = ('Only the coordinator\'s family is present (or no other present family is in the tier table), '
                            'so there is nothing to recommend.')
    else:
        planner = ranked[0][1]
        roles = {f: [] for f in present}
        roles[reviewers[0]].extend(REVIEW_ROLES)
        roles[planner].append('plan')
        names = present + [name for name in works if name not in present]
        lines = [f'{f}: levels 1-5' + (f"; works on {', '.join(works[f])}" if f in works else '') +
                 (f"; roles {', '.join(roles[f])}" if roles.get(f) else '') for f in names]
        build_values(lines, 'host', 'yes')
        result.update(recommend=True, judge='host', lines=lines,
                      reasons={'review': f'{reviewers[0]} is the strongest family other than the coordinator\'s',
                               'plan': f'{planner} has the strongest planning model'})
        if default:
            result['screen'] = '\n'.join(['Routing to save:'] + [f'- {line}' for line in lines] + ['- Judge: host'])
    if default and not result['recommend']:
        result['screen'] = DEFAULT_KEEP
    return result


# ---------------------------------------------------------------------------------------------------------------
# The decision matrix writer (docs/specs/decision-matrix.md parts I, J2, J4): `decision-matrix.json` only, never
# `host.md`. Every write needs the token its preview printed: the SHA-256 of the exact bytes to be written together
# with the digest of the `host.md` the preview read. Writes take the setup lock (the data root folder), keep at most
# five backups, each published atomically, and publish the new file through a temporary file that is flushed,
# checked and renamed, so a crash at any step leaves the old file or the new one.
# ---------------------------------------------------------------------------------------------------------------

import hashlib  # noqa: E402
import decision_matrix as dm  # noqa: E402

BACKUP = re.compile(r'decision-matrix\.json\.bak-\d{8}T\d{6}(?:-[1-9])?')
KEEP = 5
APPLY_CAP = 4  # Proposed P9: `propose` offers at most four candidates per list; a confirmed list has no maximum (owner decision, 18/12/2026)
CELL_KEYS = {'rows', 'installs', 'pools', 'modifiers'}
GROUPS = {'implementation': lambda row: row.startswith('implement.') or row in ('plan', 'mechanical'),
          'reviews': lambda row: row.startswith('review.'),
          'advice': lambda row: row.startswith('advisor') or row == 'committee'}
PROPOSED = [row for row in dm.ROWS if row not in ('judge', 'committee', 'image')]
CHANGE_CLASSES = {1: 'review holders now review at every level',
                  3: 'level-5 implement cells plan first',
                  4: 'volume shapes are capped at medium',
                  5: '--retry follows part D5',
                  6: 'default image row',
                  7: 'lists another install for the same model family and model'}


class Refusal(Exception):
    """A fixed refusal line for the decision matrix writer; it never repeats a value from a file."""


def today_date():
    return datetime.date.fromisoformat(today())


def discovery_digest(snap):
    """Bind only machine answers used by discovery and resolution, including unconfirmed quota installs."""
    try:
        inventory = settings.matrix_inventory(snap)
        rows = settings.agents(snap, inventory=True)
    except ValueError:
        inventory, rows = "ambiguous", {}
    answers = {
        "inventory": inventory, "rows": rows,
        "families": [sorted(names) for names in settings.agents(snap)],
        "coordinator": settings.coordinator(snap),
        "reach": {family: sorted(settings.reach(snap, family)[1]) for family in settings.FAMILIES},
        "quota_inventory": settings.quota_probe(snap, inventory=True),
        "quota_programs": settings.quota_probe(snap),
        "weekly_floors": settings.weekly_floors(snap, environment=False),
    }
    return hashlib.sha256(json.dumps(answers, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def token_of(new, host_raw, text):
    answers = discovery_digest(settings.snapshot_for(text))
    return hashlib.sha256(new + b'\n' + (cs.content_hash(host_raw) or 'absent').encode()
                          + b'\n' + answers.encode()).hexdigest()


def encode(data):
    raw = (json.dumps(data, indent=1, ensure_ascii=True) + '\n').encode()
    if len(raw) > dm.SIZE_CAP:
        raise Refusal('matrix invalid: too large')
    return raw


def read_private(folder, name):
    """Bytes of a regular owner-only file in the data root, opened without following a symlink; None when absent."""
    try:
        return dr.read_file(folder, name, dm.SIZE_CAP)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise Refusal('matrix invalid: unsafe file') from None


def state_of(folder):
    """(host bytes, host text, current matrix bytes or None, Source) under one snapshot of the data root."""
    host_raw, _ = read_host(folder)
    snap = settings.load(canonical_only=True)
    if snap.host().encode('utf-8') != (host_raw or b''):
        raise Refusal('preview stale: host changed during read')
    text = settings.RoutingText(snap)
    current, refused = dm.read_snapshot(folder)
    return host_raw, text, current, dm.source_state(text, current, today_date(), refused=refused)


def checked(raw, text):
    """Part E7 `check` on the exact bytes, and the state they resolve to against this host config: `matrix` only."""
    try:
        data, thin = dm.check(raw, text, today_date())
    except dm.Refused as refused:
        raise Refusal('matrix invalid: ' + refused.args[0]) from None
    if dm.source_state(text, raw, today_date()).state != 'matrix':
        raise Refusal('matrix stale: the assignment matrix changed after conversion')
    return data, thin


def lock(folder, root):
    try:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise Refusal('setup busy: another setup step holds the lock; try again') from None
    if root is None:
        raise Refusal('data root moved; run again')
    try:
        writer.check_root(folder, root)
    except (OSError, ValueError):
        raise Refusal('data root moved; run again') from None


def publish(folder, name, raw, text=None):
    """Temporary file, flush, fsync, `check` (when text is given), rename; the target is never moved away first."""
    temporary = '.matrix-' + os.urandom(12).hex()
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if text is not None:
            checked(dr.read_file(folder, temporary, dm.SIZE_CAP), text)
        os.replace(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
        os.fsync(folder)
    finally:
        try:
            os.unlink(temporary, dir_fd=folder)
        except FileNotFoundError:
            pass


def backups(folder):
    return sorted(name for name in os.listdir(folder) if BACKUP.fullmatch(name))


def keep_backup(folder, raw):
    """Publish the current bytes as a new backup, then keep only the newest five."""
    base = 'decision-matrix.json.bak-' + time.strftime('%Y%m%dT%H%M%S')
    name, number = base, 0
    while name in os.listdir(folder):
        number += 1
        if number > 9:
            raise Refusal('setup busy: too many backups this second; try again')
        name = f'{base}-{number}'
    publish(folder, name, raw)
    for old in backups(folder)[:-KEEP]:
        os.unlink(old, dir_fd=folder)
    os.fsync(folder)
    return name


def write_matrix(folder, raw, text, current):
    if current is not None:
        keep_backup(folder, current)
    publish(folder, dm.MATRIX_FILE, raw, text)


def lists(cell):
    """Every candidate list of a cell."""
    for _, items in candidate_lists(cell):
        yield items


def candidate_lists(cell, path=()):
    """Candidate lists of a cell, keyed by their path within it."""
    if isinstance(cell, list):
        yield path, cell
    elif isinstance(cell, dict):
        if isinstance(cell.get('types'), dict):
            for work_type, items in cell['types'].items():
                if isinstance(items, list):
                    yield (*path, 'types', work_type), items
        if 'run' in cell:
            yield from candidate_lists(cell['run'], (*path, 'run'))
        for key in ('seats', 'third'):
            if isinstance(cell.get(key), list):
                yield (*path, key), cell[key]


def spans(row, cells):
    for key, cell in cells.items():
        span = dm.parse_range(key, dm.ROWS.get(row)) if row in dm.ROWS else None
        if span is not None:
            yield key, range(max(span[0], 1), span[1] + 1), cell


def product_rules(data, row, cells, previous=None):
    """Part F rules `matrix_setup.py` enforces on a row the user wrote; (refusal or None, levels over the ceiling)."""
    if not isinstance(cells, dict):
        return None, []
    previous = previous or {}
    if 'holder' in cells and ('holder' not in previous or cells['holder'] != previous['holder']):
        return 'holder is written only by convert', []
    previous_lists = {levels: dict(candidate_lists(cell)) for _, levels, cell in spans(row, previous)}
    over = []
    for key, levels, cell in spans(row, cells):
        for path, items in candidate_lists(cell):
            old = previous_lists.get(levels, {}).get(path, [])
            for index, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                if 'when' in item:
                    if not index or (items[index - 1], item) not in zip(old, old[1:]):
                        return 'pin and when are written only by convert', []
                elif 'pin' in item and item not in old:
                    return 'pin and when are written only by convert', []
                install = item.get('install') or next(iter((data.get('pools') or {}).get(item.get('pool'), [])), None)
                effort, model = item.get('effort'), item.get('model')
                if row in dm.VOLUME and effort in ('high', 'xhigh', 'max') and item not in old:
                    return 'no high or above for volume shapes', []
                if index == 0 and effort in ('xhigh', 'max'):
                    return 'xhigh and max are never a first pick', []
                if (install and dm.family_of(install) == 'claude' and not dm.gateway(data, install)
                        and any(dm.below_floor(model, level) for level in levels)):
                    return 'Fable from level 4 and Mythos at level 5 only', []
                if effort in dm.SCALE and any(dm.SCALE.index(effort) > dm.SCALE.index(dm.D['ceiling'][str(level)])
                                              for level in levels):
                    over.append(f'{row} {key}')
    return None, sorted(set(over))


def present_installs(text):
    _, rows = inventory_rows(text)
    return {family: {'levels': [1, 5]} for family, (present, _) in (rows or {}).items() if present is True}


def compose(cells, source, text):
    """The whole file `apply` would write: the confirmed rows over the current file's rows."""
    if not isinstance(cells, dict) or not set(cells) <= CELL_KEYS or not isinstance(cells.get('rows'), dict):
        raise Refusal('cells file invalid: an object with rows, and optionally installs, pools and modifiers')
    base = source.data if source.state == 'matrix' else {}
    data = {'schema': dm.SCHEMA, 'consent': today(),
            'source': {'legacy_digest': dm.legacy_digest(text),
                       'converted': (base.get('source') or {}).get('converted')}}
    data['installs'] = cells.get('installs') or base.get('installs') or present_installs(text)
    for key in ('pools', 'modifiers'):
        value = cells[key] if key in cells else base.get(key)
        if value:
            data[key] = value
    rows = dict(base.get('rows') or {})
    changed = []
    for row, cell in cells['rows'].items():
        if cell is None:
            rows.pop(row, None)
        elif rows.get(row) != cell:
            rows[row] = cell
        else:
            continue
        changed.append(row)
    data['rows'] = rows
    return data, changed


def load_cells(path):
    try:
        with open(path, 'rb') as stream:
            raw = stream.read(dm.SIZE_CAP + 1)
        return dm.parse_bytes(raw)
    except dm.Refused as refused:
        raise Refusal('cells file invalid: ' + refused.args[0]) from None
    except OSError:
        raise Refusal('cells file unreadable') from None


def guard(source, text):
    if source.state == 'unsupported':
        raise Refusal('matrix written by a newer version; update the plugin')
    if source.state != 'matrix' and dm.config.usable(am.parse(text)):
        raise Refusal('convert first: the assignment matrix is still the routing source (matrix_setup.py convert)')


def plan_apply(folder, cells, token=None):
    host_raw, text, current, source = state_of(folder)
    guard(source, text)
    data, changed = compose(cells, source, text)
    raw = encode(data)
    # A changed allowlist can now reject a previously valid candidate. Check the preview first.
    if token is not None and token != token_of(raw, host_raw, text):
        raise Refusal('preview stale: preview again')
    previous = source.data['rows'] if source.state == 'matrix' else {}
    over = set()
    for row in changed:
        if row in data['rows']:
            refused, above_ceiling = product_rules(data, row, data['rows'][row], previous.get(row))
            if refused:
                raise Refusal(f'refused by product rule: {refused} ({row})')
            over.update(above_ceiling)
    data, thin = checked(raw, text)
    return host_raw, text, current, source, data, raw, changed, thin, sorted(over)


def entries_of(text, data, state, row, level, work_type=None):
    """The configured candidates of a row at a level. The legacy view drops the coordinator's family from advice,
    which every state does at dispatch, so advice rows compare without it."""
    if state == 'none':
        data, state = dm.default_data(text), 'matrix'
    ctx = dm.Context(text, data, state)
    entries, _ = dm.configured_entries(ctx, dm.Source(state, data), row, level, work_type)
    return [f'{e.phase}:{e.install} {e.model} {e.effort}' for e in entries
            if not (row in dm.ADVICE and e.quota == ctx.coordinator)]


def grid(text, data):
    local = [install for install in data['installs'] if dm.local_gateway(data, install)]
    lines = dm.show_lines(dm.Context(text, data, 'matrix'), dm.Source('matrix', data))
    lines.insert(1, 'local gateways: ' + (', '.join(local) or 'none'))
    return lines


def candidate_changes(text, source, data, rows):
    for row in rows:
        for level in dm.all_levels(row):
            cells = [dm.row_cell(matrix or {}, row, level)[1] for matrix in (source.data, data)]
            selectors = set()
            for cell in cells:
                if isinstance(cell, dict):
                    part = cell.get('run', cell)
                    if isinstance(part, dict):
                        selectors.update(set(part.get('types', {})) - {'*'})
            untyped = None
            for work_type in (None, *sorted(selectors)):
                before = entries_of(text, source.data, source.state, row, level, work_type)
                after = entries_of(text, data, 'matrix', row, level, work_type)
                if work_type is None:
                    untyped = before, after
                elif (before, after) == untyped:
                    continue
                if before != after:
                    yield row, level, work_type, before, after


def candidate_diff(row, level, work_type, before, after):
    label = f'{row} {level if dm.ROWS[row] else "all"}'
    if work_type:
        label += f' ({work_type})'
    return f'parity {label}: ' + (' > '.join(before) or 'none') + ' -> ' + (' > '.join(after) or 'none')


def preview_cells(path):
    with dr.root_folder() as folder:
        host_raw, text, current, source, data, raw, changed, thin, over = plan_apply(folder, load_cells(path))
    print('Target: decision-matrix.json in the data root; host.md is not changed.')
    print('\n'.join(grid(text, data)))
    print('\n'.join(f'change {row}: ' + ('back to defaults' if row not in data['rows'] else 'confirmed cells')
                    for row in changed) or 'change none')
    for change in candidate_changes(text, source, data, changed):
        print(candidate_diff(*change))
    for item in thin:
        print(f'thin row {item}: fewer than two candidates; the eligible set offers no more, written only as shown')
    if over:
        print('Warning: these confirmed cells bypass the default first-dispatch effort ceiling and run at their '
              'stated effort, with reason-required: ' + ', '.join(over))
    print('Backup: the current file is kept as a backup (at most 5).' if current is not None else 'Backup: none (no file yet).')
    print('Token: ' + token_of(raw, host_raw, text))
    print('Nothing written; apply --cells <file> --yes <token> after the user says yes.')


def apply_cells(path, value):
    root = dr.consent_root()
    with dr.root_folder() as folder:
        lock(folder, root)
        _, text, current, _, _, raw, _, _, _ = plan_apply(folder, load_cells(path), token=value)
        write_matrix(folder, raw, text, current)
    print('decision-matrix.json saved; host.md unchanged; no command was run.')


def added_install_only(before, after):
    def route(entry):
        phase, rest = entry.split(':', 1)
        install, model, effort = rest.split(' ', 2)
        return phase, dm.family_of(install), model, effort

    routes = {route(entry) for entry in before}
    return len(after) > len(before) and [entry for entry in after if entry in before] == before and all(
        route(entry) in routes for entry in after if entry not in before)


def classify(row, level):
    if row.startswith('review.'):
        return 1
    if row.startswith('implement.') and level == 5:
        return 3
    if row in dm.VOLUME:
        return 4
    if row == 'image':
        return 6
    return None


def plan_convert(folder):
    host_raw, text, current, source = state_of(folder)
    if source.state == 'unsupported':
        # As `apply` (guard): a file from a newer version is never backed up and replaced by an older one.
        raise Refusal('matrix written by a newer version; update the plugin')
    if source.state == 'matrix':
        raise Refusal('nothing to convert: decision-matrix.json is already the routing source')
    if not dm.config.usable(am.parse(text)):
        raise Refusal('nothing to convert: no usable assignment matrix')
    day = today_date()
    # A legacy-newer file passed validation. Its install metadata still applies to installs in the new section.
    filed = dm.check(current, text, day)[0]['installs'] if source.state == 'legacy-newer' else None
    data, problems = dm.convert_legacy(text, day, filed_installs=filed)
    if problems:
        return host_raw, text, current, None, None, problems
    return host_raw, text, current, data, encode(data), []


def convert(value=None):
    root = dr.consent_root()
    with dr.root_folder() as folder:
        if value is not None:
            lock(folder, root)
        host_raw, text, current, data, raw, problems = plan_convert(folder)
        if problems:
            for problem in problems:
                print(problem)
            print('Nothing written; routing keeps reading the assignment matrix, fully supported.')
            return 3
        _, thin = checked(raw, text)
        if value is not None:
            if value != token_of(raw, host_raw, text):
                raise Refusal('preview stale: preview again')
            write_matrix(folder, raw, text, current)
            print('decision-matrix.json saved from the assignment matrix; host.md unchanged; no command was run.')
            return 0
    print('Target: decision-matrix.json in the data root; host.md and its assignment matrix stay unchanged.')
    print('\n'.join(grid(text, data)))
    changes = {}
    rows = (row for row in dm.ROWS if row not in ('judge', 'committee'))
    for row, level, work_type, before, after in candidate_changes(text, dm.Source('legacy'), data, rows):
        change = 7 if added_install_only(before, after) else classify(row, level)
        changes.setdefault(change, []).append(candidate_diff(row, level, work_type, before, after))
    for number in sorted(n for n in changes if n is not None):
        print(f'expected change {number} ({CHANGE_CLASSES[number]}):')
        print('\n'.join(changes[number]))
    print(f'expected change 5 ({CHANGE_CLASSES[5]}): every row')
    if None in changes:
        print('change outside the expected classes:')
        print('\n'.join(changes[None]))
    for item in thin:
        row, key = item.split(' ')
        added = fill_hint(text, data, row, key)
        print(f'thin row {item}: conversion adds no candidate' + (f'; propose would add {added}' if added else ''))
    print('Backup: the current file is kept as a backup (at most 5).' if current is not None else 'Backup: none (no file yet).')
    print('Token: ' + token_of(raw, host_raw, text))
    print('Nothing written; convert --yes <token> after the user says yes.')
    return 0


def rollback_targets(folder, text):
    found = []
    for name in reversed(backups(folder)):
        try:
            raw = read_private(folder, name)
            checked(raw, text)
            found.append((name, raw))
        except Refusal:
            continue
    return found


def plan_rollback(folder, target, none):
    host_raw, text, current, _ = state_of(folder)
    if current is None:
        raise Refusal('nothing to roll back: no decision-matrix.json')
    if none:
        if not dm.config.usable(am.parse(text)):
            raise Refusal('no rollback target: no usable assignment matrix; run /setup delegation')
        return host_raw, text, current, None, token_of(b'remove ' + hashlib.sha256(current).hexdigest().encode(), host_raw, text)
    if not BACKUP.fullmatch(target or ''):
        raise Refusal('no rollback target: name one backup that rollback lists')
    raw = read_private(folder, target)
    if raw is None:
        raise Refusal('no rollback target: backup missing')
    checked(raw, text)
    return host_raw, text, current, raw, token_of(raw, host_raw, text)


def rollback(target=None, none=False, value=None):
    root = dr.consent_root()
    with dr.root_folder() as folder:
        if target is None and not none:
            _, text, current, source = state_of(folder)
            usable = dm.config.usable(am.parse(text))
            targets = rollback_targets(folder, text)
            print(f'source={source.state}')
            for name, _ in targets:
                print(f'backup {name}: usable')
            print('legacy section: ' + ('usable (rollback --none)' if usable else 'absent or unusable'))
            if not targets and not usable:
                print('no rollback target; run /setup delegation')
                return 3
            return 0
        if value is not None:
            lock(folder, root)
        host_raw, text, current, raw, token = plan_rollback(folder, target, none)
        if value is None:
            if raw is not None:
                print('\n'.join(grid(text, dm.parse_bytes(raw))))
            else:
                print('decision-matrix.json would be removed; the assignment matrix in host.md routes again (source=legacy).')
            print('Backup: the current file is kept as a backup (at most 5).')
            print('Token: ' + token)
            print('Nothing written; rollback ' + ('--none' if none else '--to <backup>') + ' --yes <token> after the user says yes.')
            return 0
        if value != token:
            raise Refusal('preview stale: preview again')
        keep_backup(folder, current)
        if raw is None:
            os.unlink(dm.MATRIX_FILE, dir_fd=folder)
            os.fsync(folder)
        else:
            publish(folder, dm.MATRIX_FILE, raw, text)
    print('Rolled back; host.md unchanged; no command was run.')
    return 0


# Proposing (part I2 step 3, E10): the defaults the resolver gives each row, shaped by the user's preferences and
# filled to the candidate floor with other efforts or models the same installs serve.

def shift(family, effort, step):
    words = dm.FAM.get(family, {}).get('words', [])
    if effort not in dm.SCALE or effort not in words:
        return effort
    index = dm.SCALE.index(effort) + step
    if 0 <= index < len(dm.SCALE) and dm.SCALE[index] in words and dm.SCALE[index] not in ('xhigh', 'max'):
        return dm.SCALE[index]
    return effort


def allowed_tuple(ctx, row, level, install, model, effort):
    family = dm.family_of(install)
    if family not in dm.FAM or not dm.serves(ctx.data, install, model, effort, ctx.allowed):
        return False
    if not dm.effort_ok(install, model, effort) or effort in dm.FAM[family].get('never', []):
        return False
    if dm.UNAVAILABLE.search(model) or (model == dm.LUNA and row != 'mechanical'):
        return False
    if family == 'claude' and not dm.gateway(ctx.data, install) and dm.below_floor(model, level):
        return False
    return not (row in dm.VOLUME and effort in ('high', 'xhigh', 'max')) and effort not in ('xhigh', 'max')


def extras(ctx, row, level, items):
    """Other tuples the installs already in the list serve: another effort, then another model at that effort."""
    for item in list(items):
        install = item.get('install')
        if not install:
            continue
        family = dm.family_of(install)
        for step in (-1, 1):
            yield {'install': install, 'model': item['model'], 'effort': shift(family, item['effort'], step)}
        models = dm.FAM.get(family, {}).get('models', {})
        tiers = sorted(models, key=lambda m: (dm.TIERS.index(models[m].get('tier', 'fast'))
                                              if models[m].get('tier') in dm.TIERS else 0), reverse=True)
        for model in tiers:
            yield {'install': install, 'model': model, 'effort': item['effort']}


def fill(ctx, row, level, items, target=3):
    found = [dict(item) for item in items]
    keys = {json.dumps(item, sort_keys=True) for item in found}
    added = []
    for extra in extras(ctx, row, level, found):
        if len(found) >= target:
            break
        key = json.dumps(extra, sort_keys=True)
        if key in keys or not allowed_tuple(ctx, row, level, extra['install'], extra['model'], extra['effort']):
            continue
        keys.add(key)
        found.append(extra)
        added.append(extra)
    return found, added


def fill_hint(text, data, row, key):
    ctx = dm.Context(text, data, 'matrix')
    cell = data['rows'][row][key]
    level = (dm.parse_range(key, dm.ROWS[row]) or (1, 1))[0] or 1
    for items in lists(cell):
        if len(items) < 2:
            _, added = fill(ctx, row, level, [i for i in items if 'install' in i], target=2)
            return ', '.join(f"{a['install']} {a['model']} {a['effort']}" for a in added)
    return ''


def load_prefs(path):
    prefs = load_cells(path)
    avoid = prefs.get('avoid', {}) if isinstance(prefs, dict) else None
    if (not isinstance(prefs, dict) or not set(prefs) <= {'cost', 'avoid', 'pool'}
            or prefs.get('cost', 'balanced') not in ('economical', 'balanced', 'best')
            or not isinstance(avoid, dict) or not set(avoid) <= set(GROUPS)
            or any(not isinstance(v, list) or not set(v) <= set(dm.FAMILY_ORDER) for v in avoid.values())
            or type(prefs.get('pool', False)) is not bool):
        raise Refusal('preferences invalid: cost (economical, balanced, best), avoid per group, pool yes or no')
    return prefs


# The method of part D2 over the catalog's dated evidence (`evidence` in the defaults file) and the user's ledger.

EVIDENCE = dm.D.get('evidence') or {}
CLASSES = tuple(EVIDENCE.get('classes') or ())
LEDGER_ROWS = lambda row: row.startswith('implement.') or row == 'plan'  # noqa: E731  (the ledger measures acceptance)
QUALITY_FREE = lambda row: row.startswith(('review.', 'advisor')) or row == 'committee'  # noqa: E731
DRIFT_STATE = 'matrix-drift-offers.json'
DRIFT_DAYS = 30


def tuple_of(item):
    return item.get('install') or item.get('pool'), item.get('model'), item.get('effort')


def name_of(item):
    return ' '.join(str(part) for part in tuple_of(item))


def score(bench, item):
    """A benchmark's score for a candidate: the `model effort` key first, then the `model` key, else None."""
    scores = bench.get('scores') or {}
    for key in (f"{item.get('model')} {item.get('effort')}", item.get('model')):
        if isinstance(scores.get(key), (int, float)):
            return scores[key]
    return None


def cohort_source(row, items, evidence=None):
    """Part D2 step 2: the one benchmark of the highest class that covers the most candidates (at least two) of this
    row; a tie goes to the newer reading, then to the benchmark name. Classes are never averaged."""
    evidence = EVIDENCE if evidence is None else evidence
    classes = list(evidence.get('classes') or ())
    found = []
    for bench in evidence.get('benchmarks') or ():
        if row not in (bench.get('rows') or ()) or bench.get('class') not in classes:
            continue
        covered = sum(score(bench, item) is not None for item in items)
        if covered >= 2:
            read = datetime.date.fromisoformat(bench['read']).toordinal()
            found.append(((classes.index(bench['class']), -covered, -read, bench['name']), bench))
    return min(found, key=lambda pair: pair[0])[1] if found else None


def tie_groups(scored, margin):
    """Candidates sorted by score, highest first, into groups: a new group starts at the first candidate whose score
    is at least the margin below the current group's first member, so the result is a total order of groups."""
    groups = []
    for value, item in sorted(scored, key=lambda pair: -pair[0]):
        if groups and groups[-1][0] - value < margin:
            groups[-1][1].append(item)
        else:
            groups.append([value, [item]])
    return [members for _, members in groups]


def tie_rank(item, family):
    """(model family, ladder rank) of a candidate, the rank None where the catalog does not know the model."""
    try:
        model_family = dm.model_family(family(item), item.get('model'))
    except StopIteration:  # an install name of no known family
        return None, None
    return model_family, dm.model_rank(model_family, item.get('model'))


def tie_order(group, by_install, cost, family):
    """Part D2 step 4 inside one tie group: (members, note). Under `best`, when every member is of one model family
    with a known rank, the higher rank goes first and, at equal rank, the lower effort (the cheaper); otherwise the
    group keeps `installs` order (the catalog records no cost class, so `economical` and `balanced` decide nothing)."""
    ranks = [tie_rank(item, family) for item in group] if cost == 'best' else []
    if not ranks or len({f for f, _ in ranks}) != 1 or any(r is None for _, r in ranks):
        return by_install(group), 'tie, cost unknown'
    rank = {id(item): r for item, (_, r) in zip(group, ranks)}
    effort = {id(item): dm.SCALE.index(item['effort']) if item.get('effort') in dm.SCALE else len(dm.SCALE)
              for item in group}
    keep = {id(item): n for n, item in enumerate(by_install(group))}
    members = sorted(group, key=lambda item: (-rank[id(item)], effort[id(item)], keep[id(item)]))
    return members, 'tie, best: higher rank first, then lower effort'


def evidence_order(row, items, order, evidence=None, cost=None, family=None):
    """(candidates, evidence line per candidate) by part D2 steps 2 and 4. `order` gives each install's place in
    `installs`; a tie keeps that order unless `tie_order` ranks it under the `best` cost preference. `family` maps a
    candidate to its install family (default: the install's own)."""
    evidence = EVIDENCE if evidence is None else evidence
    family = family or (lambda item: dm.family_of(item.get('install') or ''))
    place = {id(item): (order.get(tuple_of(item)[0], len(order)), n) for n, item in enumerate(items)}
    by_install = lambda group: sorted(group, key=lambda item: place[id(item)])  # noqa: E731
    bench = cohort_source(row, items, evidence)
    if bench is None:
        ranked = by_install(items)
        return ranked, {id(item): 'no evidence: installs order; the user decides' for item in ranked}
    margin = bench.get('margin', evidence.get('tie_margin', 2))
    covered = [(score(bench, item), item) for item in items if score(bench, item) is not None]
    ranked, lines = [], {}
    label = f"{bench['name']} ({bench['class']}, read {bench['read']})"
    for group in tie_groups(covered, margin):
        members, note = tie_order(group, by_install, cost, family) if len(group) > 1 else (group, '')
        for item in members:
            ranked.append(item)
            lines[id(item)] = f'{label} {score(bench, item)}' + (f'; {note}' if note else '')
    for item in by_install([item for item in items if score(bench, item) is None]):
        ranked.append(item)
        lines[id(item)] = f"incomparable: {bench['name']} does not cover it; the user places it"
    return ranked, lines


def ledger_stats(text_today, rows=None):
    """Finished dispatches per (row, level, install, model, effort) within the catalog's window: [runs, first-pass,
    completed]. Reads `ledger.jsonl` in the data root; a missing or unreadable ledger is an empty one."""
    window = (EVIDENCE.get('ledger') or {}).get('days', 90)
    since = text_today - datetime.timedelta(days=window)
    try:
        text = dr.read_data('ledger.jsonl', 16 * 1024 * 1024).decode('utf-8')
    except (OSError, ValueError, UnicodeError):
        return {}
    starts, finishes = {}, {}
    for line in text.split('\n'):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get('id'), str):
            if record.get('event') == 'start':
                starts[record['id']] = record
            elif record.get('event') == 'finish':
                finishes[record['id']] = record
    stats = {}
    for ident, finish in finishes.items():
        start = starts.get(ident)
        try:
            day = datetime.date.fromisoformat(str(finish.get('ts', ''))[:10])
        except ValueError:
            continue
        if start is None or day < since or type(start.get('level')) is not int or not isinstance(start.get('row'), str):
            continue
        if rows is not None and start['row'] not in rows:
            continue
        key = (start['row'], start['level'], start.get('install') or start.get('agent'), start.get('model'),
               start.get('effort'))
        entry = stats.setdefault(key, [0, 0, 0])
        entry[0] += 1
        entry[1] += finish.get('outcome') == 'accepted' and finish.get('rework_rounds') == 0
        entry[2] += finish.get('outcome') in ('accepted', 'rejected')
    return stats


def sample(stats, row, levels, item, pools=None):
    """[runs, first-pass, completed] of one candidate over the levels of a cell; a pool's candidate sums its
    members, since the ledger records the install a dispatch ran on."""
    total = [0, 0, 0]
    installs = (pools or {}).get(item['pool'], []) if item.get('pool') else [item.get('install')]
    for level in levels:
        for install in installs:
            for n, value in enumerate(stats.get((row, level, install, item.get('model'), item.get('effort')),
                                                (0, 0, 0))):
                total[n] += value
    return total


def ledger_order(row, levels, items, stats, pools=None):
    """Part D2 step 3 for `implement.*` and `plan`: only when every candidate has the minimum sample (proposal P2),
    tie groups by first-pass rate with the P2 margin, the evidence order kept within each group; else None."""
    rule = EVIDENCE.get('ledger') or {}
    if not LEDGER_ROWS(row) or len(items) < 2:
        return None
    counts = [sample(stats, row, levels, item, pools) for item in items]
    if any(runs < rule.get('min_runs', 20) for runs, _, _ in counts):
        return None
    rates = {id(item): 100 * first / runs for item, (runs, first, _) in zip(items, counts)}
    keep = {id(item): n for n, item in enumerate(items)}
    groups = tie_groups([(rates[id(item)], item) for item in items], rule.get('margin', 15))
    return [item for group in groups for item in sorted(group, key=lambda item: keep[id(item)])]


def ledger_note(row, levels, item, stats, best, pools=None):
    runs, first, completed = sample(stats, row, levels, item, pools)
    if not runs:
        return ''
    rule = EVIDENCE.get('ledger') or {}
    note = f'; ledger first pass {round(100 * first / runs)}% of {runs} runs'
    if (QUALITY_FREE(row) and runs >= rule.get('min_runs', 20) and best is not None
            and 100 * completed / runs < best - rule.get('margin', 15)):
        note += ', unreliable (completion below the row best); the user decides'
    return note


def method(ctx, row, level, items, stats, evidence=None, cost=None):
    """(candidates, {id: evidence line}) for one cell by part D2 steps 2 to 5, before the floor fillers."""
    order = {name: n for n, name in enumerate(ctx.data.get('installs') or {})}
    pools = ctx.data.get('pools') or {}
    for pool, members in pools.items():
        order[pool] = min(order.get(member, len(order)) for member in members)
    ranked, lines = evidence_order(row, items, order, evidence, cost, lambda item: family_of_item(ctx, item))
    reordered = ledger_order(row, [level], ranked, stats, pools)
    if reordered is not None and reordered != ranked:
        ranked = reordered
        for item in ranked:
            lines[id(item)] += '; reordered by the ledger (minimum sample met)'
    if row.startswith('review.') and ranked and family_of_item(ctx, ranked[0]) == ctx.coordinator:
        other = next((item for item in ranked if family_of_item(ctx, item) != ctx.coordinator), None)
        if other is not None:
            ranked.remove(other)
            ranked.insert(0, other)
            lines[id(other)] += "; placed first: a family other than the coordinator's"
    rule = EVIDENCE.get('ledger') or {}
    done = [sample(stats, row, [level], item, pools) for item in ranked]
    sampled = [100 * completed / runs for runs, _, completed in done if runs >= rule.get('min_runs', 20)]
    best = max(sampled) if sampled else None
    for item in ranked:
        lines[id(item)] += ledger_note(row, [level], item, stats, best, pools)
    return ranked, lines


def family_of_item(ctx, item):
    """The family of an install or of a pool's members (one family per pool, part E2)."""
    members = (ctx.data.get('pools') or {}).get(item.get('pool'), [None])
    return dm.family_of(item.get('install') or members[0] or '')


def efforts_by_preference(family, reference, cost):
    """The family's first-pick effort words in the order the cost preference tries them (part D2 step 4: the lower
    effort is the cheaper): `economical` lowest first, `best` highest first, `balanced` nearest the reference."""
    words = [w for w in dm.SCALE if w in dm.FAM.get(family, {}).get('words', {}) and w not in ('xhigh', 'max')]
    if cost == 'economical':
        return words
    if cost == 'best':
        return words[::-1]
    centre = dm.SCALE.index(reference) if reference in dm.SCALE else dm.SCALE.index('medium')
    return sorted(words, key=lambda w: (abs(dm.SCALE.index(w) - centre), dm.SCALE.index(w)))


def cohort(ctx, row, level, avoid, cost):
    """Part D2 step 1: every eligible (install or pool, model, effort) of this cell, before any ranking or cap. The
    resolver's own candidates for the cell come first, so a tie keeps them ahead of an alternative on the same
    install; a pool stands for its members (part E2). Only members whose level band covers this level count, and a
    gateway install offers only its own served ids (part D1)."""
    pools = ctx.data.get('pools') or {}
    installs = ctx.data.get('installs') or {}
    pooled = {member: pool for pool, members in pools.items() for member in members}
    columns = []
    for install in installs:
        column = pooled.get(install, install)
        if column not in columns:
            columns.append(column)

    def eligible(column):
        """The members of an install or pool whose level band covers this level."""
        return [m for m in pools.get(column, [column])
                if isinstance(installs.get(m), dict) and len(installs[m].get('levels') or ()) == 2
                and installs[m]['levels'][0] <= level <= installs[m]['levels'][1]]

    def served(column):
        """The models a column can offer: each member's gateway ids, else the family's catalog models."""
        members = eligible(column)
        models = []
        for member in members:
            ids = installs[member].get('gateway') if dm.gateway(ctx.data, member) else \
                dm.FAM.get(dm.family_of(member), {}).get('models', {})
            models += [m for m in ids if m not in models]
        return models

    phases = dm.configured_phases(ctx, row, level, None, False)
    seeds = next((c for phase, c, _ in phases if phase == 'run'), phases[-1][1] if phases else [])
    reference = {}
    items = []

    def add(column, model, effort):
        item = {'pool': column, 'model': model, 'effort': effort} if column in pools else \
            {'install': column, 'model': model, 'effort': effort}
        members = eligible(column)
        if item not in items and members and dm.family_of(members[0]) not in avoid and any(
                allowed_tuple(ctx, row, level, member, model, effort) for member in members):
            items.append(item)

    for cand in seeds:
        column = cand.pool or pooled.get(cand.install, cand.install)
        if cand.drop or not column:
            continue
        reference.setdefault(column, cand.effort)
        for effort in efforts_by_preference(dm.family_of(pools.get(column, [column])[0]), cand.effort, cost):
            add(column, cand.model, effort)
    for column in columns:
        family = dm.family_of(pools.get(column, [column])[0])
        for model in served(column):
            for effort in efforts_by_preference(family, reference.get(column, 'medium'), cost):
                add(column, model, effort)
    return items


def capped(items, cap):
    """Part D2 step 6: the ranked list cut to `cap`. The cut keeps one tuple per install or pool first, then one per
    (install or pool, model), then the other efforts, so one install's variants never crowd out the others; the kept
    tuples stay in rank order."""
    kept = []
    for depth in (1, 2, 3):
        seen = {tuple_of(item)[:depth] for item in kept}
        for item in items:
            if len(kept) < cap and item not in kept and tuple_of(item)[:depth] not in seen:
                kept.append(item)
                seen.add(tuple_of(item)[:depth])
    return [item for item in items if item in kept]


def propose(path):
    prefs = load_prefs(path)
    with dr.root_folder() as folder:
        _, text, _, source = state_of(folder)
    installs = (source.data or {}).get('installs') if source.state == 'matrix' else None
    data = {'schema': dm.SCHEMA, 'consent': today(), 'installs': installs or present_installs(text),
            'rows': {}}
    if source.state == 'matrix' and source.data.get('pools') and prefs.get('pool', True):
        data['pools'] = source.data['pools']
    if not data['installs']:
        raise Refusal('no installs: run /setup scan first')
    ctx = dm.Context(text, data, 'matrix')
    stats = ledger_stats(today_date())
    cost = prefs.get('cost', 'balanced')
    rows, evidence, thin, incomparable = {}, [], [], []
    for row in PROPOSED:
        avoid = set(next((v for g, v in prefs.get('avoid', {}).items() if GROUPS[g](row)), []))
        cells = {}
        for level in dm.all_levels(row):
            items, lines = method(ctx, row, level, cohort(ctx, row, level, avoid, cost), stats, cost=cost)
            items = capped(items, APPLY_CAP)
            for item in items:
                evidence.append(f'evidence {row} {level} {name_of(item)}: {lines[id(item)]}')
            loose = [name_of(item) for item in items if lines[id(item)].startswith('incomparable')]
            if loose:
                incomparable.append(f"incomparable {row} {level}: {', '.join(loose)}")
            if len(items) < 2:
                thin.append(f'thin row {row} {level}: the eligible set offers {len(items)} candidate(s)')
            if not items:
                cells[str(level)] = {'default': True} if not (row.startswith('implement.') and level == 5) else None
            elif row.startswith('implement.') and level == 5:
                cells[str(level)] = {'plan': True, 'run': items}
            else:
                cells[str(level)] = items
        if any(cell is None for cell in cells.values()):
            continue
        rows[row] = cells
    result = {'cells': {'rows': rows}, 'evidence': evidence, 'thin': thin}
    if incomparable:
        result['incomparable'] = incomparable
    print(json.dumps(result, indent=1))
    return 0


def discover():
    """Installs from host.md with their allowed models, gateway ids, quota state and the current source state."""
    with dr.root_folder() as folder:
        fcntl.flock(folder, fcntl.LOCK_SH | fcntl.LOCK_NB)
        _, text, _, source = state_of(folder)
        snap = settings.snapshot_for(text)
    probe = dm.quota_probe
    quota = probe.reply_lines(probe.read_installs((agent, label) for agent, entry in probe.config(snap).items()
                                                  for label in entry['configs']), snap)
    picked = choices(snap)
    allowed = dm.host_allowed(text)
    filed = (source.data or {}).get('installs', {}) if source.state == 'matrix' else {}
    installs = []
    for helper in picked['helpers']:
        entry = {'name': helper['name'], 'family': helper['family'], 'present': helper['present'],
                 'allowed': allowed.get(helper['family']), 'in_matrix': helper['name'] in filed}
        record = filed.get(helper['name'], {})
        entry.update({key: record[key] for key in ('gateway', 'local') if key in record})
        installs.append(entry)
    result = {'inventory': picked['inventory'], 'coordinator': picked['coordinator'], 'source': source.state,
               'installs': installs, 'quota': quota,
              'reach': {family: sorted(settings.reach(snap, family)[1]) for family in settings.FAMILIES},
              'quota_installs': {agent: sorted(entry['configs']) for agent, entry in
                               settings.quota_probe(snap, inventory=True).items()}}
    if source.note:
        result['note'] = source.note
    if 'advice' in picked:
        result['advice'] = picked['advice']
    print(json.dumps(result, separators=(',', ':')))
    return 0 if picked['inventory'] == 'current' else 3


def drift(ledger=False):
    """What a new catalog or rule changes for the confirmed file: models no longer served, cells a rule now refuses."""
    with dr.root_folder() as folder:
        _, text, _, source = state_of(folder)
    print(f'drift source={source.state}')
    if ledger:
        return drift_ledger(source, text)
    if source.state != 'matrix':
        print(source.note or 'no confirmed matrix: nothing to compare')
        return 0
    data, found = source.data, []
    ctx = dm.Context(text, data, 'matrix')
    for row, cells in data['rows'].items():
        refused, _ = product_rules(data, row, {k: v for k, v in cells.items() if k != 'holder'})
        if refused and 'convert' not in refused and 'four' not in refused:
            found.append(f'drift {row}: refused by product rule now: {refused}')
        for key, levels, cell in spans(row, cells):
            for items in lists(cell):
                for item in items:
                    install, model = item.get('install'), item.get('model')
                    if install and not dm.gateway(data, install) and model not in ('app', 'default') and \
                            not dm.serves(data, install, model, item.get('effort'), ctx.allowed):
                        found.append(f'drift {row} {key}: {install} {model} not served or not in the catalog')
                    elif install and dm.UNAVAILABLE.search(str(model)):
                        found.append(f'drift {row} {key}: {install} {model} unavailable')
    found += [f'thin row {item}' for item in source.thin]
    print('\n'.join(found) or 'no drift')
    return 0


def read_offers(folder):
    try:
        raw = dr.read_file(folder, DRIFT_STATE, 65536)
        offers = json.loads(raw.decode('utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, UnicodeError):
        return {}  # an unreadable mark offers again; it is rewritten below
    return {k: v for k, v in offers.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(offers, dict) else {}


def drift_ledger(source, text):
    """Part I1: confirmed cells whose ledger sample now meets the minimum and would change the recommendation, each
    offered at most once per 30 days. The mark holds only row keys, level ranges, work type words and dates."""
    if source.state != 'matrix':
        print(source.note or 'no confirmed matrix: nothing to compare')
        return 0
    day = today_date()
    stats = ledger_stats(day)
    found = []
    for row, cells in source.data['rows'].items():
        if not LEDGER_ROWS(row) or not isinstance(cells, dict):
            continue
        for key, levels, cell in spans(row, cells):
            own = cell.get('run') if isinstance(cell, dict) and 'plan' in cell else cell
            # A confirmed `types` cell holds one list per work type (part E4); each is offered on its own.
            if isinstance(own, dict) and isinstance(own.get('types'), dict):
                configured = [(f'{row} {key} type {kind}', items) for kind, items in own['types'].items()]
            else:
                configured = [(f'{row} {key}', own)]
            for label, items in configured:
                if not isinstance(items, list):
                    continue
                reordered = ledger_order(row, list(levels), items, stats, source.data.get('pools'))
                if reordered is not None and reordered != items:
                    found.append((label, ' > '.join(name_of(item) for item in reordered)))
    with dr.data_folder('state', create=True, private=True) as folder:
        offers = read_offers(folder)
        offers = {cell: when for cell, when in offers.items()
                  if (day - datetime.date.fromisoformat(when)).days < DRIFT_DAYS} if offers else {}
        due = [(cell, order) for cell, order in found if cell not in offers]
        for cell, order in due:
            print(f'drift ledger {cell}: the ledger now meets the minimum sample; recommended order {order}')
            offers[cell] = day.isoformat()
        if due:
            dr.atomic_write(folder, DRIFT_STATE, json.dumps(offers, sort_keys=True).encode())
    if not due:
        print('no ledger drift')
    return 0


def main(argv=None):
    try:
        return run(argv)
    except Refusal as refusal:
        print('Decision matrix setup refused: ' + refusal.args[0], file=sys.stderr)
        return 3


def run(argv=None):
    try:
        parser = cs.Parser(description=__doc__)
        commands = parser.add_subparsers(dest='action', required=True)
        for name in ('validate', 'preview'):
            sub = commands.add_parser(name)
            sub.add_argument('--line', action='append', default=[], metavar='AGENT_LINE')
            sub.add_argument('--judge', required=name == 'validate', choices=('jev', 'host'))
            sub.add_argument('--consent', required=name == 'validate', choices=('yes', 'no'))
            if name == 'preview':
                sub.add_argument('--cells', metavar='FILE')
        app = commands.add_parser('apply')
        target = app.add_mutually_exclusive_group(required=True)
        target.add_argument('--digest')
        target.add_argument('--cells', metavar='FILE')
        app.add_argument('--yes', metavar='TOKEN')
        app.add_argument('--consent', choices=('yes',))
        app.add_argument('--ack-dropped', action='store_true')
        commands.add_parser('discover')
        sub = commands.add_parser('propose')
        sub.add_argument('--prefs', required=True, metavar='FILE')
        sub = commands.add_parser('convert')
        sub.add_argument('--yes', metavar='TOKEN')
        sub = commands.add_parser('rollback')
        which = sub.add_mutually_exclusive_group()
        which.add_argument('--to', metavar='BACKUP')
        which.add_argument('--none', action='store_true')
        sub.add_argument('--yes', metavar='TOKEN')
        sub = commands.add_parser('drift')
        sub.add_argument('--ledger', action='store_true')
        commands.add_parser('migrate').add_argument('--approve-instruction-check', action='store_true')
        commands.add_parser('show')
        commands.add_parser('candidates')
        commands.add_parser('choices')
        recommend_parser = commands.add_parser('recommend')
        recommend_parser.add_argument('--works', action='append', default=[], metavar='HELPER=TYPES')
        recommend_parser.add_argument('--detected', metavar='HOST:FAMILIES')
        recommend_parser.add_argument('--default', action='store_true')
        args = parser.parse_args(argv)
        if args.action == 'discover':
            return discover()
        if args.action == 'propose':
            return propose(args.prefs)
        if args.action == 'convert':
            return convert(args.yes)
        if args.action == 'rollback':
            return rollback(args.to, args.none, args.yes)
        if args.action == 'drift':
            return drift(args.ledger)
        if args.action == 'preview' and args.cells:
            preview_cells(args.cells)
            return 0
        if args.action == 'apply' and args.cells:
            if not args.yes:
                raise Refusal('apply --cells needs --yes <token> from its preview')
            apply_cells(args.cells, args.yes)
            return 0
        if args.action == 'preview' and (args.judge is None or args.consent is None):
            raise ValueError('preview needs --cells, or --judge and --consent')
        if args.action == 'show':
            return show()
        if args.action == 'candidates':
            print(json.dumps(candidates(), separators=(',', ':')))
            return 0
        if args.action == 'choices':
            print(json.dumps(choices(), separators=(',', ':')))
            return 0
        if args.action == 'recommend':
            print(json.dumps(recommend(works_entries=args.works, detected=args.detected, default=args.default),
                             separators=(',', ':')))
            return 0
        if args.action == 'validate':
            print(am.render(build_values(args.line, args.judge, args.consent)), end='')
            print('Valid; nothing written.')
        elif args.action == 'preview':
            preview('set', build_values(args.line, args.judge, args.consent))
        elif args.action == 'migrate':
            text = ''
            with dr.root_folder() as folder:
                raw, _ = read_host(folder)
                text = raw.decode('utf-8') if raw is not None else ''
            route = build_route(text)
            instruction, extra, more = route if route is not None else (None, [], [])
            if sections(text, am.HEADING) or not (sections(text, ROLES_HEADING) or sections(text, LEVELS_HEADING)):
                if route is None:
                    raise ValueError('nothing to migrate')
                preview('route', None, extra, more, instruction, True, args.approve_instruction_check, raw or b'')
            else:
                values, dropped, notes = build_migration(text)
                preview('migrate', values, dropped + extra, notes + more, instruction, route is not None,
                        args.approve_instruction_check, raw or b'')
        else:
            apply(args.digest, args.consent, args.ack_dropped)
        return 0
    except Dropped:
        print('Assignment matrix setup refused: unmapped legacy lines need --ack-dropped.', file=sys.stderr)
        return 3
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError, RecursionError) as error:
        message = writer.diagnostic(error) or 'invalid arguments, unsafe or changed file, or stale preview; preview again.'
        print('Assignment matrix setup refused: ' + message, file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
