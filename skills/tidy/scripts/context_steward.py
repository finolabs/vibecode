#!/usr/bin/env python3
"""Decide a context action from supplied token counts; with the first configured nudge band."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compaction_bands


def check(used, window, threshold, boundary="unknown", first_band=compaction_bands.DEFAULTS[0]):
    if (any(type(value) is not int for value in (used, window, threshold))
            or window <= 0 or not 0 <= used <= 10 * window
            or not 0 < threshold <= window or boundary not in ("yes", "no", "unknown")):
        raise ValueError("invalid input")
    if used * 100 < threshold * first_band:
        return {"action": "ok", "reason": f"Context use is below {first_band}% of the chosen threshold."}
    if used < threshold:
        return {"action": "prepare", "reason": "Write the handover now before reaching the chosen threshold."}
    if boundary == "no":
        return {"action": "wait", "reason": "Finish the current unit of work before compacting."}
    return {"action": "compact", "reason": "Ask the user to compact, or start a fresh session with a handover if the story just closed."}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid input")


def main():
    try:
        parser = Parser(description=__doc__)
        commands = parser.add_subparsers(dest="command", required=True)
        command = commands.add_parser("check")
        for name in ("used", "window", "threshold"):
            command.add_argument("--" + name, type=int, required=True)
        command.add_argument("--boundary", choices=("yes", "no", "unknown"), default="unknown")
        args = parser.parse_args()
        result = check(args.used, args.window, args.threshold, args.boundary, compaction_bands.configured()[0])
    except (ValueError, OverflowError):
        print("Context steward refused: invalid input.", file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
