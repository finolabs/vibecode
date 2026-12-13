"""Read pull requests and their posted review markers for routing and merging."""
import json
import re
import subprocess

MARKER = re.compile(
    r"<!-- fnl-review kind=(code|security|docs|ui) head=([0-9a-f]{40}) verdict=(APPROVE|REWORK)( lane=yes)? -->"
)
PAGE = 100  # `gh pr view` returns at most this many comments or reviews
TIMEOUT = 60  # seconds for each gh call
WRITE = {"admin", "maintain", "write"}


# The former low-risk lane's strict conditions (owner decisions 15/11 and 17/11/2026), now the docs class of
# `required_kinds` (docs/specs/review-kinds.md decision 6): a plugin manifest is docs only when modified in its
# top-level "version", a plugin catalog only as `catalog_pin_only` says.
LANE_VERSION_ONLY = {".claude-plugin/plugin.json", ".codex-plugin/plugin.json", ".antigravity-plugin/plugin.json"}
# A catalog pin (owner decision, 17/11/2026): a plugin catalog may change only an
# existing entry's `source.ref`, to a release tag vX.Y.Z, and its `description`;
# no entry is added, removed or moved and no source, repository or URL changes.
LANE_CATALOG = {".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"}

# Review kinds by content (docs/specs/review-kinds.md, owner decisions 29/11/2026). The first class that matches wins.
CODE = frozenset(("code", "security"))
UI_EXTENSIONS = {".tsx", ".jsx", ".vue", ".svelte", ".astro", ".html", ".htm", ".css", ".scss", ".sass", ".less"}
TOKEN_FILE = re.compile(r"(?:design-)?tokens(?:\.[a-z0-9]+)+|.+\.tokens\.json")
DOC_EXTENSIONS = {".md", ".mdx", ".markdown", ".rst", ".adoc", ".txt", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
DOC_ROOT_NAMES = {"license", "notice", "authors"}
INSTRUCTION_NAMES = {"skill.md", "claude.md", "agents.md", "gemini.md"}
INSTRUCTION_FOLDERS = {".claude", ".codex", ".agents", ".specify", ".cursor", ".gemini", ".github", "agents", "commands",
                       "prompts"}
INSTRUCTION_FILE = re.compile(r"(?:claude|agents)\..+\.md|.+\.(?:instructions|prompt|agent|chatmode)\.md|copilot-instructions\.md")
# A file in these folders runs or configures a tool, whatever its extension (Codex review of PR 411).
CODE_FOLDERS = {"scripts", "hooks", "bin"}
TEST_FOLDERS = {"tests", "test", "evals"}


def instruction_path(name):
    """Whether the review floor classes `name` as an instruction, or its file name is an instruction name wherever it
    sits (a nested `AGENTS.md` under `scripts/` too): the two-model rule's scope (routing-resolver.md 12)."""
    if not isinstance(name, str) or not name:
        return False
    parts = name.casefold().split("/")
    base, folders = parts[-1], parts[:-1]
    # Instruction names and folders are checked first, so a code or test folder elsewhere in the path never masks
    # them (`rules/scripts/review.md`, `scripts/AGENTS.md`).
    return (base in INSTRUCTION_NAMES or bool(INSTRUCTION_FILE.fullmatch(base)) or "rules" in folders
            or any(part in INSTRUCTION_FOLDERS for part in folders) or path_class(name)[0] == "instruction")


def path_class(name):
    """(class, kinds) for one path by name alone; manifests and catalogs return their class for a content check."""
    if not isinstance(name, str) or not name or name.startswith("/") or "\\" in name:
        return "code", CODE
    folded = name.casefold()
    parts = folded.split("/")
    base, folders = parts[-1], parts[:-1]
    extension = "." + base.rsplit(".", 1)[1] if "." in base.lstrip(".") else ""
    if name in LANE_VERSION_ONLY:
        return "manifest", CODE
    if name in LANE_CATALOG:
        return "catalog", CODE
    if any(part in TEST_FOLDERS for part in folders):
        return "tests", CODE
    if any(part in CODE_FOLDERS for part in folders):
        return "code", CODE
    if (base in INSTRUCTION_NAMES or INSTRUCTION_FILE.fullmatch(base) or "rules" in folders
            or any(part in INSTRUCTION_FOLDERS for part in folders)
            or ("skills" in folders and extension in {".md", ".mdx", ".markdown"}
                and not folded.startswith("skills/help/references/"))):
        return "instruction", CODE
    # Diagram sources are illustrations that do not run: docs + ui (owner decision 30/11/2026).
    if folders == ["docs", "diagrams"] and extension in {".html", ".htm"}:
        return "diagram", frozenset(("docs", "ui"))
    if (extension in UI_EXTENSIONS or base.startswith("tailwind.config.") or TOKEN_FILE.fullmatch(base)
            or any(part in {"tokens", "design-tokens"} for part in folders)):
        return "UI", CODE | {"ui"}
    if extension in DOC_EXTENSIONS or (not folders and base in DOC_ROOT_NAMES):
        return "docs", frozenset(("docs",))
    return "code", CODE


def carry_path_is_docs(name):
    # A .txt file can be a tool's input (requirements.txt, CMakeLists.txt).
    return "docs" in path_class(name)[1] and not name.casefold().endswith(".txt")


class Unknown(Exception):
    """The check cannot be decided from what GitHub returned."""


def run_gh(*args):
    try:
        return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=TIMEOUT)
    except FileNotFoundError:
        raise Unknown("gh is not installed")
    except subprocess.TimeoutExpired:
        raise Unknown(f"gh {args[0]} timed out")


def gh(*args):
    result = run_gh(*args)
    if result.returncode != 0:
        raise Unknown(f"gh {args[0]} failed: {result.stderr.strip()[:200]}")
    return result.stdout


def read_pull_request(number, repo, fields, read):
    return json.loads(read("pr", "view", number, "--repo", repo, "--json", fields))


def login(node):
    return ((node or {}).get("author") or {}).get("login")


def permission(repo, who):
    """Write access for a login; GitHub's 404 means no access, any other failure is unknown."""
    result = run_gh("api", f"repos/{repo}/collaborators/{who}/permission", "--jq", ".permission")
    if result.returncode == 0:
        return result.stdout.strip() in WRITE
    if "(HTTP 404)" in result.stderr:
        return False
    raise Unknown(f"permission lookup for {who} failed: {result.stderr.strip()[:200]}")


def writer_check(repo, lookup=permission):
    cache = {}

    def can_write(who):
        if not who:
            return False
        if who not in cache:
            cache[who] = lookup(repo, who)
        return cache[who]

    return can_write


def check_review_pages(*pages):
    if any(not isinstance(page, list) for page in pages):
        raise Unknown("incomplete pull request data")
    if any(len(page) >= PAGE for page in pages):
        raise Unknown(f"{PAGE} or more comments or reviews; a later verdict may be cut off")


def comment_marker(comment):
    first = (comment.get("body") or "").split("\n", 1)[0].strip()
    return MARKER.fullmatch(first) if comment.get("includesCreatedEdit") is False else None


def rework_rounds(comments, can_write):
    """Count each head with an eligible REWORK marker once, across all review kinds."""
    return len({match[2] for comment in comments if (match := comment_marker(comment))
                and match[3] == "REWORK" and can_write(login(comment))})
