"""The fixture scratch stays inside the worktree's temporary root (review-merge-throughput C1 acceptance)."""
import os
from pathlib import Path
import unittest

from tests.scratch_fixture import Scratch, ScratchRefused, scratch, temporary_root


class ScratchFixtureTest(unittest.TestCase):
    def setUp(self):
        # A synthetic worktree topology inside this run's own scratch, so the boundary cases never touch the real one.
        self.outer = scratch(self)
        self.worktree = self.outer.make('worktree')

    def tree(self, folder):
        return sorted(str(path.relative_to(folder)) for path in Path(folder).rglob('*'))

    def test_creates_repo_home_and_caches_inside_and_cleans_up_without_outside_writes(self):
        before = self.tree(self.outer.path)
        inner = Scratch(self.worktree)
        repo = inner.repo()
        (inner.cache / 'synthetic-cache').write_text('x')
        root = temporary_root(self.worktree)
        for path in (repo, inner.home, inner.cache, inner.tmp):
            self.assertTrue(os.path.realpath(path).startswith(str(inner.path) + os.sep), path)
        self.assertEqual(oct(inner.path.stat().st_mode & 0o777), oct(0o700))
        self.assertEqual(inner.path.parent, root)
        self.assertEqual(inner.git(repo, 'rev-parse', '--abbrev-ref', 'HEAD'), 'main')
        # Every variable the synthetic environment points at a folder names the run folder; only names are compared.
        self.assertEqual(sorted(name for name in ('HOME', 'XDG_CACHE_HOME', 'TMPDIR')
                                if inner.env()[name].startswith(str(inner.path))), ['HOME', 'TMPDIR', 'XDG_CACHE_HOME'])
        inner.cleanup()
        self.assertFalse(inner.path.exists())
        after = self.tree(self.outer.path)
        self.assertEqual(sorted(set(after) - set(before)), ['worktree/.finolabs', 'worktree/.finolabs/tmp'])

    def test_a_symlinked_temporary_root_is_refused(self):
        elsewhere = self.outer.make('elsewhere')
        os.symlink(elsewhere, self.worktree / '.finolabs')
        with self.assertRaises(ScratchRefused):
            Scratch(self.worktree)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_unavailable_scratch_is_refused_with_no_fallback(self):
        (self.worktree / '.finolabs').write_text('not a folder')
        with self.assertRaises(ScratchRefused):
            Scratch(self.worktree)

    def test_a_path_that_escapes_the_run_folder_is_refused(self):
        inner = Scratch(self.worktree)
        self.addCleanup(inner.cleanup)
        outside = self.outer.make('outside')
        os.symlink(outside, inner.path / 'link')
        for parts in (('..', 'escape'), ('link', 'cache')):
            with self.assertRaises(ScratchRefused, msg=parts):
                inner.make(*parts)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
