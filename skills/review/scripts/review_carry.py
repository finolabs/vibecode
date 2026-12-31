"""Which earlier heads a review may name: those followed only by base merges that change nothing of the pull request
(docs/specs/review-carry.md). Routing and the merge check also use the walk for authorship. Any doubt leaves a merge counted.

Reads git objects only, with fixed argv and no shell, in a temporary bare repository that borrows the clone's objects:
no repository or user configuration, hook, attribute, merge driver, replace ref or graft takes part. Fetches nothing.
"""
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import git_metadata

CHANGELOG = "CHANGELOG.md"
CHANGELOG_CAP = 1024 * 1024  # bytes
STEPS = 10  # base merges walked at most
DEADLINE = 120  # seconds per object-read budget
SHA = re.compile(r"[0-9a-f]{40}")
UNRELEASED = "## [Unreleased]"


class Stop(Exception):
    """This commit is not a base merge that changes nothing; the text is a fixed reason, never file content."""


class Unreadable(Exception):
    """The walk itself failed, so nothing carries, not even over the merges already proved."""


class DeadlineExceeded(Unreadable):
    def __init__(self):
        super().__init__("comparing the commits took too long")


class Objects:
    """The clone's objects, read by git from an empty repository of our own."""

    def __init__(self, folder, objects):
        self.folder = folder
        self.renew_deadline()
        for name in ("objects/info", "refs"):
            (folder / name).mkdir(parents=True)
        (folder / "HEAD").write_text("ref: refs/heads/none\n")
        (folder / "config").write_text("[core]\n\trepositoryformatversion = 0\n\tbare = true\n")
        if "\n" in str(objects) or not objects.is_dir():
            raise Unreadable("the local clone has no readable objects")
        (folder / "objects/info/alternates").write_text(f"{objects}\n")
        self.env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(folder), "LC_ALL": "C",
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
                    "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0"}

    def renew_deadline(self):
        self.until = time.monotonic() + DEADLINE

    def left(self):
        """Seconds left for the walk; past the deadline the walk fails, whatever it has proved."""
        left = self.until - time.monotonic()
        if left <= 0:
            raise DeadlineExceeded()
        return left

    def run(self, *argv, codes=(0,)):
        """(exit code, output bytes); any other exit code stops the walk."""
        try:
            done = subprocess.run(["git", f"--git-dir={self.folder}", "-c", "core.commitGraph=false", *argv],
                                  cwd=self.folder, env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=self.left(), check=False)
        except subprocess.TimeoutExpired:
            raise DeadlineExceeded() from None
        except (OSError, subprocess.SubprocessError):
            raise Unreadable("git could not be run") from None
        if done.returncode not in codes:
            raise Unreadable("git could not compare the commits (an object is missing from the local clone, or git is older than 2.38)")
        return done.returncode, done.stdout

    def words(self, *argv):
        return self.run(*argv)[1].decode("ascii", "replace").split()

    def is_ancestor(self, old, new):
        return self.run("merge-base", "--is-ancestor", old, new, codes=(0, 1))[0] == 0

    def changed(self, old, new):
        """Paths that differ between two trees in content or mode; a rename counts under both names."""
        return {os.fsdecode(name) for name in
                self.run("diff-tree", "-r", "-z", "--name-only", "--no-renames", old, new)[1].split(b"\0") if name}

    def root(self, tree):
        """The (mode, name, object id) entries of a root tree as stored: `ls-tree` would print an odd mode as a usual one."""
        entries, data = [], self.run("cat-file", "tree", tree)[1]
        while data:
            mode, _, data = data.partition(b" ")
            name, _, data = data.partition(b"\0")
            entries.append((mode, name, data[:20].hex()))
            data = data[20:]
        return entries

    def others(self, tree):
        """The root entries without the changelog."""
        return [entry for entry in self.root(tree) if entry[1] != CHANGELOG.encode()]

    def is_plain(self, tree, name):
        """Whether `name` is a regular, non-executable file of `tree`, or not there at all."""
        entry = self.run("ls-tree", "-z", "--full-tree", tree, "--", f":(literal){name}")[1]
        return not entry or entry.startswith(b"100644 blob ")

    def changelog(self, tree):
        found = [entry for entry in self.root(tree) if entry[1] == CHANGELOG.encode()]
        if len(found) != 1 or found[0][0] != b"100644":
            raise Stop("CHANGELOG.md is not a regular file on every side")
        blob = found[0][2]
        if int(self.words("cat-file", "-s", blob)[0]) > CHANGELOG_CAP:
            raise Stop("CHANGELOG.md is too large")
        try:
            return self.run("cat-file", "blob", blob)[1].decode("utf-8")
        except UnicodeDecodeError:
            raise Stop("CHANGELOG.md is not UTF-8") from None


def sections(text):
    """(preface, {heading or None: entries}, released sections). Entries may precede the first heading."""
    lines = text.split("\n")
    if lines.count(UNRELEASED) != 1:
        raise Stop("CHANGELOG.md has no single Unreleased section")
    start = lines.index(UNRELEASED) + 1
    end = next((n for n in range(start, len(lines)) if lines[n].startswith("## ")), len(lines))
    start = next((n for n in range(start, end) if lines[n].startswith(("### ", "- "))), end)
    preface = lines[:start]
    while preface and not preface[-1].strip():
        preface.pop()
    groups, entries = {}, None
    for line in lines[start:end]:
        if line.startswith("### ") and line not in groups:
            entries = groups[line] = []
        elif line.startswith("- "):
            if entries is None:
                entries = groups[None] = []
            entries.append(line)
        elif line.startswith("  ") and line.strip() and entries:
            entries[-1] += "\n" + line
        elif line.strip():
            raise Stop("the Unreleased section holds more than groups of entries")
    return preface, groups, lines[end:]


def keeps_both(old, ours, theirs, merged):
    """Whether `merged` is the base's changelog (`theirs`) plus exactly the entries the pull request (`ours`) added to
    the Unreleased section of `old`, each in its group and in order."""
    (old_top, old, old_rest), (top, ours, rest) = sections(old), sections(ours)
    (base_top, theirs, base_rest), (new_top, merged, new_rest) = sections(theirs), sections(merged)
    if (top, rest) != (old_top, old_rest) or (new_top, new_rest) != (base_top, base_rest):
        return False
    # The base's headings stay as they are; another one is there only for an entry of the pull request.
    if [group for group in merged if group in theirs] != list(theirs) or any(not merged[group] for group in {*merged} - {*theirs}):
        return False
    in_base = {entry for entries in theirs.values() for entry in entries}
    for group in {*old, *ours, *theirs, *merged}:
        before, after = old.get(group, []), ours.get(group, [])
        added = [entry for entry in after if entry not in before]
        if [entry for entry in after if entry in before] != before or in_base & set(added):
            return False
        result = merged.get(group, [])
        if ([entry for entry in result if entry in added] != added
                or [entry for entry in result if entry not in added] != theirs.get(group, [])):
            return False
    return True


def check_merge_tree(git, commit, ours, theirs, bases, *, landing=False):
    """Accept the computed tree or a resolution that only keeps both sides' changelog entries."""
    code, output = git.run("merge-tree", "--write-tree", "-z", "--name-only", "--no-messages", ours, theirs, codes=(0, 1))
    tree, *conflicts = output.rstrip(b"\0").split(b"\0")
    tree = tree.decode("ascii", "replace")
    if not SHA.fullmatch(tree):
        raise Unreadable("git gave no merged tree")
    if code == 0 and not conflicts and git.words("rev-parse", "--verify", f"{commit}^{{tree}}") == [tree]:
        return
    if code != 0 and set(conflicts) != {CHANGELOG.encode()}:
        raise Stop("the merge had conflicts outside CHANGELOG.md")
    if (code == 0 and (not landing or conflicts)) or len(bases) != 1 or git.others(commit) != git.others(tree):
        raise Stop("it is not the merge git computes: the merge itself changed files")
    unit, base = (theirs, ours) if landing else (ours, theirs)
    if not keeps_both(*(git.changelog(side) for side in (bases[0], unit, base, commit))):
        raise Stop("CHANGELOG.md does not keep exactly both sides' entries")


def previous_head(git, commit, base, is_docs):
    """The pull request's head before `commit`, a base merge that changes nothing of it; None when `commit` is no
    merge at all. Raises Stop with the reason when it is another kind of merge."""
    found = git.words("rev-list", "--parents", "--max-count=1", commit)
    if found[:1] != [commit] or not all(SHA.fullmatch(oid) for oid in found):
        raise Unreadable("the commit could not be read")
    parents = found[1:]
    if len(parents) < 2:
        return None
    if len(parents) > 2:
        raise Stop("it merges more than one branch")
    ours, theirs = parents
    if not git.is_ancestor(theirs, base):
        raise Stop("it merges commits that are not in the base branch")
    if git.is_ancestor(ours, base):
        raise Stop("its first parent is already in the base branch")
    bases = git.words("merge-base", "--all", ours, theirs)
    if len(bases) != 1:
        raise Stop("its parents have no single merge base")
    check_merge_tree(git, commit, ours, theirs, bases)
    shared = (git.changed(bases[0], ours) & git.changed(bases[0], theirs)) - {CHANGELOG}
    if not all(is_docs(name) and all(git.is_plain(tree, name) for tree in (bases[0], ours, theirs, commit)) for name in shared):
        raise Stop("both sides changed the same code or instruction file")
    return ours


def carried_heads(checkout, head, base, is_docs):
    """(heads, reason): the current head, then each earlier head a review may name, newest first. `reason` says why the
    walk stopped at a merge commit, None when it ended at an ordinary one. An error leaves the current head alone. `is_docs(path)` is the review floor's."""
    heads, reason = [head], None
    try:
        if not all(isinstance(oid, str) and SHA.fullmatch(oid) for oid in (head, base)):
            raise Unreadable("the pull request's commits are unknown")
        _, common = git_metadata.git_dirs(checkout)
        with tempfile.TemporaryDirectory(prefix="fnl-carry-") as folder:
            git = Objects(Path(folder).resolve(), Path(common) / "objects")
            try:
                while len(heads) <= STEPS:
                    previous = previous_head(git, heads[-1], base, is_docs)
                    if previous is None:
                        break
                    heads.append(previous)
            except Stop as stop:
                reason = f"{heads[-1][:12]}: {stop}"
            git.left()
        return heads, reason
    except Unreadable as error:
        return [head], f"{str(head)[:12]}: {error}"
    except Exception:  # noqa: BLE001 - whatever else fails carries nothing
        return [head], f"{str(head)[:12]}: the local clone could not be read"
