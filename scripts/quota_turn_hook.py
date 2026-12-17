#!/usr/bin/env python3
"""Mark a typed Claude Code delegation turn. Always allow and stay silent."""

import json
import os
from pathlib import Path
import signal
import sys


def timeout(*_):
    raise TimeoutError("quota turn hook timeout")


def main():
    try:
        signal.signal(signal.SIGALRM, timeout)
        signal.alarm(2)
        root = Path(os.environ.get("CLAUDE_PLUGIN_ROOT", ""))
        script = Path(__file__).resolve()
        if not root.is_absolute() or script.parent.parent != root.resolve():
            return 0
        event = json.load(sys.stdin.buffer)
        if not isinstance(event, dict) or event.get("hook_event_name") != "UserPromptSubmit":
            return 0
        agent = event.get("agent_id")
        if isinstance(agent, str) and agent:
            return 0
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(script.parent))
        from quota_turn import digest, update
        from typed_delegate import delegate_prompt, typed_prompt

        session = digest(event.get("session_id"))
        if session:
            turn = digest(event.get("prompt_id"))
            update(session, turn, delegate_prompt(typed_prompt(event)))
    except Exception:
        pass
    finally:
        try:
            signal.alarm(0)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
