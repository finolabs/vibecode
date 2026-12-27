#!/usr/bin/env python3
"""Queue a title for the agent's own Claude Code session after a desktop refusal."""
import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
try:
    from run_env import refuse_in_worker_mode
    from session_title_hook import disabled, write_request
except ModuleNotFoundError as error:
    if error.name not in {"run_env", "session_title_hook"}:
        raise
    print("The title hook is not installed here; use /rename <title>.", file=sys.stderr)
    sys.exit(2)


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
