"""Tests for review carry: skills/review-gate/scripts/review_carry.py on real synthetic repositories, and how
merge_check.py counts a carried review (docs/specs/review-carry.md)."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.merge_check_fixture import SCRIPT, WRITERS, comment, marker, mc, pr

sys.path.insert(0, str(SCRIPT.parent))
import review_carry
import review_route

LOG = """# Changelog

Preface.

## [Unreleased]

### Added

- Old addition
  with a second line.

### Fixed

- Old fix.

## [1.0.0]

### Added

- First release.
"""


def is_docs(name):
    return "docs" in mc.path_class(name)[1]


class Repository(unittest.TestCase):
    """`main` with one commit and `work`, the pull request's branch, with one change of code.py; each test adds both
    sides' commits and the base merge."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "Synthetic", "GIT_AUTHOR_EMAIL": "synthetic@example.com",
                    "GIT_COMMITTER_NAME": "Synthetic", "GIT_COMMITTER_EMAIL": "synthetic@example.com"}
        self.git("init", "-q", "-b", "main")
        self.start = self.commit({"code.py": "".join(f"line {n}\n" for n in range(30)), "other.py": "other\n",
                                  "docs/guide.md": "".join(f"step {n}\n" for n in range(30)), "CHANGELOG.md": LOG})
        self.git("switch", "-q", "-c", "work")
        self.reviewed = self.commit({"code.py": self.read("code.py").replace("line 2\n", "line two\n")})

    def git(self, *argv, check=True):
        done = subprocess.run(["git", *argv], cwd=self.repo, env=self.env, capture_output=True, text=True, check=False)
        if check:
            self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def read(self, name):
        return (self.repo / name).read_text()

    def commit(self, files, branch=None, message="Change"):
        if branch:
            self.git("switch", "-q", branch)
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def merge(self, files=None, other="main", message="Change"):
        """Merge `other` into work; `files` are written over the result, as a hand-resolved merge does."""
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "--no-commit", "--no-ff", other, check=False)
        return self.commit(files or {}, message=message)

    def walk(self, head=None, base=None):
        return review_carry.carried_heads(self.repo, head or self.git("rev-parse", "work"),
                                          base or self.git("rev-parse", "main"), is_docs)

    def assert_carries(self, *heads):
        self.assertEqual(self.walk(), ([*heads], None))

    def assert_stops(self, reason, head):
        heads, stopped = self.walk()
        self.assertEqual(heads, [head])
        self.assertIn(reason, stopped)
        self.assertTrue(stopped.startswith(head[:12]))


class WalkTest(Repository):
    def test_a_head_that_is_no_merge_names_only_itself(self):
        self.assert_carries(self.reviewed)

    def test_a_clean_base_merge_carries(self):
        self.commit({"other.py": "changed\n"}, "main")
        self.assert_carries(self.merge(), self.reviewed)

    def test_two_base_merges_in_a_row_carry(self):
        self.commit({"other.py": "changed\n"}, "main")
        first = self.merge()
        self.commit({"other.py": "changed again\n"}, "main")
        self.assert_carries(self.merge(), first, self.reviewed)

    def test_a_base_that_moved_on_since_the_merge_still_carries(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge()
        self.commit({"other.py": "changed again\n"}, "main")
        self.assert_carries(head, self.reviewed)

    def test_the_walk_is_bounded(self):
        heads = [self.reviewed]
        for number in range(review_carry.STEPS + 1):
            self.commit({"other.py": f"{number}\n"}, "main")
            heads.insert(0, self.merge())
        self.assert_carries(*heads[:review_carry.STEPS + 1])

    def test_documentation_changed_by_both_sides_carries(self):
        self.git("switch", "-q", "work")
        reviewed = self.commit({"docs/guide.md": self.read("docs/guide.md").replace("step 2\n", "step two\n")})
        self.commit({"docs/guide.md": self.read("docs/guide.md").replace("step two\n", "step 2\n").replace("step 27\n", "step x\n")}, "main")
        self.assert_carries(self.merge(), reviewed)

    def test_executable_documentation_changed_by_both_sides_stops(self):
        self.git("switch", "-q", "work")
        (self.repo / "docs/guide.md").chmod(0o755)
        self.commit({"docs/guide.md": self.read("docs/guide.md").replace("step 2\n", "step two\n")})
        self.git("switch", "-q", "main")
        self.commit({"docs/guide.md": self.read("docs/guide.md").replace("step 27\n", "step x\n")})
        self.assert_stops("both sides changed the same code", self.merge())

    def test_an_edit_in_the_merge_stops(self):
        self.commit({"other.py": "changed\n"}, "main")
        for files in ({"code.py": "rewritten\n"}, {"extra.py": "new\n"}, {"docs/guide.md": "x\n"}):
            with self.subTest(files=files):
                self.assert_stops("the merge itself changed files", self.merge(files))
                self.git("reset", "-q", "--hard", self.reviewed)

    def test_a_mode_change_in_the_merge_stops(self):
        self.commit({"other.py": "changed\n"}, "main")
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        (self.repo / "code.py").chmod(0o755)
        self.assert_stops("the merge itself changed files", self.commit({}))

    def test_a_merge_of_another_branch_stops(self):
        self.git("switch", "-q", "-c", "side", "main")
        self.commit({"other.py": "never reviewed\n"})
        self.assert_stops("not in the base branch", self.merge(other="side"))

    def test_an_octopus_merge_stops(self):
        self.git("switch", "-q", "-c", "side", "main")
        self.commit({"side.py": "side\n"})
        self.commit({"other.py": "changed\n"}, "main")
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "-m", "Octopus", "main", "side")
        self.assert_stops("more than one branch", self.git("rev-parse", "HEAD"))

    def test_a_swapped_merge_stops(self):
        # Merging the branch into main puts the base first: the first parent is no head of the pull request.
        self.commit({"other.py": "changed\n"}, "main")
        self.git("merge", "-q", "--no-ff", "-m", "Swapped", "work")
        swapped = self.git("rev-parse", "HEAD")
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.git("branch", "-f", "work", swapped)
        self.assert_stops("not in the base branch", swapped)

    def test_a_first_parent_already_in_the_base_stops(self):
        self.commit({"other.py": "changed\n"}, "main")
        self.git("merge", "-q", "--no-ff", "-m", "Landed", "work")
        self.assert_stops("already in the base branch", self.merge())

    def test_two_merge_bases_stop(self):
        theirs = self.commit({"other.py": "changed\n"}, "main")
        self.git("merge", "-q", "--no-ff", "-m", "Cross", self.reviewed)
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "--no-ff", "-m", "Cross", theirs)
        self.commit({"work.py": "work\n"})
        self.commit({"main.py": "main\n"}, "main")
        self.assert_stops("no single merge base", self.merge())

    def test_a_code_file_changed_by_both_sides_stops(self):
        self.commit({"code.py": self.read("code.py").replace("line two\n", "line 2\n").replace("line 27\n", "line x\n")}, "main")
        self.assert_stops("both sides changed the same code", self.merge())

    def test_a_code_file_one_side_renamed_stops(self):
        self.git("switch", "-q", "main")
        self.git("mv", "code.py", "renamed.py")
        self.commit({})
        self.assert_stops("both sides changed the same code", self.merge())

    def test_a_missing_object_stops(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge()
        blob = self.git("rev-parse", "main:other.py")
        (self.repo / ".git/objects" / blob[:2] / blob[2:]).unlink()
        tree = self.git("rev-parse", "main^{tree}")
        (self.repo / ".git/objects" / tree[:2] / tree[2:]).unlink()
        self.assert_stops("an object is missing", head)

    def test_an_error_after_a_proved_merge_cancels_the_whole_walk(self):
        self.commit({"other.py": "changed\n"}, "main")
        first = self.merge()
        self.commit({"other.py": "changed again\n"}, "main")
        head = self.merge()
        self.assert_carries(head, first, self.reviewed)
        real = review_carry.previous_head
        for error in (review_carry.Unreadable("git could not be run"), RuntimeError("synthetic")):
            def failing(git, commit, *rest, error=error):
                if commit == first:
                    raise error
                return real(git, commit, *rest)
            with self.subTest(error=error), patch.object(review_carry, "previous_head", failing):
                heads, stopped = self.walk()
                self.assertEqual(heads, [head])
                self.assertTrue(stopped.startswith(head[:12]))

    def test_a_walk_past_its_deadline_cancels_what_it_proved(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge()
        real = review_carry.previous_head
        for late in (self.reviewed, head):  # after the last step, and before the first
            def slow(git, commit, *rest, late=late):
                if commit == late:
                    git.until = 0
                    if commit == self.reviewed:
                        return None
                return real(git, commit, *rest)
            with self.subTest(late=late), patch.object(review_carry, "previous_head", slow):
                self.assertEqual(self.walk(), ([head], f"{head[:12]}: comparing the commits took too long"))

    def test_a_stop_past_the_deadline_cancels_what_it_proved(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge()
        real = review_carry.previous_head

        def slow(git, commit, *rest):
            if commit == self.reviewed:
                git.until = 0
                raise review_carry.Stop("synthetic")
            return real(git, commit, *rest)
        with patch.object(review_carry, "previous_head", slow):
            self.assertEqual(self.walk(), ([head], f"{head[:12]}: comparing the commits took too long"))

    def tree_with_an_empty_folder(self, commit):
        """`commit` again, with an empty subtree no file list shows."""
        empty = subprocess.run(["git", "hash-object", "-t", "tree", "-w", "--stdin"], cwd=self.repo, env=self.env, input="",
                               capture_output=True, text=True, check=True).stdout.strip()
        listing = self.git("ls-tree", commit) + f"\n040000 tree {empty}\tzz-empty\n"
        done = subprocess.run(["git", "mktree"], cwd=self.repo, env=self.env, input=listing, capture_output=True, text=True, check=True)
        parents = [word for parent in self.git("rev-list", "--parents", "-n1", commit).split()[1:] for word in ("-p", parent)]
        return self.git("commit-tree", done.stdout.strip(), *parents, "-m", "Crafted")

    def test_a_tree_that_differs_without_a_changed_file_stops(self):
        self.commit({"other.py": "changed\n"}, "main")
        crafted = self.tree_with_an_empty_folder(self.merge())
        self.assertEqual(self.git("diff-tree", "-r", "--name-only", crafted, "work"), "")
        heads, stopped = self.walk(crafted)
        self.assertEqual(heads, [crafted])
        self.assertIn("the merge itself changed files", stopped)

    def test_an_unknown_base_or_head_names_only_the_head(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge()
        for base in (None, "", "main", "e" * 40, "--all"):
            with self.subTest(base=base):
                heads, stopped = review_carry.carried_heads(self.repo, head, base, is_docs)
                self.assertEqual(heads, [head])
                self.assertTrue(stopped)
        self.assertEqual(review_carry.carried_heads(self.home, head, self.start, is_docs)[0], [head])

    def test_no_git_names_only_the_head(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge()
        with patch.dict(os.environ, {"PATH": str(self.home)}):
            self.assertEqual(self.walk(head, self.start), ([head], f"{head[:12]}: git could not be run"))

    def test_no_repository_configuration_or_attribute_takes_part(self):
        ran = self.home / "ran"
        self.git("config", "merge.spy.driver", f"touch '{ran}'; printf 'theirs' > %A")
        self.git("config", "core.fsmonitor", f"touch '{ran}'")
        (self.repo / ".git/info/attributes").write_text("* merge=spy\n")
        (self.home / ".gitconfig").write_text(f"[merge \"spy\"]\n\tdriver = touch '{ran}'\n")
        self.git("switch", "-q", "main")
        base = self.commit({"code.py": self.read("code.py").replace("line 2\n", "line 2 in the base\n")})
        head = self.merge({"code.py": "theirs"})
        ran.unlink(missing_ok=True)
        self.assertEqual(self.walk(head, base)[0], [head])
        self.assertFalse(ran.exists())

    def test_a_replace_ref_takes_no_part(self):
        self.commit({"other.py": "changed\n"}, "main")
        honest = self.merge()
        self.git("reset", "-q", "--hard", self.reviewed)
        edited = self.merge({"code.py": "rewritten\n"})
        self.git("replace", edited, honest)
        self.assertEqual(self.walk(edited)[0], [edited])


class ChangelogTest(Repository):
    tree_with_an_empty_folder = WalkTest.tree_with_an_empty_folder
    OURS = "- Our entry\n  in two lines.\n"
    LEAD = "The next release includes these changes."

    def both(self, ours, theirs):
        self.git("switch", "-q", "work")
        self.ours = self.commit({"CHANGELOG.md": ours})
        self.commit({"CHANGELOG.md": theirs}, "main")

    def same_group(self):
        self.both(self.merged(self.OURS), self.merged("- Their entry.\n"))

    def merged(self, entries):
        """LOG with `entries` first in its Added group and an empty Removed group before the release."""
        return LOG.replace("### Added\n\n", "### Added\n\n" + entries, 1).replace("## [1.0.0]", "### Removed\n\n## [1.0.0]")

    def with_lead(self, text, lead=LEAD):
        return text.replace("## [Unreleased]\n\n", f"## [Unreleased]\n\n{lead}\n\n", 1)

    def both_with_lead(self, ours_lead=LEAD):
        self.commit({"CHANGELOG.md": self.with_lead(LOG)}, "main")
        self.merge()
        theirs = "- Their entry.\n"
        self.both(self.with_lead(self.merged(self.OURS), ours_lead), self.with_lead(self.merged(theirs)))
        return self.with_lead(self.merged(self.OURS + theirs))

    def test_both_entries_kept_in_either_order_carry(self):
        for text in (self.OURS + "- Their entry.\n", "- Their entry.\n" + self.OURS):
            with self.subTest(text=text):
                self.setUp()
                self.same_group()
                self.assert_carries(self.merge({"CHANGELOG.md": self.merged(text)}), self.ours)

    def test_entries_before_the_first_group_are_compared(self):
        def ungrouped(entries):
            return LOG.replace("### Added", entries + "\n### Added", 1)

        theirs = "- Their entry.\n"
        self.both(ungrouped(self.OURS), ungrouped(theirs))
        self.assert_carries(self.merge({"CHANGELOG.md": ungrouped(self.OURS + theirs)}), self.ours)
        for wrong in (theirs, self.OURS + "- Edited.\n", self.OURS + theirs + "- Added.\n"):
            with self.subTest(entries=wrong):
                self.git("reset", "-q", "--hard", self.ours)
                self.assert_stops("CHANGELOG.md does not keep", self.merge({"CHANGELOG.md": ungrouped(wrong)}))

    def test_an_unchanged_lead_and_both_entries_carry(self):
        resolved = self.both_with_lead()
        self.assert_carries(self.merge({"CHANGELOG.md": resolved}), self.ours)

    def test_a_lead_changed_in_the_merge_stops(self):
        resolved = self.both_with_lead().replace(self.LEAD, "The merge edited this lead.")
        self.assert_stops("CHANGELOG.md does not keep", self.merge({"CHANGELOG.md": resolved}))

    def test_a_lead_changed_by_the_pull_request_stops(self):
        resolved = self.both_with_lead("The pull request edited this lead.")
        self.assert_stops("CHANGELOG.md does not keep", self.merge({"CHANGELOG.md": resolved}))

    def test_prose_after_a_group_stops(self):
        self.same_group()
        resolved = self.merged(self.OURS + "- Their entry.\n\nThis is not an entry.\n")
        self.assert_stops("the Unreleased section holds more than groups of entries",
                          self.merge({"CHANGELOG.md": resolved}))

    def test_entries_in_different_groups_carry(self):
        ours = LOG.replace("## [1.0.0]", "### Security\n\n- Ours.\n\n## [1.0.0]")
        theirs = LOG.replace("## [1.0.0]", "### Removed\n\n- Theirs.\n\n## [1.0.0]")
        self.both(ours, theirs)
        both = LOG.replace("## [1.0.0]", "### Removed\n\n- Theirs.\n\n### Security\n\n- Ours.\n\n## [1.0.0]")
        self.assert_carries(self.merge({"CHANGELOG.md": both}), self.ours)

    def test_a_release_cut_in_the_base_carries_when_the_entry_stays_unreleased(self):
        ours = LOG.replace("### Added\n\n", "### Added\n\n" + self.OURS, 1)
        cut = LOG.replace("## [Unreleased]\n", "## [Unreleased]\n\n## [1.1.0]\n").replace("### Added\n\n", "### Added\n\n- Their entry.\n", 1)
        self.both(ours, cut)
        kept = cut.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Added\n\n" + self.OURS)
        self.assert_carries(self.merge({"CHANGELOG.md": kept}), self.ours)
        self.git("reset", "-q", "--hard", self.ours)
        released = cut.replace("### Added\n\n", "### Added\n\n" + self.OURS, 1)
        head = self.merge({"CHANGELOG.md": released})
        self.assertEqual(self.walk(head)[0], [head])

    def test_any_other_resolution_stops(self):
        theirs = "- Their entry.\n"
        cases = {
            "our entry edited": self.merged("- Our entry\n  in three lines.\n" + theirs),
            "their entry edited": self.merged(self.OURS + "- Their edited entry.\n"),
            "our entry dropped": self.merged(theirs),
            "their entry dropped": self.merged(self.OURS),
            "an entry added": self.merged(self.OURS + theirs + "- Nobody's entry.\n"),
            "an entry duplicated": self.merged(self.OURS + self.OURS + theirs),
            "an entry moved": self.merged(theirs).replace("### Fixed\n\n", "### Fixed\n\n" + self.OURS, 1),
            "a group added": self.merged(self.OURS + theirs).replace("### Fixed", "### Invented\n\n### Fixed", 1),
            "a heading dropped": self.merged(self.OURS + theirs).replace("### Removed\n\n", "", 1),
            "headings swapped": self.merged(self.OURS + theirs).replace("### Removed\n\n", "", 1).replace("### Added", "### Removed\n\n### Added", 1),
            "a paragraph added": self.merged("Read this.\n\n" + self.OURS + theirs),
            "an old entry changed": self.merged(self.OURS + theirs).replace("Old fix", "New fix"),
            "a release changed": self.merged(self.OURS + theirs).replace("First release", "Last release"),
            "the preface changed": self.merged(self.OURS + theirs).replace("Preface", "Afterword"),
            "two Unreleased sections": self.merged(self.OURS + theirs) + "\n## [Unreleased]\n",
            "not UTF-8": None,
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                self.setUp()
                self.same_group()
                if text is None:
                    self.git("switch", "-q", "work")
                    self.git("merge", "-q", "--no-commit", "--no-ff", "main", check=False)
                    (self.repo / "CHANGELOG.md").write_bytes(self.merged(self.OURS + theirs).encode() + b"\xff")
                    head = self.commit({})
                else:
                    head = self.merge({"CHANGELOG.md": text})
                heads, stopped = self.walk(head)
                self.assertEqual(heads, [head])
                self.assertIn("CHANGELOG.md" if name != "a paragraph added" else "Unreleased section", stopped)
                self.assertNotIn("entry.", stopped)  # no file content in the reason

    def test_a_pull_request_that_edited_an_old_entry_stops(self):
        ours = LOG.replace("- Old addition", "- Our addition")
        self.both(ours, LOG.replace("- Old addition", "- Their addition"))
        self.assert_stops("CHANGELOG.md does not keep", self.merge({"CHANGELOG.md": ours}))

    def test_a_second_file_in_conflict_or_edited_stops(self):
        self.same_group()
        resolved = {"CHANGELOG.md": self.merged(self.OURS + "- Their entry.\n")}
        for name in ("other.py", "x\tCHANGELOG.md", "docs/CHANGELOG.md"):
            self.assert_stops("the merge itself changed files", self.merge({**resolved, name: "edited\n"}))
            self.git("reset", "-q", "--hard", self.ours)
        self.git("switch", "-q", "main")
        self.commit({"code.py": self.read("code.py").replace("line 2\n", "line deux\n")})
        self.assert_stops("conflicts outside CHANGELOG.md", self.merge({**resolved, "code.py": "x\n"}))

    def test_a_changelog_merge_whose_tree_differs_without_a_changed_file_stops(self):
        self.same_group()
        head = self.merge({"CHANGELOG.md": self.merged(self.OURS + "- Their entry.\n")})
        self.assert_carries(head, self.ours)
        crafted = self.tree_with_an_empty_folder(head)
        self.assertEqual(self.walk(crafted)[0], [crafted])

    def test_a_changelog_merge_with_an_odd_stored_mode_stops(self):
        self.same_group()
        head = self.merge({"CHANGELOG.md": self.merged(self.OURS + "- Their entry.\n")})
        raw = subprocess.run(["git", "cat-file", "tree", head], cwd=self.repo, env=self.env, capture_output=True, check=True).stdout
        for name in (b"other.py", b"CHANGELOG.md"):
            with self.subTest(name=name):
                odd = raw.replace(b"100644 " + name + b"\0", b"100664 " + name + b"\0")
                self.assertNotEqual(odd, raw)
                tree = subprocess.run(["git", "hash-object", "--literally", "-t", "tree", "-w", "--stdin"], cwd=self.repo,
                                      env=self.env, input=odd, capture_output=True, check=True).stdout.decode().strip()
                crafted = self.git("commit-tree", tree, "-p", f"{head}^1", "-p", f"{head}^2", "-m", "Crafted")
                self.assertEqual(self.git("ls-tree", crafted), self.git("ls-tree", head))
                self.assertEqual(self.walk(crafted)[0], [crafted])

    def test_a_changelog_that_is_no_plain_file_stops(self):
        self.same_group()
        self.merge({"CHANGELOG.md": self.merged(self.OURS + "- Their entry.\n")})
        (self.repo / "CHANGELOG.md").chmod(0o755)
        self.git("add", "-A")
        self.git("commit", "-q", "--amend", "--no-edit")
        self.assert_stops("not a regular file", self.git("rev-parse", "HEAD"))

    def test_a_large_changelog_stops(self):
        self.same_group()
        head = self.merge({"CHANGELOG.md": self.merged(self.OURS + "- Their entry.\n")})
        with patch.object(review_carry, "CHANGELOG_CAP", 10):
            self.assert_stops("too large", head)


CODEX = "Co-Authored-By: Codex <noreply@example.com>"
CLAUDE = "Co-Authored-By: Claude Opus 5.5 <noreply@example.com>"


class AuthorTest(Repository):
    """A base merge the carry check accepts counts toward no author family and needs no binding; any other merge
    counts for whoever made it (owner decision, 09/12/2026). The pull request's own commit is Codex's, bound."""

    def setUp(self):
        super().setUp()
        self.git("commit", "-q", "--amend", "-m", f"Change\n\n{CODEX}")
        self.reviewed = self.git("rev-parse", "HEAD")
        self.binds = [self.bind(self.reviewed, "codex")]

    @staticmethod
    def bind(head, agent):
        return json.dumps({"event": "bind", "ts": "2026-12-09T00:00:00+00:00", "head": head, "agent": agent})

    def data(self):
        return dict(pr(), headRefOid=self.git("rev-parse", "work"), baseRefOid=self.git("rev-parse", "main"))

    def families(self, *binds, walk=True, data=None):
        """`independent_families` over the synthetic clone and ledger; `walk` False is a run with no carry walk (the
        fallback, an author without write access)."""
        data = self.data() if data is None else data
        with patch.object(Path, "cwd", return_value=self.repo), \
                patch.object(review_route, "read_ledger", return_value="\n".join([*self.binds, *binds])):
            return mc.independent_families(data, carry=(lambda: mc.carry_heads(data)) if walk else None)

    def authors(self, *binds, walk=True):
        found = self.families(*binds, walk=walk)
        return found and found["authors"]

    def routing_authors(self, *binds):
        data = self.data()
        return review_route.author_families(self.repo, "\n".join([*self.binds, *binds]),
                                            base=data["baseRefOid"], head=data["headRefOid"])

    def test_first_review_routes_after_an_unbound_base_merge(self):
        from tests.test_review_route import host

        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge(message="Merge main")
        data = dict(self.data(), comments=[], reviews=[])
        evidence = self.families(data=data)
        self.assertEqual(evidence["authors"], ("codex",))
        self.assertEqual(evidence["reviews"], {})
        self.assertEqual(self.routing_authors(), ("codex",))
        self.assertEqual(self.routing_authors(self.bind(head, "claude")), ("codex",))
        rows = review_route.route(self.routing_authors(), host(present=("claude", "codex")), [])
        self.assertEqual([row[0] for row in rows], ["claude", "claude"])

    def test_first_review_rejects_doubtful_bindings_even_on_verified_merges(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge(message="Merge main")
        doubtful = json.dumps(dict(json.loads(self.bind(head, "claude")), ts="unknown"))
        with self.assertRaisesRegex(ValueError, "unverified ledger author"):
            self.routing_authors(doubtful)
        self.assertIsNone(self.families(doubtful))

    def test_first_review_refuses_an_unbound_non_exempt_head(self):
        self.commit({"other.py": "changed\n"}, "main")
        self.merge({"extra.py": "new\n"}, message="Merge main with an extra edit")
        with self.assertRaisesRegex(ValueError, "unverified ledger author"):
            self.routing_authors()
        self.assertIsNone(self.families())
        self.commit({"extra.py": "edited\n"}, message=f"Change\n\n{CODEX}")
        with self.assertRaisesRegex(ValueError, "unverified ledger author"):
            self.routing_authors()
        self.assertIsNone(self.families())

    def test_a_clean_base_merge_by_another_family_adds_none_and_needs_no_binding(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge(message="Merge main")
        self.assertEqual(self.authors(), ("codex",))
        self.assertEqual(self.authors(self.bind(head, "claude")), ("codex",))
        # Without the walk the merge head needs a binding and counts for whoever made it, as before.
        self.assertIsNone(self.authors(walk=False))
        self.assertEqual(self.authors(self.bind(head, "claude"), walk=False), ("claude", "codex"))

    def test_a_claude_review_stays_independent_over_a_claude_base_merge(self):
        self.commit({"other.py": "changed\n"}, "main")
        self.merge(message="Merge main")
        data = self.data()
        data["comments"] = [comment(marker(kind, "APPROVE", self.reviewed) + "\nReviewer: claude model=synthetic\nreport",
                                    cid=number) for number, kind in ((1, "code"), (2, "security"))]
        records = {(1, "claude"): ("synthetic", "r1"), (2, "claude"): ("synthetic", "r1")}
        # One dispatch, r1, was routed for both kinds and posted both markers (docs/specs/review-scope.md I6).
        families = dict(self.families(), reviews_at=lambda head: records if head == self.reviewed else {},
                        kinds_of=lambda dispatch: frozenset({"code", "security"}) if dispatch == "r1" else frozenset())
        with patch.object(Path, "cwd", return_value=self.repo):
            ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, independent=True,
                                    families=families, carry=lambda: mc.carry_heads(data))
        self.assertTrue(ok, lines)
        self.assertIn("ok    independent code review: different family (claude)", lines)
        self.assertIn("ok    independent security review: different family (claude)", lines)

    def test_a_changelog_conflict_that_keeps_both_sides_adds_none(self):
        def entries(text):
            return LOG.replace("### Added\n\n", "### Added\n\n" + text, 1)
        self.git("switch", "-q", "work")
        ours = self.commit({"CHANGELOG.md": entries("- Our entry.\n")}, message=f"Change\n\n{CODEX}")
        self.binds.append(self.bind(ours, "codex"))
        self.commit({"CHANGELOG.md": entries("- Their entry.\n")}, "main")
        head = self.merge({"CHANGELOG.md": entries("- Our entry.\n- Their entry.\n")}, message="Merge main")
        self.assertEqual(self.walk()[0], [head, ours])
        self.assertEqual(self.authors(self.bind(head, "claude")), ("codex",))
        self.assertEqual(self.authors(), ("codex",))

    def test_a_verified_merge_whose_trailer_names_claude_adds_no_family(self):
        self.commit({"other.py": "changed\n"}, "main")
        self.merge(message=f"Merge main\n\n{CLAUDE}")
        self.assertEqual(self.authors(), ("codex",))

    def test_a_merge_both_sides_changed_code_in_counts_for_whoever_made_it(self):
        self.commit({"code.py": self.read("code.py").replace("line two\n", "line 2\n").replace("line 27\n", "line x\n")},
                    "main")
        head = self.merge(message="Merge main")
        self.assertIsNone(self.authors())
        self.assertEqual(self.authors(self.bind(head, "claude")), ("claude", "codex"))

    def test_a_merge_with_an_extra_edit_counts_for_whoever_made_it(self):
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge({"extra.py": "new\n"}, message=f"Merge main\n\n{CLAUDE}")
        self.assertIsNone(self.authors())
        self.assertEqual(self.authors(self.bind(head, "claude")), ("claude", "codex"))

    def test_an_ordinary_commit_after_a_verified_merge_counts_and_stops_the_carry(self):
        self.commit({"other.py": "changed\n"}, "main")
        self.merge(message="Merge main")
        head = self.commit({"docs/guide.md": "edited\n"}, message=f"Change\n\n{CLAUDE}")
        self.assertEqual(self.walk()[0], [head])
        self.assertIsNone(self.authors())
        self.assertEqual(self.authors(self.bind(head, "claude")), ("claude", "codex"))

    def test_a_verified_merge_over_an_unbound_head_needs_a_bound_head_below(self):
        # The chain from the head is verified merges, then the last bound head; a later bound head below it is enough.
        self.commit({"other.py": "changed\n"}, "main")
        first = self.merge(message="Merge main")
        self.commit({"other.py": "changed again\n"}, "main")
        self.merge(message="Merge main")
        self.assertEqual(self.authors(self.bind(first, "claude")), ("codex",))
        self.binds = []
        self.assertIsNone(self.authors(self.bind(first, "claude")))

    def test_a_bound_verified_merge_never_stands_in_for_an_unbound_head_below(self):
        # An older commit is bound, the last content-changing head is not, and the verified merge on top is bound.
        self.git("switch", "-q", "work")
        unbound = self.commit({"code.py": self.read("code.py").replace("line two\n", "line 2\n")},
                              message=f"Change\n\n{CODEX}")
        self.commit({"other.py": "changed\n"}, "main")
        head = self.merge(message="Merge main")
        self.assertEqual(self.walk()[0], [head, unbound])
        self.assertIsNone(self.authors(self.bind(head, "claude")))
        data = self.data()
        data["comments"] = [comment(marker(kind, "APPROVE", head) + "\nReviewer: claude model=synthetic\nreport",
                                    cid=number) for number, kind in ((1, "code"), (2, "security"))]
        with patch.object(Path, "cwd", return_value=self.repo):
            ok, lines = mc.evaluate(data, lambda who: who in WRITERS, adopted=False, independent=True,
                                    families=self.families(self.bind(head, "claude")),
                                    carry=lambda: mc.carry_heads(data))
        self.assertFalse(ok, lines)
        # Bound where the walk ends, the same range counts as before.
        self.assertEqual(self.authors(self.bind(head, "claude"), self.bind(unbound, "codex")), ("codex",))


class VerdictTest(unittest.TestCase):
    """What merge_check.py counts over a walk: H and OLD, with BEFORE under it."""
    H, OLD, BEFORE = "a" * 40, "b" * 40, "c" * 40

    def at(self, kind, verdict, head, when="2026-11-02T01:00:00Z", cid=None, family="codex"):
        return comment(marker(kind, verdict, head) + f"\nReviewer: {family} model=synthetic\nreport", at=when, cid=cid)

    def both(self, head=None, **options):
        return [self.at(kind, "APPROVE", head or self.OLD, **options) for kind in ("code", "security")]

    def evaluate(self, comments, heads=None, **options):
        data = pr(comments=comments, author=options.pop("author", "owner"), checks=options.pop("checks", None),
                  reviews=options.pop("reviews", None))
        self.asked = 0

        def carry():
            self.asked += 1
            return heads or [self.H, self.OLD, self.BEFORE], options.get("stopped")
        options_for = {name: value for name, value in options.items() if name != "stopped"}
        return mc.evaluate(data, lambda who: who in WRITERS, adopted=False, carry=carry, **options_for)

    def test_a_review_of_an_earlier_head_counts_and_says_so(self):
        ok, lines = self.evaluate(self.both())
        self.assertTrue(ok, lines)
        self.assertIn(f"ok    code review: APPROVE (2026-11-02T01:00:00Z) at {self.OLD[:12]}, carried over 1 base merge", lines)
        ok, lines = self.evaluate(self.both(self.BEFORE))
        self.assertTrue(ok, lines)
        self.assertTrue(any(line.endswith("carried over 2 base merges") for line in lines))

    def test_a_head_with_its_own_reviews_never_asks(self):
        ok, lines = self.evaluate(self.both(self.H))
        self.assertTrue(ok, lines)
        self.assertEqual(self.asked, 0)
        self.assertFalse(any("carried" in line for line in lines))

    def test_a_head_outside_the_walk_does_not_count_and_the_reason_shows(self):
        ok, lines = self.evaluate(self.both(), heads=[self.H], stopped="aaaaaaaaaaaa: a reason")
        self.assertFalse(ok)
        self.assertIn("note  no review carries past aaaaaaaaaaaa: a reason", lines)

    def test_the_newest_head_decides_each_kind(self):
        late = "2026-11-03T01:00:00Z"
        for head in (self.H, self.OLD):
            with self.subTest(head=head):
                # The older head's APPROVE was posted later; the newer head's REWORK still decides.
                ok, lines = self.evaluate([self.at("code", "REWORK", head), *self.both(self.BEFORE, when=late)])
                self.assertFalse(ok)
                self.assertTrue(any(line.startswith("BLOCK code review") for line in lines), lines)
        ok, lines = self.evaluate([self.at("code", "REWORK", self.BEFORE, when=late), *self.both()])
        self.assertTrue(ok, lines)

    def test_docs_take_the_newest_head_of_docs_and_code(self):
        docs = {"required": frozenset(("docs",))}
        self.assertTrue(self.evaluate([self.at("code", "APPROVE", self.OLD)], **docs)[0])
        late = self.at("code", "APPROVE", self.BEFORE, when="2026-11-03T01:00:00Z")
        self.assertFalse(self.evaluate([self.at("docs", "REWORK", self.OLD), late], **docs)[0])
        # A docs marker at the head leaves a carried code review alone.
        ok, lines = self.evaluate([self.at("docs", "APPROVE", self.H), *self.both()],
                                  required=frozenset(("code", "security", "docs")))
        self.assertTrue(ok, lines)

    def test_a_carried_review_needs_a_hosted_success_on_the_head(self):
        receipt = []
        for checks in ([], [{"name": "validate", "conclusion": "FAILURE"}], [{"name": "validate", "conclusion": "SKIPPED"}],
                       [{"name": "validate", "conclusion": "SKIPPED"}, {"context": "merge-check", "state": "SUCCESS"}],
                       [{"name": "validate", "status": "IN_PROGRESS", "conclusion": ""}]):
            with self.subTest(checks=checks):
                ok, lines = self.evaluate(self.both(), checks=checks,
                                          local_receipt=lambda head, repo: receipt.append(head) or (True, "ok"))
                self.assertFalse(ok)
                self.assertTrue(any(line.startswith("BLOCK checks") for line in lines), lines)
        self.assertEqual(receipt, [])

    def test_the_gates_own_status_still_counts_beside_another_success_and_at_the_exact_head(self):
        own = {"context": "merge-check", "state": "SUCCESS"}
        self.assertTrue(self.evaluate(self.both(), checks=[{"name": "validate", "conclusion": "SUCCESS"}, own])[0])
        self.assertTrue(self.evaluate(self.both(self.H), checks=[own], need_success=True)[0])

    def test_nothing_carries_for_the_fallback_or_an_outside_author(self):
        families = {"authors": ("codex",), "posted": {"codex"}, "reviews": {}}
        self.assertFalse(self.evaluate(self.both(), independent=True, families=families, fallback_family="codex")[0])
        self.assertEqual(self.asked, 0)
        approved = [{"author": {"login": "owner"}, "state": "APPROVED", "commit": {"oid": self.H},
                     "submittedAt": "2026-11-02T02:00:00Z"}]
        self.assertFalse(self.evaluate(self.both(), author="outsider", reviews=approved)[0])
        self.assertEqual(self.asked, 0)

    def test_independence_is_looked_up_at_the_head_the_marker_names(self):
        comments = [self.at("code", "APPROVE", self.OLD, cid=11), self.at("security", "APPROVE", self.OLD, cid=12)]
        records = {(11, "codex"): ("synthetic", "r1"), (12, "codex"): ("synthetic", "r1")}

        def families(where):
            return {"authors": ("claude",), "posted": set(), "reviews": {}, "reviews_at": lambda head: records if head == where else {}}
        ok, lines = self.evaluate(comments, independent=True, families=families(self.OLD))
        self.assertTrue(ok, lines)
        self.assertFalse(self.evaluate(comments, independent=True, families=families(self.BEFORE))[0])
        without = families(self.OLD)
        del without["reviews_at"]
        self.assertFalse(self.evaluate(comments, independent=True, families=without)[0])
        self.assertFalse(self.evaluate(comments, independent=True, families={**families(self.OLD), "authors": ("codex",)})[0])
        self.assertFalse(self.evaluate(comments, independent=True, families=None)[0])  # an unbound head

    def test_an_out_of_route_code_marker_at_the_head_does_not_stop_a_docs_carry(self):
        # Code review B4 of PR 552 round 2: the carry decision applies the literal-kind check first.
        docs, code = self.at("docs", "APPROVE", self.OLD, cid=11), self.at("code", "APPROVE", self.H, cid=12)
        records = {(11, "codex"): ("synthetic", "r1"), (12, "codex"): ("synthetic", "r2")}
        routed = {"r1": frozenset({"docs"}), "r2": frozenset({"docs"})}
        families = {"authors": ("claude",), "posted": set(), "reviews": records,
                    "reviews_at": lambda head: records, "kinds_of": lambda dispatch: routed[dispatch]}
        # Tied at the head to a docs-only dispatch, or tied to none, the code marker leaves the docs approval to carry.
        for current in (records, {}):
            with self.subTest(tied=bool(current)):
                ok, lines = self.evaluate([docs, code], independent=True, families={**families, "reviews": current},
                                          required=frozenset(("docs",)))
                self.assertTrue(ok, lines)
                self.assertEqual(self.asked, 1)
                self.assertTrue(any(line.startswith("ok    docs review") and "carried" in line for line in lines),
                                lines)
        # A code marker tied to a code-routed dispatch still decides docs at the head, with no carry.
        routed["r2"] = frozenset({"code"})
        ok, lines = self.evaluate([docs, code], independent=True, families=families, required=frozenset(("docs",)))
        self.assertTrue(ok, lines)
        self.assertEqual(self.asked, 0)
        routed["r2"] = frozenset({"docs"})
        # A newer code REWORK whose dispatch finish is not recorded yet stays in the docs decision (code review B1 of
        # PR 552 round 3): unresolved routing evidence never drops a blocker, it only drops an ineligible approval.
        rework_code = self.at("code", "REWORK", self.H, cid=14)
        for current in (records, {}):
            with self.subTest(code_rework_tied=bool(current)):
                ok, lines = self.evaluate([docs, rework_code], independent=True,
                                          families={**families, "reviews": current}, required=frozenset(("docs",)))
                self.assertFalse(ok, lines)
        # A newer REWORK still stops the carry.
        rework = self.at("docs", "REWORK", self.H, cid=13)
        self.assertFalse(self.evaluate([docs, code, rework], independent=True, families=families,
                                       required=frozenset(("docs",)))[0])


class WiringTest(Repository):
    def test_the_check_reads_the_clone_in_the_working_folder(self):
        base = self.commit({"other.py": "changed\n"}, "main")
        head = self.merge()
        before = Path.cwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.repo)
        self.assertEqual(mc.carry_heads({"headRefOid": head, "baseRefOid": base}), ([head, self.reviewed], None))
        self.assertEqual(mc.carry_heads({"headRefOid": head})[0], [head])
        with patch.dict(sys.modules, {"review_carry": None}):
            heads, stopped = mc.carry_heads({"headRefOid": head, "baseRefOid": base})
        self.assertEqual(heads, [head])
        self.assertIn("could not be read", stopped)
        with patch.object(Path, "cwd", side_effect=FileNotFoundError):  # the working folder was removed
            self.assertEqual(mc.carry_heads({"headRefOid": head, "baseRefOid": base}), ([head], stopped))

    def test_a_text_file_changed_by_both_sides_stops(self):
        for name, carries in (("docs/guide.md", True), ("requirements.txt", False)):
            with self.subTest(name=name):
                self.setUp()
                lines = [f"package{n}==1\n" for n in range(30)]
                self.commit({name: "".join(lines)}, "main")
                self.git("switch", "-q", "work")
                self.git("merge", "-q", "-m", "Start", "main")
                ours = self.commit({name: "".join(["ours==2\n", *lines[1:]])})
                base = self.commit({name: "".join([*lines[:-1], "theirs==2\n"])}, "main")
                head = self.merge()
                with patch.object(Path, "cwd", return_value=self.repo):
                    heads = mc.carry_heads({"headRefOid": head, "baseRefOid": base})[0]
                self.assertEqual(heads[:2], [head, ours] if carries else [head])

    def test_the_hosted_workflow_has_the_history_and_runs_only_the_default_branch(self):
        text = (SCRIPT.parents[3] / ".github/workflows/merge-check.yml").read_text()
        self.assertIn("ref: ${{ github.event.repository.default_branch }}\n          fetch-depth: 0", text)
        self.assertNotIn("pull_request_target:", text)  # GitHub blocks it on public repositories by default
        self.assertIn("workflows: [Validate, Pull request text]", text)
        self.assertEqual(re.findall(r"git [a-z]+[^\n]*", text.split("run: |")[2]),
                         ['git fetch --quiet --no-tags --no-recurse-submodules origin "refs/pull/$number/head" || echo "head objects not fetched"'])


if __name__ == "__main__":
    unittest.main()
