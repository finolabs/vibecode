"""Recognize Claude Code's typed delegation prompt and ignore host notices."""

import re

NAME = r"(?:finolabs-vibecode:)?delegate"
PLAIN = re.compile(rf"/{NAME}(?=\s|$)(?P<args>.*)", re.DOTALL)
TAGGED = re.compile(
    rf"<command-message>(?P<name>{NAME})</command-message>\n"
    r"<command-name>/(?P=name)</command-name>\n<command-args>",
)
NOTICE_SOURCES = ("system", "loop_wakeup", "schedule_wakeup", "poll_event")
NOTICE_FRAMES = ("Another Claude session sent a message:", "<cross-session-message", "<agent-message",
                 "<task-notification", "<system-reminder")
HOST = re.compile(r"host (?=[^\n]*\S)")


def typed_prompt(event):
    """A prompt eligible to begin a turn, or None for framed or host-identified notices."""
    prompt = event.get("prompt")
    agent = event.get("agent_id")
    if event.get("source") in NOTICE_SOURCES or isinstance(agent, str) and agent:
        return None
    if not isinstance(prompt, str):
        return ""
    return None if prompt.startswith(NOTICE_FRAMES) else prompt


def delegate_prompt(prompt):
    """Return 'delegate' or 'host' for an anchored command, or None."""
    if prompt is None:
        return None
    plain = PLAIN.fullmatch(prompt)
    if plain:
        args = plain["args"]
        return "host" if args.startswith(" ") and HOST.match(args[1:]) else "delegate"
    tagged = TAGGED.match(prompt)
    if tagged:
        args, end, rest = prompt[tagged.end():].partition("</command-args>")
        if end and not rest:
            return "host" if args.startswith("host ") and args[5:].strip() else "delegate"
    return None
