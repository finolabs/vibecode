"""Path policy for the coordinator in a Git checkout."""
import re
from pathlib import Path

MINOR_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".pptx", ".csv"}
PLAN_FILES = {"plan.md", "tasks.md", "research.md", "data-model.md", "quickstart.md"}
INSTRUCTION = re.compile(r"(?:agents?(?:\.[^.]+)?|claude(?:\.local)?|gemini(?:\.local)?|skill|constitution|"
                         r"copilot-instructions|.+\.instructions)\.md|\.(?:cursor|windsurf|cline)rules", re.I)
INSTRUCTION_DIRS = {
    (".claude", "rules"), (".claude", "agents"), (".claude", "commands"),
    (".github", "instructions"), (".github", "agents"), (".github", "prompts"), (".cursor", "rules"),
    (".windsurf", "rules"), (".clinerules",),
}


def instruction_path(relative):
    parts = relative.parts
    name, folders = parts[-1], parts[:-1]
    return (bool(INSTRUCTION.fullmatch(name)) or ".git" in folders or name == ".git"
            or ({"rules", "agents"} & {folder.lower() for folder in folders} and name.lower().endswith(".md"))
            or any(folders[i:i + len(directory)] == directory for directory in INSTRUCTION_DIRS
                   for i in range(len(folders))))


def may_write(path, checkout, ignored):
    """The fixed path classes. Ask Git only if no earlier rule settles the path."""
    relative = Path(path).relative_to(checkout)
    if relative.name == '.gitignore' or instruction_path(relative):
        return False
    name, folders = relative.name, relative.parts[:-1]
    if folders and folders[0] == ".finolabs":
        return True
    if name == "CONTEXT.md":
        return True
    if name.lower().endswith(".md"):
        if ("specs" in folders and name.lower() not in PLAN_FILES
                and "contracts" not in folders[folders.index("specs") + 1:]):
            return True
        if folders[:2] == (".specify", "memory") or {"adr", "decisions", "context"}.intersection(folders):
            return True
    return ignored(relative)
