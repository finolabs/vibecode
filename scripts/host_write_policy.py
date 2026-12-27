"""Path policy for the coordinator in a Git checkout."""
import re
from pathlib import Path

MINOR_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".pptx", ".csv"}
PLAN_FILES = {"plan.md", "tasks.md", "research.md", "data-model.md", "quickstart.md"}
HOST_INSTRUCTIONS = {"CLAUDE.md", "AGENTS.md"}
INSTRUCTION = re.compile(r"(?:agents?(?:\.[^.]+)?|claude(?:\.local)?|gemini(?:\.local)?|skill|constitution|"
                         r"copilot-instructions|.+\.instructions)\.md|\.(?:cursor|windsurf|cline)rules", re.I)
RULE_DIRS = {
    (".claude", "rules"), (".claude", "agents"), (".github", "instructions"), (".github", "agents"), (".cursor", "rules"),
    (".windsurf", "rules"), (".clinerules",),
}
INSTRUCTION_DIRS = RULE_DIRS | {(".claude", "commands"), (".github", "prompts")}


def in_instruction_directory(folders, directories):
    return any(folders[i:i + len(directory)] == directory for directory in directories for i in range(len(folders)))


def instruction_path(relative):
    parts = relative.parts
    name, folders = parts[-1], parts[:-1]
    return (bool(INSTRUCTION.fullmatch(name)) or ".git" in folders or name == ".git"
            or ({"rules", "agents"} & {folder.lower() for folder in folders} and name.lower().endswith(".md"))
            or in_instruction_directory(folders, INSTRUCTION_DIRS))


def write_policy(path, checkout, ignored):
    """The fixed path classes. Ask Git only if no earlier rule settles the path."""
    relative = Path(path).relative_to(checkout)
    name, folders = relative.name, relative.parts[:-1]
    if name == ".gitignore":
        return "hold"
    markdown = name.lower().endswith(".md")
    if name in HOST_INSTRUCTIONS:
        return "allow"
    if markdown and ".git" in folders:
        return "hold"
    if ".git" not in relative.parts and ((folders and folders[0] == ".finolabs") or ignored(relative)):
        return "allow"
    if markdown and (name.lower() == "skill.md" or any(folder.lower() in ("rules", "agents") for folder in folders)
                     or in_instruction_directory(folders, RULE_DIRS)):
        return "instruction"
    if markdown or not instruction_path(relative):
        if name == "CONTEXT.md":
            return "allow"
        if markdown:
            if "specs" in folders:
                subfolders = folders[folders.index("specs") + 1:]
                if name.lower() not in PLAN_FILES and all(folder.lower() != "contracts" for folder in subfolders):
                    return "allow"
            elif folders[:2] == (".specify", "memory") or {"adr", "decisions", "context"}.intersection(folders):
                return "allow"
    if markdown:
        return "markdown"
    return "document" if relative.suffix.lower() in MINOR_EXTENSIONS else "hold"
