#!/usr/bin/env python3
"""Read a repository's task and delegation records into a bounded report."""
import argparse
import html
import importlib.util
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import project_progress as pp
import dev_build_state
import fnl_metrics as metrics

LEDGER = HERE.parent.parent / "delegate/scripts/ledger.py"
ROW_LIMIT = 40
DOCUMENT_DIRS = ("docs/specs", "docs/spec", "specs")
METRICS_FILE_LIMIT = 8 * 1024 * 1024


def clean_name(value, limit):
    return "".join(ch for ch in value if unicodedata.category(ch) not in ("Cc", "Cf", "Cs")
                   and ch not in "\u2028\u2029")[:limit].strip()


def read_ledger(cwd):
    if not LEDGER.is_file():
        return {}, {}, None, "delegate skill is unavailable", None
    try:
        spec = importlib.util.spec_from_file_location("status_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        project = ledger.this_project(cwd)
        if project is None:
            return {}, {}, None, "repository ledger project is unknown", None
        # The ledger reader treats an absent file as empty. Check its presence to distinguish the two.
        with ledger.dr.data_folder() as folder:
            os.stat("ledger.jsonl", dir_fd=folder, follow_symlinks=False)
        starts, finishes = ledger.load()
        starts = {ident: run for ident, run in starts.items() if run["project"] == project}
        # An older `delegate` skill beside this one has no such line.
        unverified = ledger.unverified_lines(starts, finishes) if hasattr(ledger, "unverified_lines") else []
        return starts, finishes, project, None, unverified[0] if unverified else None
    except FileNotFoundError:
        return {}, {}, None, "ledger file is missing", None
    except (ImportError, OSError, ValueError, TypeError):
        return {}, {}, None, "ledger could not be read", None


def kept_tasks(cwd, since, until):
    """Sum existing keep events from the UTC months that overlap the report window."""
    repo = metrics.repo_code(cwd)
    folder = metrics._open_store()
    if folder is None:
        return 0
    total = 0
    try:
        for month in sorted({f"{since:%Y-%m}", f"{until:%Y-%m}"}):
            try:
                raw = metrics.dr.read_file(folder, f"events-{month}.jsonl", METRICS_FILE_LIMIT)
            except FileNotFoundError:
                continue
            for line in raw.splitlines():
                try:
                    event = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if (isinstance(event, dict) and event.get("event") == "kept" and event.get("repo") == repo
                        and metrics.valid_event(event) and since <= pp.timestamp(event["ts"]) <= until):
                    total += event["tasks"]
    finally:
        os.close(folder)
    return total


def delegation_line(cwd, starts, ledger_readable, now):
    until = now.astimezone(timezone.utc)
    since = until - timedelta(days=7)
    dispatched = sum(since <= at <= until for start in starts.values()
                     if start["kind"] == "implement" and (at := pp.timestamp(start["ts"])) is not None)
    counts = f"{dispatched} dispatched" if ledger_readable else "dispatched count unavailable"
    prefix = "Delegation, last 7 days: "
    if not metrics.enabled():
        return f"{prefix}{counts}. Kept count needs usage metrics on."
    try:
        kept = kept_tasks(cwd, since, until)
    except (OSError, ValueError):
        return f"{prefix}{counts}. Kept count unavailable."
    return f"{prefix}{kept} kept, {counts}."


def spec_names(fd):
    # Follow collect's folder order and recognition, including duplicate numeric prefixes.
    folders = [(name, int(name[:3])) for name, folder, _ in pp.directory_entries(fd, "specs", [])
               if folder and re.fullmatch(r"[0-9]{3}-.+", name)]
    names = []
    for name, number in folders[-60:]:
        base = "specs/" + name
        files = {file for file, _, regular in pp.directory_entries(fd, base, []) if regular}
        if "plan.md" in files:
            names.append((number, name))
            continue
        for file in ("spec.md", "tasks.md"):
            if file in files:
                try:
                    pp.read_task(fd, base + "/" + file)
                except (OSError, ValueError):
                    continue
                names.append((number, name))
                break
    return names


def record_names(fd):
    # Ordinals are assigned after unfinished-first retention, then sorted by filename.
    remaining, records = 200, []
    for directory in DOCUMENT_DIRS:
        skipped = []
        entries = pp.directory_entries(fd, directory, skipped, cap=remaining)
        remaining -= len(entries)
        if directory == "specs" and (skipped or any(
                folder and re.fullmatch(r"[0-9]{3}-.+", name) for name, folder, _ in entries)):
            break
        files = [(name, regular) for name, _, regular in entries
                 if name.lower().endswith(".md") and name != "index.md" and name.upper() not in pp.INSTRUCTION_FILES]
        for name, regular in files:
            if not regular:
                continue
            try:
                item = pp.work_record(pp.read_task(fd, directory + "/" + name, pp.DOC_LIMIT), 1)
            except (OSError, ValueError):
                continue
            if item:
                records.append((item["state"] == "done", name))
        if files or remaining <= 0:
            break
    return sorted(name for _, name in sorted(records)[:ROW_LIMIT]), max(0, len(records) - ROW_LIMIT)


def document_names(fd, directory, recognition):
    if recognition == "index":
        index = pp.read_task(fd, directory + "/index.md", pp.DOC_LIMIT)
        names = [name for cells in pp.table_rows(index) if (name := pp.index_link(cells)) is not None]
        return names[:ROW_LIMIT], max(0, len(names) - ROW_LIMIT)
    names = [name for name, _, regular in pp.directory_entries(fd, directory, [])
             if regular and name.lower().endswith(".md") and name != "index.md"
             and name.upper() not in pp.INSTRUCTION_FILES]
    readable = []
    for name in names[:ROW_LIMIT]:
        try:
            pp.read_task(fd, directory + "/" + name, pp.DOC_LIMIT)
        except (OSError, ValueError):
            continue
        readable.append(name)
    return readable, max(0, len(names) - ROW_LIMIT)


def feature_rows(cwd, progress):
    source, items = progress.get("source"), progress["features"]
    root = pp.find_root(cwd)
    omitted = 0
    with pp.budget(), pp.open_dir(root) as fd:
        if source == "speckit":
            folders = spec_names(fd)
            if [number for number, _ in folders] != [item["feature"] for item in items]:
                raise ValueError("feature folders changed")
            names = [name for _, name in folders]
        elif source == "work-record":
            names, omitted = record_names(fd)
        elif source == "checkbox":
            state, values = pp.store.settings_state(root)
            names = [Path(values["tasks"]).name] if state == "approved" and "tasks" in values else []
        else:
            names, omitted = document_names(fd, source, progress["recognition"])
    if len(names) != len(items) or any(not clean_name(name, 60) for name in names):
        raise ValueError("feature names unavailable")
    rows = []
    for name, item in zip(names, items):
        # Document status and package counts are metadata, not checkboxes.
        total = item["total"] if item["tasks"] else None
        state = {"done": "done", "active": "doing"}.get(item["state"], "todo")
        if total is None and state != "done":
            state = "no-tasks"
        rows.append(dict(name=clean_name(name, 60), done=item["done"] if total else 0, total=total, state=state))
    return sorted(rows, key=lambda row: row["state"] == "done"), omitted


def output_saving(session):
    try:
        from usage import plugin_output_store

        output_store = plugin_output_store()
    except ImportError:
        return None
    if output_store is None:
        return None
    totals = output_store.savings_totals(session)
    if totals is None:
        return None
    lines = ["Token saver (bytes)"]
    for label, (kept, reopened, added) in zip(("This session", "Last 7 days"), totals):
        if label == "This session" and session is None:
            continue
        lines.append(f"{label}: {kept} kept out, {reopened} reopened, {added} added, {kept - reopened - added} net.")
    return "\n".join(lines)


def report(cwd, session=None):
    now = datetime.now().astimezone()
    result = {"date": now.date().isoformat(), "source": "none"}
    saving = output_saving(session)
    if saving is not None:
        result["output_saving"] = saving
    root = pp.find_root(cwd)
    build = dev_build_state.status(root)
    if build != 'none':
        result['build'] = build
    missing, totals, dispatches, features = {}, {}, [], []
    starts, finishes, project, reason, unverified = read_ledger(cwd)
    if reason:
        missing["ledger"] = reason
    else:
        for ident, start in starts.items():
            if ident in finishes:
                continue
            timestamp = pp.timestamp(start["ts"])
            label = clean_name(start["task"], 80) if isinstance(start["task"], str) else ""
            if timestamp is None or not isinstance(ident, str) or not pp.IDENT.fullmatch(ident):
                missing["ledger"] = "some dispatch records could not be read"
                continue
            row = dict(id=ident, label=label or "unknown", agent=start["agent"] if start["agent"] in pp.AGENTS else "unknown",
                       age_min=max(0, round((now - timestamp).total_seconds() / 60, 1)))
            value = start.get("budget_min")
            if type(value) is int and value > 0:
                row["budget_min"] = value
            dispatches.append(row)
        if "ledger" not in missing:
            totals["open"] = len(dispatches)

    progress = pp.collect(cwd, None, starts=starts, finishes=finishes, now=now)
    source = progress.get("source", "none")
    omitted = 0
    if source in {"speckit", "work-record", "checkbox", *DOCUMENT_DIRS}:
        try:
            features, omitted = feature_rows(cwd, progress)
            result["source"] = ("documents" if source in DOCUMENT_DIRS else
                                "work-record" if source == "checkbox" else source)
            totals["features"] = len(features)
            counted = [row for row in features if row["total"] is not None]
            if counted:
                totals.update(done=sum(row["done"] for row in counted), total=sum(row["total"] for row in counted))
        except (OSError, TypeError, ValueError, pp.ProgressTimeout):
            result["reason"] = "feature names could not be read"
    else:
        result["reason"] = progress["reason"] or "no readable project task lists or spec documents"

    notes = [note for note in progress["skipped"] if note != "settings need setup"]
    if not notes and not progress["reason"] and progress["work_records"]["skipped"] > omitted:
        notes.append("work record skipped")
    if notes:
        missing["tasks"] = ", ".join(notes)
    if project and "settings need setup" in progress["skipped"]:
        # Settings changed between the ledger and task reads. Drop the earlier association.
        dispatches = []
        starts, unverified = {}, None
        totals.pop("open", None)
        missing["ledger"] = "repository settings need setup"
    if root is not None:
        result["delegation"] = delegation_line(root, starts, "ledger" not in missing, now)
    if unverified:
        result["unverified"] = unverified
    if dispatches:
        result["dispatches"] = dispatches[:ROW_LIMIT]
    visible = features[:max(0, ROW_LIMIT - len(dispatches))]
    if visible:
        result["features"] = visible
    if missing:
        result["missing"] = missing
    if totals:
        result["totals"] = totals
    result["omitted"] = omitted + len(features) + len(dispatches) - min(ROW_LIMIT, len(features) + len(dispatches))
    return result


def markdown_text(value):
    return re.sub(r"([\\|`*_\[\]~])", r"\\\1", html.escape(value, quote=False))


def table(data):
    lines = [f'Status report · {data["date"]} · {data["source"]}']
    if 'build' in data:
        lines.append(f'Development build: {data["build"]}')
    if "delegation" in data:
        lines.append(data["delegation"])
    if "unverified" in data:
        lines.append(data["unverified"])
    if "output_saving" in data:
        lines += ["", data["output_saving"], ""]
    if "reason" in data:
        lines.append(data["reason"])
    if "features" in data:
        lines += ["", "| Feature | Tasks | State |", "| --- | ---: | --- |"]
        for row in data["features"]:
            tasks = f'{row["done"]}/{row["total"]}' if row["total"] is not None else "—"
            lines.append(f'| {markdown_text(row["name"])} | {tasks} | {row["state"]} |')
    if "dispatches" in data:
        lines += ["", "| Dispatch | Label | Agent | Age / budget (min) |", "| --- | --- | --- | ---: |"]
        for row in data["dispatches"]:
            lines.append(f'| {markdown_text(row["id"])} | {markdown_text(row["label"])} | {row["agent"]} | '
                         f'{row["age_min"]}/{row.get("budget_min", "—")} |')
    totals = data.get("totals", {})
    if "features" in totals:
        lines += ["", f'{totals["features"]} features counted.']
    if "total" in totals:
        lines += ["", f'{totals["done"]}/{totals["total"]} tasks counted.']
    if "open" in totals:
        lines += ["", f'{totals["open"]} open dispatches.']
    if data["omitted"]:
        lines += ["", f'{data["omitted"]} rows omitted.']
    for name, reason in data.get("missing", {}).items():
        lines += ["", f"Missing {name} evidence: {reason}."]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", action="store_true")
    parser.add_argument("--session", help="current host session ID")
    args = parser.parse_args()
    data = report(os.getcwd(), args.session)
    print(table(data) if args.table else json.dumps(data, separators=(",", ":")))


if __name__ == "__main__":
    main()
