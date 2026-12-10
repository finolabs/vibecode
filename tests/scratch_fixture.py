"""Private per-run scratch for fixtures (review-merge-throughput part C1).

Synthetic repositories, fake homes and caches live in one owner-only folder per run under the worktree's ignored
temporary root, `.finolabs/tmp`, never in the real home or a shared temporary folder. A symlink on the way, a path
that leaves the run folder or a root that cannot be created is refused, with no fallback elsewhere; cleanup removes
the run folder.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

WORKTREE = Path(__file__).resolve().parents[1]
TEMP_ROOT = ('.finolabs', 'tmp')


class ScratchRefused(Exception):
    pass


def temporary_root(worktree=WORKTREE):
    """The worktree's temporary root, created owner-only; refused when a component is a symlink or not a folder."""
    path = Path(os.path.realpath(worktree))
    for part in TEMP_ROOT:
        path = path / part
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        except OSError as error:
            raise ScratchRefused('scratch unavailable') from error
        if path.is_symlink() or not path.is_dir():
            raise ScratchRefused('scratch unavailable: %s is not a plain folder' % part)
    return path


class Scratch:
    def __init__(self, worktree=WORKTREE):
        root = temporary_root(worktree)
        try:
            self.path = Path(tempfile.mkdtemp(prefix='run-', dir=root))
        except OSError as error:
            raise ScratchRefused('scratch unavailable') from error
        self.home = self.make('home')
        self.cache = self.make('cache')
        self.tmp = self.make('tmp')

    def inside(self, path):
        real = os.path.realpath(path)
        return real == str(self.path) or real.startswith(str(self.path) + os.sep)

    def make(self, *parts):
        """A folder under the run folder; refused when it would resolve outside it."""
        path = self.path.joinpath(*parts)
        if not self.inside(path):
            raise ScratchRefused('path leaves the scratch folder')
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self.inside(path):
            raise ScratchRefused('path leaves the scratch folder')
        return path

    def env(self):
        """A synthetic environment whose home, caches and temporary folder are all in the run folder."""
        return {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(self.home), 'XDG_CACHE_HOME': str(self.cache),
                'TMPDIR': str(self.tmp), 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
                'GIT_AUTHOR_NAME': 'Synthetic', 'GIT_AUTHOR_EMAIL': 'synthetic@example.invalid',
                'GIT_COMMITTER_NAME': 'Synthetic', 'GIT_COMMITTER_EMAIL': 'synthetic@example.invalid'}

    def git(self, repo, *args):
        done = subprocess.run(['git', '-C', str(repo), *args], env=self.env(), capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def repo(self, name='repo'):
        """A fresh synthetic repository on branch main with one empty commit."""
        path = self.make(name)
        self.git(path, 'init', '-q', '-b', 'main')
        self.git(path, 'commit', '-q', '--allow-empty', '-m', 'Start')
        return path

    def cleanup(self):
        shutil.rmtree(self.path, ignore_errors=True)


def scratch(test, worktree=WORKTREE):
    """A Scratch removed when `test` ends."""
    folder = Scratch(worktree)
    test.addCleanup(folder.cleanup)
    return folder
