"""Tests for skills/review-gate/scripts/merge_check.py."""

import base64
import io
import re
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parent.parent / "skills/review-gate/scripts/merge_check.py"
spec = importlib.util.spec_from_file_location("merge_check", SCRIPT)
mc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mc)

HEAD = "a" * 40
OLD = "b" * 40
WRITERS = {"owner", "bot-reviewer"}


def marker(kind, verdict, head=HEAD):
    return f"<!-- fnl-review kind={kind} head={head} verdict={verdict} -->"


def comment(body, who="owner", at="2026-11-02T01:00:00Z", edited=False, cid=None):
    """A pull request comment; its URL carries a number derived from its content unless `cid` names one."""
    import hashlib
    cid = cid or int(hashlib.sha256(f"{body}|{who}|{at}".encode()).hexdigest()[:12], 16) + 1
    return {"author": {"login": who}, "body": body, "createdAt": at, "includesCreatedEdit": edited,
            "url": f"https://github.com/acme/demo/pull/7#issuecomment-{cid}"}


def review(state, who="owner", oid=HEAD, at="2026-11-02T02:00:00Z"):
    return {"author": {"login": who}, "state": state, "commit": {"oid": oid}, "submittedAt": at}


def pr(comments=None, reviews=None, author="owner", checks=None, merge_state="CLEAN", body=""):
    if comments is None:
        comments = reviewed("codex")
    return {
        "state": "OPEN", "headRefOid": HEAD, "author": {"login": author},
        "comments": comments, "reviews": reviews or [],
        "statusCheckRollup": checks if checks is not None else [{"name": "validate", "conclusion": "SUCCESS"}],
        "mergeStateStatus": merge_state, "body": body,
    }


def reviewed(code, security=None):
    """Code and security APPROVE markers whose second line names the reviewing family (routing-resolver.md 9)."""
    return [comment(marker("code", "APPROVE") + f"\nReviewer: {code} model=synthetic\nreport"),
            comment(marker("security", "APPROVE") + f"\nReviewer: {security or code} model=synthetic\nreport")]


class Posted(dict):
    """Stand-in for `review_route.posted_reviews`: every comment that names a family in `families` was recorded by a
    dispatch of its own of that family, with no recorded model. Real records are a plain dict."""
    def __init__(self, families):
        super().__init__()
        self.families = frozenset(families)

    def get(self, key, default=None):
        cid, family = key
        return (None, f"d-{family}-{cid}") if family in self.families else default

    def __eq__(self, other):
        return isinstance(other, Posted) and self.families == other.families


def fam(*authors, posted=()):
    """`independent_families`' answer: the verified author families, the families with a posting record and the
    posted reviews each counted marker is tied to."""
    return {"authors": tuple(authors), "posted": set(posted), "reviews": Posted(posted)}


def ev(lines, current=None, configured=None):
    """A `quota_probe.live_evidence` snapshot from status-line fixtures: each fresh reading line is a cached entry with
    a successful backoff record, a marker line a rate-limit marker, a "no plan limits" line a `no-limits` record.
    `configured`: {agent: labels} the config records; None takes the agents and labels the lines name."""
    from datetime import datetime, timezone, timedelta
    import quota_probe as qp
    current = current or datetime.now(timezone.utc)
    cache, backoffs, markers, unlimited = {}, {}, {}, []
    for line in lines:
        marked = qp.MARKED.fullmatch(line)
        if marked:
            markers[marked[1]] = marked[2]
            continue
        free = qp.UNLIMITED.fullmatch(line)
        if free:
            unlimited.append(free[1])
            continue
        match = qp.READING.fullmatch(line)
        if not match or "unverified" in line or "reset passed" in line:
            continue
        groups = []
        for part in re.sub(r"; weekly floor \d+%", "", match[4]).split("; "):
            pool = qp.POOL.fullmatch(part)
            if not pool:
                groups = None
                break
            groups.append({"name": pool[1], "window": pool[2], "remaining_fraction": float(pool[3]) / 100,
                           "reset_time": pool[4]})
        if groups:
            cache.setdefault(match[1], {})[match[2]] = {"measured": match[3], "groups": groups}
            backoffs.setdefault(match[1], {})[match[2]] = {"retry_after": match[3], "error": ""}
    for label in unlimited:
        backoffs.setdefault("claude", {})[label] = {"retry_after": current.isoformat(), "error": "no-limits"}
    if configured is None:
        configured = {agent: set(labels) for agent, labels in cache.items()}
    configs = {("agy" if agent == "antigravity" else agent): {"configs": dict.fromkeys(labels)}
               for agent, labels in configured.items()}
    return {"current": current, "configs": configs, "cache": cache, "backoffs": backoffs, "markers": markers,
            "config_changed": current - timedelta(hours=1)}


def out_from(lines, current=None, configured=None, text=None, kinds=("code", "security"), authors=None):
    """`merge_check.out_families` over the live evidence `ev` builds from status-line fixtures."""
    return mc.out_families(ev(lines, current, configured), text=text, kinds=kinds)


def recorded(data):
    """Every comment of `data` recorded by its own dispatch of the family and model its second line names."""
    reviews = {}
    for item in data["comments"]:
        second = ((item.get("body") or "").split("\n") + [""])[1]
        family = mc.reviewer_family(second)
        model, _ = mc.marker_model(second)
        if family:
            reviews[(mc.comment_id(item), family)] = (model, f"d{mc.comment_id(item)}")
    return reviews


def run(data):
    return mc.evaluate(data, lambda who: who in WRITERS, adopted=False)


BASE = "d" * 40
FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if args[0] == 'pr':
    data = json.loads(@PR@)
    data['baseRefOid'] = os.environ.get('FAKE_BASE', 'd' * 40)
    print(json.dumps(data))
elif args[0] == 'api' and '/compare/' in args[1]:
    files = [{'filename': name, 'status': 'modified'} for name in os.environ['FAKE_FILES'].split(',')]
    print(json.dumps({'merge_base_commit': {'sha': 'c' * 40}, 'files': files}))
elif args[0] == 'api' and '/git/trees/' in args[1]:
    modes = os.environ.get('FAKE_MODES', '')
    override = dict(item.split('=', 1) for item in modes.split(',') if '=' in item)
    tree = [{'path': name, 'type': 'blob', 'mode': override.get(name, '100644')}
            for name in os.environ['FAKE_FILES'].split(',')]
    print(json.dumps({'tree': tree, 'truncated': modes == 'truncated'}))
elif args[0] == 'api' and '/contents/' in args[-1]:
    endpoint = args[-1]
    if len(args) > 2:  # the low-risk lane reads raw manifest content
        print(json.dumps({'name': 'demo', 'version': '1' if 'c' * 40 in endpoint else '2'}))
    else:
        entries = json.loads(@CONTENTS@)
        entry = entries.get(endpoint, {'error': 'gh: Not Found (HTTP 404)'})
        if isinstance(entry, dict) and 'error' in entry:
            sys.stderr.write(entry['error']); sys.exit(1)
        print(json.dumps(entry))
elif args[0] == 'api':
    who = args[1].split('/')[4]
    if who == 'owner':
        print('admin')
    elif who == 'broken':
        sys.stderr.write('HTTP 502: Bad Gateway'); sys.exit(1)
    else:
        sys.stderr.write('gh: Not Found (HTTP 404)'); sys.exit(1)
else:
    sys.exit(1)
"""


ADOPTED = "# Demo\n\n## Agent skills\n\nPull requests follow `review-gate`.\n"
ROUTED = "Summary\n<!-- fnl-router depth=NORMAL trigger=none -->\n"


def contents_file(content):
    raw = content if isinstance(content, bytes) else content.encode("utf-8")
    return {"type": "file", "size": len(raw), "encoding": "base64",
            "content": base64.encodebytes(raw).decode("ascii")}


def run_cli(data, *extra, files="CHANGELOG.md", base_files=None, base=None, head_files=None, cwd=None, modes=""):
    """Serve base/head contents through fake gh; run without creating any git repository.

    Strings/bytes become file responses, dictionaries model API responses or errors,
    and an absent key (or None) serves a clean 404.
    """
    contents = {}
    for ref, entries in ((BASE, base_files or {}), (HEAD, head_files or {})):
        for path, content in entries.items():
            if content is not None:
                contents[f"repos/acme/demo/contents/{path}?ref={ref}"] = (
                    contents_file(content) if isinstance(content, (str, bytes)) else content)
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(FAKE_GH.replace("#!/usr/bin/env python3", "#!" + sys.executable).replace("@PR@", json.dumps(json.dumps(data)))
                        .replace("@CONTENTS@", json.dumps(json.dumps(contents))))
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.defpath}", "FAKE_FILES": files,
               "FAKE_BASE": BASE if base is None else base, "GIT_CEILING_DIRECTORIES": tmp,
               "FAKE_MODES": modes}
        return subprocess.run([sys.executable, "-I", str(SCRIPT), "7", "--repo", "acme/demo", *extra],
                              capture_output=True, text=True, env=env, cwd=cwd or tmp)


class MergeCheckTest(unittest.TestCase):
    def assertBlocked(self, data, reason):
        ok, lines = run(data)
        self.assertFalse(ok, lines)
        self.assertTrue(any(line.startswith("BLOCK") and reason in line for line in lines), lines)

    def test_two_approvals_on_the_head_pass(self):
        ok, lines = run(pr())
        self.assertTrue(ok, lines)

    def test_a_verdict_for_an_older_head_is_stale(self):
        data = pr(comments=[comment(marker("code", "APPROVE", OLD)), comment(marker("security", "APPROVE"))])
        self.assertBlocked(data, "code review: no counted verdict")

    def test_a_later_rework_blocks(self):
        data = pr()
        data["comments"].append(comment(marker("security", "REWORK"), at="2026-11-02T03:00:00Z"))
        self.assertBlocked(data, "security review: latest verdict is REWORK")

    def test_a_newer_approve_replaces_a_rework(self):
        data = pr(comments=[comment(marker("code", "APPROVE")),
                            comment(marker("security", "REWORK"), at="2026-11-02T01:00:00Z"),
                            comment(marker("security", "APPROVE"), at="2026-11-02T04:00:00Z")])
        self.assertTrue(run(data)[0])

    def test_an_edited_verdict_does_not_count(self):
        data = pr(comments=[comment(marker("code", "APPROVE"), edited=True), comment(marker("security", "APPROVE"))])
        self.assertBlocked(data, "code review: no counted verdict")

    def test_a_marker_without_the_edit_flag_does_not_count(self):
        data = pr()
        del data["comments"][0]["includesCreatedEdit"]
        self.assertBlocked(data, "code review: no counted verdict")

    def test_a_quoted_marker_is_not_a_verdict(self):
        data = pr(comments=[comment("> " + marker("code", "APPROVE")),
                            comment("see\n" + marker("code", "APPROVE")),
                            comment(marker("security", "APPROVE"))])
        self.assertBlocked(data, "code review: no counted verdict")

    def test_a_marker_from_an_author_without_write_access_does_not_count(self):
        data = pr(comments=[comment(marker("code", "APPROVE"), who="stranger"),
                            comment(marker("security", "APPROVE"))])
        self.assertBlocked(data, "code review: no counted verdict")

    def test_an_outside_author_needs_an_owner_approval_on_the_head(self):
        self.assertBlocked(pr(author="stranger"), "no owner approved this head")
        self.assertTrue(run(pr(author="stranger", reviews=[review("APPROVED")]))[0])

    def test_an_owner_approval_of_an_older_commit_does_not_count(self):
        self.assertBlocked(pr(author="stranger", reviews=[review("APPROVED", oid=OLD)]),
                           "no owner approved this head")

    def test_a_comment_review_after_an_approval_keeps_the_approval(self):
        reviews = [review("APPROVED"), review("COMMENTED", at="2026-11-02T05:00:00Z")]
        self.assertTrue(run(pr(author="stranger", reviews=reviews))[0])

    def test_a_dismissed_approval_blocks(self):
        reviews = [review("APPROVED"), review("DISMISSED", at="2026-11-02T05:00:00Z")]
        self.assertBlocked(pr(author="stranger", reviews=reviews), "no owner approved this head")

    def test_changes_requested_by_another_owner_blocks(self):
        reviews = [review("APPROVED"), review("CHANGES_REQUESTED", who="bot-reviewer")]
        self.assertBlocked(pr(author="stranger", reviews=reviews), "no owner approved this head")

    def test_the_authors_own_approval_does_not_count(self):
        data = pr(author="stranger", reviews=[review("APPROVED", who="stranger")])
        self.assertBlocked(data, "no owner approved this head")

    def test_failing_or_pending_checks_block(self):
        self.assertBlocked(pr(checks=[{"name": "validate", "conclusion": "FAILURE"}]), "validate=FAILURE")
        self.assertBlocked(pr(checks=[{"name": "validate", "conclusion": "", "status": "IN_PROGRESS"}]),
                           "validate=IN_PROGRESS")

    def test_a_branch_behind_its_base_blocks(self):
        self.assertBlocked(pr(merge_state="BEHIND"), "merge state: BEHIND")

    def test_a_closed_pull_request_is_unknown(self):
        data = pr()
        data["state"] = "MERGED"
        with self.assertRaises(mc.Unknown):
            run(data)

    def test_on_a_tie_the_rework_wins(self):
        data = pr(comments=[comment(marker("code", "APPROVE")),
                            comment(marker("security", "APPROVE"), at="2026-11-02T01:00:00Z"),
                            comment(marker("security", "REWORK"), at="2026-11-02T01:00:00Z")])
        self.assertBlocked(data, "security review: latest verdict is REWORK")

    def test_a_failed_permission_lookup_is_unknown(self):
        def can_write(who):
            raise mc.Unknown("lookup failed")
        with self.assertRaises(mc.Unknown):
            mc.evaluate(pr(), can_write, adopted=False)

    def test_an_uncomputed_merge_state_is_unknown(self):
        for state in ("UNKNOWN", None):
            with self.assertRaises(mc.Unknown):
                run(pr(merge_state=state))

    def test_no_reported_checks_block(self):
        self.assertBlocked(pr(checks=[]), "checks: none reported")

    def test_a_status_context_counts_by_its_state(self):
        self.assertTrue(run(pr(checks=[{"context": "ci/legacy", "state": "SUCCESS"}]))[0])
        self.assertBlocked(pr(checks=[{"context": "ci/legacy", "state": "PENDING"}]), "ci/legacy=PENDING")

    def test_a_full_page_of_comments_is_unknown(self):
        data = pr()
        data["comments"] += [comment("note")] * mc.PAGE
        with self.assertRaises(mc.Unknown):
            run(data)

    def test_a_lane_verdict_counts_only_toward_a_docs_floor(self):
        """The low-risk lane folded into the docs kind (docs/specs/review-kinds.md 6)."""
        data = pr(comments=[comment(marker("code", "APPROVE")),
                            comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))])
        self.assertTrue(mc.evaluate(data, lambda who: who in WRITERS, adopted=False, required={"docs"})[0])
        # A lane_ok callback is read no more.
        ok, lines = mc.evaluate(data, lambda who: who in WRITERS, lambda: (True, []), adopted=False)
        self.assertFalse(ok)
        self.assertTrue(any("took the low-risk lane" in line for line in lines), lines)

    def test_only_a_catalog_pin_is_docs(self):
        # A catalog pin may change only an existing entry's source ref, to a vX.Y.Z tag, and its description.
        base = json.dumps({"name": "cat", "plugins": [
            {"name": "demo", "source": {"source": "github", "repo": "org/demo", "ref": "v0.1.2"},
             "description": "Old text."},
            {"name": "other", "source": {"source": "url", "url": "https://example.com/other.git"}}]})
        def pinned(**change):
            data = json.loads(base)
            entry = data["plugins"][0]
            for key, value in change.items():
                if key == "ref":
                    entry["source"]["ref"] = value
                elif key == "repo":
                    entry["source"]["repo"] = value
                elif key == "drop":
                    data["plugins"].pop()
                elif key == "name":
                    data["name"] = value
                else:
                    entry[key] = value
            return json.dumps(data)
        def check(head, path=".claude-plugin/marketplace.json"):
            texts = {"base": base, "head": head}
            return kinds_of([{"filename": path, "status": "modified"},
                                      {"filename": "README.md", "status": "modified"}],
                                     lambda name, side: texts[side])[0] == {"docs"}
        self.assertTrue(check(pinned(ref="v0.1.3")))
        self.assertTrue(check(pinned(ref="v0.1.3", description="New text.")))
        self.assertTrue(check(pinned(ref="v0.1.3"), ".agents/plugins/marketplace.json"))
        for bad in (pinned(ref="main"), pinned(ref="v0.1.3-rc.1"), pinned(ref=1), pinned(repo="evil/demo"),
                    pinned(drop=True), pinned(name="other"), pinned(homepage="https://example.com"),
                    pinned(description=["x"]), "not json"):
            self.assertFalse(check(bad), bad)
        self.assertFalse(check(pinned(ref="v0.1.3"), "catalog/marketplace.json"))
        # JSON types count: true is not 1, so a changed type stays out.
        strict = json.loads(base); strict["plugins"][0]["strict"] = True
        loose = json.loads(json.dumps(strict)); loose["plugins"][0]["strict"] = 1
        texts = {"base": json.dumps(strict), "head": json.dumps(loose)}
        self.assertEqual(kinds_of([{"filename": ".claude-plugin/marketplace.json", "status": "modified"}],
                                           lambda name, side: texts[side])[0], {"code", "security"})
        # An unchanged ref that is not a tag does not block another entry's pin.
        branch = json.loads(base); branch["plugins"][1]["source"]["ref"] = "main"
        moved = json.loads(json.dumps(branch)); moved["plugins"][0]["source"]["ref"] = "v0.1.3"
        texts = {"base": json.dumps(branch), "head": json.dumps(moved)}
        self.assertEqual(kinds_of([{"filename": ".claude-plugin/marketplace.json", "status": "modified"}],
                                           lambda name, side: texts[side])[0], {"docs"})

    def test_a_manifest_bump_keeps_json_types(self):
        base = '{"name": "demo", "version": "0.1.2", "strict": true}'
        texts = {"base": base, "head": base.replace("0.1.2", "0.1.3").replace("true", "1")}
        self.assertFalse(mc.version_only(texts["base"], texts["head"]))

    def test_former_lane_files_and_their_look_alikes(self):
        base = '{"name": "demo", "version": "0.1.2", "author": {"name": "x"}}'
        texts = {"base": base, "head": base.replace("0.1.2", "0.1.3-dev")}
        read = lambda path, side: texts[side]
        ok = [{"filename": "CHANGELOG.md", "status": "modified"},
              {"filename": ".claude-plugin/plugin.json", "status": "modified"}]
        self.assertEqual(kinds_of(ok, read)[0], {"docs"})
        for bad in (
            {"filename": "CLAUDE.md", "status": "modified"},
            {"filename": "skills/x/SKILL.md", "status": "modified"},
            {"filename": "README.md", "status": "renamed", "previous_filename": "skills/x/SKILL.md"},
            {"filename": "CHANGELOG.md", "status": "renamed", "previous_filename": "skills/x/SKILL.md"},
            {"filename": "CHANGELOG.md", "status": "changed"},
        ):
            self.assertEqual(kinds_of(ok + [bad], read)[0], {"code", "security"}, bad)
        # A release record and the spec index are Markdown: docs whatever they change.
        records = [{"filename": "docs/specs/release-0.3.0.md", "status": "modified"},
                   {"filename": "docs/specs/index.md", "status": "modified"}]
        self.assertEqual(kinds_of(records, no_read)[0], {"docs"})

    def test_a_manifest_qualifies_only_for_its_top_level_version(self):
        base = '{"name": "demo", "version": "0.1.2", "author": {"name": "x"}}'
        self.assertTrue(mc.version_only(base, base.replace("0.1.2", "0.1.3")))
        for head in (
            base.replace('"name": "x"', '"name": "x", "version": "9"'),   # nested version added
            base.replace('"name": "demo"', '"name": "demo", "hooks": "./h.json"'),
            base.replace('"version": "0.1.2", ', ''),                       # version removed
            base.replace('"version": "0.1.2"', '"version": "0.1.2", "version": "0.1.3"'),  # duplicate key
            "not json",
        ):
            self.assertFalse(mc.version_only(base, head), head)

    def test_cli_reads_gh_and_exits_by_result(self):
        result = self.cli(pr())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("MERGE OK", result.stdout)
        self.assertIn("repo acme/demo", result.stdout)

    def test_cli_reports_checkpoint_only_for_a_blocked_merge_at_the_limit(self):
        from tests.data_root_fixture import account
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        account(self, Path(folder.name) / "account")
        first = comment(marker("code", "REWORK", OLD))
        second = comment(marker("docs", "REWORK", "c" * 40))
        ineligible = comment(marker("code", "REWORK", "e" * 40), who="visitor")
        for comments, code, checkpoint in (
            ([first, ineligible], 1, False),
            ([first, second], 1, True),
            ([first, second, *reviewed("codex")], 0, False),
        ):
            data = dict(pr(comments=comments), baseRefOid=BASE)
            out = io.StringIO()
            with self.subTest(code=code, checkpoint=checkpoint), \
                 patch.object(mc, "gh", return_value=json.dumps(data)), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "compare", side_effect=mc.Unknown("unavailable")), \
                 patch.object(mc, "permission", side_effect=lambda repo, who: who in WRITERS), \
                 patch.object(mc, "record_gate"), patch("sys.stdout", out):
                self.assertEqual(mc.main(["7", "--repo", "owner/demo"]), code)
                self.assertEqual("checkpoint due: 2/2" in out.getvalue().splitlines(), checkpoint)

    def cli(self, data, *extra, **kwargs):
        """Run the CLI with fake gh contents, without a local clone."""
        return run_cli(data, *extra, **kwargs)

    def test_cli_lane_check(self):
        result = self.cli(pr(), "--lane", files="CHANGELOG.md,.claude-plugin/plugin.json")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"head {HEAD}", result.stdout)
        result = self.cli(pr(), "--lane", files="CHANGELOG.md,CLAUDE.md")
        self.assertEqual(result.returncode, 1, result.stdout)

    def test_cli_permission_404_means_no_access_and_other_errors_are_unknown(self):
        stranger = pr(comments=[comment(marker("code", "APPROVE"), who="stranger"),
                                comment(marker("security", "APPROVE"))])
        self.assertEqual(self.cli(stranger).returncode, 1)
        broken = pr(comments=[comment(marker("code", "APPROVE"), who="broken"),
                              comment(marker("security", "APPROVE"))])
        result = self.cli(broken)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("permission lookup for broken failed", result.stdout)

    def test_compare_fails_closed(self):
        def fake(payload):
            mc.gh = lambda *args: json.dumps(payload)
        real = mc.gh
        try:
            for payload in ({"merge_base_commit": {"sha": "c" * 40}},
                            {"merge_base_commit": {"sha": "c" * 40},
                             "files": [{"filename": f"f{i}", "status": "modified"} for i in range(mc.COMPARE_CAP)]}):
                fake(payload)
                with self.assertRaises(mc.Unknown):
                    mc.compare("acme/demo", "b" * 40, HEAD)
            for payload in ({"files": []}, {"merge_base_commit": None, "files": []},
                            {"merge_base_commit": {"sha": "main"}, "files": []},
                            {"merge_base_commit": {"sha": "c" * 40}, "files": {}}):
                fake(payload)
                with self.assertRaises(mc.Unknown):
                    mc.compare("acme/demo", "b" * 40, HEAD)
            below = [{"filename": f"f{i}", "status": "modified"} for i in range(mc.COMPARE_CAP - 1)]
            fake({"merge_base_commit": {"sha": "c" * 40}, "files": below})
            self.assertEqual(mc.compare("acme/demo", "b" * 40, HEAD), (below, "c" * 40))
        finally:
            mc.gh = real

    def test_cli_requires_the_repository(self):
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "7"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "main", "--repo", "acme/demo"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)


class RouterMarkerTest(unittest.TestCase):
    """Part K3: the router marker, required only when the base commit adopted the gate."""

    def adopted(self, data, lane_ok=None):
        return mc.evaluate(data, lambda who: who in WRITERS, lane_ok, adopted=True)

    def assertMarkerBlocks(self, result):
        ok, lines = result
        self.assertFalse(ok, lines)
        self.assertTrue(any(line.startswith("BLOCK router marker") for line in lines), lines)

    def test_adopts_reads_only_the_agent_skills_section(self):
        self.assertTrue(mc.adopts(ADOPTED))
        self.assertTrue(mc.adopts("## Agent skills\n- review-gate\n## Other\n"))
        self.assertTrue(mc.adopts("## Agent skills\n```sh\n# a shell comment\n```\nfnl-review-gate\n"))
        for text in ("", "review-gate\n", "## Reviews\nfnl-review-gate\n",
                     "## Agent skills\n## Reviews\nfnl-review-gate\n",
                     "## Agent skills\n# Other\nfnl-review-gate\n",
                     "## Agent skills\nfnl-review-gates\n", "## Agent skills\nmy-fnl-review-gate\n",
                     "### Agent skills\nfnl-review-gate\n", "## Agent skills extra\nfnl-review-gate\n"):
            self.assertFalse(mc.adopts(text), text)

    def test_a_valid_marker_passes_when_adopted(self):
        for depth in mc.DEPTHS:
            for trigger in mc.TRIGGERS:
                body = f"text\r\n<!-- fnl-router depth={depth} trigger={trigger} -->\r\n"
                ok, lines = self.adopted(pr(body=body))
                self.assertTrue(ok, lines)
                self.assertIn(f"ok    router marker: depth={depth} trigger={trigger}", lines)

    def test_the_values_match_the_router_receipt(self):
        path = SCRIPT.parents[2] / "delegate/scripts/record.py"
        record_spec = importlib.util.spec_from_file_location("record_for_merge_check", path)
        record = importlib.util.module_from_spec(record_spec)
        record_spec.loader.exec_module(record)
        self.assertEqual(mc.DEPTHS, record.DEPTHS)
        self.assertEqual(mc.TRIGGERS, record.TRIGGERS)

    def test_a_missing_or_malformed_marker_blocks_when_adopted(self):
        for body in ("", "no marker here",
                     " <!-- fnl-router depth=MIN trigger=none -->",
                     "<!-- fnl-router depth=MIN trigger=none --> trailing",
                     "> <!-- fnl-router depth=MIN trigger=none -->",
                     "<!-- fnl-router depth=min trigger=none -->",
                     "<!-- fnl-router depth=SHALLOW trigger=none -->",
                     "<!-- fnl-router depth=MIN trigger=other -->",
                     "<!-- fnl-router depth=MIN -->",
                     "<!-- fnl-router  depth=MIN trigger=none -->",
                     "<!-- fnl-router depth=MIN trigger=none -->\n<!-- fnl-router depth=MIN trigger=nonee -->",
                     "<!-- fnl-router depth=MIN trigger=none -->\n<!-- fnl-router depth=DEEP trigger=security -->"):
            with self.subTest(body=body):
                self.assertMarkerBlocks(self.adopted(pr(body=body)))

    def test_prose_mentioning_the_marker_name_is_not_malformed(self):
        ok, lines = self.adopted(pr(body="About the fnl-router marker.\n" + ROUTED))
        self.assertTrue(ok, lines)

    def test_block_lines_never_echo_the_body(self):
        body = "<!-- fnl-router depth=MIN trigger=SECRET-TEXT -->"
        ok, lines = self.adopted(pr(body=body))
        self.assertFalse(ok)
        self.assertFalse(any("SECRET-TEXT" in line for line in lines), lines)

    def test_the_marker_is_not_required_without_adoption(self):
        ok, lines = run(pr(body=""))
        self.assertTrue(ok, lines)
        self.assertFalse(any("router marker" in line for line in lines), lines)

    def test_an_unreadable_body_is_unknown_when_adopted(self):
        data = pr()
        for body in (None, 7, ["x"]):
            data["body"] = body
            with self.assertRaises(mc.Unknown):
                self.adopted(data)
        del data["body"]
        with self.assertRaises(mc.Unknown):
            self.adopted(data)

    def test_the_marker_never_relaxes_the_review_markers(self):
        # depth=MIN on a change that hits a security trigger still needs the security marker.
        only_code = [comment(marker("code", "APPROVE"))]
        for body in ("<!-- fnl-router depth=MIN trigger=security -->", "<!-- fnl-router depth=MIN trigger=none -->"):
            ok, lines = self.adopted(pr(comments=only_code, body=body))
            self.assertFalse(ok)
            self.assertIn("BLOCK security review: no counted verdict for this head", lines)
        # Nor the lane: a lane verdict on a pull request outside the lane still blocks.
        lane = [comment(marker("code", "APPROVE")),
                comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))]
        ok, lines = self.adopted(pr(comments=lane, body="<!-- fnl-router depth=MIN trigger=none -->"),
                                 lambda: (False, ["skills/x/SKILL.md: outside the lane"]))
        self.assertFalse(ok)
        self.assertTrue(any("took the low-risk lane" in line for line in lines), lines)
        # Nor an outside author's need for an owner approval.
        self.assertFalse(self.adopted(pr(author="stranger", body=ROUTED))[0])

    def test_a_lane_or_bot_pull_request_still_needs_the_marker(self):
        lane = [comment(marker("code", "APPROVE")),
                comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))]
        docs = lambda data: mc.evaluate(data, lambda who: who in WRITERS, adopted=True, required={"docs"})
        self.assertMarkerBlocks(docs(pr(comments=lane)))
        self.assertTrue(docs(pr(comments=lane, body=ROUTED))[0])
        bot = pr(author="dependabot[bot]", reviews=[review("APPROVED")])
        self.assertMarkerBlocks(self.adopted(bot))
        bot["body"] = ROUTED
        self.assertTrue(self.adopted(bot)[0])

    # The command line: adoption read from the base commit through the contents API.

    def test_cli_adopted_base_blocks_a_missing_marker(self):
        for name in ("CLAUDE.md", "AGENTS.md"):
            with self.subTest(name=name):
                result = run_cli(pr(), base_files={name: ADOPTED})
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("BLOCK router marker: missing", result.stdout)
                result = run_cli(pr(body=ROUTED), base_files={name: ADOPTED})
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("ok    router marker: depth=NORMAL trigger=none", result.stdout)

    def test_cli_missing_files_mean_not_adopted(self):
        for files in ({"README.md": "x\n"}, {"CLAUDE.md": "# Demo\n## Reviews\nfnl-review-gate\n"}):
            result = run_cli(pr(), base_files=files)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("router marker", result.stdout)

    def test_cli_a_head_that_adds_or_removes_adoption_does_not_count(self):
        result = run_cli(pr(), base_files={"README.md": "x\n"}, head_files={"CLAUDE.md": ADOPTED})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("router marker", result.stdout)
        for head in ({"CLAUDE.md": None}, {"CLAUDE.md": "# Demo\n"}):
            result = run_cli(pr(), base_files={"CLAUDE.md": ADOPTED}, head_files=head)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("BLOCK router marker: missing", result.stdout)

    def test_cli_unreadable_adoption_or_body_is_unknown(self):
        for base in ("main", "", "d" * 39, "d" * 41, "d" * 39 + "g"):
            with self.subTest(base=base):
                result = run_cli(pr(body=ROUTED), base=base)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("UNKNOWN the pull request has no base commit", result.stdout)
        for entry in ({"type": "dir"}, {"type": "submodule"}, {"type": "other"}, []):
            with self.subTest(entry=entry):
                result = run_cli(pr(body=ROUTED), base_files={"CLAUDE.md": entry})
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("CLAUDE.md at the base commit is not a regular file", result.stdout)
        result = run_cli(pr(body=ROUTED), base_files={"AGENTS.md": b"## Agent skills\n\xff\n"})
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("AGENTS.md at the base commit is not UTF-8", result.stdout)
        for body in (None, 7, ["x"]):
            result = run_cli(pr(body=body))  # unreadable even without adoption
            self.assertEqual(result.returncode, 2, result.stdout)
        data = pr(body=ROUTED)
        del data["body"]
        result = run_cli(data)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("UNKNOWN the pull request body could not be read", result.stdout)

    def test_cli_clean_404_is_absent_but_other_errors_are_unknown(self):
        result = run_cli(pr(), base_files={"CLAUDE.md": {"error": "gh: Not Found (HTTP 404)"}})
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("router marker", result.stdout)
        for error in ("gh: Forbidden (HTTP 403)", "gh: Bad Gateway (HTTP 502)", "404 without HTTP status"):
            with self.subTest(error=error):
                # Read both files even when the first already adopts the gate.
                result = run_cli(pr(body=ROUTED), base_files={
                    "CLAUDE.md": ADOPTED, "AGENTS.md": {"error": error}})
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("UNKNOWN AGENTS.md at the base commit could not be read", result.stdout)

    def test_cli_invalid_file_content_is_unknown(self):
        valid = contents_file(ADOPTED)
        for changes in ({"size": 256 * 1024 + 1}, {"size": -1}, {"size": True},
                        {"size": "10"}, {"encoding": "none"}, {"content": "!!!"},
                        {"content": None}, {"size": 0}):
            with self.subTest(changes=changes):
                result = run_cli(pr(body=ROUTED), base_files={"CLAUDE.md": {**valid, **changes}})
                self.assertEqual(result.returncode, 2, result.stdout)
        result = run_cli(pr(body=ROUTED), base_files={"CLAUDE.md": "x" * (256 * 1024)})
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_size_cap_is_checked_before_decoding(self):
        payload = {"type": "file", "size": 256 * 1024 + 1, "encoding": "base64", "content": ""}
        response = subprocess.CompletedProcess([], 0, json.dumps(payload), "")
        with patch.object(mc, "run_gh", return_value=response), patch.object(mc.base64, "b64decode") as decode:
            with self.assertRaises(mc.Unknown):
                mc.adopted_at("acme/demo", BASE)
            decode.assert_not_called()

    def test_cli_a_link_to_the_other_adoption_file_counts_through_its_target(self):
        for name, target in (("CLAUDE.md", "AGENTS.md"), ("AGENTS.md", "CLAUDE.md")):
            with self.subTest(name=name):
                files = {name: {"type": "symlink", "target": target}, target: ADOPTED}
                result = run_cli(pr(body=ROUTED), base_files=files)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                result = run_cli(pr(), base_files=files)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("BLOCK router marker: missing", result.stdout)

    def test_cli_a_link_to_anything_else_is_unknown(self):
        for target in ("docs/NOTES.md", "./AGENTS.md", "AGENTS.md\n", "CLAUDE.md", None):
            with self.subTest(target=target):
                result = run_cli(pr(body=ROUTED), base_files={
                    "CLAUDE.md": {"type": "symlink", "target": target}, "AGENTS.md": ADOPTED})
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("CLAUDE.md at the base commit is not a regular file", result.stdout)

    def test_cli_runs_from_an_unrelated_working_directory(self):
        with tempfile.TemporaryDirectory() as unrelated:
            for files in ({}, {"CLAUDE.md": ADOPTED}):
                result = run_cli(pr(body=ROUTED), base_files=files, cwd=unrelated)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cli_unadopted_output_is_byte_identical(self):
        result = run_cli(pr(), files="scripts/a.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.encode(), (
            "repo acme/demo pull request #7\n"
            f"head {HEAD}\n"
            "kinds: code security (code: scripts/a.py)\n"
            "ok    code review: APPROVE (2026-11-02T01:00:00Z)\n"
            "ok    security review: APPROVE (2026-11-02T01:00:00Z)\n"
            "ok    author has write access\n"
            "ok    checks: all passed\n"
            "MERGE OK: merge pinned to the head above\n").encode())
        self.assertEqual(result.stderr, "")

    def test_two_identical_marker_lines_block(self):
        body = ROUTED + ROUTED
        self.assertMarkerBlocks(self.adopted(pr(body=body)))
        result = run_cli(pr(body=body), base_files={"CLAUDE.md": ADOPTED})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("BLOCK router marker", result.stdout)

    def test_evaluate_requires_an_explicit_adoption_decision(self):
        with self.assertRaises(TypeError):
            mc.evaluate(pr(), lambda who: True)

    def test_the_lane_check_does_not_read_adoption(self):
        result = run_cli(pr(), "--lane", base_files={"CLAUDE.md": {"error": "gh: Forbidden (HTTP 403)"}})
        self.assertEqual(result.returncode, 0, result.stdout)


RECORDED_FALLBACK = "## Reviews\n- Rework limit: 3\n- Same-family security fallback: yes (2026-11-17)\n"


def files(*names, status="modified"):
    return [{"filename": name, "status": status} for name in names]


def no_read(path, side):
    raise AssertionError(f"read {path} at {side}")


def regular(path, side):
    return "100644"


def kinds_of(entries, read, mode=regular):
    return mc.required_kinds(entries, read, mode)


class ReviewKindsTest(unittest.TestCase):
    """docs/specs/review-kinds.md (owner decisions 29/11/2026): the review kinds follow the pull request's content."""

    def floor(self, entries, read=no_read, mode=regular):
        return kinds_of(entries, read, mode)[0]

    def test_docs_only_needs_one_docs_review(self):
        for name in ("README.md", "CHANGELOG.md", "docs/specs/x.md", "docs/how-it-compares.md", "PRIVACY.md",
                     "skills/help/references/map.md", "skills/help/references/skills/review-gate.md",
                     "assets/banner.png", "LICENSE", "notes/a.txt"):
            with self.subTest(name=name):
                self.assertEqual(self.floor(files(name)), {"docs"})
        self.assertEqual(self.floor(files("README.md", "docs/a.md") + files("docs/b.md", status="added")
                                    + files("docs/c.md", status="removed")), {"docs"})

    def test_instruction_files_count_as_code(self):
        for name in ("skills/x/SKILL.md", "CLAUDE.md", "AGENTS.md", "sub/dir/claude.md", "AGENTS.afk.md", "GEMINI.md",
                     "rules/a.md", "agents/reviewer.md", "agents/openai.yaml", ".claude/agents/x.md",
                     ".claude/commands/go.md", ".specify/memory/constitution.md",
                     "skills/review-gate/references/merge-check.md", "skills/help/SKILL.md"):
            with self.subTest(name=name):
                self.assertEqual(self.floor(files(name)), {"code", "security"})

    def test_location_and_role_are_never_docs(self):
        """Codex review of PR 411 finding 1: a Markdown file is not docs where it configures an agent or a tool."""
        for name in (".github/pull_request_template.md", ".github/copilot-instructions.md",
                     ".github/instructions/a.instructions.md", ".github/prompts/a.prompt.md", "docs/a.prompt.md",
                     "x.agent.md", "a.chatmode.md", "scripts/notes.md", "hooks/readme.md", "bin/tool.md",
                     "skills/x/scripts/help.md", "plugins/p/agents/x.md", "commands/go.md", "plugin/hooks/hooks.md"):
            with self.subTest(name=name):
                self.assertEqual(self.floor(files(name)), {"code", "security"})

    def test_a_docs_file_needs_a_regular_mode_on_each_side(self):
        """Codex review of PR 411 finding 2: a symlink or an executable or unknown mode is never docs."""
        def modes(head="100644", base="100644"):
            def read(path, side):
                value = {"head": head, "base": base}[side]
                if isinstance(value, Exception):
                    raise value
                return value
            return read
        self.assertEqual(self.floor(files("README.md"), mode=modes()), {"docs"})
        for mode in (modes(head="120000"), modes(head="100755"), modes(base="100755"), modes(base="120000"),
                     modes(head=None), modes(head=mc.Unknown("truncated")), modes(head="160000")):
            self.assertEqual(self.floor(files("README.md"), mode=mode), {"code", "security"})
        self.assertEqual(mc.required_kinds(files("README.md"), no_read)[0], {"code", "security"})
        # An added file has no base side, a removed one no head side; a rename reads its old name at the base.
        self.assertEqual(self.floor(files("docs/a.md", status="added"), mode=modes(base=AssertionError("base"))),
                         {"docs"})
        self.assertEqual(self.floor(files("docs/a.md", status="removed"), mode=modes(head=AssertionError("head"))),
                         {"docs"})
        seen = []
        def record(path, side):
            seen.append((path, side))
            return "100644"
        moved = [{"filename": "docs/b.md", "previous_filename": "docs/a.md", "status": "renamed"}]
        self.assertEqual(self.floor(moved, mode=record), {"docs"})
        self.assertEqual(sorted(set(seen)), [("docs/a.md", "base"), ("docs/b.md", "head")])
        self.assertTrue({"code", "security"} <= self.floor(files("docs/diagrams/x.html"), mode=modes(head="120000")))
        # A manifest bump is docs only as a regular file.
        base = '{"name": "demo", "version": "0.1.2"}'
        texts = {"base": base, "head": base.replace("0.1.2", "0.1.3")}
        self.assertEqual(self.floor(files(".claude-plugin/plugin.json"), lambda p, s: texts[s], modes(head="120000")),
                         {"code", "security"})

    def test_scripts_hooks_and_tests_count_as_code(self):
        for name in ("scripts/a.py", "skills/x/scripts/run.sh", ".claude-plugin/hooks.json",
                     ".github/workflows/validate.yml", "tests/fixture.md", "evals/x/prompt.md"):
            with self.subTest(name=name):
                self.assertEqual(self.floor(files(name)), {"code", "security"})

    def test_ui_files_need_a_ui_review_beside_code_and_security(self):
        for name in ("web/app.tsx", "src/Button.jsx", "a.vue", "b.svelte", "c.astro", "site/docs/diagrams/x.html",
                     "styles/main.css", "a.scss", "b.less", "tailwind.config.js", "tailwind.config.ts",
                     "design/tokens.json", "src/tokens/color.json", "theme.tokens.json"):
            with self.subTest(name=name):
                self.assertEqual(self.floor(files(name)), {"code", "security", "ui"})

    def test_unknown_files_and_statuses_need_code_and_security(self):
        for entries in (files("Makefile"), files("assets/logo.svg"), files(".gitignore"), files("data.bin"),
                        files("README.md", status="changed"), files("README.md", status="copied"), [],
                        [{"status": "modified"}], [{"filename": "", "status": "modified"}]):
            with self.subTest(entries=entries):
                self.assertEqual(self.floor(entries), {"code", "security"})

    def test_diagram_sources_are_docs_and_ui(self):
        """Owner decision 30/11/2026: `docs/diagrams/*.html` are illustrations that do not run."""
        for name in ("docs/diagrams/x.html", "docs/diagrams/request-to-merge-dark.html"):
            self.assertEqual(self.floor(files(name)), {"docs", "ui"})
        self.assertEqual(self.floor(files("docs/diagrams/x.html", "README.md")), {"docs", "ui"})
        self.assertEqual(self.floor(files("docs/diagrams/x.js")), {"code", "security"})
        self.assertEqual(self.floor(files("docs/diagrams/sub/x.html")), {"code", "security", "ui"})
        self.assertEqual(self.floor(files("docs/diagrams/x.html", "scripts/a.py")), {"code", "security", "ui"})
        both = [comment(marker("docs", "APPROVE")), comment(marker("ui", "APPROVE"))]
        self.assertTrue(self.check({"docs", "ui"}, both)[0])
        self.assertFalse(self.check({"docs", "ui"}, both[:1])[0])

    def test_mixed_takes_the_union_and_drops_docs(self):
        self.assertEqual(self.floor(files("README.md", "scripts/a.py")), {"code", "security"})
        self.assertEqual(self.floor(files("README.md", "web/app.tsx")), {"code", "security", "ui"})

    def test_a_rename_is_classified_under_both_names(self):
        moved = [{"filename": "docs/a.md", "previous_filename": "scripts/a.py", "status": "renamed"}]
        self.assertEqual(self.floor(moved), {"code", "security"})
        moved = [{"filename": "docs/b.md", "previous_filename": "docs/a.md", "status": "renamed"}]
        self.assertEqual(self.floor(moved), {"docs"})

    def test_former_lane_changes_are_docs_only_under_their_strict_conditions(self):
        manifest = ".claude-plugin/plugin.json"
        texts = {(manifest, "base"): '{"name": "demo", "version": "1"}', (manifest, "head"): '{"name": "demo", "version": "2"}'}
        read = lambda path, side: texts[(path, side)]
        self.assertEqual(self.floor(files(manifest, "CHANGELOG.md"), read), {"docs"})
        texts[(manifest, "head")] = '{"name": "demo", "version": "2", "hooks": "./h.json"}'
        self.assertEqual(self.floor(files(manifest, "CHANGELOG.md"), read), {"code", "security"})
        self.assertEqual(self.floor(files(manifest, status="added"), read), {"code", "security"})
        catalog = ".claude-plugin/marketplace.json"
        entry = {"name": "demo", "source": {"source": "github", "repo": "acme/demo", "ref": "v0.1.0"}}
        moved = dict(entry, source=dict(entry["source"], ref="v0.2.0"))
        texts = {(catalog, "base"): json.dumps({"plugins": [entry]}), (catalog, "head"): json.dumps({"plugins": [moved]})}
        self.assertEqual(self.floor(files(catalog), read), {"docs"})
        texts[(catalog, "head")] = json.dumps({"plugins": [dict(moved, source=dict(moved["source"], repo="evil/demo"))]})
        self.assertEqual(self.floor(files(catalog), read), {"code", "security"})

        def broken(path, side):
            raise mc.Unknown("unreadable")
        self.assertEqual(self.floor(files(manifest), broken), {"code", "security"})

    def test_reasons_name_the_files_that_raised_the_floor(self):
        kinds, reasons = kinds_of(files("README.md", "web/app.tsx", "scripts/a.py"), no_read)
        self.assertTrue(any("web/app.tsx" in reason for reason in reasons), reasons)
        self.assertTrue(any("scripts/a.py" in reason for reason in reasons), reasons)
        self.assertFalse(any("README.md" in reason for reason in reasons), reasons)

    def check(self, required, comments, body=ROUTED, adopted=True):
        return mc.evaluate(pr(comments=comments, body=body), lambda who: who in WRITERS, adopted=adopted,
                           required=required)

    def test_a_docs_floor_needs_only_a_docs_approval(self):
        docs = comment(marker("docs", "APPROVE") + "\nreport")
        ok, lines = self.check({"docs"}, [docs])
        self.assertTrue(ok, lines)
        self.assertIn("ok    docs review: APPROVE (2026-11-02T01:00:00Z)", lines)
        self.assertFalse(any("security review" in line for line in lines), lines)
        ok, lines = self.check({"docs"}, [])
        self.assertFalse(ok)
        self.assertIn("BLOCK docs review: no counted verdict for this head", lines)
        self.assertFalse(self.check({"docs"}, [comment(marker("docs", "REWORK"))])[0])
        self.assertFalse(self.check({"docs"}, [comment(marker("docs", "APPROVE", head=OLD))])[0])
        self.assertFalse(self.check({"docs"}, [comment(marker("docs", "APPROVE"), who="stranger")])[0])
        # Neither a security nor a UI marker stands in for a docs review.
        self.assertFalse(self.check({"docs"}, [comment(marker("security", "APPROVE")), comment(marker("ui", "APPROVE"))])[0])

    def test_a_code_review_or_an_old_lane_pass_counts_as_the_docs_review(self):
        self.assertTrue(self.check({"docs"}, [comment(marker("code", "APPROVE"))])[0])
        lane = [comment(marker("code", "APPROVE").replace(" -->", " lane=yes -->")),
                comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))]
        self.assertTrue(self.check({"docs"}, lane)[0])
        # The latest of the docs and code markers decides.
        later = [comment(marker("code", "APPROVE"), at="2026-11-02T01:00:00Z"),
                 comment(marker("docs", "REWORK"), at="2026-11-02T02:00:00Z")]
        self.assertFalse(self.check({"docs"}, later)[0])

    def test_a_code_floor_needs_code_and_security_and_retires_the_lane(self):
        both = [comment(marker("code", "APPROVE")), comment(marker("security", "APPROVE"))]
        self.assertTrue(self.check({"code", "security"}, both)[0])
        self.assertFalse(self.check({"code", "security"}, [comment(marker("docs", "APPROVE")),
                                                            comment(marker("security", "APPROVE"))])[0])
        lane = [comment(marker("code", "APPROVE")),
                comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))]
        ok, lines = self.check({"code", "security"}, lane)
        self.assertFalse(ok)
        self.assertTrue(any(line.startswith("BLOCK security review") and "low-risk lane" in line for line in lines), lines)

    def test_a_ui_floor_needs_a_ui_approval_whatever_the_base_adopts(self):
        both = [comment(marker("code", "APPROVE")), comment(marker("security", "APPROVE"))]
        for adopted in (True, False):
            ok, lines = self.check({"code", "security", "ui"}, both, adopted=adopted)
            self.assertFalse(ok)
            self.assertIn("BLOCK ui review: no counted verdict for this head", lines)
            self.assertTrue(self.check({"code", "security", "ui"}, both + [comment(marker("ui", "APPROVE"))],
                                       adopted=adopted)[0])
        lane = comment(marker("ui", "APPROVE").replace(" -->", " lane=yes -->"))
        self.assertFalse(self.check({"code", "security", "ui"}, both + [lane])[0])

    def test_the_router_marker_adds_kinds_but_never_removes_one(self):
        docs = [comment(marker("docs", "APPROVE"))]
        body = "<!-- fnl-router depth=NORMAL trigger=none add=security -->\n"
        ok, lines = self.check({"docs"}, docs, body=body)
        self.assertFalse(ok)
        self.assertIn("BLOCK security review: no counted verdict for this head", lines)
        self.assertTrue(self.check({"docs"}, docs + [comment(marker("security", "APPROVE"))], body=body)[0])
        # The older ui=yes still adds a UI review; ui=no removes nothing.
        old = "<!-- fnl-router depth=NORMAL trigger=none ui=yes -->\n"
        self.assertFalse(self.check({"docs"}, docs, body=old)[0])
        both = [comment(marker("code", "APPROVE")), comment(marker("security", "APPROVE"))]
        self.assertFalse(self.check({"code", "security", "ui"}, both,
                                    body="<!-- fnl-router depth=NORMAL trigger=none ui=no -->\n")[0])
        for bad in ("add=", "add=docs,,ui", "add=secret", "add=ui ui=yes"):
            with self.subTest(bad=bad):
                ok, lines = self.check({"docs"}, docs, body=f"<!-- fnl-router depth=NORMAL trigger=none {bad} -->\n")
                self.assertFalse(ok)
                self.assertTrue(any(line.startswith("BLOCK router marker") for line in lines), lines)
        self.assertTrue(self.check({"docs"}, docs + [comment(marker("ui", "APPROVE"))],
                                   body="<!-- fnl-router depth=NORMAL trigger=none ui=yes add=docs,ui -->\n")[0])

    def test_the_floor_line_is_printed(self):
        ok, lines = self.check({"docs"}, [comment(marker("docs", "APPROVE"))])
        self.assertIn("kinds: docs (every changed file is documentation)", lines)

    def test_a_ui_marker_never_breaks_the_fallback_reader(self):
        comments = [comment(marker("code", "APPROVE")), comment(marker("security", "APPROVE")),
                    comment(marker("ui", "APPROVE")), comment(marker("docs", "APPROVE"))]
        found = mc.head_markers(pr(comments=comments), lambda who: who in WRITERS)
        self.assertEqual([len(found[k]) for k in ("code", "security", "ui", "docs")], [1, 1, 1, 1])

    def test_cli_kinds_and_the_lane_alias(self):
        result = run_cli(pr(), "--kinds", files="CHANGELOG.md,docs/a.md")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("kinds: docs", result.stdout)
        result = run_cli(pr(), "--kinds", files="CHANGELOG.md,web/app.tsx")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("kinds: code security ui", result.stdout)
        self.assertIn("web/app.tsx", result.stdout)
        result = run_cli(pr(), "--lane", files="CHANGELOG.md,.claude-plugin/plugin.json")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("LANE OK", result.stdout)
        result = run_cli(pr(), "--lane", files="CHANGELOG.md,CLAUDE.md")
        self.assertEqual(result.returncode, 1, result.stdout)
        result = run_cli(pr(), "--kinds", files="CHANGELOG.md,docs/a.md", modes="docs/a.md=120000")
        self.assertIn("kinds: code security", result.stdout)
        result = run_cli(pr(), "--kinds", files="CHANGELOG.md", modes="truncated")
        self.assertIn("kinds: code security", result.stdout)

    def test_cli_merge_check_enforces_the_floor(self):
        docs_only = pr(comments=[comment(marker("docs", "APPROVE") + "\nreport")])
        result = run_cli(docs_only, files="README.md")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("kinds: docs", result.stdout)
        result = run_cli(docs_only, files="README.md,scripts/a.py")
        self.assertEqual(result.returncode, 1, result.stdout)
        result = run_cli(pr(), files="web/app.tsx")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("BLOCK ui review", result.stdout)


class SameFamilyFallbackTest(unittest.TestCase):
    """docs/specs/afk-per-project.md D: outside a lease, with the recorded same-family security fallback, same-family
    markers count only with every condition (the strict lease that also ran them was removed in 0.3.3,
    docs/specs/afk-one-mode.md)."""
    FAMILIES = fam("claude", posted={"claude"})
    LINE = "Reviewer: claude (same family as the author; no other family reachable)"

    def setUp(self):
        from datetime import datetime, timedelta, timezone
        sys.path.insert(0, str(SCRIPT.parent))
        import away_lease
        import quota_probe
        import review_config
        now = datetime.now(timezone.utc)
        iso = lambda delta: (now + delta).isoformat(timespec="seconds")
        self.out = [f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; week 7d: 2% remaining, resets {iso(timedelta(days=1))}",
                    f"Quota agy: rate-limit marker {iso(timedelta(minutes=-5))}; out of quota until {iso(timedelta(hours=1))} (advisory)"]
        self.iso = iso
        self.quota = list(self.out)
        self.lease = patch.object(away_lease, "live_lease", return_value=None)
        self.present = patch.object(review_config, "present_families", return_value={"claude", "codex", "antigravity"})
        self.host = patch.object(review_config, "host_text", return_value=RECORDED_FALLBACK)
        self.real_status_lines = quota_probe.status_lines
        self.status = patch.object(quota_probe, "status_lines", side_effect=lambda strict=False: self.out)
        self.installs = {agent: {"configs": {"default": None}} for agent in ("agy", "claude", "codex")}
        self.real_config = quota_probe.canonical_config
        self.config = patch.object(quota_probe, "canonical_config", side_effect=lambda **kw: self.installs)
        self.real_live_evidence = quota_probe.live_evidence
        self.evidence = patch.object(quota_probe, "live_evidence", side_effect=lambda current=None: ev(
            self.out, None, {agent: set(entry["configs"]) for agent, entry in
                             quota_probe.canonical_config(inventory=True, strict=True).items()}))
        for p in (self.lease, self.present, self.host, self.status, self.config, self.evidence):
            p.start()
            self.addCleanup(p.stop)
        self.files = [{"filename": "docs/notes.md"}]

    def data(self, second=None, trigger="none"):
        second = self.LINE + " relayed by the coordinator" if second is None else second
        return pr(comments=[comment(marker("code", "APPROVE") + "\n" + second),
                            comment(marker("security", "APPROVE") + "\n" + second)],
                  body=f"Summary\n<!-- fnl-router depth=NORMAL trigger={trigger} -->\n")

    def evaluate(self, data=None, family="claude", families=None):
        # By default every marker was recorded by its own dispatch of the family and model it names.
        data = data or self.data()
        families = families or {**self.FAMILIES, "reviews": recorded(data)}
        return mc.evaluate(data, lambda who: who in WRITERS, adopted=False, independent=True,
                           families=families, fallback_family=family, changed_files=lambda: self.files)

    def test_all_five_conditions_pass(self):
        ok, lines = self.evaluate()
        self.assertTrue(ok, lines)
        self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security fallback: "
                      "no other family reachable (antigravity, codex)", lines)
        self.assertTrue(mc.evaluate(self.data(self.LINE), lambda who: who in WRITERS, adopted=False, independent=True,
                                    families=self.FAMILIES, fallback_family="claude", changed_files=lambda: self.files)[0])

    def test_each_failed_condition_blocks(self):
        import away_lease
        import review_config
        with patch.object(review_config, "host_text", return_value="synthetic"):
            self.assertFalse(self.evaluate()[0])  # no recorded fallback
        with patch.object(away_lease, "live_lease", side_effect=OSError):
            self.assertFalse(self.evaluate()[0])
        self.assertFalse(self.evaluate(family="codex")[0])  # not the author's family
        for name in ("skills/delegate/scripts/afk.py", "skills/x/SKILL.md", "CLAUDE.md", "sub/AGENTS.md",
                     "skills/review-gate/scripts/Merge_Check.py"):
            with self.subTest(name=name):
                self.files = [{"filename": "docs/notes.md"}, {"filename": name}]
                self.assertFalse(self.evaluate()[0])
        self.files = [{"filename": "docs/new.md", "previous_filename": "CLAUDE.md"}]
        self.assertFalse(self.evaluate()[0])
        self.files = [{"filename": "docs/notes.md"}]
        for second in ("", "Reviewer: claude", "Reviewer: codex (same family as the author; no other family reachable)",
                       self.LINE + "x", "x " + self.LINE):
            with self.subTest(second=second):
                self.assertFalse(self.evaluate(self.data(second))[0])

    def models(self, *reviews):
        """Code and security markers per (model, verdict, time); a None model leaves the model out of the line."""
        comments = []
        for model, verdict, at in reviews:
            second = self.LINE + (f" model={model}" if model else "") + " relayed by the coordinator"
            for kind in ("code", "security"):
                comments.append(comment(marker(kind, verdict) + "\n" + second, at=at))
        return pr(comments=comments, body="Summary\n<!-- fnl-router depth=NORMAL trigger=none -->\n")

    def test_instruction_paths_the_review_floor_classes_need_two_models(self):
        # Round-4 review of PR 418: the two-model rule reads the review floor's instruction classifier, rename
        # sources included.
        first = "2026-11-02T01:00:00Z"
        one = self.models(("opus-5", "APPROVE", first))
        two = self.models(("opus-5", "APPROVE", first), ("sonnet-5", "APPROVE", first))
        for listed in ([{"filename": "rules/review.md"}], [{"filename": "agents/helper.md"}],
                       [{"filename": "scripts/AGENTS.md"}], [{"filename": "hooks/sub/CLAUDE.md"}],
                       [{"filename": "rules/scripts/review.md"}], [{"filename": "tests/agents/helper.md"}],
                       [{"filename": "docs/notes.md", "previous_filename": ".claude/agents/helper.md"}]):
            with self.subTest(listed=listed):
                self.files = listed
                self.assertFalse(self.evaluate(one)[0])
                self.assertTrue(self.evaluate(two)[0])

    def test_two_models_need_two_dispatches_of_those_models(self):
        # Round-3 review of PR 418: each model's marker is tied to its own dispatch of that model; one dispatch never
        # backs both models, and a marker its dispatch did not record counts for nothing.
        first = "2026-11-02T01:00:00Z"
        self.files = [{"filename": "CLAUDE.md"}]
        data = self.models(("opus-5", "APPROVE", first), ("sonnet-5", "APPROVE", first))
        ids = [mc.comment_id(c) for c in data["comments"]]  # opus code, opus security, sonnet code, sonnet security
        def run(reviews):
            return self.evaluate(data, families={"authors": ("claude",), "posted": {"claude"}, "reviews": reviews})
        own = {(ids[0], "claude"): ("opus-5", "r1"), (ids[1], "claude"): ("opus-5", "r1"),
               (ids[2], "claude"): ("sonnet-5", "r2"), (ids[3], "claude"): ("sonnet-5", "r2")}
        ok, lines = run(own)
        self.assertTrue(ok, lines)
        shared = {key: (model, "r1") for key, (model, _) in own.items()}
        cases = {"one dispatch for both models": (shared, "share one dispatch"),
                 "another model's dispatch": ({**own, (ids[2], "claude"): ("opus-5", "r2")}, "another model"),
                 "an unrecorded marker": ({k: v for k, v in own.items() if k[0] != ids[3]}, "no accepted claude"),
                 "a dispatch with no model": ({**own, (ids[2], "claude"): (None, "r2")}, "names no model")}
        for case, (reviews, text) in cases.items():
            with self.subTest(case=case):
                ok, lines = run(reviews)
                self.assertFalse(ok)
                self.assertTrue(any(text in line for line in lines), lines)

    def test_an_enforcer_or_instruction_change_needs_two_models_of_each_kind(self):
        # Owner decision 15/11/2026: two different models of the author's family, both APPROVE at the head.
        first, later = "2026-11-02T01:00:00Z", "2026-11-02T02:00:00Z"
        for name in ("skills/delegate/scripts/afk.py", "CLAUDE.md", "skills/x/SKILL.md"):
            with self.subTest(name=name):
                self.files = [{"filename": "docs/notes.md"}, {"filename": name}]
                ok, lines = self.evaluate(self.models(("opus-5", "APPROVE", first), ("Sonnet-5", "APPROVE", first)))
                self.assertTrue(ok, lines)
                self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security "
                              "fallback: no other family reachable (antigravity, codex); two models approved each "
                              "kind", lines)
        cases = {
            "one model only": self.models(("opus-5", "APPROVE", first)),
            "same model twice": self.models(("opus-5", "APPROVE", first), ("OPUS-5", "APPROVE", later)),
            "one of two rework": self.models(("opus-5", "APPROVE", first), ("sonnet-5", "REWORK", later)),
            # The latest marker of the kind is an approval, but the other model's own latest verdict is REWORK.
            "an earlier rework of the other model": self.models(("sonnet-5", "REWORK", first), ("opus-5", "APPROVE", later)),
            "a missing model name": self.models(("opus-5", "APPROVE", first), (None, "APPROVE", later)),
            "the model is not right after the line": pr(comments=[
                comment(marker(kind, "APPROVE") + "\n" + self.LINE + " note model=" + model, at=first)
                for kind in ("code", "security") for model in ("opus-5", "sonnet-5")],
                body="Summary\n<!-- fnl-router depth=NORMAL trigger=none -->\n"),
        }
        for case, data in cases.items():
            with self.subTest(case=case):
                ok, lines = self.evaluate(data)
                self.assertFalse(ok, lines)
        # Two models in one kind only: the other kind still needs its own two.
        data = self.models(("opus-5", "APPROVE", first), ("sonnet-5", "APPROVE", first))
        data["comments"] = [c for c in data["comments"] if "kind=code" in c["body"] or "model=opus-5" in c["body"]]
        self.assertFalse(self.evaluate(data)[0])
        # The out-of-quota evidence still holds.
        self.out = [self.out[1]]
        self.assertFalse(self.evaluate(self.models(("opus-5", "APPROVE", first), ("sonnet-5", "APPROVE", first)))[0])

    def test_fallback_model_reads_only_the_token_after_the_exact_line(self):
        self.assertEqual(mc.fallback_model(self.LINE + " model=Opus-5.5", "claude"), "opus-5.5")
        self.assertEqual(mc.fallback_model(self.LINE + " model=opus-5 note", "claude"), "opus-5")
        for second in (self.LINE, self.LINE + " model=", self.LINE + " model=-x", self.LINE + "model=opus",
                       self.LINE + " model=opus;x", self.LINE.replace("claude", "codex") + " model=opus", None):
            with self.subTest(second=second):
                self.assertIsNone(mc.fallback_model(second, "claude"))

    def test_fallback_evidence_follows_earliest_reset(self):
        from datetime import datetime, timedelta, timezone
        current = datetime.now(timezone.utc)
        # A reading counts only when measured within 15 minutes and not in the future (routing-resolver.md 12).
        for minutes, reset, expected in ((5, -1, set()), (5, 1, {"codex"}), (14, 1, {"codex"}), (20, 1, set()),
                                         (-5, 1, set())):
            line = (f"Quota codex/default: measured {(current - timedelta(minutes=minutes)).isoformat()}; "
                    f"session 5h: 2% remaining, resets {(current + timedelta(hours=reset)).isoformat()}; "
                    f"week weekly: 2% remaining, resets {(current + timedelta(days=1)).isoformat()}")
            self.assertEqual(out_from([line], current, {"codex": {"default"}}), expected)

    def test_real_status_forms_are_not_out_evidence(self):
        import quota_probe as qp
        from contextlib import nullcontext
        current = qp.timestamp("2026-11-19T08:00:00Z")
        def entry(measured, reset):
            return {"measured": qp.stamp(measured), "source": "claude-usage", "groups": [
                qp.group("week-all", "weekly", .02, qp.stamp(reset))]}
        for kind in ("passed", "future", "no-limits"):
            cache = {"claude": {"work": entry(current, current + qp.timedelta(days=1))}}
            if kind != "no-limits":
                cache["claude"]["default"] = entry(
                    current + qp.timedelta(hours=1) if kind == "future" else current - qp.timedelta(hours=1),
                    current - qp.timedelta(minutes=1) if kind == "passed" else current + qp.timedelta(days=1))
            with self.subTest(kind=kind), patch.object(qp, "now", return_value=current), \
                    patch.object(qp, "state_folder", return_value=nullcontext(None)), \
                    patch.object(qp, "read_cache", return_value=cache), \
                    patch.object(qp, "limit_markers", return_value={}), \
                    patch.object(qp, "weekly_floors", return_value={}), \
                    patch.object(qp, "no_limits", return_value={"default"} if kind == "no-limits" else set()):
                lines = self.real_status_lines()
                joined = "\n".join(lines)
                if kind == "passed":
                    self.assertIn("reset passed at ", joined)
                elif kind == "future":
                    self.assertTrue(any(line.endswith(" (unverified: reset passed or future measurement)") for line in lines))
                else:
                    self.assertIn("Quota claude/default: no plan limits (no reading)", lines)
                self.assertEqual(out_from(lines, current, {"claude": {"default", "work"}}), set())

    def test_far_future_resets_are_not_out_evidence(self):
        from datetime import datetime, timedelta, timezone
        current = datetime.now(timezone.utc)
        line = (f"Quota codex/default: measured {(current - timedelta(days=3)).isoformat()}; "
                f"codex 5h: 2% remaining, resets {(current + timedelta(days=30)).isoformat()}; "
                f"codex weekly: 2% remaining, resets {(current + timedelta(days=300)).isoformat()}")
        self.assertEqual(out_from([line], current, {"codex": {"default"}}), set())

    def test_only_positive_evidence_counts_as_out(self):
        iso = self.iso
        from datetime import timedelta
        for lines in ([],  # no reading
                      [self.out[0]],  # antigravity has no evidence
                      [f"Quota codex/default: measured {iso(timedelta(hours=1))}; week 7d: 2% remaining, resets {iso(timedelta(days=1))}", self.out[1]],
                      [f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; week 7d: 2% remaining, resets {iso(timedelta(hours=-1))}", self.out[1]],
                      [f"Quota agy: rate-limit marker {iso(timedelta(hours=-3))}; out of quota until {iso(timedelta(hours=-1))} (advisory)", self.out[0]],
                      ["Quota: unverified (no reading)."]):
            with self.subTest(lines=[line[:40] for line in lines]):
                self.out = lines
                self.assertFalse(self.evaluate()[0])

    def test_one_spent_window_is_evidence_as_it_is_for_routing(self):
        # AC1 (routing audit HIGH 2): Codex at 5h 79% / weekly 2% is skipped by routing, so the same-family fallback
        # it forces must accept it as out; before 0.3.5 every pool had to be below 10%, a dead end.
        iso = self.iso
        from datetime import timedelta
        sys.path.insert(0, str(SCRIPT.parent))
        import review_route
        self.out = [f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; codex 5h: 79% remaining, resets "
                    f"{iso(timedelta(hours=2))}; codex weekly: 2% remaining, resets {iso(timedelta(days=1))}", self.out[1]]
        self.assertIn("codex", review_route.blocked_families(self.out))
        ok, lines = self.evaluate()
        self.assertTrue(ok, lines)
        self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security fallback: "
                      "no other family reachable (antigravity, codex)", lines)

    def test_live_evidence_refuses_every_state_it_cannot_read_as_a_success(self):
        # Owner decision 01/12/2026 (routing-resolver.md 12): only a successful reading within 15 minutes, taken after
        # the config changed, of every recorded install shows a family out; every other state leaves it not out.
        import quota_probe as qp
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        line = (f"Quota codex/default: measured {(current - timedelta(minutes=5)).isoformat()}; codex weekly: "
                f"2% remaining, resets {(current + timedelta(days=1)).isoformat()}")
        evidence = ev([line], current, {"codex": {"default"}})
        self.assertTrue(qp.live_out(evidence, "codex"))
        for error in ("unfinished", "unverified", "timeout", "execution", "prompt"):
            with self.subTest(error=error):
                broken = {**evidence, "backoffs": {"codex": {"default": {"retry_after": "x", "error": error}}}}
                self.assertFalse(qp.live_out(broken, "codex"))
        self.assertFalse(qp.live_out({**evidence, "backoffs": {}}, "codex"))  # no record of a successful reading
        self.assertFalse(qp.live_out({**evidence, "config_changed": current - timedelta(minutes=1)}, "codex"))
        self.assertTrue(qp.live_out({**evidence, "config_changed": current - timedelta(minutes=10)}, "codex"))
        # Round-5 review of PR 418: strictly after the change, and a change time must be known.
        measured = qp.timestamp(evidence["cache"]["codex"]["default"]["measured"])
        self.assertFalse(qp.live_out({**evidence, "config_changed": measured}, "codex"))
        self.assertFalse(qp.live_out({**evidence, "config_changed": None}, "codex"))
        # Round-6 review of PR 418: a family whose live read this request refuses (probe off, unconfirmed or changed
        # program) is not out, whatever earlier success the cache holds; a live marker still is.
        self.assertFalse(qp.live_out({**evidence, "refused": {"codex"}}, "codex"))
        # Round-7 review of PR 418: 90% used parses to 0.09999999999999998 remaining, which is exactly 10%, not out;
        # 90.1% used is out. Codex and Claude shapes.
        for agent, family, pool in (("codex", "codex", "codex"), ("claude", "claude", "week-all")):
            for used, expected in ((90, False), (90.1, True)):
                with self.subTest(family=family, used=used):
                    shaped = {**evidence, "configs": {agent: {"configs": {"default": None}}},
                              "backoffs": {agent: {"default": {"retry_after": "x", "error": ""}}},
                              "cache": {agent: {"default": {**evidence["cache"]["codex"]["default"], "groups": [
                                  {**evidence["cache"]["codex"]["default"]["groups"][0], "name": pool,
                                   "remaining_fraction": qp.remaining(used)}]}}}}
                    self.assertIs(qp.live_out(shaped, family), expected)
                    self.assertEqual(qp.percent_text(qp.remaining(used)), "10%" if used == 90 else "9.9%")
        # Round-8 review of PR 418: a raw fraction just below 10% (an Antigravity reading of 0.099999999) is out;
        # rounding must not lift it to 10.
        self.assertLess(qp.exact_percent(0.099999999), 10)
        self.assertEqual(qp.exact_percent(qp.remaining(90)), 10)
        # Round-9 review of PR 418: no rounding at all; the parsers store 90% used as exactly 0.1, and a raw fraction
        # just below it, however close, is below 10 and out.
        self.assertEqual(qp.remaining(90), 0.1)
        self.assertEqual(qp.remaining(90.1), 0.099)
        self.assertLess(qp.exact_percent(0.0999999999999), 10)
        self.assertLess(qp.exact_percent(0.09999999999999998), 10)
        near = {**evidence, "cache": {"codex": {"default": {**evidence["cache"]["codex"]["default"], "groups": [
            {**evidence["cache"]["codex"]["default"]["groups"][0], "remaining_fraction": 0.099999999}]}}}}
        self.assertTrue(qp.live_out(near, "codex"))
        from contextlib import contextmanager
        @contextmanager
        def no_folder(**kw):
            yield None
        def snapshot(change):
            with patch.object(qp, "config", return_value={"codex": {"executable": "/x", "resolved": "/y"}}), \
                    patch.object(qp, "program_change", return_value=change), \
                    patch.object(qp, "canonical_config", return_value={"codex": {"configs": {"default": None}}}), \
                    patch.object(qp, "state_folder", no_folder), \
                    patch.object(qp, "read_cache", return_value=evidence["cache"]), \
                    patch.object(qp, "read_json", return_value=evidence["backoffs"]), \
                    patch.object(qp, "limit_markers", return_value={}):
                return self.real_live_evidence(current)
        self.assertEqual(snapshot(("1.0", "1.1"))["refused"], {"codex"})
        self.assertEqual(snapshot(None)["refused"], set())
        refused = {**snapshot(("1.0", "1.1")), "config_changed": current - timedelta(hours=1)}
        self.assertFalse(qp.live_out(refused, "codex"))
        self.assertTrue(qp.live_out({**refused, "refused": set()}, "codex"))
        self.assertFalse(qp.live_out(ev([line], current, {"codex": {"default", "work"}}), "codex"))  # one of two
        self.assertFalse(qp.live_out(ev([line], current, {}), "codex"))  # the config records no codex install
        self.assertFalse(qp.live_out(ev([line.replace("2%", "10%")], current, {"codex": {"default"}}), "codex"))
        self.assertTrue(qp.live_out(ev([line.replace("2%", "9.9%")], current, {"codex": {"default"}}), "codex"))
        # The real reader refuses a malformed backoff file instead of reading it as empty.
        from contextlib import contextmanager
        @contextmanager
        def folder(**kw):
            yield None
        def files(folder, name):
            if name == "backoff.json":
                return {"claude": {"default": {"error": "no-limits"}}}
            raise FileNotFoundError(name)
        with patch.object(qp, "state_folder", folder), patch.object(qp, "read_cache", return_value={}), \
                patch.object(qp, "read_json", side_effect=files), self.assertRaises(ValueError):
            self.real_live_evidence(current)

    def test_strict_quota_failures_and_the_shared_inventory(self):
        # Round-3 review of PR 418: unreadable or malformed quota state refuses the fallback even when no other family
        # is present; a live "no plan limits" record wins over a depleted cached reading of the same install; and
        # routing and the merge check expect the same installs of an incomplete config.
        import quota_probe
        import review_config
        import review_route
        from contextlib import contextmanager
        @contextmanager
        def folder(**kw):
            yield None
        with patch.object(quota_probe, "live_evidence", self.real_live_evidence), \
                patch.object(quota_probe, "state_folder", folder), \
                patch.object(quota_probe, "read_cache", side_effect=ValueError("cache shape")), \
                patch.object(review_config, "present_families", return_value={"claude"}):
            ok, lines = self.evaluate()
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: fallback evidence cannot be read", lines)
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        spent = (f"Quota claude/default: measured {current.isoformat()}; week-all weekly: 2% remaining, resets "
                 f"{(current + timedelta(days=1)).isoformat()}")
        for lines in ([f"Quota claude/default: no plan limits (no reading)", spent],
                      [spent, f"Quota claude/default: no plan limits (no reading)"]):
            with self.subTest(order=lines[0][:30]):
                self.assertEqual(quota_probe.quota_state(lines, "claude", current=current), "ok")
                self.assertNotIn("claude", out_from(lines, current, {"claude": {"default"}}))
        # One snapshot for both: an unconfirmed Claude install with two labels and one depleted reading is not out.
        expected = {"claude": {"default", "work"}}
        with patch.object(quota_probe, "canonical_config", side_effect=lambda **kw: {
                "claude": {"configs": {"default": None, "work": None}}} if kw.get("inventory") else {}):
            self.assertEqual(quota_probe.configured_labels(), expected)
            self.assertEqual(quota_probe.configured_labels(strict=True), expected)
        self.assertNotIn("claude", review_route.blocked_families([spent], current, expected))
        self.assertNotIn("claude", out_from([spent], current, expected))

    def test_fallback_markers_need_their_posting_record(self):
        # Round-2 review of PR 418: a same-family marker counts only with an accepted, posted review dispatch of that
        # family at the head, outside a lease and under one. `posted_reviewers` reads the head, so a record at another
        # head leaves the family out of the set (tests/test_review_route.py covers that reader).
        for families in (fam("claude"), fam("claude", posted={"codex"})):
            with self.subTest(families=families):
                ok, lines = self.evaluate(families=families)
                self.assertFalse(ok)
                self.assertTrue(any("no accepted claude review dispatch at this head" in line for line in lines), lines)

    def test_docs_and_ui_evidence_follows_the_effective_route(self):
        # Round-2 review of PR 418: a docs or ui review whose role owner cannot take it routes as a code review, so
        # the code review's pools decide whether that family is out; a usable owner keeps its own pool.
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        reset = (current + timedelta(hours=1)).isoformat()
        def agy(gemini, other):
            return [f"Quota agy/default: measured {current.isoformat()}; gemini 5h: {gemini}% remaining, resets {reset}; "
                    f"claude-gpt 5h: {other}% remaining, resets {reset}"]
        rules = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n- codex: levels 1-5\n"
                 "- antigravity: levels 1-5; models gemini-4-neon for docs-review, ui-review | "
                 "claude-opus-5-5-high for code-review%s\n")
        owned, unowned = rules % "; roles docs-review, ui-review", rules % ""
        import assignments, review_config
        self.assertTrue(all(review_config.usable(assignments.parse(text)) for text in (owned, unowned)))
        installs = {"agy": {"default"}}
        out = lambda lines, text, authors=("claude",): out_from(lines, current, installs, text=text,
                                                                       kinds=("docs", "ui"), authors=authors)
        # Live evidence (routing-resolver.md 12) fails closed: a docs or ui review may route as a code review, so
        # the family is out only when the pools of both routes are spent.
        for gemini, other in ((3, 60), (60, 3)):
            for text in (owned, unowned):
                self.assertNotIn("antigravity", out(agy(gemini, other), text))
        self.assertIn("antigravity", out(agy(3, 3), owned))
        self.assertIn("antigravity", out(agy(3, 3), unowned))

    def test_fallback_evidence_holds_at_every_level(self):
        # Code review of PR 418: merge does not know the level, so a level-bound rule that reads another pool keeps
        # Antigravity reachable for the fallback, as routing at that level would.
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        reset = (current + timedelta(hours=1)).isoformat()
        agy = [f"Quota agy/default: measured {current.isoformat()}; gemini 5h: 3% remaining, resets {reset}; "
               f"claude-gpt 5h: 60% remaining, resets {reset}"]
        plain = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n- codex: levels 1-5\n"
                 "- antigravity: levels 1-5; roles code-review, security-review\n")
        ruled = plain.replace("roles code-review", "models claude-opus-5-5-high for code-review, levels 4-5; roles code-review")
        self.assertIn("antigravity", out_from(agy, current, {"agy": {"default"}}, text=plain, kinds=("code",)))
        self.assertNotIn("antigravity", out_from(agy, current, {"agy": {"default"}}, text=ruled, kinds=("code",)))

    def test_unconfigured_installs_and_a_broken_config(self):
        # An install the quota config does not record is no evidence (routing-resolver.md 12); a config that turns
        # the probe on but cannot be read refuses instead of passing for a missing one.
        from datetime import datetime, timezone, timedelta
        current = datetime.now(timezone.utc)
        line = (f"Quota codex/default: measured {current.isoformat()}; codex 5h: 79% remaining, resets "
                f"{(current + timedelta(hours=2)).isoformat()}; codex weekly: 2% remaining, resets "
                f"{(current + timedelta(days=1)).isoformat()}")
        self.assertEqual(out_from([line], current, {}), set())
        self.assertEqual(out_from([line], current, {"codex": {"default"}}), {"codex"})
        import quota_probe
        self.installs = {}
        with patch.object(quota_probe.dr, "read_data", return_value=b"## Quota probe\n\n- Quota probe: on\n"), \
                patch.object(quota_probe, "canonical_config", self.real_config):
            with self.assertRaises(ValueError):
                quota_probe.configured_labels(strict=True)
            ok, lines = self.evaluate()
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: fallback evidence cannot be read", lines)
        with patch.object(quota_probe.dr, "read_data", side_effect=FileNotFoundError), \
                patch.object(quota_probe, "canonical_config", self.real_config):
            self.assertEqual(quota_probe.configured_labels(strict=True), {})
        # Round-2 review of PR 418: one snapshot lists every recorded agent, so an enabled agent still awaiting its
        # confirmation is expected (no reading for it is no evidence), never read as an absent family.
        import hashlib
        digest = hashlib.sha256(b"/opt/x/codex").hexdigest()
        text = ("## Quota probe\n\n- Quota probe: on\n- Date: 2026-11-14\n- Agents: codex, agy\n"
                f"- Executable codex: /opt/x/codex\n- Resolved codex: /opt/x/codex\n- Resolved digest codex: {digest}\n")
        with patch.object(quota_probe.dr, "read_data", return_value=text.encode()), \
                patch.object(quota_probe, "canonical_config", self.real_config):
            self.assertEqual(set(quota_probe.canonical_config()), {"codex"})
            self.assertEqual(quota_probe.configured_labels(strict=True),
                             {"codex": {"default"}, "antigravity": {"default"}})
        # A strict read takes a cache of the wrong shape as a failure; a status read still takes it as no reading.
        with patch.object(quota_probe, "read_json", return_value={"codex": []}):
            self.assertEqual(quota_probe.read_cache(None), {})
            with self.assertRaises(ValueError):
                quota_probe.read_cache(None, strict=True)
        # Round-10 review of PR 418: a cache that breaks what the parser guarantees (Claude: one `session` and one
        # `week-all`; Codex: one pool per window) is contradictory, so a strict read refuses it; legitimate repeats
        # (Claude `week-model`, Codex's 5h and weekly pools, Antigravity buckets) stay valid.
        later = "2999-01-01T00:00:00Z"
        def entry(agent, groups):
            return {agent: {"default": {"measured": "2026-01-01T00:00:00Z", "source": quota_probe.SOURCES[agent],
                                        "groups": [{"name": n, "window": w, "remaining_fraction": f, "reset_time": later}
                                                   for n, w, f in groups]}}}
        for bad in (entry("claude", [("week-all", "weekly", .05), ("week-all", "weekly", .9)]),
                    entry("claude", [("session", "5h", .05), ("session", "5h", .9)]),
                    entry("codex", [("codex", "weekly", .05), ("codex", "weekly", .9)])):
            with self.subTest(bad=bad), patch.object(quota_probe, "read_json", return_value=bad):
                self.assertEqual(quota_probe.read_cache(None), {})
                with self.assertRaises(ValueError):
                    quota_probe.read_cache(None, strict=True)
        for good in (entry("claude", [("session", "5h", .5), ("week-all", "weekly", .5),
                                      ("week-model", "weekly", .5), ("week-model", "weekly", .4)]),
                     entry("codex", [("codex", "5h", .05), ("codex", "weekly", .9)]),
                     entry("agy", [("gemini", "weekly", .05), ("gemini", "weekly", .9)])):
            with self.subTest(good=good), patch.object(quota_probe, "read_json", return_value=good):
                self.assertEqual(quota_probe.read_cache(None, strict=True), good)

    def test_a_weekly_floor_suffix_neither_hides_nor_creates_evidence(self):
        iso = self.iso
        from datetime import timedelta
        line = f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; week 7d: %d%% remaining, resets {iso(timedelta(days=1))}; weekly floor 15%%"
        self.out = [line % 2, self.out[1]]
        self.assertTrue(self.evaluate()[0])
        self.out = [line % 12, self.out[1]]  # under the user's floor, but above the evidence line
        self.assertFalse(self.evaluate()[0])

    def test_the_fallback_runs_whatever_routing_picks(self):
        # Routing picks codex because codex has no reading: the fallback still runs and refuses.
        self.out = [self.out[1]]
        ok, lines = self.evaluate(families=fam("claude", posted={"codex"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: no evidence that codex is out", lines)
        self.assertFalse(any("different family" in line for line in lines), lines)

    def test_zcode_reviews_of_a_claude_pull_request_count_as_independent(self):
        ok, lines = mc.evaluate(self.data("Reviewer: zcode"), lambda who: who in WRITERS, adopted=False,
                                independent=True, families=fam("claude", posted={"zcode"}))
        self.assertTrue(ok, lines)
        self.assertIn("ok    independent code review: different family (zcode)", lines)

    def test_a_fallback_marker_without_the_flag_blocks(self):
        ok, lines = mc.evaluate(self.data(), lambda who: who in WRITERS, adopted=False, independent=True,
                                families=fam("claude", posted={"codex"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK independent code review: a same-family fallback marker needs --fallback-family", lines)

    def test_a_fallback_marker_of_any_family_without_the_flag_blocks(self):
        # The refusal reads the one family list, `zcode` included.
        ok, lines = mc.evaluate(self.data(mc.fallback_line("zcode")), lambda who: who in WRITERS, adopted=False,
                                independent=True, families=fam("claude", posted={"codex"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK independent code review: a same-family fallback marker needs --fallback-family", lines)

    def test_an_unmeasured_matrix_codex_install_refuses_the_fallback(self):
        # Codex review of PR 420: a depleted default never stands in for a matrix-listed extra Codex install.
        from datetime import timedelta
        import review_config
        matrix = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n- claude: levels 1-5\n"
                  "- codex: levels 1-5; roles code-review, security-review\n- codexfinos: levels 1-5\n"
                  "- antigravity: levels 1-5\n")
        with patch.object(review_config, "host_text", return_value=RECORDED_FALLBACK + matrix):
            ok, lines = self.evaluate()  # only the default is recorded and measured
            self.assertFalse(ok)
            self.assertIn("BLOCK same-family review: no evidence that codex is out", lines)
            self.installs["codex"] = {"configs": {"default": None, "finos": "/synthetic/finos"}}
            self.assertFalse(self.evaluate()[0])  # recorded, but no reading of finos
            self.out.append(f"Quota codex/finos: measured {self.iso(timedelta(minutes=-5))}; week 7d: 3% remaining, "
                            f"resets {self.iso(timedelta(days=1))}")
            ok, lines = self.evaluate()  # both installs depleted
            self.assertTrue(ok, lines)

    def test_partial_or_unknown_evidence_refuses(self):
        from datetime import timedelta
        iso = self.iso
        # Two configured codex installs, only one reading: codex is not shown out.
        self.installs["codex"] = {"configs": {"default": None, "work": None}}
        self.assertFalse(self.evaluate()[0])
        self.installs["codex"] = {"configs": {"default": None}}
        # A pool segment that does not parse is no evidence.
        self.out = [f"Quota codex/default: measured {iso(timedelta(minutes=-5))}; week 7d: 2% remaining, resets "
                    f"{iso(timedelta(days=1))}; garbled", self.out[1]]
        self.assertFalse(self.evaluate()[0])
        import review_config
        for present in (set(), {"codex", "antigravity"}):
            with self.subTest(present=present), patch.object(review_config, "present_families", return_value=present):
                self.assertFalse(self.evaluate()[0])
        for files in ([], [{"filename": ""}], ["docs/notes.md"], None):
            with self.subTest(files=files):
                self.files = files
                self.assertFalse(self.evaluate()[0])

    def test_no_fallback_flag_keeps_the_same_family_block(self):
        ok, lines = mc.evaluate(self.data(), lambda who: who in WRITERS, adopted=False, independent=True,
                                families=self.FAMILIES)
        self.assertFalse(ok)
        self.assertFalse(any("same-family review" in line for line in lines))

    def test_the_fallback_never_replaces_head_reviews_or_checks(self):
        self.assertFalse(self.evaluate(pr(comments=[], body=self.data()["body"]))[0])
        self.assertFalse(self.evaluate(dict(self.data(), statusCheckRollup=[]))[0])

    def test_the_enforcer_list_names_the_away_and_review_enforcers(self):
        # Frozen here since afk.py's own copy went with `strict` (docs/specs/afk-one-mode.md).
        self.assertLessEqual({"afk.py", "away_lease.py", "afk_stop_hook.py", "afk_permit_hook.py", "merge_check.py",
                              "afk_overlay.py", "project_store.py"}, mc.ENFORCERS)

    def test_cli_needs_independent(self):
        import contextlib
        import io
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(mc.main(["7", "--repo", "acme/demo", "--fallback-family", "claude"]), 2)


class RecordedSecurityFallbackTest(unittest.TestCase):
    """Owner decision 17/11/2026: outside a lease, the recorded `## Reviews` choice runs the strict fallback without
    its router-trigger condition; quota evidence, the exact fallback line and the two-model rule still apply."""
    FAMILIES = SameFamilyFallbackTest.FAMILIES
    LINE = SameFamilyFallbackTest.LINE
    setUp = SameFamilyFallbackTest.setUp
    data = SameFamilyFallbackTest.data
    evaluate = SameFamilyFallbackTest.evaluate
    RECORDED = RECORDED_FALLBACK

    def outside(self, text=None):
        import away_lease
        import review_config
        for p in (patch.object(away_lease, "live_lease", return_value=None),
                  patch.object(review_config, "host_text", return_value=self.RECORDED if text is None else text)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_recorded_choice_grants_with_every_other_family_out(self):
        self.outside()
        for trigger in ("none", "security", "permission", "privacy"):
            with self.subTest(trigger=trigger):
                ok, lines = self.evaluate(self.data(trigger=trigger))
                self.assertTrue(ok, lines)
                self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security "
                              "fallback: no other family reachable (antigravity, codex)", lines)
        ok, lines = self.evaluate(pr(comments=self.data()["comments"], body="no marker"))
        self.assertTrue(ok, lines)

    def test_a_live_lease_takes_the_lease_fallback_whatever_the_trigger(self):
        import away_lease
        import review_config
        with patch.object(away_lease, "live_lease", return_value={"start": 1}), \
                patch.object(review_config, "read_roles", return_value={"judge": "host"}):
            for trigger in ("security", "permission", "privacy"):
                with self.subTest(trigger=trigger):
                    ok, lines = self.evaluate(self.data(trigger=trigger))
                    self.assertTrue(ok, lines)
                    self.assertIn("ok    same-family review: open lease: code same family; security same family", lines)

    def test_without_the_recorded_yes_outside_a_lease_refuses(self):
        import away_lease
        import review_config
        for text in ("", "synthetic", "## Reviews\n- Same-family security fallback: no (2026-11-17)\n",
                     "## Reviews\n- Same-family security fallback: yes\n",
                     "## Reviews\n- Same-family security fallback: yes (2999-01-01)\n",
                     "## Reviews\n- Same-family security fallback: yes (2026-02-30)\n",
                     "## Reviews\n- Same-family security fallback: Yes (2026-11-17)\n",
                     self.RECORDED + "- Same-family security fallback: yes (2026-11-17)\n",
                     "## Afk\n- Same-family security fallback: yes (2026-11-17)\n",
                     self.RECORDED + "## Reviews\n"):
            with self.subTest(text=text):
                with patch.object(away_lease, "live_lease", return_value=None), \
                        patch.object(review_config, "host_text", return_value=text):
                    ok, lines = self.evaluate()
                self.assertFalse(ok)
                self.assertIn("BLOCK same-family review: no live away lease", lines)

    def test_a_family_without_a_matrix_line_never_counts(self):
        # Routing never picks a present family with no line in a usable matrix, so the fallback needs no evidence
        # that it is out (`review_config.review_families`); a listed family with no review role still needs it.
        import review_config
        matrix = ("## Assignment matrix\n\n- Consent: yes (2026-11-19)\n- Judge: host\n"
                  "- codex: levels 1-5; roles code-review, security-review\n- claudework: levels 1-5\n")
        self.outside(self.RECORDED + matrix)
        self.out = [self.quota[0]]  # only codex is out; antigravity has no evidence
        with patch.object(review_config, "present_families", return_value={"claude", "codex", "antigravity"}):
            ok, lines = self.evaluate()
            self.assertTrue(ok, lines)
            self.assertIn("ok    same-family review: outside a lease, by the recorded same-family security "
                          "fallback: no other family reachable (codex)", lines)
            self.outside(self.RECORDED + matrix + "- antigravity: levels 1-2\n")
            ok, lines = self.evaluate()
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: no evidence that antigravity is out", lines)

    def test_every_other_condition_still_applies(self):
        self.outside()
        self.out = [self.quota[0]]  # antigravity has no evidence of being out
        ok, lines = self.evaluate()
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: no evidence that antigravity is out", lines)
        self.out = list(self.quota)
        self.assertFalse(self.evaluate(family="codex")[0])  # not the author's family
        for second in ("", "Reviewer: claude", self.LINE + "x"):
            with self.subTest(second=second):
                self.assertFalse(self.evaluate(self.data(second))[0])
        self.files = [{"filename": "skills/review-gate/scripts/merge_check.py"}]
        self.assertFalse(self.evaluate(self.data(self.LINE + " model=opus-5"))[0])  # an enforcer change, one model

    def test_the_reader_takes_only_the_exact_line(self):
        import datetime
        import review_config
        today = datetime.date(2026, 11, 17)
        self.assertTrue(review_config.security_fallback(self.RECORDED, today))
        self.assertTrue(review_config.security_fallback("```\n## Reviews\n```\n" + self.RECORDED, today))
        self.assertFalse(review_config.security_fallback(self.RECORDED, datetime.date(2026, 11, 16)))
        self.assertFalse(review_config.security_fallback(self.RECORDED.replace("yes", "no"), today))


class OpenLeaseFallbackTest(SameFamilyFallbackTest):
    """docs/specs/afk-autonomy.md D and acceptance 7: under a live lease (one mode since 0.3.3,
    docs/specs/afk-one-mode.md) the fallback needs only the lease, an author family and, on each kind, the fallback
    line or a marker naming another family with its posting record (routing-resolver.md decision 9: the role no
    longer supplies the family)."""
    FAMILIES = fam("claude", posted={"codex", "claude"})

    def setUp(self):
        super().setUp()
        import away_lease
        import review_config
        for patcher in (patch.object(away_lease, "live_lease", return_value={"start": 1}),
                        patch.object(review_config, "host_text", return_value="synthetic")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.roles = {"judge": "host"}
        patcher = patch.object(review_config, "read_roles", side_effect=lambda text: self.roles)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.out = []  # no quota reading at all

    def test_all_five_conditions_pass(self):
        ok, lines = self.evaluate()
        self.assertTrue(ok, lines)
        self.assertIn("ok    same-family review: open lease: code same family; security same family", lines)

    def test_each_router_trigger_and_an_enforcer_change_pass_without_quota_evidence(self):
        for trigger in mc.TRIGGERS:
            with self.subTest(trigger=trigger):
                ok, lines = self.evaluate(self.data(trigger=trigger))
                self.assertTrue(ok, lines)
        for name in ("skills/delegate/scripts/afk.py", "skills/review-gate/scripts/merge_check.py", "CLAUDE.md"):
            with self.subTest(name=name):
                self.files = [{"filename": name}]
                ok, lines = self.evaluate(self.data(self.LINE))  # one model, no model named
                self.assertTrue(ok, lines)

    def test_a_codex_code_review_with_a_same_family_security_review(self):
        self.roles = {"judge": "host", "code review": "codex", "security review": "claude"}
        data = pr(comments=[comment(marker("code", "APPROVE") + "\nReviewer: codex model=x"),
                            comment(marker("security", "APPROVE") + "\n" + self.LINE)], body=ROUTED)
        ok, lines = self.evaluate(data)
        self.assertTrue(ok, lines)
        self.assertIn("ok    same-family review: open lease: code by codex; security same family", lines)
        # The role alone no longer names the family, and the named family needs its posting record.
        data["comments"][0] = comment(marker("code", "APPROVE") + "\nreport by codex")
        self.assertFalse(self.evaluate(data)[0])
        data["comments"][0] = comment(marker("code", "APPROVE") + "\nReviewer: codex model=x")
        ok, lines = self.evaluate(data, families=fam("claude"))
        self.assertFalse(ok)
        self.assertIn("BLOCK same-family review: code marker has no accepted codex review dispatch at this head", lines)
        # The security kind's role is the author's own family: its marker without the line refuses.
        data["comments"][1] = comment(marker("security", "APPROVE") + "\nreport")
        self.assertFalse(self.evaluate(data)[0])

    def test_each_failed_condition_blocks(self):
        import away_lease
        with patch.object(away_lease, "live_lease", return_value=None):
            ok, lines = self.evaluate()
            self.assertFalse(ok)
            self.assertIn("BLOCK same-family review: no live away lease", lines)
        with patch.object(away_lease, "live_lease", side_effect=OSError):
            self.assertFalse(self.evaluate()[0])
        self.assertFalse(self.evaluate(family="codex")[0])  # not the author's family
        for second in ("", "report", "Reviewer: claude", self.LINE + "x", "x " + self.LINE,
                       "Reviewer: codex (same family as the author; no other family reachable)"):
            with self.subTest(second=second):
                self.assertFalse(self.evaluate(self.data(second))[0])
        # A marker naming another family's fallback line never counts through a role.
        self.roles = {"judge": "host", "code review": "codex", "security review": "codex"}
        self.assertFalse(self.evaluate(self.data("Reviewer: codex (same family as the author; no other family reachable)"))[0])
        self.roles = {"judge": "host", "code review": "zcode-x", "security review": "claude"}
        self.assertFalse(self.evaluate(pr(comments=[comment(marker("code", "APPROVE") + "\nreport"),
                                                    comment(marker("security", "APPROVE") + "\n" + self.LINE)],
                                          body=ROUTED))[0])

    def test_a_line_naming_another_family_than_the_role_refuses(self):
        # A same-family line that is not the exact fallback line never counts as the configured role's review.
        self.roles = {"judge": "host", "code review": "codex", "security review": "claude"}
        # Case, spacing and compatibility forms fold before the name is compared (review of PR 329).
        for second in ("Reviewer: claude", "Reviewer: claude (same family as the author)", self.LINE[:-1],
                       "Reviewer: Claude", "Reviewer:  claude", " Reviewer: claude", "Reviewer:\tCLAUDE",
                       "Reviewer: \uff43\uff4c\uff41\uff55\uff44\uff45", "\uff32eviewer: claude",
                       "Reviewer:claude", "Reviewer: claude\uff3f",
                       # A Cyrillic look-alike letter at either end of the name (LOW of PR 330).
                       "Reviewer: \u0441laude", "Reviewer: claud\u0435", "Reviewer: \u0441odex",
                       # ASCII disguises of a family name (security review of PR 332).
                       "Reviewer: ClaudeCode", "Reviewer: Cl-aude"):
            with self.subTest(second=second):
                data = pr(comments=[comment(marker("code", "APPROVE") + "\n" + second),
                                    comment(marker("security", "APPROVE") + "\n" + self.LINE)], body=ROUTED)
                self.assertFalse(self.evaluate(data)[0])

    def test_a_role_reviewer_may_name_itself(self):
        # A non-author role's marker may carry its own `Reviewer:` line; only a fallback line of another family refuses.
        self.roles = {"judge": "host", "code review": "codex", "security review": "claude"}
        data = pr(comments=[comment(marker("code", "APPROVE") + "\nReviewer: codex, relayed by the coordinator"),
                            comment(marker("security", "APPROVE") + "\n" + self.LINE)], body=ROUTED)
        ok, lines = self.evaluate(data)
        self.assertTrue(ok, lines)

    # The outside-a-lease cases of the parent class do not apply under a lease.
    def test_an_enforcer_or_instruction_change_needs_two_models_of_each_kind(self):
        pass

    def test_two_models_need_two_dispatches_of_those_models(self):
        pass

    def test_instruction_paths_the_review_floor_classes_need_two_models(self):
        pass

    def test_live_evidence_refuses_every_state_it_cannot_read_as_a_success(self):
        pass

    def test_strict_quota_failures_and_the_shared_inventory(self):
        pass

    def test_only_positive_evidence_counts_as_out(self):
        pass

    def test_a_weekly_floor_suffix_neither_hides_nor_creates_evidence(self):
        pass

    def test_one_spent_window_is_evidence_as_it_is_for_routing(self):
        pass

    def test_fallback_evidence_holds_at_every_level(self):
        pass

    def test_unconfigured_installs_and_a_broken_config(self):
        pass

    def test_the_fallback_runs_whatever_routing_picks(self):
        ok, lines = self.evaluate(families=fam("claude", posted={"codex", "claude"}))
        self.assertTrue(ok, lines)

    def test_docs_and_ui_evidence_follows_the_effective_route(self):
        pass

    def test_partial_or_unknown_evidence_refuses(self):
        pass

    def test_an_unmeasured_matrix_codex_install_refuses_the_fallback(self):
        pass


class IndependentMergeTest(unittest.TestCase):
    """docs/specs/routing-resolver.md decision 9: the family a counted marker names, with its posting record."""

    def evaluate(self, families, data=None):
        return mc.evaluate(data or pr(), lambda who: who in WRITERS, adopted=False,
                           independent=True, families=families)

    def test_both_other_family_markers_pass_even_with_shared_login(self):
        for author, reviewer in (("claude", "codex"), ("codex", "antigravity"), ("antigravity", "claude")):
            with self.subTest(author=author, reviewer=reviewer):
                ok, lines = self.evaluate(fam(author, posted={reviewer}), pr(comments=reviewed(reviewer)))
                self.assertTrue(ok, lines)
                self.assertIn(f"ok    independent code review: different family ({reviewer})", lines)

    def test_either_same_family_marker_refuses(self):
        for code, security in (("codex", "codex"), ("codex", "claude"), ("claude", "codex")):
            ok, lines = self.evaluate(fam("codex", posted={code, security}), pr(comments=reviewed(code, security)))
            self.assertFalse(ok)
            self.assertTrue(any("same family" in line for line in lines), lines)

    def test_every_author_family_is_excluded(self):
        ok, lines = self.evaluate(fam("claude", "codex", posted={"codex"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK independent code review: same family as the pull request author", lines)
        self.assertTrue(self.evaluate(fam("claude", "antigravity", posted={"codex"}))[0])

    def test_an_ambiguous_model_field_refuses(self):
        # Round-4 review of PR 418: one valid `model=` field or none; a malformed or repeated one refuses.
        for second in ("Reviewer: codex model=a model=b", "Reviewer: codex model=", "Reviewer: codex model=-x",
                       "Reviewer: codex;model=a model=b", "Reviewer: codex \tmodel=a model=b"):
            with self.subTest(second=second):
                data = pr(comments=[comment(marker("code", "APPROVE") + "\n" + second),
                                    comment(marker("security", "APPROVE") + "\nReviewer: codex")])
                ok, lines = self.evaluate(fam("claude", posted={"codex"}), data)
                self.assertFalse(ok)
                self.assertIn("BLOCK independent code review: its model= field is malformed or repeated", lines)
        self.assertEqual(mc.marker_model("Reviewer: codex model=GPT-6.2"), ("gpt-6.2", None))
        self.assertEqual(mc.marker_model("Reviewer: codex"), (None, None))
        # Round-5 review of PR 418: a field after a semicolon or a tab is read, so a differing model blocks.
        for second in ("Reviewer: codex;model=gpt-z", "Reviewer: codex \tmodel=gpt-z", "Reviewer: codex,model=gpt-z"):
            with self.subTest(second=second):
                self.assertEqual(mc.marker_model(second), ("gpt-z", None))
                data = pr(comments=[comment(marker("code", "APPROVE") + "\n" + second),
                                    comment(marker("security", "APPROVE") + "\nReviewer: codex")])
                cid = mc.comment_id(data["comments"][0])
                families = {"authors": ("claude",), "posted": {"codex"},
                            "reviews": {(cid, "codex"): ("gpt-x", "r1"),
                                        (mc.comment_id(data["comments"][1]), "codex"): (None, "r2")}}
                ok, lines = self.evaluate(families, data)
                self.assertFalse(ok)
                self.assertIn("BLOCK independent code review: the codex dispatch that recorded it ran another model",
                              lines)

    def test_a_marker_counts_only_with_its_own_recorded_comment(self):
        # Round-3 review of PR 418: a dispatch that recorded the code comment does not back the security comment.
        data = pr(comments=reviewed("codex"))
        code, security = (mc.comment_id(c) for c in data["comments"])
        families = {"authors": ("claude",), "posted": {"codex"}, "reviews": {(code, "codex"): (None, "r1")}}
        ok, lines = self.evaluate(families, data)
        self.assertFalse(ok)
        self.assertIn("ok    independent code review: different family (codex)", lines)
        self.assertIn("BLOCK independent security review: no accepted codex review dispatch at this head in the local "
                      "ledger for this marker", lines)
        families["reviews"][(security, "codex")] = ("synthetic", "r1")  # the model the marker names
        self.assertTrue(self.evaluate(families, data)[0])
        other = pr(comments=[data["comments"][0], comment(marker("security", "APPROVE") + "\nReviewer: codex model=gpt-z")])
        families["reviews"] = {(code, "codex"): (None, "r1"), (mc.comment_id(other["comments"][1]), "codex"): ("gpt-y", "r2")}
        ok, lines = self.evaluate(families, other)
        self.assertFalse(ok)
        self.assertIn("BLOCK independent security review: the codex dispatch that recorded it ran another model", lines)

    def test_the_marker_and_the_posting_record_must_agree(self):
        # AC6: the named family needs an accepted review dispatch of that family at the head.
        ok, lines = self.evaluate(fam("claude", posted={"antigravity"}))
        self.assertFalse(ok)
        self.assertIn("BLOCK independent code review: no accepted codex review dispatch at this head in the local "
                      "ledger for this marker", lines)
        for second in ("report", "", "Reviewer: Codex", "Reviewer: \u0441odex", "Reviewer: codexx",
                       "reviewer: codex", " Reviewer: codex"):
            with self.subTest(second=second):
                data = pr(comments=[comment(marker(kind, "APPROVE") + "\n" + second) for kind in ("code", "security")])
                ok, lines = self.evaluate(fam("claude", posted={"codex"}), data)
                self.assertFalse(ok)
                self.assertTrue(any("names no reviewing family" in line for line in lines), lines)
        for second in ("Reviewer: codex", "Reviewer: codex model=x", "Reviewer: codex; relayed by claude",
                       "Reviewer: codex, relayed", "Reviewer: codex (relayed)"):
            with self.subTest(second=second):
                self.assertEqual(mc.reviewer_family(second), "codex")

    def test_a_required_ui_review_needs_an_independent_reviewer(self):
        # Security review of PR 418: every required kind, ui included, is checked for independence.
        ui = lambda second: comment(marker("ui", "APPROVE") + "\n" + second)
        def run_ui(second, families):
            return mc.evaluate(pr(comments=reviewed("codex") + [ui(second)]), lambda who: who in WRITERS,
                               adopted=False, independent=True, families=families,
                               required={"code", "security", "ui"})
        ok, lines = run_ui("Reviewer: antigravity model=x", fam("claude", posted={"codex", "antigravity"}))
        self.assertTrue(ok, lines)
        self.assertIn("ok    independent ui review: different family (antigravity)", lines)
        for second, families in (("report", fam("claude", posted={"codex"})),
                                 ("Reviewer: antigravity model=x", fam("claude", posted={"codex"})),
                                 ("Reviewer: claude model=x", fam("claude", posted={"codex", "claude"}))):
            with self.subTest(second=second):
                ok, lines = run_ui(second, families)
                self.assertFalse(ok)
                self.assertTrue(any(line.startswith("BLOCK independent ui review") for line in lines), lines)

    def test_unknown_family_refuses_and_normal_gate_is_unchanged(self):
        for families in (None, {}, fam(), {"authors": ("unknown",), "posted": set()}, {"authors": ("codex",)},
                         dict(author="codex", code="claude", security="claude")):
            self.assertFalse(self.evaluate(families)[0])
        self.assertTrue(run(pr())[0])

    def test_independence_never_replaces_current_head_reviews_or_checks(self):
        families = fam("claude", posted={"codex"})
        self.assertTrue(self.evaluate(families)[0])
        self.assertFalse(self.evaluate(families, pr(comments=[]))[0])
        self.assertFalse(self.evaluate(families, pr(checks=[]))[0])
        self.assertFalse(self.evaluate(families, pr(comments=[comment(marker("code", "APPROVE", OLD) + "\nReviewer: codex"),
                                                            reviewed("codex")[1]]))[0])

    def test_cli_flag_prints_no_merge_ok_on_same_or_unknown_family(self):
        import contextlib
        import io
        for families, status in ((None, 1), (fam("codex", posted={"codex"}), 1), (fam("claude", posted={"codex"}), 0)):
            output = io.StringIO()
            with patch.object(mc, "gh", return_value=json.dumps(pr())), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "permission", return_value=True), \
                 patch.object(mc, "independent_families", return_value=families), \
                 patch.object(mc, "away_receipt", return_value=False) as receipt, \
                 contextlib.redirect_stdout(output):
                actual = mc.main(["7", "--repo", "acme/demo", "--independent"])
            self.assertEqual(actual, status, output.getvalue())
            self.assertEqual("MERGE OK" in output.getvalue(), status == 0)
            # Only MERGE OK with --independent records a receipt for the away lease.
            if status == 0:
                receipt.assert_called_once_with("acme/demo", "7", pr()["headRefOid"])
            else:
                receipt.assert_not_called()

    def test_merge_ok_prints_the_receipt_line_only_when_one_was_recorded(self):
        import contextlib
        import io
        families = fam("claude", posted={"codex"})
        for recorded in (True, False):
            output = io.StringIO()
            with patch.object(mc, "gh", return_value=json.dumps(pr())), \
                 patch.object(mc, "adoption_at", return_value=(False, False)), \
                 patch.object(mc, "permission", return_value=True), \
                 patch.object(mc, "independent_families", return_value=families), \
                 patch.object(mc, "away_receipt", return_value=recorded), \
                 contextlib.redirect_stdout(output):
                self.assertEqual(mc.main(["7", "--repo", "acme/demo", "--independent"]), 0)
            self.assertEqual("receipt: recorded for the away lease" in output.getvalue(), recorded)

    def test_away_receipt_names_the_casefolded_target_and_fails_closed(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import away_lease
        with patch.object(away_lease, "record_merge_ok", return_value=True) as record:
            self.assertTrue(mc.away_receipt("Acme/Demo.GIT", "7", "c" * 40))
        self.assertEqual(record.call_args.args[:3], ("github.com/acme/demo", 7, "c" * 40))
        with patch.object(away_lease, "record_merge_ok", side_effect=OSError("disk")):
            self.assertFalse(mc.away_receipt("acme/demo", "7", "c" * 40))
        with patch.object(away_lease, "live_lease", return_value=None):
            self.assertFalse(away_lease.record_merge_ok("github.com/acme/demo", 7, "c" * 40, 1.0))

    def test_resolver_reads_the_ledger_never_a_routing_pick(self):
        # AC6: the answer comes from the author families and the posting records alone, so a quota reading or a role
        # change between two runs cannot change the verdict for an unchanged comment.
        sys.path.insert(0, str(SCRIPT.parent))
        import review_route
        data = dict(pr(), baseRefOid=BASE)
        # Round 15 of PR 418: both checks read one ledger snapshot.
        snapshot = patch.object(review_route, "read_ledger", return_value="SNAPSHOT")
        snapshot.start()
        self.addCleanup(snapshot.stop)
        with patch.object(review_route, "author_families", return_value=("codex",)) as authors, \
             patch.object(review_route, "posted_reviews", return_value={(5, "claude"): (None, "r1")}) as posted, \
             patch.object(review_route, "route", side_effect=AssertionError("routing is not evidence")), \
             patch.object(review_route, "review_states", side_effect=AssertionError("quota is not evidence")):
            self.assertEqual(mc.independent_families(data), {"authors": ("codex",), "posted": {"claude"},
                                                             "reviews": {(5, "claude"): (None, "r1")}})
            self.assertEqual(authors.call_args.kwargs, dict(base=BASE, head=HEAD))
            self.assertEqual(authors.call_args.args[1], "SNAPSHOT")
            posted.assert_called_once_with(HEAD, "SNAPSHOT")
        with patch.object(review_route, "author_families", side_effect=ValueError("unverified ledger author")):
            self.assertIsNone(mc.independent_families(data))
        for answer in ((), ("gemini",)):
            with patch.object(review_route, "author_families", return_value=answer), \
                    patch.object(review_route, "posted_reviews", return_value={}):
                self.assertIsNone(mc.independent_families(data))
        with patch.object(review_route, "author_families", return_value=("codex",)), \
                patch.object(review_route, "posted_reviews", side_effect=OSError("ledger")):
            self.assertIsNone(mc.independent_families(data))


class LocalReceiptTest(unittest.TestCase):
    """The local receipt stands in for hosted checks only when the mode is on and repository, head and digest match."""

    def setUp(self):
        from tests.data_root_fixture import account
        root = Path(__file__).resolve().parent.parent
        scratch = root / ".finolabs/tmp"  # git-ignored; keeps test files inside the checkout
        scratch.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.home = account(self, base / "home")
        env = patch.dict(os.environ, {"HOME": str(self.home)}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.host = self.home / ".finolabs/vibecode/host.md"
        self.host.parent.mkdir(parents=True, exist_ok=True)
        self.base = base
        self.repo = self.init(base / "repo", "https://github.com/acme/demo.git")
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        scripts = root / "skills/review-gate/scripts"
        for name in ("checks_list", "project_progress"):
            loaded = importlib.util.spec_from_file_location(name + "_for_receipt", scripts / (name + ".py"))
            module = importlib.util.module_from_spec(loaded)
            loaded.loader.exec_module(module)
            setattr(self, {"checks_list": "cl", "project_progress": "project"}[name], module)
        self.code = self.project.repository_code(self.repo)
        self.checks = [("lint", ["make", "lint"]), ("test", ["make", "test"])]
        self.store(self.checks, receipt=True)

    def git(self, folder, *argv):
        env = {"HOME": str(self.home), "PATH": os.defpath + ":/usr/local/bin:/opt/homebrew/bin",
               "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", *argv], cwd=folder, env=env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def init(self, folder, origin=None):
        folder.mkdir(parents=True)
        self.git(folder, "init", "-q", "-b", "main")
        self.git(folder, "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.com",
                 "commit", "-q", "--allow-empty", "-m", "Start")
        if origin:
            self.git(folder, "remote", "add", "origin", origin)
        return folder

    def store(self, checks, receipt):
        self.store_file(checks, receipt)

    def receipt(self, head=HEAD, checks=None, code=None):
        record = self.cl.write_receipt(self.code, head, self.cl.list_digest(checks or self.checks))
        if code:
            path = self.home / ".finolabs/vibecode/state/checks-receipts" / self.code / (head + ".json")
            path.write_text(json.dumps(dict(record, code=code)))

    def evaluate(self, data, repo="acme/demo"):
        return mc.evaluate(data, lambda who: who in WRITERS, adopted=False, local_receipt=mc.local_receipt, repo=repo)

    def checks_line(self, lines):
        return next(line for line in lines if "checks:" in line)

    def test_a_matching_receipt_stands_in_for_missing_or_failing_hosted_checks(self):
        self.receipt()
        for rollup in ([], [{"name": "validate", "conclusion": "FAILURE"}]):
            with self.subTest(rollup=rollup):
                ok, lines = self.evaluate(pr(checks=rollup))
                self.assertTrue(ok, lines)
                self.assertEqual(self.checks_line(lines), f"ok    checks: local receipt ({HEAD[:12]})")

    def test_a_receipt_at_another_head_does_not_count(self):
        self.receipt(head=OLD)
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported; local receipt: no local receipt")

    def test_each_mismatch_blocks_as_today_and_says_which(self):
        cases = {
            "another check list": dict(checks=[("lint", ["make", "lint"])]),
            "another repository": dict(code="0" * 8 if self.code != "0" * 8 else "1" * 8),
        }
        for reason, args in cases.items():
            with self.subTest(reason):
                self.receipt(**args)
                ok, lines = self.evaluate(pr(checks=[]))
                self.assertFalse(ok)
                self.assertEqual(self.checks_line(lines),
                                 f"BLOCK checks: none reported; local receipt: local receipt is for {reason}")

    def test_no_or_an_invalid_receipt_blocks(self):
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported; local receipt: no local receipt")
        self.receipt()
        path = self.home / ".finolabs/vibecode/state/checks-receipts" / self.code / (HEAD + ".json")
        path.write_text('{"kind": "checks"}')
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertIn("local receipt unreadable or invalid", self.checks_line(lines))

    def test_with_the_mode_off_nothing_changes(self):
        self.receipt()
        self.store(self.checks, receipt=False)
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")
        self.assertEqual(lines, run(pr(checks=[]))[1])

    def test_an_invalid_project_file_is_mode_off(self):
        import hashlib
        self.receipt()
        raw = json.dumps({"version": 1, "checks": [{"name": "test", "argv": ["sh", "-c", "x"]}],
                          "local_receipt": True}).encode()
        (self.repo / ".finolabs/vibecode/checks.json").write_bytes(raw)
        self.cl.write_approved(self.code, hashlib.sha256(raw).hexdigest(),
                                  self.cl.store.identity_digest(self.cl.layout(self.repo)[0]))
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")

    def store_file(self, checks, receipt, approve=True):
        import hashlib
        raw = self.cl.render_project([[name, argv] for name, argv in checks], receipt)
        folder = self.repo / ".finolabs/vibecode"
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        (folder / "checks.json").write_bytes(raw)
        os.chmod(folder / "checks.json", 0o600)
        if approve:
            self.cl.write_approved(self.code, hashlib.sha256(raw).hexdigest(),
                                  self.cl.store.identity_digest(self.cl.layout(self.repo)[0]))

    def test_a_legacy_section_never_turns_the_mode_on(self):
        (self.repo / ".finolabs/vibecode/checks.json").unlink()
        self.cl.remove_approved(self.code)
        lines = "".join("- %s: %s = %s\n" % (self.code, name, json.dumps(argv, separators=(",", ":")))
                        for name, argv in self.checks)
        self.host.write_text("# Host\n\n## Checks\n\n" + lines + "- %s: local-receipt = on\n" % self.code)
        self.receipt()
        self.assertFalse(self.cl.receipt_mode(self.code, root=self.repo))
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")

    def test_an_unapproved_project_file_is_mode_off(self):
        self.store_file(self.checks, receipt=True, approve=False)
        self.cl.remove_approved(self.code)
        self.receipt()
        ok, lines = self.evaluate(pr(checks=[]))
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines), "BLOCK checks: none reported")

    def test_passing_hosted_checks_ignore_the_receipt(self):
        def never(head, repo):
            raise AssertionError("receipt read while hosted checks pass")
        ok, lines = mc.evaluate(pr(), lambda who: who in WRITERS, adopted=False, local_receipt=never, repo="acme/demo")
        self.assertTrue(ok, lines)
        self.assertEqual(self.checks_line(lines), "ok    checks: all passed")

    def test_running_hosted_checks_are_never_replaced_by_the_receipt(self):
        self.receipt()
        def never(head, repo):
            raise AssertionError("receipt read while hosted checks are running")
        for check in ({"name": "validate", "status": "IN_PROGRESS", "conclusion": None},
                      {"name": "validate", "status": "QUEUED", "conclusion": ""},
                      {"context": "legacy", "state": "PENDING"}):
            with self.subTest(check=check):
                ok, lines = mc.evaluate(pr(checks=[check]), lambda who: who in WRITERS, adopted=False,
                                        local_receipt=never, repo="acme/demo")
                self.assertFalse(ok)
                self.assertTrue(self.checks_line(lines).startswith("BLOCK checks: "), lines)
                self.assertTrue(self.checks_line(lines).endswith(
                    "; local receipt: not used while hosted checks are still running"), lines)

    def test_outside_a_repository_the_mode_is_off(self):
        os.chdir(self.home)
        self.receipt()
        self.assertIsNone(mc.local_receipt(HEAD, "acme/demo"))

    # The receipt is bound to the repository the merge check targets

    def test_another_repository_sharing_the_head_is_not_satisfied_by_this_receipt(self):
        other = self.init(self.base / "other", "https://github.com/acme/other.git")
        self.assertNotEqual(self.project.repository_code(other), self.code)
        self.receipt()  # mode on, list and receipt for repository A (acme/demo) only
        ok, lines = self.evaluate(pr(checks=[]), repo="acme/other")  # run from A against B
        self.assertFalse(ok)
        self.assertEqual(self.checks_line(lines),
                         "BLOCK checks: none reported; local receipt: checkout is not acme/other")

    def test_a_linked_worktree_of_the_same_repository_matches(self):
        linked = self.base / "linked"
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(linked))
        self.assertEqual(self.project.repository_code(linked), self.code)
        self.receipt()
        os.chdir(linked)
        ok, lines = self.evaluate(pr(checks=[]), repo="ACME/Demo")
        self.assertTrue(ok, lines)
        self.assertEqual(self.checks_line(lines), f"ok    checks: local receipt ({HEAD[:12]})")

    def test_each_github_remote_form_is_parsed(self):
        forms = ("https://github.com/acme/demo", "https://github.com/acme/demo.git", "https://github.com/acme/demo/",
                 "git" "@github.com:acme/demo.git", "git" "@github.com:acme/demo", "ssh://git" "@github.com/acme/demo.git",
                 "https://GitHub.com/Acme/Demo.git")
        for url in forms:
            with self.subTest(url):
                self.assertEqual(mc.origin_repository(url), ("acme", "demo"))
        for url in ("https://gitlab.com/acme/demo.git", "https://github.com.evil.example/acme/demo",
                    "https://github.com/acme/demo/extra", "file:///tmp/acme/demo", "git" "@github.com:acme",
                    "https://user" "@github.com/acme/demo", "", "https://github.com/acme/..", "https://github.com/acme/.git"):
            with self.subTest(url):
                self.assertIsNone(mc.origin_repository(url))

    def test_a_missing_odd_or_ambiguous_origin_is_not_consulted(self):
        self.receipt()
        cases = {
            "missing": lambda: self.git(self.repo, "remote", "remove", "origin"),
            "not github": lambda: self.git(self.repo, "remote", "set-url", "origin", "https://gitlab.com/acme/demo.git"),
            "two urls": lambda: self.git(self.repo, "config", "--add", "remote.origin.url", "git" "@github.com:acme/fork.git"),
        }
        for name, change in cases.items():
            with self.subTest(name):
                try:
                    change()
                    ok, lines = self.evaluate(pr(checks=[]))
                    self.assertFalse(ok)
                    self.assertEqual(self.checks_line(lines),
                                     "BLOCK checks: none reported; local receipt: checkout is not acme/demo")
                finally:
                    subprocess.run(["git", "-C", str(self.repo), "remote", "remove", "origin"], capture_output=True)
                    self.git(self.repo, "remote", "add", "origin", "https://github.com/acme/demo.git")

    def test_the_effective_origin_decides_not_the_raw_config_value(self):
        self.receipt()
        fork = "https://github.com/acme/fork.git"
        included = self.base / "included.gitconfig"
        included.write_text('[remote "origin"]\n\turl = ' + fork + "\n")

        def worktree_url():
            linked = self.base / "wt-config"
            self.git(self.repo, "worktree", "add", "-q", "--detach", str(linked))
            self.git(self.repo, "config", "extensions.worktreeConfig", "true")
            self.git(linked, "config", "--worktree", "remote.origin.url", fork)
            os.chdir(linked)
        cases = {
            "insteadOf to a fork": lambda: self.git(self.repo, "config", "url." + fork + ".insteadOf",
                                                    "https://github.com/acme/demo.git"),
            "push url differs": lambda: self.git(self.repo, "config", "remote.origin.pushurl", fork),
            "second url from an include": lambda: self.git(self.repo, "config", "include.path", str(included)),
            "worktree-specific url": worktree_url,
        }
        for name, change in cases.items():
            with self.subTest(name):
                try:
                    change()
                    ok, lines = self.evaluate(pr(checks=[]))
                    self.assertFalse(ok)
                    self.assertEqual(self.checks_line(lines),
                                     "BLOCK checks: none reported; local receipt: checkout is not acme/demo")
                finally:
                    os.chdir(self.repo)
                    for key in ("url." + fork + ".insteadOf", "remote.origin.pushurl", "include.path",
                                "extensions.worktreeConfig"):
                        subprocess.run(["git", "-C", str(self.repo), "config", "--unset-all", key], capture_output=True)
                    subprocess.run(["git", "-C", str(self.repo), "worktree", "remove", "--force",
                                    str(self.base / "wt-config")], capture_output=True)

    def test_matching_fetch_and_push_urls_in_other_forms_match(self):
        self.receipt()
        self.git(self.repo, "remote", "set-url", "origin", "git" "@github.com:Acme/Demo.git")
        self.git(self.repo, "config", "remote.origin.pushurl", "ssh://git" "@github.com/acme/demo.git")
        ok, lines = self.evaluate(pr(checks=[]), repo="acme/DEMO")
        self.assertTrue(ok, lines)

    def test_main_binds_the_receipt_to_the_repo_argument(self):
        seen = []

        def spy(head, repo):
            seen.append((head, repo))
            return False, "spied"
        data = dict(pr(checks=[]), baseRefOid=OLD)
        with patch.object(mc, "gh", return_value=json.dumps(data)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", return_value=True), \
                patch.object(mc, "local_receipt", spy), \
                patch("sys.stdout", new_callable=__import__("io").StringIO):
            self.assertEqual(mc.main(["7", "--repo", "acme/other"]), 1)
        self.assertEqual(seen, [(HEAD, "acme/other")])



class CiContextTest(unittest.TestCase):
    """--ci-context: the hosted merge-check status ignores itself, accepts BLOCKED, waits with exit 3."""

    def main(self, data, *extra):
        data = dict(data, baseRefOid=OLD)
        out = __import__("io").StringIO()
        receipts = []
        with patch.object(mc, "gh", return_value=json.dumps(data)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", return_value=True), \
                patch.object(mc, "local_receipt", lambda head, repo: receipts.append(head) or (True, "x")), \
                patch("sys.stdout", out):
            code = mc.main(["7", "--repo", "acme/demo", *extra])
        return code, out.getvalue(), receipts

    def test_own_failing_status_is_ignored_and_blocked_state_accepted(self):
        checks = [{"name": "validate", "conclusion": "SUCCESS"}, {"context": "merge-check", "state": "FAILURE"}]
        code, out, _ = self.main(pr(checks=checks, merge_state="BLOCKED"), "--ci-context", "merge-check")
        self.assertEqual(code, 0, out)
        self.assertIn("MERGE OK", out)
        code, out, _ = self.main(pr(checks=checks, merge_state="BLOCKED"))
        self.assertEqual(code, 1, out)

    def test_other_running_check_is_pending_and_failures_still_block(self):
        running = [{"name": "validate", "status": "IN_PROGRESS"}, {"context": "merge-check", "state": "PENDING"}]
        code, out, _ = self.main(pr(checks=running, merge_state="BLOCKED"), "--ci-context", "merge-check")
        self.assertEqual(code, 3, out)
        self.assertIn("MERGE PENDING", out)
        failed = [{"name": "validate", "conclusion": "FAILURE"}]
        self.assertEqual(self.main(pr(checks=failed), "--ci-context", "merge-check")[0], 1)
        code, out, _ = self.main(pr(comments=[], checks=[{"name": "validate", "conclusion": "SUCCESS"}]),
                                 "--ci-context", "merge-check")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.main(pr(merge_state="BEHIND"), "--ci-context", "merge-check")[0], 1)

    def test_no_local_receipt_and_bad_flags_refuse(self):
        code, out, receipts = self.main(pr(checks=[]), "--ci-context", "merge-check")
        self.assertEqual((code, receipts), (1, []), out)
        for extra in (["--ci-context", "Merge Check"], ["--ci-context", "merge-check", "--lane"],
                      ["--ci-context", "merge-check", "--independent"]):
            self.assertEqual(self.main(pr(), *extra)[0], 2, extra)


class AutoMergeFlagTest(unittest.TestCase):
    """--auto-merge: AUTO-MERGE OK only on MERGE OK with the setting on; blocked keeps its own answer."""

    def main(self, data, *extra, setting=("on", "project"), receipt=None,
             families=fam("claude", posted={"codex"}),
             compare=lambda repo, base, head: ([{"filename": "x.py", "status": "modified"}], OLD)):
        data = dict(data, baseRefOid=OLD)
        out = __import__("io").StringIO()
        with patch.object(mc, "gh", return_value=json.dumps(data)), \
                patch.object(mc, "adoption_at", return_value=(False, False)), \
                patch.object(mc, "permission", return_value=True), \
                patch.object(mc, "local_receipt", lambda head, repo: receipt), \
                patch.object(mc, "auto_merge_setting", return_value=setting) as effective, \
                patch.object(mc, "compare", side_effect=compare), \
                patch.object(mc, "required_kinds", return_value=({"code", "security"}, [])), \
                patch.object(mc, "independent_families", return_value=families), \
                patch.object(mc, "away_receipt", return_value=False) as away, \
                patch("sys.stdout", out):
            code = mc.main(["7", "--repo", "acme/demo", *extra])
        return code, out.getvalue(), effective

    def test_on_prints_auto_merge_ok_and_off_asks_the_owner(self):
        code, out, effective = self.main(pr(), "--auto-merge")
        self.assertEqual(code, 0, out)
        self.assertIn("MERGE OK", out)
        self.assertIn("auto-merge: on (project)", out)
        self.assertTrue(out.rstrip().endswith("AUTO-MERGE OK: merge pinned to the head above without asking"), out)
        effective.assert_called_once_with("acme/demo")
        code, out, _ = self.main(pr(), "--auto-merge", setting=("off", "user"))
        self.assertEqual(code, 1, out)
        self.assertIn("auto-merge: off (user)", out)
        self.assertTrue(out.rstrip().endswith("AUTO-MERGE NO: ask the owner"), out)

    def test_blocked_check_keeps_its_answer_and_never_reads_the_setting(self):
        code, out, effective = self.main(pr(comments=[]), "--auto-merge")
        self.assertEqual(code, 1, out)
        self.assertIn("MERGE BLOCKED", out)
        self.assertNotIn("AUTO-MERGE", out)
        effective.assert_not_called()

    def test_without_the_flag_nothing_changes(self):
        code, out, effective = self.main(pr())
        self.assertEqual(code, 0, out)
        self.assertNotIn("auto-merge", out.lower())
        effective.assert_not_called()

    def test_a_local_receipt_never_replaces_hosted_checks(self):
        red = pr(checks=[{"name": "validate", "conclusion": "FAILURE"}])
        self.assertEqual(self.main(red, receipt=(True, "match"))[0], 0)  # the ordinary check takes the receipt
        for checks in ([{"name": "validate", "conclusion": "FAILURE"}], []):
            with self.subTest(checks=checks):
                code, out, effective = self.main(pr(checks=checks), "--auto-merge", receipt=(True, "match"))
                self.assertEqual(code, 1, out)
                self.assertIn("MERGE BLOCKED", out)
                self.assertNotIn("local receipt", out)
                effective.assert_not_called()

    def test_an_incomplete_file_list_is_unknown(self):
        def fails(repo, base, head):
            raise mc.Unknown("the compare API did not list every changed file")
        code, out, effective = self.main(pr(), "--auto-merge", compare=fails)
        self.assertEqual(code, 2, out)
        self.assertIn("UNKNOWN auto-merge needs every changed file listed", out)
        self.assertNotIn("MERGE OK", out)
        effective.assert_not_called()
        self.assertEqual(self.main(pr(), compare=fails)[0], 0)  # the ordinary check keeps code + security

    def test_the_checked_head_is_the_one_the_merge_pins_and_a_moved_head_blocks(self):
        code, out, _ = self.main(pr(), "--auto-merge")
        self.assertEqual(code, 0, out)
        printed = [line.split()[1] for line in out.splitlines() if line.startswith("head ")]
        self.assertEqual(printed, [HEAD])  # the full SHA step 2 passes to --match-head-commit
        procedure = (Path(__file__).resolve().parents[1] / "skills/review-gate/references/merge-check.md").read_text()
        self.assertIn("gh pr merge <number> --merge --match-head-commit <the head it printed>", procedure)
        moved = dict(pr(), headRefOid="c" * 40)  # a push after the reviews: their markers name the old head
        code, out, effective = self.main(moved, "--auto-merge")
        self.assertEqual(code, 1, out)
        self.assertIn("MERGE BLOCKED", out)
        self.assertNotIn("AUTO-MERGE", out)
        effective.assert_not_called()

    def test_skipped_or_neutral_checks_alone_never_auto_merge(self):
        for checks in ([{"name": "validate", "conclusion": "SKIPPED"}],
                       [{"name": "validate", "conclusion": "SKIPPED"}, {"name": "lint", "conclusion": "NEUTRAL"}]):
            with self.subTest(checks=checks):
                self.assertEqual(self.main(pr(checks=checks))[0], 0)  # the ordinary check keeps accepting them
                code, out, effective = self.main(pr(checks=checks), "--auto-merge")
                self.assertEqual(code, 1, out)
                self.assertIn("no check succeeded", out)
                effective.assert_not_called()
        mixed = [{"name": "validate", "conclusion": "SUCCESS"}, {"name": "docs", "conclusion": "SKIPPED"}]
        self.assertEqual(self.main(pr(checks=mixed), "--auto-merge")[0], 0)

    def test_auto_merge_checks_independence_without_the_flag(self):
        same = fam("claude", posted={"codex", "claude"})
        code, out, effective = self.main(pr(comments=reviewed("codex", "claude")), "--auto-merge", families=same)
        self.assertEqual(code, 1, out)
        self.assertIn("BLOCK independent security review: same family", out)
        effective.assert_not_called()
        self.assertEqual(self.main(pr(comments=reviewed("codex", "claude")), families=same)[0], 0)  # not asked
        code, out, effective = self.main(pr(), "--auto-merge", families=None)
        self.assertNotEqual(code, 0, out)  # unknown families never pass
        effective.assert_not_called()

    def test_refuses_with_kinds_lane_and_ci_context(self):
        for extra in (["--kinds"], ["--lane"], ["--ci-context", "merge-check"]):
            self.assertEqual(self.main(pr(), "--auto-merge", *extra)[0], 2, extra)


class GateReasonsTest(unittest.TestCase):
    """`gate_reasons` maps BLOCK lines by prefix to the closed reasons (docs/specs/dashboard-metrics.md, metric 3)."""

    def test_each_prefix_and_an_unknown_line(self):
        table = {
            "BLOCK code review: no counted verdict for this head": "no-review",
            "BLOCK security review: took the low-risk lane, which no longer applies; post a full security review": "no-review",
            "BLOCK docs review: latest verdict is REWORK (owner)": "rework-verdict",
            "BLOCK independent code review: same family as the pull request author": "independence",
            "BLOCK independent reviews: the author families or the posting records cannot be determined": "independence",
            "BLOCK same-family review: not granted": "fallback",
            "BLOCK router marker: missing": "router-marker",
            "BLOCK author lacks write access and no owner approved this head": "write-access",
            "BLOCK checks: validate FAILURE": "checks",
            "BLOCK merge state: BEHIND": "merge-state",
            "BLOCK something new": "unknown",
        }
        for line, reason in table.items():
            with self.subTest(line=line):
                self.assertEqual(mc.gate_reasons([f"head {HEAD}", "ok    checks: all passed", line]), [reason])

    def test_distinct_reasons_in_block_reasons_order(self):
        lines = ["BLOCK merge state: DIRTY", "BLOCK checks: x", "BLOCK code review: no counted verdict for this head",
                 "BLOCK security review: no counted verdict for this head", "MERGE BLOCKED"]
        self.assertEqual(mc.gate_reasons(lines), ["no-review", "checks", "merge-state"])
        self.assertEqual(mc.gate_reasons(["ok    code review: APPROVE (owner)"]), [])

    def test_order_matches_the_schema(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import fnl_metrics
        self.assertEqual(mc.GATE_REASONS, fnl_metrics.BLOCK_REASONS)
        self.assertEqual(mc.KIND_ORDER, fnl_metrics.MERGE_KINDS)


class GateEventTest(unittest.TestCase):
    """One `merge_gate` usage event per verdict run, with consent, from a checkout bound to --repo."""

    def setUp(self):
        from unittest import mock
        from tests.data_root_fixture import account
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.home = account(self, base / "home")
        self.addCleanup(mock.patch.stopall)
        sys.path.insert(0, str(SCRIPT.parent))
        import auto_merge
        import fnl_metrics
        self.fm = fnl_metrics
        mock.patch.dict(os.environ, {}, clear=True).start()
        self.fm.write_consent(90)
        self.state = self.home / ".finolabs/vibecode/state"
        self.cwd = base / "checkout"
        self.cwd.mkdir()
        mock.patch("os.getcwd", return_value=str(self.cwd)).start()
        self.binding = mock.patch.object(auto_merge, "merge_binding", return_value=True).start()

    def main(self, data, *extra, required=("code", "security"), adopted=False, write=True,
             families=fam("claude", posted={"codex"}), fallback=None):
        data = dict(data, baseRefOid=OLD)
        out = __import__("io").StringIO()
        patches = [patch.object(mc, "gh", return_value=json.dumps(data)),
                   patch.object(mc, "adoption_at", return_value=(adopted, False)),
                   patch.object(mc, "permission", side_effect=lambda repo, who: write and who in WRITERS),
                   patch.object(mc, "local_receipt", lambda head, repo: None),
                   patch.object(mc, "auto_merge_setting", return_value=("off", "user")),
                   patch.object(mc, "compare", return_value=([{"filename": "x.py", "status": "modified"}], OLD)),
                   patch.object(mc, "required_kinds", return_value=(set(required), [])),
                   patch.object(mc, "independent_families", return_value=families),
                   patch.object(mc, "away_receipt", return_value=False),
                   patch("sys.stdout", out)]
        if fallback is not None:
            patches.append(patch.object(mc, "fallback", return_value=fallback))
        for item in patches:
            item.start()
        try:
            code = mc.main(["7", "--repo", "acme/demo", *extra])
        finally:
            for item in reversed(patches):
                item.stop()
        return code, out.getvalue()

    def events(self):
        found = []
        for path in sorted(self.state.glob("events-*.jsonl")):
            found += [json.loads(line) for line in path.read_text().splitlines()]
        return [e for e in found if e["event"] == "merge_gate"]

    def one(self, *args, **kwargs):
        code, out = self.main(*args, **kwargs)
        events = self.events()
        self.assertEqual(len(events), 1, out)
        self.assertTrue(self.fm.valid_event(events[0]))
        return code, out, events[0]

    def test_a_passing_run_records_passed_kinds_and_mode(self):
        code, out, event = self.one(pr())
        self.assertEqual(code, 0, out)
        self.assertEqual({k: event[k] for k in ("pr", "passed", "reasons", "kinds", "mode", "sid", "rounds")},
                         {"pr": 7, "passed": True, "reasons": [], "kinds": ["code", "security"], "mode": "plain",
                          "sid": "cli", "rounds": 0})
        self.assertEqual(event["repo"], self.fm.repo_code(self.cwd))  # the code a review event from here gets
        self.binding.assert_called_once_with("acme/demo", str(self.cwd))

    def test_rounds_count_distinct_eligible_rework_heads(self):
        comments = reviewed("codex") + [
            comment(marker("code", "REWORK", OLD), who="bot-reviewer"),
            comment(marker("security", "REWORK", OLD)),
            comment(marker("docs", "REWORK")),
            comment(marker("ui", "REWORK", "c" * 40), edited=True),
            comment(marker("code", "REWORK", "d" * 40), who="reader"),
            comment(marker("code", "APPROVE", "e" * 40)),
        ]
        code, out, event = self.one(pr(comments=comments))
        self.assertEqual(code, 0, out)
        self.assertEqual(event["rounds"], 2)

    def test_recorded_rounds_are_capped_at_twenty(self):
        comments = reviewed("codex") + [comment(marker("code", "REWORK", f"{i:040x}")) for i in range(21)]
        _, _, event = self.one(pr(comments=comments))
        self.assertEqual(event["rounds"], 20)

    def test_modes_and_auto_merge_no_is_still_passed(self):
        code, out, event = self.one(pr(), "--independent")
        self.assertEqual((code, event["mode"], event["passed"]), (0, "independent", True), out)
        for path in self.state.glob("events-*.jsonl"):
            path.unlink()
        code, out, event = self.one(pr(), "--auto-merge")
        self.assertIn("AUTO-MERGE NO", out)
        self.assertEqual((code, event["mode"], event["passed"], event["reasons"]), (1, "auto-merge", True, []))

    def test_kinds_in_order_with_docs_dropped_beside_code(self):
        _, _, event = self.one(pr(), required=("ui", "docs", "security", "code"))
        self.assertEqual(event["kinds"], ["code", "security", "ui"])
        self.assertFalse(event["passed"])
        self.assertEqual(event["reasons"], ["no-review"])

    def test_each_review_line_records_its_reason(self):
        lane = [comment(marker("code", "APPROVE")),
                comment(marker("security", "APPROVE").replace(" -->", " lane=yes -->"))]
        rework = [comment(marker("code", "APPROVE")), comment(marker("security", "REWORK"))]
        for comments, reason in (([], "no-review"), (lane, "no-review"), (rework, "rework-verdict")):
            with self.subTest(reason=reason, comments=len(comments)):
                for path in self.state.glob("events-*.jsonl"):
                    path.unlink()
                code, out, event = self.one(pr(comments=comments))
                self.assertEqual(code, 1, out)
                self.assertEqual(event["reasons"], [reason])

    def test_independence_and_fallback_producers(self):
        code, out, event = self.one(pr(), "--independent", families=fam("codex", posted={"codex"}))
        self.assertEqual((code, event["reasons"]), (1, ["independence"]), out)
        for path in self.state.glob("events-*.jsonl"):
            path.unlink()
        code, out, event = self.one(pr(), "--independent", "--fallback-family", "codex",
                                    families=fam("codex", posted={"codex"}), fallback=(False, "not granted"))
        self.assertIn("BLOCK same-family review", out)
        self.assertEqual((code, event["reasons"]), (1, ["independence", "fallback"]))

    def test_router_marker_only_when_needed(self):
        code, out, event = self.one(pr(body=""), adopted=True)
        self.assertEqual((code, event["reasons"]), (1, ["router-marker"]), out)
        for path in self.state.glob("events-*.jsonl"):
            path.unlink()
        code, out, event = self.one(pr(body=""), adopted=False)  # no marker needed: no reason
        self.assertEqual((code, event["reasons"]), (0, []), out)

    def test_checks_merge_state_and_write_access(self):
        failing = [{"name": "validate", "conclusion": "FAILURE"}]
        cases = ((dict(checks=failing), {}, ["checks"]), (dict(merge_state="BEHIND"), {}, ["merge-state"]),
                 (dict(checks=failing, merge_state="DIRTY"), {}, ["checks", "merge-state"]),
                 (dict(comments=[], checks=failing), {}, ["no-review", "checks"]))
        for data, extra, reasons in cases:
            with self.subTest(reasons=reasons):
                for path in self.state.glob("events-*.jsonl"):
                    path.unlink()
                code, out, event = self.one(pr(**data), **extra)
                self.assertEqual((code, event["reasons"], event["passed"]), (1, reasons, False), out)
        for path in self.state.glob("events-*.jsonl"):
            path.unlink()
        code, out, event = self.one(pr(), write=False)
        self.assertEqual(code, 1, out)
        self.assertIn("write-access", event["reasons"])

    def test_unknown_after_the_request_is_a_blocked_run(self):
        comments = reviewed("codex") + [comment(marker("code", "REWORK", OLD))]
        code, out, event = self.one(dict(pr(comments=comments), state="CLOSED"))
        self.assertEqual(code, 2, out)
        self.assertIn("UNKNOWN", out)
        self.assertEqual((event["passed"], event["reasons"], event["kinds"], event["rounds"]),
                         (False, ["unknown"], [], 1))

    def test_nothing_for_usage_errors_listing_runs_and_ci(self):
        for argv in (["x", "--repo", "acme/demo"], ["7", "--repo", "acme/demo", "--fallback-family", "claude"]):
            with patch("sys.stdout", __import__("io").StringIO()):
                self.assertEqual(mc.main(argv), 2)
        for extra in (["--kinds"], ["--lane"], ["--ci-context", "merge-check"]):
            self.main(pr(), *extra)
        self.main(dict(pr(), state="CLOSED"), "--kinds")
        self.assertEqual(self.events(), [])
        self.binding.assert_not_called()

    def test_nothing_without_consent_or_binding_and_no_binding_without_consent(self):
        (self.state / "consent.json").unlink()
        with patch.object(mc, "metric_rework_rounds") as rounds:
            baseline = self.main(pr())
        rounds.assert_not_called()
        self.assertEqual(self.events(), [])
        self.binding.assert_not_called()
        self.fm.write_consent(90)
        with patch.dict(os.environ, {"FNL_METRICS": "OFF"}):
            self.assertEqual(self.main(pr()), baseline)
        self.binding.assert_not_called()
        self.binding.return_value = False
        self.assertEqual(self.main(pr()), baseline)
        self.assertEqual(self.events(), [])

    def test_session_id_is_cli_and_the_write_goes_through_record_command(self):
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-123"}), \
                patch.object(self.fm, "record", side_effect=AssertionError("record")), \
                patch.object(self.fm, "append", side_effect=AssertionError("append")):
            _, _, event = self.one(pr())
        self.assertEqual(event["sid"], "cli")

    def test_failures_and_unsafe_month_files_change_nothing(self):
        import time
        (self.state / "consent.json").unlink()
        baseline = self.main(pr(comments=[]))
        self.fm.write_consent(90)
        with patch.object(self.fm, "record_command", side_effect=RuntimeError("boom")):
            self.assertEqual(self.main(pr(comments=[])), baseline)
        month = self.state / ("events-%s.jsonl" % self.fm.now().strftime("%Y-%m"))
        os.mkfifo(month, 0o600)
        started = time.monotonic()
        self.assertEqual(self.main(pr(comments=[])), baseline)
        self.assertLess(time.monotonic() - started, 5)
        month.unlink()
        month.write_text("")
        os.chmod(month, 0o644)
        self.assertEqual(self.main(pr(comments=[])), baseline)
        self.assertEqual(month.read_text(), "")


class RecordGateBytecodeTest(unittest.TestCase):
    """Round-1 review of PR 423: a fresh process with metrics off writes no bytecode cache beside the scripts."""

    def test_record_gate_writes_no_bytecode_cache_without_consent(self):
        import shutil
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            shutil.copytree(SCRIPT.parent, scripts, ignore=shutil.ignore_patterns("__pycache__"))
            code = ("import sys; sys.path.insert(0, sys.argv[1]); import merge_check; "
                    "merge_check.record_gate('acme/demo', 7, True, [], ['code'], 'gate', {}, lambda _: False)")
            env = {"PATH": os.environ.get("PATH", ""), "HOME": tmp, "FNL_METRICS": "off"}
            result = subprocess.run([sys.executable, "-I", "-c", code, str(scripts)], env=env, cwd=tmp,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(any(p.name == "fnl_metrics" or "fnl_metrics" in p.name
                                 for p in scripts.rglob("*.pyc")))


if __name__ == "__main__":
    unittest.main()
