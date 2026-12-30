"""Posting boundary tests use a fake gh and a synthetic account, never a forge."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import post_review as post
import data_root as dr
from tests.data_root_fixture import account
from tests.merge_check_fixture import owner_answer

HEAD = "0123456789abcdef0123456789abcdef01234567"
MARKER = f"<!-- fnl-review kind=code head={HEAD} verdict=APPROVE -->"
BODY = MARKER + "\nNo findings.\n"


AT = chr(64)


class PostingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.home = account(self, self.base / "account")
        self.checkout = self.base / "checkout"
        (self.checkout / ".git").mkdir(parents=True)
        self.remote("https://github.com/sample-owner/sample-repository.git")
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.fake = self.bin / "gh"
        self.fake.write_text(f"#!{sys.executable}\n" + '''import json, os, sys
from pathlib import Path
root = Path(os.environ["FAKE_GH_STATE"])
args = sys.argv[1:]
with (root / "argv.jsonl").open("a") as stream:
    stream.write(json.dumps(args) + "\\n")
error = (root / "error").read_text() if (root / "error").exists() else ""
if error:
    print(error, file=sys.stderr)
    sys.exit(1)
head = (root / "head").read_text()
comments_path = root / "comments.json"
comments = json.loads(comments_path.read_text()) if comments_path.exists() else []
if args[:2] == ["pr", "view"]:
    print(json.dumps(dict(headRefOid=head, comments=comments)))
elif args[:2] == ["pr", "comment"]:
    assert args[-2:] == ["--body-file", "-"]
    who = (root / "login").read_text() if (root / "login").exists() else "sample-reviewer"
    link = f"https://github.com/sample-owner/sample-repository/pull/31#issuecomment-{1000 + len(comments)}"
    comments.append(dict(body=sys.stdin.read(), author=dict(login=who), includesCreatedEdit=False, url=link))
    comments_path.write_text(json.dumps(comments))
    if (root / "move-head").exists():
        (root / "head").write_text("f" * 40)
    print(link)
elif args[0] == "api" and len(args) == 4 and args[2:] == ["--jq", ".permission"]:
    parts = args[1].split("/")
    assert parts[:4] == ["repos", "sample-owner", "sample-repository", "collaborators"] and parts[5:] == ["permission"]
    writers = (root / "writers").read_text().split() if (root / "writers").exists() else []
    admins = (root / "admins").read_text().split() if (root / "admins").exists() else []
    if parts[4] not in writers + admins:
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        sys.exit(1)
    print("admin" if parts[4] in admins else "write")
elif args[:2] == ["api", "graphql"] and (root / "graph").exists():
    print((root / "graph").read_text())
elif args[:2] == ["api", "graphql"]:
    print("gh: HTTP 502", file=sys.stderr)
    sys.exit(1)
elif args == ["api", "user", "--jq", ".login"] and (root / "login").exists():
    print((root / "login").read_text())
elif args == ["api", "user", "--jq", ".login"]:
    print("gh: not logged in", file=sys.stderr)
    sys.exit(1)
else:
    raise AssertionError("forbidden gh argv")
''')
        self.fake.chmod(0o700)
        (self.base / "head").write_text(HEAD)
        (self.base / "login").write_text("sample-reviewer")  # the host CLI's posting login
        patch = mock.patch.dict(os.environ, {"PATH": str(self.bin), "FAKE_GH_STATE": str(self.base),
                                           "GH_REPO": "malicious.example/other/repo", "GH_HOST": "malicious.example",
                                           "GH_TOKEN": "synthetic-gh-token", "GITHUB_TOKEN": "synthetic-github-token"})
        patch.start()
        self.addCleanup(patch.stop)
        environment = post.gh_environment
        def fake_environment():
            return {**environment(), "FAKE_GH_STATE": str(self.base)}
        patch = mock.patch.object(post, "gh_environment", side_effect=fake_environment)
        patch.start()
        self.addCleanup(patch.stop)
        def fake_executable():
            if not self.fake.exists():
                raise post.CannotPost("no-cli")
            return str(self.fake)
        self.real_trusted_gh = post.trusted_gh
        patch = mock.patch.object(post, "trusted_gh", side_effect=fake_executable)
        patch.start()
        self.addCleanup(patch.stop)
        self.body = post.create_run_folder()
        self.body.write_text(BODY)
        # The merge check's tie (`review_route.history_eligibility`) admits every report unless a test says otherwise.
        patch = mock.patch.object(post, "history_eligibility", return_value=lambda report, kind, head: True)
        self.eligibility = patch.start()
        self.addCleanup(patch.stop)

    def remote(self, remote):
        (self.checkout / ".git/config").write_text('[remote "origin"]\n\turl = ' + remote + '\n')

    def calls(self):
        path = self.base / "argv.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def main(self, argv):
        output, error = io.StringIO(), io.StringIO()
        with mock.patch.object(post.Path, "cwd", return_value=self.checkout), \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            try:
                code = post.main(argv)
            except SystemExit as raised:
                code = raised.code
        return code, output.getvalue(), error.getvalue()

    def test_prepare_creates_private_run_and_body_under_data_root(self):
        self.assertEqual(self.body.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.body.parent.stat().st_mode & 0o777, 0o700)
        self.assertTrue(self.body.is_relative_to(dr.consent_root()))
        code, output, _ = self.main(["31"])
        self.assertEqual(code, 0)
        self.assertEqual(Path(output.strip()).read_bytes(), b"")
        self.assertEqual(self.calls(), [])

    def test_already_present_file_comment_is_reported_without_a_write(self):
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))
        self.body = Path(post.create_run_folder())
        self.body.write_text(BODY)
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "comment already there\n"))
        self.assertEqual(len([call for call in self.calls() if call[:2] == ["pr", "comment"]]), 1)

    def test_fixed_argv_post_and_view_with_verified_stdin(self):
        post.post(31, self.body, self.checkout)
        self.assertEqual(self.calls(), [
            ["pr", "view", "31", "--repo", "github.com/sample-owner/sample-repository", "--json", "headRefOid,baseRefOid,comments"],
            ["api", "user", "--jq", ".login"],  # the posting login, the provenance of each verified comment
            ["pr", "comment", "31", "--repo", "github.com/sample-owner/sample-repository", "--body-file", "-"],
            ["pr", "view", "31", "--repo", "github.com/sample-owner/sample-repository", "--json", "headRefOid,baseRefOid,comments"]])
        comments = json.loads((self.base / "comments.json").read_text())
        self.assertEqual(comments[0]["body"], BODY)
        self.assertTrue(post.posting_verified(comments, "sample-reviewer", MARKER))

    def stdin_main(self, argv, data):
        with mock.patch.object(post.sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8")):
            return self.main(argv)

    def run_folders(self):
        # Run folders only: the shared posting locks live beside them (`post.LOCKS`).
        return sorted(p.name for p in (dr.consent_root() / post.ROOT).iterdir() if post.RUN.fullmatch(p.name))

    def test_body_on_stdin_posts_through_a_private_run_without_a_file_outside_the_workspace(self):
        """Antigravity cannot write outside its workspace, so the body may come on stdin (owner, 28/11/2026)."""
        before = self.run_folders()
        code, output, _ = self.stdin_main(["31", "--body-stdin"], BODY.encode())
        self.assertEqual((code, output), (0, "posted\n"))
        comments = json.loads((self.base / "comments.json").read_text())
        self.assertEqual(comments[0]["body"], BODY)
        self.assertEqual(self.run_folders(), before)  # the stdin run's own draft is removed after the observed post

    def test_body_on_stdin_is_bounded_validated_and_exclusive(self):
        before = self.run_folders()
        for data in (b"", b"no marker here\n", b"\xff\xfe", BODY.encode() + b"x" * (post.CAP + 1)):
            with self.subTest(size=len(data)):
                self.assertEqual(self.stdin_main(["31", "--body-stdin"], data)[0], 2)
        self.assertEqual(self.run_folders(), before)
        self.assertEqual(self.stdin_main(["31", "--body-stdin", "--body-file", str(self.body)], BODY.encode())[0], 2)
        self.assertEqual(self.calls(), [])

    def test_a_report_in_the_briefs_folder_posts_without_a_redirection(self):
        """Antigravity's allow-rules refuse a command with `< file`, so the report is named instead."""
        briefs = self.checkout / ".finolabs/briefs"
        briefs.mkdir(parents=True)
        (briefs / "review-code.md").write_text(BODY)
        before = self.run_folders()
        self.assertEqual(self.main(["31", "--body-brief", "review-code.md"])[:2], (0, "posted\n"))
        self.assertEqual(json.loads((self.base / "comments.json").read_text())[0]["body"], BODY)
        self.assertEqual(self.run_folders(), before)

    def test_a_report_name_never_leaves_the_briefs_folder(self):
        briefs = self.checkout / ".finolabs/briefs"
        briefs.mkdir(parents=True)
        (self.checkout / "outside.md").write_text(BODY)
        (briefs / "link.md").symlink_to(self.checkout / "outside.md")
        os.link(self.checkout / "outside.md", briefs / "hard.md")
        (briefs / "plain.md").write_text("no marker here\n")
        (briefs / "large.md").write_text(BODY + "x" * post.CAP)
        before = self.run_folders()
        for name in ("../outside.md", str(self.checkout / "outside.md"), "link.md", "hard.md", "plain.md", "large.md", "missing.md",
                     "notes.txt", ""):
            with self.subTest(name=name):
                self.assertEqual(self.main(["31", "--body-brief", name])[0], 2)
        (briefs / "review-code.md").write_text(BODY)
        for other in (["--body-stdin"], ["--body-file", str(self.body)]):
            with self.subTest(other=other):
                self.assertEqual(self.main(["31", "--body-brief", "review-code.md", *other])[0], 2)
        linked = self.base / "linked"
        linked.mkdir()
        (linked / "review-code.md").write_text(BODY)
        for path in sorted(briefs.iterdir()):
            path.unlink()
        briefs.rmdir()
        briefs.symlink_to(linked)
        self.assertEqual(self.main(["31", "--body-brief", "review-code.md"])[0], 2)
        self.assertEqual((self.run_folders(), self.calls()), (before, []))

    def test_only_supported_option_and_positive_pr_number(self):
        for args in (["31", "--repo", "other/repo"], ["31", "--web"], ["31", "--edit-last"],
                     ["31", "--help"], ["31", "extra"], ["0"], ["-1"], ["https://github.com/sample-owner/sample-repository/pull/31"],
                     ["31", "--body-f", str(self.body)]):
            with self.subTest(args=args):
                self.assertEqual(self.main(args)[0], 2)
        self.assertEqual(self.calls(), [])

    def test_outside_symlink_fifo_directory_and_non_private_body_refused(self):
        outside = self.base / "body.md"
        outside.write_text(BODY)
        with self.assertRaises(ValueError):
            post.read_body(outside)
        self.body.unlink()
        self.body.symlink_to(outside)
        with self.assertRaises((ValueError, OSError)):
            post.read_body(self.body)
        self.body.unlink()
        os.mkfifo(self.body, 0o600)
        with self.assertRaises(ValueError):
            post.read_body(self.body)
        self.body.unlink()
        self.body.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            post.read_body(self.body)
        self.body.rmdir()
        self.body.write_text(BODY)
        self.body.chmod(0o644)
        with self.assertRaises(ValueError):
            post.read_body(self.body)
        self.assertEqual(self.calls(), [])

    def test_symlinked_or_non_private_run_folder_refused(self):
        folder = self.body.parent
        folder.chmod(0o755)
        with self.assertRaises(ValueError):
            post.read_body(self.body)
        folder.chmod(0o700)
        moved = folder.with_name("moved")
        folder.rename(moved)
        folder.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(ValueError):
            post.read_body(self.body)
        self.assertEqual(self.calls(), [])

    def test_size_utf8_and_exact_marker_checks(self):
        malformed = ["", "No findings.", " " + BODY, "\ufeff" + BODY, BODY.replace("kind=code", "kind=other"),
                     BODY.replace("APPROVE", "PASS"), BODY.replace(HEAD, "a" * 39), BODY.replace(HEAD, HEAD.upper()), BODY.replace(" -->", " extra -->"),
                     BODY.replace("\n", "\r\n"), MARKER + " " + "\n", MARKER + "\n" + "x" * post.CAP]
        for body in malformed:
            with self.subTest(body=body[:100]):
                self.body.write_bytes(body.encode())
                self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        self.body.write_bytes(b"\xff")
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        self.assertEqual(self.calls(), [])

    def test_size_cap_is_in_bytes_and_inclusive(self):
        self.body.write_bytes((MARKER + "\n").encode() + b"x" * (post.CAP - len(MARKER) - 1))
        self.assertEqual(len(post.read_body(self.body).encode()), post.CAP)
        self.body.write_bytes(self.body.read_bytes() + b"x")
        with self.assertRaises(ValueError):
            post.read_body(self.body)

    def test_marker_variants_and_opaque_content_after_first_line(self):
        for kind in ("code", "security", "docs", "ui"):
            for verdict in ("APPROVE", "REWORK"):
                marker = f"<!-- fnl-review kind={kind} head={HEAD} verdict={verdict} -->"
                body = marker + "\nAttacker-controlled text is not inspected by this wrapper.\n"
                self.body.write_text(body)
                self.assertEqual(post.read_body(self.body), body)
                # The low-risk lane is retired (docs/specs/review-kinds.md 6): no new lane=yes marker is posted.
                self.body.write_text(marker.replace(" -->", " lane=yes -->") + "\nreport\n")
                with self.assertRaises(ValueError):
                    post.read_body(self.body)

    def test_non_github_or_credential_bearing_remotes_refused_before_gh(self):
        for remote in ("https://other.example/sample-owner/sample-repository", "https://github.com.evil.example/sample/repo",
                       "https://user:secret" + AT + "github.com/sample/repo", "file:///sample/repo", "ext::anything",
                       "https://github.com/sample/repo?x=1", "ssh://git" + AT + "github.com:22/sample/repo", "git" + AT + "other.example:sample/repo"):
            with self.subTest(remote=remote):
                self.remote(remote)
                self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        self.assertEqual(self.calls(), [])

    def test_github_remote_forms_and_linked_worktree(self):
        for remote in ("https://github.com/sample/repo", "git" + AT + "github.com:sample/repo.git", "ssh://git" + AT + "github.com/sample/repo.git"):
            self.remote(remote)
            self.assertEqual(post.checkout_remote(self.checkout), "github.com/sample/repo")
        common = self.checkout / ".git"
        git = common / "worktrees/linked"
        git.mkdir(parents=True)
        (git / "commondir").write_text("../..\n")
        linked = self.base / "linked"
        linked.mkdir()
        (linked / ".git").write_text("gitdir: " + str(git) + "\n")
        (git / "gitdir").write_text(str(linked / ".git") + "\n")
        self.assertEqual(post.checkout_remote(linked), "github.com/sample/repo")

    def test_git_entry_redirect_fifo_and_owner_checks(self):
        git = self.checkout / ".git"
        original = self.base / "saved-git"
        git.rename(original)
        for kind in ("symlink", "fifo", "internal", "external"):
            with self.subTest(kind=kind):
                if kind == "symlink":
                    git.symlink_to(original, target_is_directory=True)
                elif kind == "fifo":
                    os.mkfifo(git)
                else:
                    target = self.checkout / "fake" if kind == "internal" else original
                    git.write_text("gitdir: " + str(target))
                self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
                git.unlink()
        original.rename(git)
        path = git / "config"
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        path.unlink()
        self.remote("https://github.com/sample/repo")
        original_fstat = os.fstat
        def wrong_owner(fd):
            info = original_fstat(fd)
            if info.st_ino == path.stat().st_ino:
                values = list(info)
                values[4] = os.getuid() + 1
                return os.stat_result(values)
            return info
        with mock.patch.object(os, "fstat", side_effect=wrong_owner):
            self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        self.assertEqual(self.calls(), [])

    def test_linked_metadata_links_and_back_pointer_refused(self):
        common = self.checkout / ".git"
        git = common / "worktrees/linked"
        git.mkdir(parents=True)
        linked = self.base / "linked"
        linked.mkdir()
        (linked / ".git").write_text("gitdir: " + str(git))
        (git / "commondir").write_text("../..")
        (git / "gitdir").write_text(str(linked / ".git"))
        for name in ("commondir", "gitdir"):
            path = git / name
            moved = git / (name + "-saved")
            path.rename(moved)
            path.symlink_to(moved)
            with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                post.checkout_remote(linked)
            path.unlink()
            moved.rename(path)
        (git / "gitdir").write_text(str(self.base / "wrong"))
        with self.assertRaises(ValueError):
            post.checkout_remote(linked)

    def test_changed_head_refuses_comment(self):
        (self.base / "head").write_text("f" * 40)
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.calls()[0][:2], ["pr", "view"])

    def test_missing_cli_and_fixed_error_reasons(self):
        self.fake.unlink()
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (1, "cannot-post: no-cli\n"))
        self.assertEqual(self.calls(), [])

    def test_failed_gh_has_fixed_reason_and_no_provider_text(self):
        for error, reason in (("HTTP 401 Authentication required", "no-auth"), ("HTTP 403 denied", "no-permission"),
                              ("Could not connect", "no-network"), ("arbitrary private error", "other")):
            with self.subTest(reason=reason):
                (self.base / "error").write_text(error)
                code, output, stderr = self.main(["31", "--body-file", str(self.body)])
                self.assertEqual((code, output, stderr), (1, f"cannot-post: {reason}\n", ""))
        self.assertTrue(all(c[:2] == ["pr", "view"] for c in self.calls()))

    def test_timeout_is_not_retried(self):
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("gh", 30)) as run:
            self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (1, "cannot-post: no-network\n"))
            self.assertEqual(run.call_count, 1)

    def test_head_moves_after_post_report_unobserved_without_retry(self):
        (self.base / "move-head").touch()
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (1, "cannot-post: other\n"))
        self.assertEqual(sum(c[:2] == ["pr", "comment"] for c in self.calls()), 1)

    def earlier(self, body, who="sample-writer", cid=900):
        """Seed one earlier pull request comment, as `gh pr view` returns it."""
        path = self.base / "comments.json"
        comments = json.loads(path.read_text()) if path.exists() else []
        comments.append(dict(body=body, author=dict(login=who), includesCreatedEdit=False,
                             createdAt=f"2026-12-01T01:{len(comments):02d}:00Z",
                             url=f"https://github.com/sample-owner/sample-repository/pull/31#issuecomment-{cid}"))
        path.write_text(json.dumps(comments))
        (self.base / "writers").write_text("sample-writer")

    def refused(self, body):
        self.body.write_text(body)
        code, output, error = self.main(["31", "--body-file", str(self.body)])
        self.assertEqual((code, output), (2, ""))
        self.assertTrue(error.startswith("refused: "), error)
        self.assertFalse(any(c[:2] == ["pr", "comment"] for c in self.calls()))
        return error

    def test_report_structure_is_refused_before_gh(self):
        rework = MARKER.replace("APPROVE", "REWORK") + "\nReviewer: codex\n"
        for body in (rework + "### Blocking findings\n- B1: zq-finding\n",
                     rework + "<!-- fnl-review-blocking 2 -->\n### Blocking findings\n- B1: zq-finding\n",
                     rework + "<!-- fnl-review-blocking 2 -->\n### Blocking findings\n- B1: zq-finding\n- B1: y\n",
                     BODY + "<!-- fnl-review-blocking 1 -->\n",
                     BODY + "### Blocking findings\n- B1: zq-finding\n"):
            with self.subTest(body=body):
                self.assertNotIn("zq-finding", self.refused(body))
        self.assertEqual(self.calls(), [])
        self.body.write_text(rework + "<!-- fnl-review-blocking 2 -->\n### Blocking findings\n- B1: zq-finding\n- B2: y\n")
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))

    def test_rulings_must_be_exactly_the_open_ids(self):
        old = "f" * 40
        self.earlier(f"<!-- fnl-review kind=code head={old} verdict=REWORK -->\nReviewer: codex\n"
                     "<!-- fnl-review-blocking 2 -->\n### Blocking findings\n- B1: a\n- B2: b\n")
        self.earlier(f"<!-- fnl-review kind=code head={old} verdict=REWORK -->\nReviewer: codex\n"
                     "<!-- fnl-review-blocking 1 -->\n### Blocking findings\n- B1: a\n", who="stranger", cid=901)

        def body(*ids, verdict="fixed"):
            return BODY + "### Earlier findings\n" + "".join(f"- {i}: {verdict}; High; blocking; seen\n" for i in ids)
        self.assertEqual(self.refused(body("901#B1", "900#B3", "901#B2")),
                         "refused: the rulings under `### Earlier findings` are not exactly the open earlier ids"
                         "; missing: 900#B1, 900#B2; extra: 900#B3, 901#B1, 901#B2\n")
        self.assertIn("missing: 900#B2", self.refused(body("900#B1")))
        self.assertIn("extra: 900#B3", self.refused(body("900#B1", "900#B2", "900#B3")))
        for wrong in (body("900#B1"), body("900#B1", "900#B1", "900#B2"), body("900#B1", "900#B2", "900#B3"),
                      body("900#B1", "901#B1"), body("900#B1", "900#B2", "901#B1"), BODY,
                      body("900#B1", "900#B2").replace("blocking; seen", "later; seen"),
                      body("900#B1", "900#B2", verdict="does not hold")):
            with self.subTest(body=wrong):
                self.refused(wrong)
        self.body.write_text(body("900#B1", "900#B2"))
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))
        self.assertTrue(all(c[0] != "api" or c[1] == "user"
                            or c[1].endswith(("/sample-writer/permission", "/stranger/permission"))
                            for c in self.calls()))

    def test_the_open_ids_are_the_merge_checks_and_unknown_ties_refuse(self):
        # Owner decision, 11/12/2026: a REWORK the merge check's tie refuses opens no id a reviewer must rule on.
        old = "f" * 40
        self.earlier(f"<!-- fnl-review kind=code head={old} verdict=REWORK -->\nReviewer: claude\n"
                     "<!-- fnl-review-blocking 1 -->\n### Blocking findings\n- B1: a\n")
        ruled = BODY + "### Earlier findings\n- 900#B1: fixed; High; blocking; seen\n"
        self.eligibility.return_value = lambda report, kind, head: report["cid"] != 900
        self.assertIn("not exactly the open earlier ids", self.refused(ruled))
        self.assertEqual(self.eligibility.call_args[0][1:], (None, HEAD))  # the view's base, absent here
        # Without the tie, an earlier REWORK of the kind could open other ids than the merge check's: refused.
        self.eligibility.return_value = None
        for body in (BODY, ruled):
            with self.subTest(body=body):
                self.assertIn("cannot be read", self.refused(body))
        security = MARKER.replace("kind=code", "kind=security")
        self.body.write_text(security + "\nNo findings.\n")  # no earlier REWORK of this kind: nothing to tell apart
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))

    def test_a_recorded_same_family_fallback_rework_opens_ids_an_approve_must_rule_on(self):
        # Code review B1 of PR 552 round 6: the history walk is one mode-independent filter (owner decision,
        # 11/12/2026), so a fallback REWORK its own accepted dispatch recorded opens its ids here as it does in
        # `merge_check --independent --fallback-family`.
        import review_route
        old = "f" * 40
        line = "Reviewer: claude (same family as the author; no other family reachable)"
        self.earlier(f"<!-- fnl-review kind=code head={old} verdict=REWORK -->\n{line}\n"
                     "<!-- fnl-review-blocking 1 -->\n### Blocking findings\n- B1: a\n")
        ledger = "\n".join(json.dumps(row) for row in (
            {"event": "start", "ts": "2026-12-01T00:00:00+00:00", "id": "r1", "kind": "review", "agent": "claude",
             "model": "claude-opus-5-5"},
            {"event": "finish", "ts": "2026-12-01T00:30:00+00:00", "id": "r1", "outcome": "accepted",
             "reviewed_head": old, "review_posted": True, "review_comments": [900],
             "actual_model": "claude-opus-5-5"}))
        self.eligibility.return_value = None
        self.eligibility.side_effect = lambda checkout, base, head: review_route.history_eligibility(
            checkout, ledger, base, head)
        self.assertIn("not exactly the open earlier ids", self.refused(BODY))
        self.body.write_text(BODY + "### Earlier findings\n- 900#B1: fixed; High; blocking; seen\n")
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))

    def test_an_unreconciled_legacy_report_refuses_every_report(self):
        self.earlier(f"<!-- fnl-review kind=code head={HEAD} verdict=REWORK -->\nold free-form report\n")
        self.assertIn("reconcile", self.refused(BODY))
        ruled = BODY + "### Earlier findings\n- 900#B1: does not hold; Low; deferrable; same head\n"
        # Security review B2 of PR 530: a writer's enumeration is not the owner's; only the admin role reconciles.
        self.earlier("<!-- fnl-review-reconcile source=900 blocking=1 -->\n- B1: the old finding\n", cid=902)
        self.assertIn("reconcile", self.refused(ruled))
        (self.base / "admins").write_text("sample-admin")
        self.earlier("<!-- fnl-review-reconcile source=900 blocking=1 -->\n- B1: the old finding\n",
                     who="sample-admin", cid=903)
        self.body.write_text(ruled)
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))

    def test_an_approve_that_leaves_an_earlier_finding_blocking_is_refused(self):
        # Security review B1 of PR 530.
        self.earlier(f"<!-- fnl-review kind=code head={HEAD} verdict=REWORK -->\nReviewer: codex\n"
                     "<!-- fnl-review-blocking 1 -->\n### Blocking findings\n- B1: a finding\n")
        for verdict in ("not fixed", "partly fixed"):
            with self.subTest(verdict=verdict):
                error = self.refused(BODY + f"### Earlier findings\n- 900#B1: {verdict}; High; blocking; seen\n")
                self.assertIn("leaves an earlier finding", error)

    def test_an_exception_marker_posts_only_under_a_counted_owner_exception(self):
        # docs/specs/review-scope.md D1 rule 4: `exception=<id>` names a comment by the host CLI's login.
        body = MARKER + "\nReviewer: codex model=gpt-6.2-sol exception=950\n"
        grant = f"<!-- fnl-exception kind=code head={HEAD} reviewer=codex -->"
        self.earlier(grant, who="sample-owner", cid=950)
        for login, reason in ((None, "no owner exception"), ("sample-other", "no owner exception")):
            with self.subTest(login=login):
                if login:
                    (self.base / "login").write_text(login)
                self.assertIn(reason, self.refused(body))
        (self.base / "login").write_text("sample-owner")
        for wrong in (body.replace("codex model", "claude model"), body.replace("950", "951"),
                      body.replace("exception=950", "exception=950 exception=950"),
                      MARKER.replace("kind=code", "kind=security") + "\nReviewer: codex exception=950\n"):
            with self.subTest(body=wrong.splitlines()[1]):
                self.refused(wrong)
        # docs/specs/hosted-exceptions.md rule 6: a failed read, then an owner file that names another account.
        self.refused(body)
        pull = {"comments": json.loads((self.base / "comments.json").read_text()), "headRefOid": HEAD, "state": "OPEN"}
        for owner_file in ("1002\n", "1999\n"):  # the fixture gives every other account the ID 1999
            (self.base / "graph").write_text(json.dumps(owner_answer(pull, owner_file)))
            if owner_file == "1002\n":
                self.refused(body)
        self.body.write_text(body)
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))
        self.assertIn(["api", "user", "--jq", ".login"], self.calls())

    def test_same_login_relay_and_missing_edit_evidence_do_not_verify(self):
        for body, edited in ((MARKER + "\nRelayed by coordinator; reviewer: codex; approval: record\n", False), (BODY, None)):
            comment = dict(body=body, author=dict(login="sample-reviewer"), includesCreatedEdit=edited)
            self.assertFalse(post.posting_verified([comment], "sample-reviewer", MARKER))

    def test_untrusted_path_does_not_select_executable(self):
        # Exercise the actual selector, outside setUp's fake-gh seam.
        with mock.patch.dict(os.environ, {"PATH": ".:" + str(self.bin)}), \
             mock.patch.object(Path, "resolve", side_effect=FileNotFoundError):
            with self.assertRaises(post.CannotPost) as raised:
                self.real_trusted_gh()
            self.assertEqual(raised.exception.reason, "no-cli")
        self.assertEqual(self.calls(), [])

    def test_edited_comment_does_not_verify_posting(self):
        comment = dict(body=BODY, author=dict(login="sample-reviewer"), includesCreatedEdit=True)
        self.assertFalse(post.posting_verified([comment], "sample-reviewer", MARKER))

    # One pass, several kinds (docs/specs/review-scope.md I6).
    def several(self, *kinds, head=HEAD, between="No findings.\n"):
        return "".join(MARKER.replace("kind=code", "kind=" + kind).replace(HEAD, head) + "\n" + between
                       for kind in kinds)

    def test_one_report_posts_one_comment_per_kind_each_with_its_marker(self):
        self.body.write_text(self.several("code", "security", "docs", between="Reviewer: codex\nNo findings.\n\n\n"))
        post.post(31, self.body, self.checkout)
        comments = json.loads((self.base / "comments.json").read_text())
        self.assertEqual([c["body"].split("\n", 1)[0] for c in comments],
                         [MARKER.replace("kind=code", "kind=" + kind) for kind in ("code", "security", "docs")])
        # Each comment keeps its own text with one trailing newline; the last keeps the report's end byte for byte.
        self.assertEqual(comments[0]["body"], MARKER + "\nReviewer: codex\nNo findings.\n")
        self.assertTrue(comments[2]["body"].endswith("No findings.\n\n\n"))
        self.assertEqual([call[:2] for call in self.calls()],
                         [["pr", "view"], ["api", "user"]] + [["pr", "comment"], ["pr", "view"]] * 3)
        self.assertFalse(self.body.parent.exists())

    def test_a_single_kind_report_posts_byte_for_byte(self):
        self.assertEqual(post.split_report(BODY + "\n\n"), [BODY + "\n\n"])

    def test_code_part_is_checked_before_posting(self):
        for kind, field in (("docs", "1/2"), ("code", "0/2"), ("security", "3/2"),
                            ("security", "1/2 part=2/2")):
            with self.subTest(kind=kind, field=field):
                self.body.write_text(self.several(kind, between=f"Reviewer: codex part={field}\n"))
                with self.assertRaisesRegex(ValueError, "part="):
                    post.post(31, self.body, self.checkout)
        self.assertEqual(self.calls(), [])
        body = self.several("code", between="Reviewer: codex part=1/2\n")
        self.body.write_text(body)
        post.post(31, self.body, self.checkout)
        self.assertEqual(json.loads((self.base / "comments.json").read_text())[0]["body"], body)

    def test_a_several_kind_report_is_refused_before_gh_when_malformed(self):
        for body in (self.several("code", "code"), self.several("code", "ui"),
                     self.several("code") + self.several("security", head="f" * 40)):
            with self.subTest(body=body):
                self.body.write_text(body)
                with self.assertRaises(ValueError):
                    post.post(31, self.body, self.checkout)
        self.assertEqual(self.calls(), [])

    def test_a_several_kind_relay_is_refused(self):
        self.body.write_text(self.several("code", "security", between="Relayed by claude\nNo findings.\n"))
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        self.assertEqual(self.calls(), [])

    def test_every_section_is_checked_before_the_first_post(self):
        rework = MARKER.replace("kind=code", "kind=security").replace("APPROVE", "REWORK") + "\nNo count line.\n"
        self.body.write_text(self.several("code") + rework)
        code, _, error = self.main(["31", "--body-file", str(self.body)])
        self.assertEqual(code, 2)
        self.assertIn("refused", error)
        self.assertFalse((self.base / "comments.json").exists())

    def flaky(self, fail):
        """Patch gh_call so `fail(args, calls, real)` may raise for a call; returns the patch."""
        calls, real = [], post.gh_call

        def call(executable, args, body=None, not_found=None):
            calls.append(args[:2])
            return fail(args, calls, lambda: real(executable, args, body, not_found))
        return mock.patch.object(post, "gh_call", side_effect=call)

    def posted_kinds(self):
        path = self.base / "comments.json"
        return [c["body"].split(" ", 3)[2] for c in json.loads(path.read_text())] if path.exists() else []

    def test_a_failure_before_a_write_reports_it_and_a_rerun_posts_only_the_rest(self):
        # Code review B2 of PR 552: a rerun never posts a verified section twice.
        self.body.write_text(self.several("code", "security"))

        def fail(args, calls, run):
            if args[:2] == ["pr", "comment"] and calls.count(["pr", "comment"]) == 2:
                raise post.CannotPost("no-network")
            return run()
        with self.flaky(fail):
            code, output, _ = self.main(["31", "--body-file", str(self.body)])
        self.assertEqual((code, output), (1, "posted code (comment 1000); not posted security; rerun the same "
                                             "command: comments already posted are skipped\n"
                                             "cannot-post: no-network\n"))
        self.assertTrue(self.body.exists())
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted; comment already there\n"))
        self.assertEqual(self.posted_kinds(), ["kind=code", "kind=security"])
        self.assertFalse(self.body.parent.exists())

    def test_a_write_github_accepted_is_reconciled_by_one_read(self):
        self.body.write_text(self.several("code", "security"))

        def fail(args, calls, run):
            answer = run()
            if args[:2] == ["pr", "comment"] and calls.count(["pr", "comment"]) == 2:
                raise post.CannotPost("no-network")  # the write landed; its answer was lost
            return answer
        with self.flaky(fail):
            self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))
        self.assertEqual(self.posted_kinds(), ["kind=code", "kind=security"])

    def test_a_write_github_accepted_but_not_verified_is_found_on_rerun(self):
        self.body.write_text(self.several("code", "security"))

        def fail(args, calls, run):
            answer = run()
            if calls.count(["pr", "comment"]) == 2:
                raise post.CannotPost("no-network")  # the write landed; its answer and the next read were lost
            return answer
        with self.flaky(fail):
            code, output, _ = self.main(["31", "--body-file", str(self.body)])
        self.assertEqual((code, output), (1, "posted code (comment 1000); security sent but not verified; rerun "
                                             "the same command: comments already posted are skipped\n"
                                             "cannot-post: no-network\n"))
        before = len(self.calls())
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "comments already there\n"))
        self.assertNotIn(["pr", "comment"], [call[:2] for call in self.calls()[before:]])
        self.assertEqual(self.posted_kinds(), ["kind=code", "kind=security"])

    def test_a_later_section_is_checked_again_against_the_refreshed_history(self):
        # A security REWORK that appears while the code comment posts leaves the security APPROVE without rulings.
        self.body.write_text(self.several("code", "security"))
        rework = (MARKER.replace("kind=code", "kind=security").replace("APPROVE", "REWORK") + "\nReviewer: codex\n"
                  "<!-- fnl-review-blocking 1 -->\n### Blocking findings\n- B1: a finding\n")

        def fail(args, calls, run):
            answer = run()
            if args[:2] == ["pr", "comment"]:
                self.earlier(rework, cid=901)
            return answer
        with self.flaky(fail):
            code, output, error = self.main(["31", "--body-file", str(self.body)])
        self.assertEqual(code, 2)
        self.assertEqual(output, "posted code (comment 1000); not posted security; rerun the same command: "
                                 "comments already posted are skipped\n")
        self.assertIn("refused", error)
        self.assertEqual(self.posted_kinds(), ["kind=code", "kind=security"])  # the second is the earlier REWORK
        self.assertEqual(len([c for c in self.calls() if c[:2] == ["pr", "comment"]]), 1)

    def test_a_later_section_another_attempt_posted_meanwhile_is_not_sent_again(self):
        # Code review B2 / security review B2 of PR 552 round 2: each section is reconciled with the latest read.
        self.body.write_text(self.several("code", "security"))
        security = post.split_report(self.body.read_text())[1]

        def fail(args, calls, run):
            answer = run()
            if args[:2] == ["pr", "comment"] and calls.count(["pr", "comment"]) == 1:
                path = self.base / "comments.json"
                comments = json.loads(path.read_text())
                comments.append(dict(body=security, author=dict(login="sample-reviewer"), includesCreatedEdit=False,
                                     url="https://github.com/sample-owner/sample-repository/pull/31#issuecomment-77"))
                path.write_text(json.dumps(comments))
            return answer
        with self.flaky(fail):
            self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted; comment already there\n"))
        self.assertEqual(len([c for c in self.calls() if c[:2] == ["pr", "comment"]]), 1)

    def test_a_matching_body_from_another_account_never_stands_in_for_a_post(self):
        # Security review B1 of PR 552: provenance is the posting login and a comment id.
        self.earlier(BODY, who="sample-writer", cid=901)
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))
        self.assertEqual(len([c for c in self.calls() if c[:2] == ["pr", "comment"]]), 1)
        # Without the host CLI's login nothing is posted and the draft stays.
        (self.base / "login").unlink()
        self.body = post.create_run_folder()
        self.body.write_text(BODY)
        before = len([c for c in self.calls() if c[:2] == ["pr", "comment"]])
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (1, "cannot-post: no-auth\n"))
        self.assertEqual(len([c for c in self.calls() if c[:2] == ["pr", "comment"]]), before)
        self.assertTrue(self.body.exists())

    def test_a_second_run_of_the_same_draft_is_refused_while_one_holds_it(self):
        import fcntl
        fd = os.open(self.body, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.assertRaises(post.Refused):
                post.post(31, self.body, self.checkout)
        finally:
            os.close(fd)
        self.assertEqual(self.calls(), [])

    def test_two_runs_of_one_report_through_separate_staging_never_both_post(self):
        # Code review B2 of PR 552 round 4: two `--body-brief` (or `--body-stdin`) runs of the same report each stage
        # their own private draft, so the draft lock cannot pair them; one lock per target and report identity does.
        report = self.several("code", "docs", between="Reviewer: codex\nNo findings.\n")
        brief = self.checkout / ".finolabs/briefs"
        brief.mkdir(parents=True)
        (brief / "report.md").write_text(report)
        (brief / "report.md").chmod(0o600)
        second = []

        def interleave(args, calls, run):
            # The first run has just read the comments; the second enters through its own staging copy before the
            # first writes. Without the shared lock both would post every section.
            answer = run()
            if args[:2] == ["pr", "view"] and not second:
                second.append(None)
                second[0] = self.stdin_main(["31", "--body-stdin"], report.encode())
            return answer
        with self.flaky(interleave):
            code, output, _ = self.main(["31", "--body-brief", "report.md"])
        self.assertEqual((code, output), (0, "posted\n"))
        self.assertEqual(second[0][0], 2)
        self.assertIn("another run is posting this report", second[0][2])
        self.assertEqual(self.posted_kinds(), ["kind=code", "kind=docs"])
        # A later run of the same report finds both comments and posts nothing more.
        self.assertEqual(self.stdin_main(["31", "--body-stdin"], report.encode())[:2], (0, "comments already there\n"))
        self.assertEqual(self.posted_kinds(), ["kind=code", "kind=docs"])

    def test_an_owner_exception_never_rides_in_a_batch(self):
        # Code review B3 of PR 552: refused before any gh call, with or without a dispatch id.
        self.body.write_text(self.several("code") + self.several("security", between="Reviewer: codex exception=950\n"))
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        self.assertEqual(self.calls(), [])

    def test_an_exception_dispatch_posts_one_marker_naming_its_exception(self):
        body = MARKER + "\nReviewer: codex model=gpt-6.2-sol exception=950\n"
        for start, text in (({"review_kinds": ["code"], "exception": 950}, MARKER + "\nReviewer: codex\n"),
                            ({"review_kinds": ["code"], "exception": 950}, body.replace("950", "951")),
                            ({"review_kinds": ["code"]}, body)):
            with self.subTest(start=start, text=text.splitlines()[1]):
                self.ledger(start)
                self.body.write_text(text)
                with self.assertRaises(post.Refused):
                    post.post(31, self.body, self.checkout, dispatch="d20261211-010203-abcd")
        self.assertEqual(self.calls(), [])

    def ledger(self, start):
        dr.write_data("ledger.jsonl", (json.dumps({"event": "start", "id": "d20261211-010203-abcd", "kind": "review",
                                                   **start}) + "\n").encode())

    def test_a_marker_posts_only_for_a_kind_its_dispatch_was_routed_for(self):
        self.body.write_text(self.several("code", "security"))
        for start, refused in (({"review_kinds": ["code"]}, True),
                               ({"pick_query": {"review_kind": "code"}}, True),
                               ({"review_kinds": ["code", "security"]}, False),
                               ({"pick_query": {"review_kind": "both"}}, False),
                               ({}, False)):  # a dispatch from before routed kinds were recorded
            with self.subTest(start=start):
                self.ledger(start)
                (self.base / "comments.json").unlink(missing_ok=True)
                body = post.create_run_folder()
                body.write_text(self.several("code", "security"))
                if refused:
                    with self.assertRaises(post.Refused):
                        post.post(31, body, self.checkout, dispatch="d20261211-010203-abcd")
                    self.assertFalse((self.base / "comments.json").exists())
                else:
                    post.post(31, body, self.checkout, dispatch="d20261211-010203-abcd")
        # The literal kind decides (code review B1 of PR 552): a dispatch routed for code posts no docs marker, and a
        # present but malformed kind list refuses every marker.
        for start in ({"review_kinds": ["code"]}, {"review_kinds": None}, {"review_kinds": []}):
            with self.subTest(start=start):
                self.ledger(start)
                body = post.create_run_folder()
                body.write_text(self.several("docs"))
                with self.assertRaises(post.Refused):
                    post.post(31, body, self.checkout, dispatch="d20261211-010203-abcd")
        # An unknown dispatch, or one that is not a review, is refused input.
        for dispatch in ("d20261211-010203-ffff",):
            with self.assertRaises(ValueError):
                post.post(31, self.body, self.checkout, dispatch=dispatch)

    def test_a_marker_names_a_model_its_dispatch_could_have_run(self):
        codex = {"agent": "codex", "model": "gpt-6.2-sol", "review_kinds": ["code"]}
        agy = {"agent": "antigravity", "model": "gemini-4-neon", "review_kinds": ["code"]}
        body = MARKER + "\nReviewer: codex{}\nNo findings.\n"
        for start, fields, refused in (
                (codex, " model=gpt-6", True), (codex, " model=gpt-6.2-sol model=gpt-6", True),
                (codex, " model=gpt-6.2-sol", False), (codex, " model=GPT-6.2-Sol", False), (codex, "", False),
                # The gate judges these by what really ran, which this script cannot know: the host can report
                # another catalog model of the family than the dispatch asked for.
                (codex, " model=gpt-6.3-astra", False), (codex, " model=GPT-6.3-Astra", False),
                (codex, " model=claude-opus-5-6", True),
                # Antigravity runs models of two families, so a run asked for one may truthfully name the other.
                (agy, " model=claude-opus-5-5", False), (agy, " model=gpt-6.2-sol", True),
                ({**codex, "agent": "subagent", "coordinator": "codex"}, " model=gpt-6", False),
                ({**codex, "gateway": True}, " model=gpt-6", False),
                ({**codex, "model": "app"}, " model=gpt-6.2-sol", False)):
            with self.subTest(start=start, fields=fields):
                self.ledger(start)
                (self.base / "comments.json").unlink(missing_ok=True)
                draft = post.create_run_folder()
                draft.write_text(body.format(fields))
                if refused:
                    before = self.calls()
                    with self.assertRaisesRegex(post.Refused, "model=" + start["model"]):
                        post.post(31, draft, self.checkout, dispatch="d20261211-010203-abcd")
                    self.assertEqual(self.calls(), before)
                else:
                    self.assertEqual(post.post(31, draft, self.checkout, dispatch="d20261211-010203-abcd"), "posted")
        # An owner exception is judged by its own rule: the model check leaves it alone.
        self.assertIsNone(post.model_problem(codex, "Reviewer: codex model=gpt-6 exception=950"))

    def test_the_dispatch_option_names_a_well_formed_id(self):
        with mock.patch.dict(os.environ, {"FNL_RUN_ROLE": ""}):
            for value in ("x", "d2026-01-01"):
                with self.subTest(value=value):
                    self.assertEqual(self.main(["31", "--body-file", str(self.body), "--dispatch", value])[0], 2)
            self.ledger({"review_kinds": ["security"]})
            code, _, error = self.main(["31", "--body-file", str(self.body), "--dispatch", "d20261211-010203-abcd"])
        self.assertEqual(code, 2)
        self.assertIn("not routed for code", error)
        self.assertEqual(self.calls(), [])

    def test_successful_post_removes_private_draft(self):
        post.post(31, self.body, self.checkout)
        self.assertFalse(self.body.parent.exists())

    def test_relay_options_are_gone(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for option in ("--relay-reviewer", "--relayed-by", "--relay-authority"):
                with self.subTest(option=option):
                    self.assertEqual(self.main(["31", "--body-file", str(self.body), option, "codex"])[0], 2)
        self.assertEqual(self.calls(), [])

    def test_a_relayed_body_is_refused_for_every_kind_and_leaves_no_receipt(self):
        import fnl_metrics as fm
        fm.write_consent(30)
        for kind in ("code", "security", "docs", "ui"):
            for second in ("Relayed by claude; reviewer: codex", "Reviewer: codex (relayed)", "Reviewer: codex, relay"):
                with self.subTest(kind=kind, second=second):
                    self.body.write_text(MARKER.replace("kind=code", "kind=" + kind) + "\n" + second + "\nNo findings.\n")
                    code, _, error = self.main(["31", "--body-file", str(self.body)])
                    self.assertEqual(code, 2)
                    self.assertIn("refused: the second line says the review is relayed", error)
        self.assertEqual(self.calls(), [])
        self.assertEqual(list(fm.state_dir().rglob("*.relay")), [])
        self.body.write_text(MARKER + "\nReviewer: codex model=x\nA relayed message is fine here.\n")
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[:2], (0, "posted\n"))

    def test_symlinked_config_is_refused_before_gh(self):
        config = self.checkout / ".git/config"
        target = self.base / "external-config"
        config.rename(target)
        config.symlink_to(target)
        self.assertEqual(self.main(["31", "--body-file", str(self.body)])[0], 2)
        self.assertEqual(self.calls(), [])

    def test_gh_redirect_environment_is_not_inherited(self):
        hostile = {"GH_HTTP_UNIX_SOCKET": "/tmp/hostile.sock", "HTTPS_PROXY": "https://hostile.invalid",
                   "GH_ENTERPRISE_TOKEN": "synthetic", "GH_CONFIG_DIR": "/tmp/hostile",
                   "GH_HOST": "hostile.invalid", "GH_REPO": "hostile/repo", "HTTP_PROXY": "https://hostile.invalid",
                   "ALL_PROXY": "https://hostile.invalid", "https_proxy": "https://hostile.invalid",
                   "LD_PRELOAD": "/tmp/hostile", "DYLD_INSERT_LIBRARIES": "/tmp/hostile"}
        with mock.patch.dict(os.environ, hostile), mock.patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "{}", "")
            post.gh_call(str(self.fake), ["pr", "view", "31"])
        kwargs = run.call_args.kwargs
        self.assertFalse(set(hostile) & set(kwargs.get("env", os.environ)))
        self.assertEqual(kwargs["env"]["GH_PROMPT_DISABLED"], "1")
        self.assertEqual(kwargs["env"]["GH_TOKEN"], "synthetic-gh-token")
        self.assertEqual(kwargs["env"]["GITHUB_TOKEN"], "synthetic-github-token")
        self.assertEqual(kwargs["env"]["HOME"], str(self.home))
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)

    def test_only_the_codex_sandbox_loopback_proxy_reaches_gh(self):
        # Codex's sandbox reaches the network only through its own loopback proxy; direct DNS fails there.
        def env_for(extra):
            # Start from a caller with neither variable, so a real Codex sandbox running this test cannot leak in.
            base = {key: value for key, value in os.environ.items()
                    if key not in ("CODEX_NETWORK_PROXY_ACTIVE", "HTTPS_PROXY", "SANDBOX_RUNTIME",
                                   "FNL_SHARED_SANDBOX_RUN", "SSL_CERT_FILE")}
            with mock.patch.dict(os.environ, {**base, **extra}, clear=True), \
                    mock.patch.object(subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, "{}", "")
                post.gh_call(str(self.fake), ["pr", "view", "31"])
            return run.call_args.kwargs["env"]
        sandbox = {"CODEX_NETWORK_PROXY_ACTIVE": "1"}
        for value in ("http://127.0.0.1:51234", "http://[::1]:51234", "http://localhost:51234/"):
            with self.subTest(value=value):
                env = env_for({**sandbox, "HTTPS_PROXY": value, "HTTP_PROXY": value, "ALL_PROXY": value})
                self.assertEqual(env.get("HTTPS_PROXY"), value)
                self.assertFalse({"HTTP_PROXY", "ALL_PROXY", "CODEX_NETWORK_PROXY_ACTIVE"} & set(env))
        for extra in ({"HTTPS_PROXY": "http://127.0.0.1:51234"},
                      {**sandbox, "HTTPS_PROXY": "http://proxy.invalid:51234"},
                      {**sandbox, "HTTPS_PROXY": "http://10.0.0.1:51234"},
                      {**sandbox, "HTTPS_PROXY": "http://user:pass@127.0.0.1:51234"},
                      {**sandbox, "HTTPS_PROXY": "socks5://127.0.0.1:51234"},
                      {**sandbox, "HTTPS_PROXY": "http://127.0.0.1"},
                      {**sandbox, "HTTPS_PROXY": "http://127.0.0.1:51234/path"},
                      {**sandbox, "HTTPS_PROXY": "http://127.0.0.1:51234?x=1"},
                      {**sandbox, "HTTPS_PROXY": " http://127.0.0.1:51234"},
                      {**sandbox, "HTTPS_PROXY": "http://127.0.0.1:51\t234"},
                      {"CODEX_NETWORK_PROXY_ACTIVE": "", "HTTPS_PROXY": "http://127.0.0.1:51234"}):
            with self.subTest(extra=extra):
                self.assertNotIn("HTTPS_PROXY", env_for(extra))

    def test_the_shared_sandboxs_proxy_and_system_roots_reach_gh(self):
        roots = Path(self.home) / "cert.pem"
        roots.write_text("roots")
        shared = {"SANDBOX_RUNTIME": "1", "FNL_SHARED_SANDBOX_RUN": "-", "SSL_CERT_FILE": "/tmp/other.pem"}
        proxy = "http://cmd%2Dabc=:synthetic@localhost:51234"

        def env_for(extra):
            with mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": os.environ["PATH"], **extra}, clear=True), \
                    mock.patch.object(post, "SYSTEM_ROOTS", str(roots)):
                return post.gh_environment()
        env = env_for({**shared, "HTTPS_PROXY": proxy, "ALL_PROXY": proxy})
        self.assertEqual((env["HTTPS_PROXY"], env["SSL_CERT_FILE"]), (proxy, str(roots)))
        self.assertNotIn("ALL_PROXY", env)
        for extra in ({"SANDBOX_RUNTIME": "1", "HTTPS_PROXY": proxy}, {"FNL_SHARED_SANDBOX_RUN": "-", "HTTPS_PROXY": proxy},
                      {"CODEX_NETWORK_PROXY_ACTIVE": "1", "HTTPS_PROXY": proxy},
                      {**shared, "HTTPS_PROXY": "http://user:pass" + "@proxy.invalid:51234"},
                      {**shared, "HTTPS_PROXY": "http://user:pass@localhost" + "@proxy.invalid:51234"},
                      {**shared, "HTTPS_PROXY": "socks5h://localhost:51234"},
                      {**shared, "HTTPS_PROXY": proxy + "/path"}, {**shared, "HTTPS_PROXY": proxy + "\n"}):
            with self.subTest(extra=extra):
                self.assertFalse({"HTTPS_PROXY", "SSL_CERT_FILE"} & set(env_for(extra)))

    def test_yes_requires_both_marker_and_expected_identity(self):
        own = dict(body=BODY, author=dict(login="sample-reviewer"), includesCreatedEdit=False)
        relay = dict(body=BODY, author=dict(login="sample-coordinator"))
        self.assertTrue(post.posting_verified([own], "sample-reviewer", MARKER))
        for comments, expected, marker in (([relay], "sample-reviewer", MARKER), ([own], "other", MARKER),
                    ([dict(body="No marker", author=dict(login="sample-reviewer"))], "sample-reviewer", MARKER),
                    ([own], "sample-reviewer", MARKER.replace(HEAD, "f" * 40)),
                    ([own], "", MARKER), ([own], "sample-reviewer", "invalid"),
                    (None, "sample-reviewer", MARKER), ([{}, None], "sample-reviewer", MARKER)):
            with self.subTest(comments=comments):
                self.assertFalse(post.posting_verified(comments, expected, marker))


class TrustedGhSelectionTest(unittest.TestCase):
    def check(self, folder, *, mode=0o755, gid=80, uid=None, repository=False, target=None):
        candidate = Path(folder) / "gh"
        resolved = target or candidate
        def resolve(path, **kwargs):
            if path != candidate:
                raise FileNotFoundError
            return resolved
        info = SimpleNamespace(st_uid=os.getuid() if uid is None else uid,
                               st_gid=gid, st_mode=0o100000 | mode)
        with mock.patch.object(Path, "resolve", resolve), \
             mock.patch.object(Path, "stat", return_value=info), \
             mock.patch.object(Path, "exists", return_value=repository), \
             mock.patch.object(os, "access", return_value=True):
            return post.trusted_gh()

    def test_other_fixed_locations_stay_strict(self):
        for folder in ("/usr" + "/local/bin", "/usr" + "/bin"):
            with self.subTest(folder=folder):
                self.assertEqual(self.check(folder), str(Path(folder) / "gh"))
                for kwargs in ({"mode": 0o775}, {"mode": 0o757},
                               {"uid": os.getuid() + 1000}, {"repository": True}):
                    with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                        self.check(folder, **kwargs)

    def test_fixed_locations_cannot_resolve_to_temporary_or_other_prefix(self):
        for target in (Path("/tmp" + "/gh"), Path("/opt" + "/other/bin/gh")):
            with self.subTest(target=target), self.assertRaises(post.CannotPost):
                self.check("/usr" + "/local/bin", target=target)


class HomebrewGhTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.prefix = self.base / "homebrew"
        self.target = self.prefix / "Cellar" / "gh" / "1.0" / "bin" / "gh"
        self.target.parent.mkdir(parents=True)
        self.target.touch(mode=0o755)
        self.candidate = self.prefix / "bin" / "gh"
        self.candidate.parent.mkdir()
        self.candidate.symlink_to(self.target)
        (self.prefix / ".git").mkdir()
        self.overrides = {}

    def stat_path(self, path):
        info = path.stat()
        # Model Homebrew's admin-writable directories without chown or a
        # dependency on the test machine's groups; all writes stay in tmp.
        mode = info.st_mode | 0o020 if path.is_dir() else info.st_mode
        fields = dict(st_mode=mode, st_uid=os.getuid(), st_gid=80)
        fields.update(self.overrides.get(path, {}))
        return SimpleNamespace(**fields)

    def check(self):
        return post.homebrew_gh(self.candidate, self.prefix, os.getuid(), self.stat_path)

    def test_admin_writable_prefix_repository_and_cellar_symlink_allowed(self):
        self.assertEqual(self.check(), self.target)

    def test_nested_repository_refused_on_both_paths(self):
        for folder in (self.target.parent, self.candidate.parent):
            with self.subTest(folder=folder):
                marker = folder / ".git"
                marker.touch()
                with self.assertRaises(ValueError):
                    self.check()
                marker.unlink()

    def test_repository_above_prefix_refused(self):
        (self.base / ".git").mkdir()
        with self.assertRaises(ValueError):
            self.check()

    def test_world_write_other_group_and_other_owner_refused(self):
        for path in (self.prefix, self.candidate.parent, self.target.parent, self.target):
            for fields in ({"st_mode": path.stat().st_mode | 0o002},
                           {"st_mode": path.stat().st_mode | 0o020, "st_gid": 81},
                           {"st_uid": os.getuid() + 1000}):
                with self.subTest(path=path, fields=fields):
                    self.overrides[path] = fields
                    with self.assertRaises(ValueError):
                        self.check()
                    self.overrides.clear()

    def test_root_owned_components_allowed(self):
        self.overrides[self.prefix] = {"st_uid": 0}
        self.assertEqual(self.check(), self.target)

    def test_symlink_escaping_prefix_refused(self):
        outside = self.base / "outside"
        outside.touch(mode=0o755)
        self.candidate.unlink()
        self.candidate.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.check()

    def test_intermediate_symlink_leaving_then_reentering_prefix_refused(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "back").symlink_to(self.target.parent, target_is_directory=True)
        self.candidate.unlink()
        self.candidate.parent.rmdir()
        self.candidate.parent.symlink_to(outside / "back", target_is_directory=True)
        with self.assertRaises(ValueError):
            self.check()

    def test_symlinked_prefix_refused(self):
        alias = self.base / "alias"
        alias.symlink_to(self.prefix, target_is_directory=True)
        with self.assertRaises(ValueError):
            post.homebrew_gh(alias / "bin" / "gh", alias, os.getuid(), self.stat_path)

    def test_installed_homebrew_gh(self):
        prefix = Path("/opt" + "/homebrew")
        if not (prefix / "bin" / "gh").exists():
            self.skipTest("Homebrew gh is not installed")
        selected = Path(post.trusted_gh())
        self.assertTrue(selected.is_relative_to(prefix))
        self.assertTrue(selected.is_file())
        self.assertTrue(os.access(selected, os.X_OK))


if __name__ == "__main__":
    unittest.main()
