#!/usr/bin/env python3
"""Queue a title for the agent's own Claude Code session after a desktop refusal."""
import argparse
import json
from pathlib import Path
import stat
import sys


def plugin_install(parents):
    if len(parents) < 4 or parents[2].name != "skills":
        return False
    manifest = parents[3] / ".claude-plugin/plugin.json"
    try:
        if not stat.S_ISREG(manifest.lstat().st_mode):
            return False
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("name") in ("finolabs-vibecode", "finolabs-vibecode-dev")


def missing_hook():
    print("The title hook is not installed here; use /rename <title>.", file=sys.stderr)
    sys.exit(2)


sys.dont_write_bytecode = True
parents = Path(__file__).resolve().parents
if not plugin_install(parents):
    missing_hook()
sys.path.insert(0, str(parents[3] / "scripts"))
try:
    from run_env import refuse_in_worker_mode
    from session_title_hook import disabled, write_request
except ModuleNotFoundError as error:
    if error.name not in {"run_env", "session_title_hook"}:
        raise
    missing_hook()


def main():
    refuse_in_worker_mode()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    request = commands.add_parser("set")
    request.add_argument("--session", required=True)
    request.add_argument("--title", required=True)
    args = parser.parse_args()
    if disabled():
        parser.error("session title hook is off")
    try:
        write_request(args.session, args.title)
    except ValueError as error:
        parser.error(str(error))
    except OSError:
        parser.error("could not save session title request")
    print("The title will appear at the next prompt in this session.")


if __name__ == "__main__":
    main()
