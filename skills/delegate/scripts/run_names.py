"""The label and slug of a delegated run (docs/specs/run-names.md); shared by `ledger.py`, `delegate_env.py` and the
run-name gate."""
import re


def run_label(agent, model, project, task):
    """`<runner>: <project> <task>` for the host's name field; the runner is the family plus a short model name."""
    family = {"claude-session": "claude", "subagent": "claude", "antigravity": "agy"}.get(agent, agent)
    words = [w for w in (model or "").split("-") if w and not any(c.isdigit() for c in w) and w not in ("claude", "gpt", "gemini", "default", "low", "medium", "high", "xhigh", "max", "ultra")]
    runner = f"{family} {words[-1]}" if words else family
    return " ".join(f"{runner}: {project} {task}".split())


def run_slug(task):
    """The ASCII slug of a task for log file names (docs/specs/run-names.md part A)."""
    slug = re.sub(r"[^a-z0-9]+", "-", (task or "").lower()).strip("-")[:40].rstrip("-")
    return slug or "run"
