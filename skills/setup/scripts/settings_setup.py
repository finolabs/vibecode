#!/usr/bin/env python3
"""Preview and apply conversion, manual area updates and rollback of the data root's machine settings."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings
from settings_writer import diagnostic, display, encode, transact

MANUAL = ("reach", "delegate_environment", "review_posting", "reviews", "instruction_check", "release_flow",
          "output_cut", "checks", "heavy_jobs.limits", "heavy_jobs.gate.commands", "heavy_jobs.load_guard")


class UsageError(ValueError):
    """Fixed instructions for this CLI's argument combinations."""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("convert", "set", "rollback", "preview", "apply", "show", "check"))
    parser.add_argument("arguments", nargs="*")
    parser.add_argument("--value", help="proposed area as JSON")
    parser.add_argument("--to", help="host or a backup filename")
    parser.add_argument("--yes", metavar="TOKEN")
    parser.add_argument("--approve", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        if args.action in ("show", "check"):
            snap = settings.load(canonical_only=True)
            print("\n".join(settings.show(snap)))
            if args.action == "show" and snap.source == "settings":
                print(encode(snap.data).decode(), end="")
            return int(snap.source in ("invalid", "unsupported"))
        words = list(args.arguments)
        if args.action in ("apply", "preview"):
            if not words or args.action == "apply" and not args.yes or args.action == "preview" and args.yes:
                raise UsageError("specify the operation and its matching preview token for apply")
            operation = words.pop(0)
        else:
            operation = args.action
        edit = None
        if operation not in ("set", "convert", "rollback"):
            raise UsageError("unknown operation")
        if operation == "set":
            if len(words) != 1 or words[0] not in MANUAL or args.value is None:
                raise UsageError("specify a manual area and its JSON value")
            area = words.pop()
            try:
                value = json.loads(args.value, object_pairs_hook=settings._no_repeat, parse_constant=settings._constant)
            except settings.Refused:
                raise
            except (ValueError, RecursionError):
                raise settings.Refused("json") from None
            if area == "heavy_jobs.limits":
                if not isinstance(value, dict):
                    raise settings.Refused("type")
                area = "heavy_jobs"
                edit = lambda old: {**old, "limits": {**old.get("limits", {}), **value}}
            elif area == "heavy_jobs.gate.commands":
                area = "heavy_jobs"
                edit = lambda old: {**old, "gate": {**old.get("gate", {}), "commands": value}}
            elif area == "heavy_jobs.load_guard":
                settings._obj(value, ("limit", "minutes"))
                area = "heavy_jobs"
                edit = lambda old: {**old, "load_guard": {**old.get("load_guard", {}), **value}}
        else:
            area = value = None
        if words:
            raise UsageError("unexpected arguments")
        plan = transact(operation, token=args.yes, approvals=args.approve, area=area, value=value, target=args.to, edit=edit)
        if args.yes is None:
            display(plan, args.approve)
        else:
            print("Settings saved.")
        return 0
    except UsageError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (ValueError, OSError) as error:
        print(diagnostic(error) or "settings file refused: file", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
