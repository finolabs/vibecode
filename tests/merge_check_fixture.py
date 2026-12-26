"""Shared fixtures of the test_merge_check* modules: the loaded script, pull requests and a fake gh."""

import base64
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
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


def ruling(cid, k=1, verdict="fixed", severity="High", disposition="blocking", evidence="checked at the head"):
    """One line under `### Earlier findings` (review_pr grammar, docs/specs/review-rounds.md 5.3)."""
    return f"- {cid}#B{k}: {verdict}; {severity}; {disposition}; {evidence}"


def report(kind, verdict, head=HEAD, blockers=1, rulings=(), reviewer="codex"):
    """A well-formed review report: a REWORK with its count line and ids B1..Bn, an APPROVE with neither."""
    lines = [marker(kind, verdict, head), f"Reviewer: {reviewer} model=synthetic"]
    if verdict == "REWORK":
        lines.append(f"<!-- fnl-review-blocking {blockers} -->")
    if rulings:
        lines += ["", "### Earlier findings", *rulings]
    if verdict == "REWORK":
        lines += ["", "### Blocking findings", *(f"- B{k}: finding {k}" for k in range(1, blockers + 1))]
    return "\n".join(lines + ["", "### Deferrable", "- nothing"])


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
    dispatch of its own of that family that observed the model `reviewed` markers name (decision-matrix.md part E8:
    the evidence model). Real records are a plain dict."""
    def __init__(self, families):
        super().__init__()
        self.families = frozenset(families)

    def get(self, key, default=None):
        cid, family = key
        return ("synthetic", f"d-{family}-{cid}") if family in self.families else default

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


# Synthetic GitHub user IDs of the fixture accounts (docs/specs/hosted-exceptions.md).
USER_IDS = {"owner": 1001, "bot-reviewer": 1002, "org-admin": 1003}


def owner_answer(data, owner_file=None, default="main", base="main", **changes):
    """GitHub's GraphQL answer about the owner file (its text, or None for no file) and the comments of `data`.
    `changes` maps a comment id to the fields that differ from what `gh pr view` returned; None removes it."""
    nodes = []
    for item in data["comments"]:
        change = changes.get(f"c{mc.comment_id(item)}", {})
        if change is not None:
            who = item["author"]["login"]
            nodes.append({"url": item["url"], "body": item["body"], "includesCreatedEdit": item["includesCreatedEdit"],
                          "lastEditedAt": None, "author": {"__typename": "User", "login": who,
                                                           "databaseId": USER_IDS.get(who, 1999)}, **change})
    blob = None if owner_file is None else {"__typename": "Blob", "byteSize": len(owner_file), "text": owner_file}
    return {"data": {"repository": {"defaultBranchRef": {"name": default}, "object": blob, "pullRequest": {
        "state": data["state"], "baseRefName": base, "headRefOid": data["headRefOid"], "comments": {"nodes": nodes}}}}}


def github(data, graph=None):
    """A stand-in for `merge_check.gh`: the pull request's JSON, and `graph` (default: no owner file) for GraphQL.
    An exception in `graph` is raised, as a failed read."""
    def gh(*args):
        if args[:2] != ("api", "graphql"):
            return json.dumps(data)
        if isinstance(graph, Exception):
            raise graph
        return json.dumps(owner_answer(data) if graph is None else graph)
    return gh


def run(data):
    return mc.evaluate(data, lambda who: who in WRITERS, adopted=False)


BASE = "d" * 40


class VersionRepository:
    """A local release graph with synthetic forge responses and a private receipt store."""

    branch = "dev/v1.2.3"
    slug = "sample/repo"

    def __init__(self, test):
        from tests.data_root_fixture import account

        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        home = account(test, folder / "account")
        self.root = folder / "repo"
        self.root.mkdir()
        self.env = {"PATH": os.defpath, "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "Synthetic", "GIT_AUTHOR_EMAIL": "test@example.com",
                    "GIT_COMMITTER_NAME": "Synthetic", "GIT_COMMITTER_EMAIL": "test@example.com"}
        test.enterContext(patch.dict(os.environ, self.env, clear=True))
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", f"https://github.com/{self.slug}.git")
        self.base = self.commit({"code.py": "base\n", "tests/test_sample.py": "# test fixture\n",
                                 "CLAUDE.md": "Diagram sources: static\n"})
        self.git("switch", "-q", "-c", self.branch)
        self.pulls = {}
        self.batches = 0

    def git(self, *args, check=True):
        return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True, check=check).stdout.strip()

    def commit(self, files):
        for name, body in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        self.git("add", "-A")
        self.git("commit", "-qm", "Synthetic change")
        return self.git("rev-parse", "HEAD")

    def settings(self, hosted=False):
        import project_store
        project_store.ensure_excluded(self.root)
        project_store.write_setting(self.root, "release-branch", "on")
        if hosted:
            project_store.write_setting(self.root, "hosted-ci", "on")

    def unit(self, number, files, *, base=None):
        base = base or self.git("rev-parse", self.branch)
        branch = f"unit-{number}"
        self.git("switch", "-qc", branch, base)
        head = self.commit(files)
        self.git("switch", "-q", self.branch)
        data = self.pulls[number] = dict(pr(comments=[comment(report("code", "APPROVE", head))], checks=[]),
                                         number=number, baseRefOid=base, headRefOid=head, headRefName=branch,
                                         baseRefName=self.branch, isDraft=False, isCrossRepository=False)
        return data

    def land(self, unit, resolution=None):
        self.git("merge", "-q", "--no-ff", "--no-edit", unit["headRefName"], check=resolution is None)
        head = self.commit(resolution) if resolution else self.git("rev-parse", "HEAD")
        unit.update(state="MERGED", mergeCommit={"oid": head}, baseRefOid=head)
        return head

    def release(self, comments=None, checks=None):
        head = self.git("rev-parse", self.branch)
        if comments is None:
            comments = [comment(report("security", "APPROVE", head))]
        self.pulls[1] = data = dict(pr(comments=comments, checks=checks or []), number=1, baseRefOid=self.base,
                                    headRefOid=head, headRefName=self.branch, baseRefName="main", isDraft=False,
                                    isCrossRepository=False)
        return data

    def security_fix(self):
        """A split review followed by a covered fix, with posting evidence for all three comments."""
        head = self.land(self.unit(2, {"code.py": "unit\n"}))
        parts = [comment(report("security", "REWORK", head).replace("model=synthetic", f"part={i}/2"),
                         cid=100 + i) for i in (1, 2)]
        fixed = self.land(self.unit(3, {"code.py": "fixed unit\n"}))
        approval = comment(report("security", "APPROVE", fixed, rulings=[ruling(101), ruling(102)]).replace(
                               " model=synthetic", ""),
                           cid=103, at="2026-11-03T01:00:00Z")
        self.receipt()
        return head, parts, approval, self.security_ledger([*parts, approval])

    def security_chain(self, *, complete=False, fresh=False):
        """Two fixes after a split; the intermediate REWORK can be a fresh whole review."""
        original = self.land(self.unit(2, {"code.py": "unit\n"}))
        slots = ("1/2", "2/2") if complete else ("1/3",)
        parts = [comment(report("security", "REWORK", original).replace("model=synthetic", f"part={slot}"),
                         cid=100 + i) for i, slot in enumerate(slots, 1)]
        first_fix = self.land(self.unit(3, {"code.py": "first fix\n"}))
        whole = " part=1/1" if fresh else ""
        rework = comment(report("security", "REWORK", first_fix,
                                rulings=[ruling(mc.comment_id(item)) for item in parts]).replace(
                                    " model=synthetic", whole),
                         cid=104, at="2026-11-03T01:00:00Z")
        last_fix = self.land(self.unit(4, {"code.py": "last fix\n"}))
        approval = comment(report("security", "APPROVE", last_fix, rulings=[ruling(104)]).replace(
                               " model=synthetic", ""),
                           cid=105, at="2026-11-04T01:00:00Z")
        comments = [*parts, rework, approval]
        self.release(comments)
        self.receipt()
        return self.security_ledger(comments)

    @staticmethod
    def security_ledger(comments):
        rows = []
        for item in comments:
            cid = mc.comment_id(item)
            oid = mc.comment_marker(item)[2]
            rows.extend([dict(event="start", id=f"r{cid}", ts="2026-11-01T00:00:00Z", kind="review",
                              agent="codex", model="synthetic", review_kinds=["security"]),
                         dict(event="finish", id=f"r{cid}", ts="2026-11-03T02:00:00Z", outcome="accepted",
                              reviewed_head=oid, review_posted=True, review_comments=[cid])])
        return "\n".join(json.dumps(row) for row in rows)

    def gh(self, *args):
        if args[:2] == ("repo", "view"):
            return "main\n"
        if args[:2] == ("pr", "view"):
            return json.dumps(self.pulls[int(args[2])])
        if args[:2] == ("pr", "list"):
            state = args[args.index("--state") + 1].upper()
            base = args[args.index("--base") + 1] if "--base" in args else None
            return json.dumps([data for data in self.pulls.values() if data["state"] == state
                               and (base is None or data["baseRefName"] == base)])
        raise AssertionError(f"unexpected fixture host call: {args}")

    def receipt(self, head=None, *, failed=False, modules=("tests.test_sample",)):
        import test_summary
        self.batches += 1
        batch = test_summary.new_batch_id()
        rows = [dict(name=name, result="failed" if failed else "passed", complete=True, known_ids=[],
                     passed_tests=0 if failed else 1, failed_ids=[f"{name}.Sample.test_case"] if failed else [])
                for name in modules]
        code = test_summary.checkout_code(str(self.root))
        test_summary.store_batch(code, batch, dict(id=batch, head=head or self.git("rev-parse", self.branch),
                                                  modules=rows, clean_before=True, clean_after=True, at_top=True,
                                                  extra_env=False, time_ns=self.batches), {})

    def approved_checks(self, *, receipt=True, merge_tree=frozenset()):
        import hashlib
        import checks_list
        import test_summary

        checks = [["first", ["python3", "first.py"]], ["second", ["python3", "second.py"]]]
        raw = checks_list.render_project(checks, receipt, merge_tree=merge_tree)
        file = self.root / ".finolabs/vibecode/checks.json"
        file.write_bytes(raw)
        file.chmod(0o600)
        code = test_summary.checkout_code(str(self.root))
        checks_list.write_approved(code, hashlib.sha256(raw).hexdigest(),
                                   checks_list.store.identity_digest(checks_list.layout(self.root)[0]))
        return code, checks


FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if args[:2] == ['pr', 'list']:
    listed = json.loads(os.environ['FAKE_OPEN_PRS'])
    if listed is None:
        sys.exit(1)
    author = args[args.index('--author') + 1]
    base = args[args.index('--base') + 1]
    assert args[args.index('--state') + 1] == 'open'
    assert '--draft=false' in args
    limit = int(args[args.index('--limit') + 1])
    print(json.dumps([item for item in listed if item['author']['login'] == author
                      and item['baseRefName'] == base and item['state'] == 'OPEN' and not item['isDraft']][:limit]))
elif args[:2] == ['pr', 'view']:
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


def run_cli(data, *extra, files="CHANGELOG.md", base_files=None, base=None, head_files=None, cwd=None, modes="",
            open_prs=None):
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
               "FAKE_MODES": modes, "FAKE_OPEN_PRS": json.dumps(open_prs)}
        return subprocess.run([sys.executable, "-I", str(SCRIPT), "7", "--repo", "acme/demo", *extra],
                              capture_output=True, text=True, env=env, cwd=cwd or tmp)


RECORDED_FALLBACK = "## Reviews\n- Rework limit: 3\n- Same-family security fallback: yes (2026-11-17)\n"


def files(*names, status="modified"):
    return [{"filename": name, "status": status} for name in names]


def no_read(path, side):
    raise AssertionError(f"read {path} at {side}")


def regular(path, side):
    return "100644"


def kinds_of(entries, read, mode=regular):
    return mc.required_kinds(entries, read, mode)
