#!/usr/bin/env python3
"""Manage local usage metrics consent, purging and Antigravity hook installation."""

import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
import shlex
import shutil
import sys
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # -I leaves the script folder off the path
import fnl_metrics as fm  # noqa: E402

HOOK_GROUP = "finolabs-vibecode"
AGY_TOOLS = "run_command|write_to_file|replace_file_content|multi_replace_file_content"


def cmd_consent(args):
    if args.revoke:
        if not args.yes:
            sys.exit("consent: pass --yes once the user has confirmed")
        try:
            with fm.dr.data_folder("state") as folder:
                os.unlink("consent.json", dir_fd=folder)
        except FileNotFoundError:
            pass
        except ValueError:
            sys.exit("consent: invalid data root; nothing recorded")
        print("consent withdrawn: nothing is recorded until consent is given again")
        return
    if args.retention is None:
        sys.exit("consent: pass --retention DAYS, or --revoke")
    try:
        fm.write_consent(args.retention)
    except ValueError:
        sys.exit("consent: invalid data root; nothing recorded")
    print("consent recorded: events kept %d days" % args.retention)


def purge_output_scope(output_store, temporary):
    removed, complete = 0, True
    try:
        with output_store.open_parent(lock=True, temporary=temporary) as (path, parent), ExitStack() as stack:
            store = None
            try:
                store = stack.enter_context(output_store.open_store(path, parent))
                removed += output_store.purge(store)
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                complete = False
            counters = output_store.counter_folder(parent, store)
            if counters is not None:
                for name in (output_store.COUNTERS, output_store.SAVINGS):
                    try:
                        os.unlink(name, dir_fd=counters)
                        removed += 1
                    except FileNotFoundError:
                        pass
                    except OSError:
                        complete = False
            if store is not None:
                try:
                    os.rmdir(output_store.STORE, dir_fd=parent)
                except OSError:
                    complete = False
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        complete = False
    return removed, complete


def plugin_output_store():
    root = HERE.parents[2]
    scripts = root / "scripts"
    source = scripts / "output_store.py"
    if (HERE != root / "skills/status/scripts" or not is_plugin_root(root)
            or source.resolve() != source or not source.is_file()):
        return None
    sys.path.insert(0, str(scripts))
    try:
        import output_store
        return output_store
    finally:
        sys.path.pop(0)


def purge_output_cut():
    output_store = plugin_output_store()
    if output_store is None:
        return 0, True
    results = [purge_output_scope(output_store, temporary) for temporary in output_store.output_scopes()]
    return sum(removed for removed, _ in results), all(complete for _, complete in results)


def cmd_purge(args):
    if not args.yes:
        sys.exit("purge: pass --yes once the user has confirmed")
    # Each store is attempted on its own, so a failure in one never skips another or its warning.
    removed, incomplete = 0, []
    try:
        removed += fm.purge_store()  # events, markers, error and legacy page files
    except Exception:
        incomplete.append("purge: events in the state folder not fully purged; run purge again")
    for purge, line in ((fm.purge_tickets, "purge: ticket folder not fully purged; run purge again"),
                        (fm.purge_test_runs, "purge: kept test batches not fully purged; run purge again"),
                        (purge_output_cut, "purge: cut outputs or counters not fully purged; run purge again"),
                        (fm.purge_canonical,
                         "purge: events in the default state folder not fully purged; run purge again")):
        try:
            count, complete = purge()
            removed += count
        except Exception:
            complete = False
        if not complete:
            incomplete.append(line)
    try:
        with fm.dr.data_folder("state") as folder:
            fcntl.flock(folder, fcntl.LOCK_EX)
            os.unlink("projects.json", dir_fd=folder)
            removed += 1
    except (OSError, ValueError):
        pass
    print("purge: removed %d files" % removed)
    print("purge: kept repositories.json (the shared repository registry)")
    for line in incomplete:
        print(line)


def is_plugin_root(folder):
    """True when folder holds the finolabs-vibecode manifest and the hook script, so a path in some other tree is never written to the user's config."""
    try:
        manifest = json.loads((folder / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and manifest.get("name") == "finolabs-vibecode" and (folder / "scripts/metrics_hook.py").is_file()


def reject_constant(name):
    raise ValueError("%s is not valid JSON" % name)


def antigravity_group(script):
    def command(event):
        return "python3 -I %s --host antigravity --event %s" % (shlex.quote(str(script)), event)
    return {"SessionStart": [{"type": "command", "command": command("session_start"), "timeout": 10}],
            "PostToolUse": [{"matcher": AGY_TOOLS, "hooks": [{"type": "command", "command": command("post_tool_use"), "timeout": 5}]}]}


def cmd_antigravity_hook(args):
    """Merge one hook group into the user's Antigravity hooks.json, keeping every other group and a backup of the file."""
    if not args.yes:
        sys.exit("antigravity-hook: pass --yes once the user has confirmed the change to their hooks file")
    script = HERE.parents[2] / "scripts/metrics_hook.py"
    if not args.remove and not is_plugin_root(script.parent.parent):
        sys.exit("antigravity-hook: this skill is not inside the finolabs-vibecode plugin (no .claude-plugin/plugin.json named finolabs-vibecode "
                 "beside scripts/metrics_hook.py); install the whole plugin. Nothing changed.")
    path = Path(args.config).expanduser().resolve()  # a symlinked file is edited in place, not replaced by a regular file
    try:
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant) if path.exists() else {}
    except (OSError, ValueError) as error:
        sys.exit("antigravity-hook: cannot read %s as JSON (%s); nothing changed" % (path, error))
    if not isinstance(data, dict):
        sys.exit("antigravity-hook: %s is not a JSON object; nothing changed" % path)
    if args.remove:
        if HOOK_GROUP not in data:
            print("antigravity-hook: no %s group in %s" % (HOOK_GROUP, path))
            return
        data.pop(HOOK_GROUP)
    else:
        data[HOOK_GROUP] = antigravity_group(script.resolve())
    try:
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        text.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate escape in the user's file cannot be written as UTF-8
        text = json.dumps(data, indent=2) + "\n"
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".finolabs-backup-" + fm.now().strftime("%Y%m%d-%H%M%S-%f")))
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    fm.atomic_write(path, text)
    os.chmod(path, mode)
    print("antigravity-hook: %s the %s group in %s" % ("removed" if args.remove else "set", HOOK_GROUP, path))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    consent = sub.add_parser("consent", help="record consent and retention")
    consent.add_argument("--retention", type=int, choices=fm.RETENTIONS)
    consent.add_argument("--revoke", action="store_true", help="withdraw consent; recording stops, recorded events stay until purge")
    consent.add_argument("--yes", action="store_true", help="confirm consent withdrawal")
    consent.set_defaults(func=cmd_consent)
    purge = sub.add_parser("purge", help="delete recorded events, cut outputs and other local state")
    purge.add_argument("--yes", action="store_true")
    purge.set_defaults(func=cmd_purge)
    agy = sub.add_parser("antigravity-hook", help="add or remove the hook group in the user's Antigravity hooks.json")
    agy.add_argument("--config", default="~/.gemini/config/hooks.json")
    agy.add_argument("--remove", action="store_true")
    agy.add_argument("--yes", action="store_true")
    agy.set_defaults(func=cmd_antigravity_hook)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
