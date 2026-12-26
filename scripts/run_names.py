"""The label and slug of a delegated run (docs/specs/run-names.md); shared by `ledger.py`, `delegate_env.py` and the
run-name gate."""
import re

SHAPES = {
    "claude": {"haiku": "○", "sonnet": "◔", "opus": "◑", "fable": "◕", "mythos": "●", None: "◌"},
    "codex": {"luna": "□", "terra": "▤", "sol": "▣", "astra": "■", None: "▢"},
    "agy": {"hydrogen": "△", "helium": "◬", "neon": "◮", "carbon": "▲", None: "▽"},
    "zcode": {"default": "◆", None: "◇"},
}
SEPARATOR = " · "
MODEL_QUALIFIERS = {"claude", "gpt", "gemini", "default", "app", "low", "medium", "high", "xhigh", "max", "ultra"}


def run_label(agent, model, project, task, install=None, *, gateway=False):
    """Build the host label, leaving the install segment out of older records."""
    family = {"claude-session": "claude", "subagent": "claude", "antigravity": "agy"}.get(agent, agent)
    words = [word for word in (model or "").split("-")
             if word and word not in MODEL_QUALIFIERS and not any(char.isdigit() for char in word)]
    short = words[-1] if words and not gateway else None
    shapes = SHAPES.get(family, {None: "◇"})
    key = "default" if family == "zcode" and model == "default" and not gateway else short
    shape = shapes.get(key, shapes[None])
    title = " ".join(f"{shape} {short or family}: {task}".split())
    suffix = (" ".join(part.split()) for part in (install, project) if part)
    return SEPARATOR.join((title, *suffix))


def run_slug(task):
    """The ASCII slug of a task for log file names (docs/specs/run-names.md part A)."""
    slug = re.sub(r"[^a-z0-9]+", "-", (task or "").lower()).strip("-")[:40].rstrip("-")
    return slug or "run"
