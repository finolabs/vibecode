"""Review routing uses synthetic account roots and local git fixtures only."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "scripts"
DELEGATE = ROOT / "skills/delegate/scripts"
with mock.patch.object(sys, "path", [str(SHARED), str(DELEGATE), *sys.path]), \
        mock.patch.object(sys, "dont_write_bytecode", True):
    import review_config as config
    import review_route as route
    import quota_probe as qp
    import data_root as dr
    import route_pick
    from tests.merge_check_fixture import (VersionRepository, comment as gate_comment, github, mc as gate, owner_answer,
                                           report as gate_report)
from tests.data_root_fixture import account

HEAD = "a" * 40
MATRIX = ("## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: jev\n"
          "- codex: levels 1-5; roles code-review\n- claudealt: levels 3-5; roles navigator\n"
          "- antigravity: levels 1-3; roles advisor\n")


def host(present=("claude", "codex", "antigravity"), roles="", posting=""):
    text = "## Agents on this machine\n\n| Agent | Present | Version | Allowed models (confirmed by user) | Checked |\n| --- | --- | --- | --- | --- |\n"
    for name, family in config.AGENTS.items():
        text += f"| {name} | {'yes' if family in present else 'no'} | fixture | unverified | 2026-11-01 |\n"
    # `roles` fills the retired `## Agent roles` section, which no reader takes roles or the judge from.
    return text + "\n## Agent roles\n" + roles + "\n## Review posting\n" + posting + "\n"


T0, T1 = "2026-12-01T00:00:00+00:00", "2026-12-01T01:00:00+00:00"


def url(cid):
    return f"https://github.com/owner/demo/pull/7#issuecomment-{cid}"


def marker(cid, head, verdict="REWORK", kind="code", reviewer="claude model=claude-opus-5-5", count=1, created=None,
           edited=False, login="reviewer", rulings=()):
    """One posted review comment; a REWORK carries its count line and `B1..Bn`, unless `count` is None."""
    body = f"<!-- fnl-review kind={kind} head={head} verdict={verdict} -->\nReviewer: {reviewer}\n"
    if verdict == "REWORK" and count is not None:
        body += f"<!-- fnl-review-blocking {count} -->\n\n### Blocking findings\n"
        body += "".join(f"- B{k}: synthetic finding\n" for k in range(1, count + 1))
    if rulings:
        body += "\n### Earlier findings\n" + "".join(f"- {rid}: fixed; Low; deferrable; synthetic\n" for rid in rulings)
    return {"body": body, "includesCreatedEdit": edited, "author": {"login": login},
            "createdAt": created or f"2026-12-01T02:{cid % 60:02d}:00Z", "url": url(cid)}


def review_dispatch(head, comments, agent="claude", model="claude-opus-5-5", ident="r1", outcome="accepted",
                    actual="requested", exception=None, kinds=None):
    """An accepted review dispatch at `head` that recorded `comments` (`ledger.py finish --review-url`); the run
    reported `actual` (the requested model by default, None for no report); `exception` is the owner exception its
    start recorded (`ledger.py start --exception`)."""
    actual = model if actual == "requested" else actual
    return records({"event": "start", "id": ident, "kind": "review", "agent": agent, "model": model,
                    **({"exception": exception} if exception is not None else {}),
                    **({"review_kinds": kinds} if kinds is not None else {})},
                   {"event": "finish", "id": ident, "outcome": outcome, "reviewed_head": head, "review_posted": True,
                    "review_comments": list(comments), **({"actual_model": actual} if actual else {})})


def records(*rows):
    """Ledger lines; a start or finish without a time gets the one `ledger.py` would write (start, then finish)."""
    return "\n".join(json.dumps({**({"ts": T0 if r.get("event") == "start" else T1}
                                    if r.get("event") in ("start", "finish") else {}), **r}) for r in rows)


def bound(head, agent):
    """One `ledger.py bind-head` line."""
    return json.dumps({"event": "bind", "ts": "2026-12-01T00:00:00+00:00", "head": head, "agent": agent})


def matrix(judge="host", **roles):
    """A consented matrix giving each role (code, security, advisor) to the named agent."""
    owned = {}
    for role, agent in roles.items():
        owned.setdefault(agent, []).append(role if role == "advisor" else role + "-review")
    lines = "".join(f"- {agent}: levels 1-5; roles {', '.join(names)}\n" for agent, names in owned.items())
    return f"## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: {judge}\n" + lines


def setUpModule():
    """One synthetic account root for the whole module: no test reads this machine's data root (its ledger, its
    quota cache or its offered Antigravity models). A test that needs its own root nests one and keeps it."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    holder = unittest.TestCase()
    account(holder, Path(folder.name) / "account")
    unittest.addModuleCleanup(holder.doCleanups)


class ReviewRouteTestCase(unittest.TestCase):
    def run(self, result=None):
        # The CLI starts with a fresh lookup budget and cache. Its lazy imports can also prepend paths.
        route._commit_evidence.cache_clear()
        try:
            with mock.patch.object(route, "spent", {"bytes": 0}), \
                    mock.patch.object(sys, "path", [str(SHARED), str(DELEGATE), *sys.path]), \
                    mock.patch.object(sys, "dont_write_bytecode", True):
                return super().run(result)
        finally:
            route._commit_evidence.cache_clear()


class PackedRefParsingTest(ReviewRouteTestCase):
    def test_unicode_separator_cannot_manufacture_a_packed_ref(self):
        import ledger

        with tempfile.TemporaryDirectory() as temp:
            git = Path(temp).resolve()
            oid = "a" * 40
            (git / "packed-refs").write_text(f"# pack-refs\n{oid} refs/heads/foreign\u2028{oid} refs/heads/target\n")
            (git / "HEAD").write_text("ref: refs/heads/target\n")
            for read in (lambda: route.resolve_ref(git, git), lambda: ledger.branch_head(route, git, git)):
                with self.subTest(reader=read), self.assertRaisesRegex(ValueError, "unknown ref"):
                    read()
            ref = "refs/heads/valid\u2028name"
            (git / "HEAD").write_text(f"ref: {ref}\n")
            (git / "packed-refs").write_text(f"{oid} {ref}\n")
            self.assertEqual(ledger.branch_head(route, git, git), oid)


class ReviewConfigTest(ReviewRouteTestCase):
    def test_owned_script_copies_match(self):
        for name in ("review_route.py", "review_carry.py", "run_choice.py", "review_config.py", "post_review.py",
                     "git_metadata.py", "data_root.py", "quota_probe.py"):
            expected = (ROOT / "scripts" / name).read_bytes()
            shared = {"review_route.py", "review_carry.py", "run_choice.py", "review_config.py", "git_metadata.py"}
            skills = ("delegate", "review-gate") if name in shared else ("review-gate",)
            for skill in skills:
                self.assertEqual((ROOT / "skills" / skill / "scripts" / name).read_bytes(), expected)

    def test_review_copy_inventory_is_complete_and_listed_in_ci(self):
        ci = (ROOT / ".github/workflows/validate.yml").read_text()
        for name in ("review_route.py", "review_carry.py", "run_choice.py", "review_config.py", "post_review.py", "git_metadata.py"):
            skills = ("delegate", "review-gate") if name != "post_review.py" else ("review-gate",)
            if name == "git_metadata.py":  # project_store's identity resolver needs it beside every copy
                # handoff, update and tidy (514a307a) and coding-router (d6029dc4) carry it too.
                skills += ("verify", "setup", "status", "handoff", "update", "tidy", "coding-router")
            if name == "review_config.py":  # the resolver's copy in setup imports it
                skills += ("setup",)
            copies ={f"scripts/{name}", *[f"skills/{skill}/scripts/{name}" for skill in skills]}
            actual = {str(p.relative_to(ROOT)) for base in (ROOT / "scripts", ROOT / "skills") for p in base.rglob(name)}
            with self.subTest(script=name):
                self.assertEqual(actual, copies)
                for path in copies:
                    self.assertIn('"' + path + '"', ci)

    def test_review_skill_scripts_run_without_repository(self):
        # Copy only the installed skill, with no repository scripts or test
        # helpers on sys.path. Help exercises CLI imports without posting,
        # quota reads or access to the real account's .finolabs folder.
        boot = (
            "import pwd,runpy,sys; from unittest.mock import patch; "
            "script=sys.argv[1]; sys.argv=[script,'--help']; "
            "guard=patch.object(pwd,'getpwuid',side_effect=AssertionError('account access forbidden')); "
            "guard.start(); runpy.run_path(script,run_name='__main__')"
        )
        with tempfile.TemporaryDirectory() as temp:
            skill = Path(temp) / "review-gate"
            shutil.copytree(ROOT / "skills/review-gate", skill)
            scripts = sorted((skill / "scripts").glob("*.py"))
            self.assertTrue(scripts)
            for script in scripts:
                with self.subTest(script=script.name):
                    result = subprocess.run(
                        [sys.executable, "-I", "-c", boot, str(script)],
                        cwd=temp, capture_output=True, text=True, timeout=10,
                    )
                    # Posting intentionally accepts only PR and --body-file,
                    # so --help must stop at its usage parser with exit 2.
                    # run_env.py (here since f357103c) is a launcher with no help: it runs `--help` as the
                    # command, cannot start it and refuses with exit 2.
                    expected = 2 if script.name in ("post_review.py", "run_env.py") else 0
                    self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                    if script.name == "run_env.py":
                        self.assertEqual(result.stderr, "run_env: refused\n")
                        continue
                    if expected == 2:
                        self.assertIn("usage: post_review.py", result.stderr)
                        self.assertIn("the following arguments are required: pr", result.stderr)
                        self.assertNotIn("Traceback", result.stderr)

    def test_exact_roles_and_judge_from_the_matrix(self):
        text = host() + matrix("jev", code="antigravity", security="codex", advisor="claude")
        self.assertEqual(config.read_roles(text), {"code review": "antigravity", "security review": "codex", "advisor": "claude", "judge": "jev"})
        self.assertEqual(config.read_roles(host() + matrix(code="codex"))["judge"], "host")

    def test_legacy_roles_section_alone_sets_no_role_and_judge_host(self):
        # Retired 13/11/2026: a well-formed `## Agent roles` section is never read for roles or the judge.
        for body in ("- code review: antigravity\n- security review: codex\n- navigator: claude\n- judge: jev",
                     "- navigator: codex", "- judge: jev"):
            with self.subTest(body=body):
                text = host(roles=body)
                self.assertEqual(config.read_roles(text), {"judge": "host"})
                self.assertEqual(config.matrix_state(text), "absent")
        self.assertEqual(config.read_roles("## Agent roles\n- navigator: codex"), {"judge": "host"})

    def test_missing_duplicate_and_fenced_sections(self):
        self.assertEqual(config.read_roles(""), {"judge": "host"})
        self.assertEqual(config.read_roles(host(roles="- code review: codex") + "\n## Agent roles\n- judge: jev"), {"judge": "host"})
        self.assertEqual(config.read_roles("```md\n" + host(roles="- judge: jev") + "```\n"), {"judge": "host"})

    def test_matrix_absent_ignores_the_legacy_roles(self):
        legacy = host(roles="- code review: antigravity\n- judge: jev")
        self.assertEqual(config.read_roles(legacy), {"judge": "host"})
        fenced = legacy + "```md\n" + MATRIX + "```\n"
        self.assertEqual(config.read_roles(fenced), {"judge": "host"})
        self.assertIsNone(config.matrix_agents(legacy))

    def test_valid_matrix_alone_decides_roles_and_judge(self):
        text = host(roles="- code review: antigravity\n- security review: antigravity\n- judge: host") + MATRIX
        # claudealt's retired navigator role reads as advisor only where no line names advisor (0.4.0).
        self.assertEqual(config.read_roles(text), {"judge": "jev", "code review": "codex", "advisor": "antigravity"})
        self.assertEqual(config.matrix_agents(text), 3)
        # Security review is named by no matrix line: unassigned, and the legacy line never resurrects it.
        self.assertNotIn("security review", config.read_roles(text))
        self.assertEqual(route.route("claude", text, [], kinds=("code",)), [("codex", "headless", "assigned")])
        with self.assertRaisesRegex(ValueError, "review role unassigned"):
            route.route("claude", text, [])
        with self.assertRaisesRegex(ValueError, "review role unassigned"):
            route.route("claude", text, [], kinds=("security",))

    def test_invalid_matrix_leaves_roles_and_judge_unset_despite_valid_legacy(self):
        legacy = host(roles="- code review: antigravity\n- judge: jev")
        for broken in (MATRIX + "- gemini: levels 1-2\n", MATRIX + "- codex: levels 1-5; roles navigator\n",
                       MATRIX.replace("- Judge: jev\n", ""), MATRIX + MATRIX, "## Assignment matrix\n```\n"):
            with self.subTest(broken=broken[-30:]):
                self.assertEqual(config.read_roles(legacy + broken), {"judge": "host"})
                self.assertIsNone(config.matrix_agents(legacy + broken))
                if "```" in broken:
                    continue  # an open fence hides every section, so no family is present to route to
                with self.assertRaisesRegex(ValueError, "assignment matrix unset"):
                    route.route("claude", legacy + broken, [])

    def test_matrix_without_consent_leaves_roles_and_judge_unset(self):
        legacy = host(roles="- code review: antigravity\n- judge: jev")
        for consent in ("- Consent: no\n- Judge: host\n", MATRIX.replace("yes (2026-11-09)", "no")):
            with self.subTest(consent=consent[:40]):
                text = legacy + "## Assignment matrix\n" + consent.split("## Assignment matrix\n")[-1]
                self.assertEqual(config.read_roles(text), {"judge": "host"})
                self.assertIsNone(config.matrix_agents(text))
                with self.assertRaisesRegex(ValueError, "assignment matrix unset"):
                    route.route("claude", text, [])

    def test_absent_matrix_keeps_the_capability_fallback(self):
        self.assertEqual({row[2] for row in route.route("claude", host(roles="- judge: host"), [])},
                         {"capability-one-run-two-comments"})
        # A legacy assignment no longer steers routing: codex leads the capability order, not antigravity.
        legacy = host(roles="- code review: antigravity\n- security review: antigravity")
        self.assertEqual(route.route("claude", legacy, []), [("codex", "headless", "capability-one-run-two-comments")] * 2)

    def test_posting_grammar_dates_duplicates_and_cap(self):
        valid = "- codex: yes (checked 2026-11-01)\n- claude: no (checked 2026-11-01)\n- antigravity: unverified (checked 2026-11-01)"
        self.assertEqual(config.read_posting(host(posting=valid)), {"codex": "yes", "claude": "no", "antigravity": "unverified"})
        for body in ("- codex: yes", "- codex: YES (checked 2026-11-01)", "- other: yes (checked 2026-11-01)",
                     "- codex: yes (checked 2026-02-30)", "- codex: yes (checked 2999-01-01)",
                     valid + "\n- codex: no (checked 2026-11-01)", "- codex: yes (checked 2026-11-01)\n" * 11,
                     valid + "\nextra", valid + "\n## Review posting\n- codex: yes (checked 2026-11-01)"):
            with self.subTest(body=body):
                self.assertEqual(config.read_posting(host(posting=body)), {})


class RouteTest(ReviewRouteTestCase):
    def pick(self, text=None, **kwargs):
        return route.route("claude", host() if text is None else text, [], **kwargs)

    def test_assigned_family(self):
        rows = self.pick(host() + matrix(code="antigravity", security="codex"))
        # Antigravity reviews headless with a named model, never on the desktop transport (owner decision 09/12/2026).
        self.assertEqual(rows, [("antigravity", "headless", "assigned"), ("codex", "headless", "assigned")])

    def test_ui_review_goes_to_its_role_owner_else_the_code_route(self):
        """A `kind=ui` review (ui-review-gate) routes to the ui-review role, else as a code review (28/11/2026)."""
        text = host() + matrix(code="codex", security="codex", ui="antigravity")
        self.assertEqual(self.pick(text, kinds=("ui",)), [("antigravity", route.FORMS["antigravity"], "assigned")])
        self.assertEqual(self.pick(text), [("codex", "headless", "assigned-one-run-two-comments")] * 2)
        plain = host() + matrix(code="codex", security="codex")
        self.assertEqual(self.pick(plain, kinds=("ui",)), self.pick(plain, kinds=("code",)))
        busy = host(present=("claude", "codex")) + matrix(code="codex", security="codex", ui="antigravity")
        self.assertEqual(self.pick(busy, kinds=("ui",)), self.pick(busy, kinds=("code",)))

    def test_docs_review_goes_to_its_role_owner_else_the_code_route(self):
        """A `kind=docs` review routes to the docs-review role, else as a code review (docs/specs/review-kinds.md 5)."""
        text = host() + matrix(code="codex", security="codex", docs="antigravity")
        self.assertEqual(self.pick(text, kinds=("docs",)), [("antigravity", route.FORMS["antigravity"], "assigned")])
        plain = host() + matrix(code="codex", security="codex")
        self.assertEqual(self.pick(plain, kinds=("docs",)), self.pick(plain, kinds=("code",)))
        busy = host(present=("claude", "codex")) + matrix(code="codex", security="codex", docs="antigravity")
        self.assertEqual(self.pick(busy, kinds=("docs",)), self.pick(busy, kinds=("code",)))
        own = host() + matrix(code="codex", security="codex", docs="claude")
        self.assertEqual(self.pick(own, kinds=("docs",)), self.pick(own, kinds=("code",)))
        # --lane is an alias of --kind docs.
        self.assertEqual(self.pick(text, lane=True), self.pick(text, kinds=("docs",)))

    def test_any_pair_of_kinds_routes_and_only_ui_stays_its_own_pass(self):
        """Codex review of PR 411 finding 3: `security,docs` (an added kind) must route, not raise KeyError. One pass
        may carry code, security and docs of one family (docs/specs/review-scope.md I6); ui never joins it."""
        text = host() + matrix(code="codex", security="codex")
        for kinds in (("docs", "ui"), ("security", "ui")):
            with self.subTest(kinds=kinds):
                rows = self.pick(text, kinds=kinds)
                self.assertEqual(len(rows), 2)
                self.assertFalse(any("-one-run-" in reason for _, _, reason in rows))
        for kinds in (("security", "docs"), ("code", "docs"), ("code", "security")):
            with self.subTest(kinds=kinds):
                self.assertTrue(all(reason.endswith("-one-run-two-comments")
                                    for _, _, reason in self.pick(text, kinds=kinds)))
        rows = self.pick(text, kinds=("code", "security", "docs"))
        self.assertTrue(all(reason.endswith("-one-run-three-comments") for _, _, reason in rows), rows)

    def test_a_shared_dispatch_names_its_kinds_and_a_ui_review_is_never_in_it(self):
        text = host() + matrix(code="codex", security="codex")
        found = []
        rows = route.route("claude", text, [], kinds=("code", "security", "docs", "ui"), dispatches=found)
        self.assertEqual(found, ["dispatch codex review-kind=code,security,docs"])
        self.assertFalse(rows[3][2].endswith("-comments"))
        assignments = route.resolve_reviews("claude", text, [], kinds=("code", "docs"))
        self.assertEqual([a.group for a in assignments], [("code", "docs")] * 2)
        self.assertIs(assignments[0].run, assignments[1].run)
        self.assertEqual(route.lead_kind(("code", "docs")), "code")
        self.assertEqual(route.lead_kind(("code", "security", "docs")), "security")
        # Two families never share a dispatch.
        split = host() + matrix(code="codex", security="antigravity")
        found = []
        route.route("claude", split, [], kinds=("code", "security", "docs"), dispatches=found)
        self.assertEqual(len(found), 1)
        self.assertNotIn("security", found[0])

    def test_kinds_the_lead_run_cannot_carry_still_share_their_own_dispatch(self):
        # Code review B4 of PR 552: security on another install of the family leaves code and docs one dispatch.
        text = host() + ("## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n- claude: levels 1-5\n"
                         "- codex: levels 1-5; model gpt-6.2-astra; roles security-review\n"
                         "- codexalt: levels 1-5; model gpt-6.2-sol; roles code-review, docs-review\n")
        for level in (None, 3):
            with self.subTest(level=level):
                found = []
                rows = route.route("claude", text, [], kinds=("code", "security", "docs"), dispatches=found, level=level)
                self.assertEqual(found, ["dispatch codex review-kind=code,docs"])
                self.assertEqual([row[2] for row in rows],
                                 ["assigned-one-run-two-comments", "assigned", "assigned-one-run-two-comments"])

    def test_model_ranks_and_floors(self):
        order = {"claude": ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"),
                 "codex": ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.2-astra"),
                 "antigravity": ("gemini-4-hydrogen-low", "gemini-4-neon-high", "gemini-4-carbon-medium")}
        for family, models in order.items():
            self.assertEqual([route.model_rank(family, m) for m in models], list(range(1, len(models) + 1)))
        self.assertEqual(route.model_rank("claude", "claude-mythos-5-2"), 4)
        for family, model in (("claude", "opus"), ("claude", "gpt-6.2-sol"), ("claude", None), ("zcode", "glm-5"),
                              ("antigravity", "gemini-pro-orchestrator-neon"), ("antigravity", "app")):
            self.assertIsNone(route.model_rank(family, model))
        self.assertTrue(route.below_floor("fable", 3) and route.below_floor("mythos", 4))
        self.assertTrue(route.below_floor("claude-fable-5-2-high", 3))
        self.assertFalse(route.below_floor("fable", 4) or route.below_floor(None, 1) or route.below_floor("claude-opus-5-5", 1))

    def test_same_family_fresh_context_disclosure(self):
        rows = self.pick(host(("claude",)))
        self.assertEqual({r[0] for r in rows}, {"claude"})
        self.assertTrue(all("same-family" in r[2] for r in rows))

    def test_absent_or_stale_assignment_falls_back_to_capability_order(self):
        self.assertEqual(self.pick(host(("claude", "codex")) + matrix(code="antigravity", security="codex"))[0][0], "codex")
        self.assertEqual(self.pick(host(roles="- code review: antigravity"))[0][0], "codex")

    def test_both_kinds_one_run_two_comments(self):
        rows = self.pick()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r == ("codex", "headless", "capability-one-run-two-comments") for r in rows))

    def test_lane_is_one_docs_review_by_the_code_reviewer_without_a_docs_owner(self):
        rows = self.pick(host() + matrix(code="antigravity", security="codex"), lane=True)
        self.assertEqual(rows, [("antigravity", route.FORMS["antigravity"], "assigned")])

    def test_posting_tie_break_never_overrides_independence_or_assignment(self):
        posting = "- claude: yes (checked 2026-11-01)\n- antigravity: yes (checked 2026-11-01)"
        self.assertEqual(self.pick(host(posting=posting))[0][0], "antigravity")
        self.assertEqual(self.pick(host(posting=posting) + matrix(code="codex", security="antigravity"))[0][0], "codex")
        self.assertEqual(self.pick(host(("claude", "codex"), posting=posting))[0][0], "codex")

    def test_an_accepted_posted_review_in_the_ledger_marks_its_family_yes(self):
        # The posting state routing reads comes from the local ledger (review_config.posted_families); this proves it
        # on a synthetic ledger in a nested root, so nothing written here reaches the module's root.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        account(self, Path(folder.name) / "account")
        before = config.posting_states(host())
        dr.write_data("ledger.jsonl", review_dispatch(HEAD, [url(1)]).encode())
        self.assertEqual(config.posting_states(host())["claude"], "yes")
        self.assertNotEqual(before.get("claude"), "yes")

    def test_zcode_reviews_headless(self):
        # Owner decision, 17/11/2026: ZCode is a review family like the others.
        self.assertEqual(route.ORDER, config.FAMILIES)
        present = ("claude", "codex", "antigravity", "zcode")
        rows = self.pick(host(present) + matrix(code="zcode", security="zcode"))
        self.assertEqual(rows, [("zcode", "headless", "assigned-one-run-two-comments")] * 2)
        # An extra ZCode command keeps its family, for roles and for the listed families (code review of PR 332).
        text = host(present) + matrix(code="zcodework", security="codex")
        self.assertEqual(config.read_roles(text)["code review"], "zcode")
        lines = ["Quota codex: rate-limit marker 2026-11-17T00:00:00Z; out of quota until 2999-01-01T00:00:00Z (advisory)"]
        self.assertEqual([r[0] for r in route.route("codex", text, lines)], ["zcode", "zcode"])

    def test_a_present_family_without_a_matrix_line_never_reviews(self):
        # 17/11/2026: Antigravity left the matrix but stayed present, and took the reviews when Codex ran out.
        text = host() + "## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n" \
            "- claude: levels 1-5\n- codex: levels 1-4; roles code-review, security-review\n"
        lines = ["Quota codex: rate-limit marker 2026-11-17T00:00:00Z; out of quota until 2999-01-01T00:00:00Z (advisory)"]
        rows = route.route("claude", text, lines)
        self.assertEqual([r[0] for r in rows], ["claude", "claude"])
        self.assertTrue(all(r[2].startswith("same-family") for r in rows))

    def test_no_available_family_is_error(self):
        with self.assertRaises(ValueError):
            self.pick(host(()))
        with self.assertRaises(ValueError):
            route.route("unknown", host(), [])
        now = qp.now()
        depleted = [f"Quota claude/default: measured {qp.stamp(now)}; week-all week: 1% remaining, resets {qp.stamp(now + timedelta(hours=1))}"]
        with self.assertRaises(ValueError):
            route.route("claude", host(("claude",)), depleted)

    def test_quota_freshness_follows_earliest_reset_and_window(self):
        # One freshness rule for routing and the merge check (quota_probe.fresh): every reset ahead, inside its window,
        # measured no later than now (docs/specs/routing-resolver.md decision 2).
        now = qp.now()
        for hours, reset, expected in ((2, -1, "unknown"), (0.5, 1, "out"), (9, 1, "unknown"), (-1, 1, "unknown")):
            line = (f"Quota codex/default: measured {qp.stamp(now - timedelta(hours=hours))}; "
                    f"session 5h: 2% remaining, resets {qp.stamp(now + timedelta(hours=reset))}; "
                    f"week weekly: 2% remaining, resets {qp.stamp(now + timedelta(days=1))}")
            with self.subTest(hours=hours):
                self.assertEqual(qp.quota_state([line], "codex", current=now), expected)

    def test_stale_and_future_quota_excludes_nothing(self):
        now = qp.now()
        for measured in (now + timedelta(hours=1),):
            lines = [f"Quota codex/default: measured {qp.stamp(measured)}; primary hour: 0% remaining, resets {qp.stamp(now + timedelta(hours=2))}"]
            self.assertEqual(route.blocked_families(lines, now), set())

    def test_no_limits_install_keeps_claude_eligible(self):
        now = qp.now()
        lines = [f"Quota claude/work: measured {qp.stamp(now)}; week-all weekly: 2% remaining, resets {qp.stamp(now + timedelta(days=1))}",
                 "Quota claude/default: no plan limits (no reading)"]
        self.assertEqual(route.blocked_families(lines, now), set())
        self.assertEqual(route.blocked_families(lines[1:], now), set())

    def test_every_recorded_codex_install_needs_fresh_depletion(self):
        now = qp.now()
        low = f"Quota codex/default: measured {qp.stamp(now)}; primary 5h: 1% remaining, resets {qp.stamp(now + timedelta(hours=1))}"
        stale = f"Quota codex/alt: measured {qp.stamp(now + timedelta(hours=1))}; primary 5h: 1% remaining, resets {qp.stamp(now + timedelta(hours=2))}"
        both = {"codex": {"default", "alt"}}
        self.assertEqual(route.blocked_families([low], now, {"codex": {"default"}}), {"codex"})
        self.assertEqual(route.blocked_families([low], now, both), set())
        self.assertEqual(route.blocked_families([low, stale], now, both), set())

    def test_band_gap_borrows_codex_without_changing_quota_evidence(self):
        now = qp.now()
        healthy = (f"Quota codex/default: measured {qp.stamp(now)}; codex weekly: 80% remaining, "
                   f"resets {qp.stamp(now + timedelta(days=1))}")
        text = host() + ("## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n"
                         "- claude: levels 1-5\n- codex: levels 1-2; roles code-review\n")
        self.assertNotIn("codex", route.review_blocked(text, [healthy], "code-review", level=2, current=now))
        self.assertIn("codex", route.review_blocked(text, [healthy], "code-review", level=4, current=now))
        row, = route.route("claude", text, [healthy], kinds=("code",), level=4)
        self.assertEqual(row[:3], ("codex", "headless", "independence-level-band"))
        self.assertIn("selected-level=2", row)

    def test_missing_quota_for_an_unreachable_alternative_is_no_same_family_evidence(self):
        from tests.decision_matrix_fixture import host as machine_host, reading
        text = machine_host(["claude: levels 1-5; roles code-review", "codexalt: levels 3-4"], blocked=("codex",))
        with self.assertRaises(route.NoFallbackFamily):
            route.route("claude", text, [], kinds=("code",), level=2)
        depleted = [reading("codex", "alt", five=0)]
        row, = route.route("claude", text, depleted, kinds=("code",), level=2)
        self.assertEqual(row, ("claude", "agent", "same-family"))
        absent = machine_host(["claude: levels 1-5; roles code-review", "codexalt: levels 3-4"], present=("claude",))
        with self.assertRaises(route.NoFallbackFamily):
            route.route("claude", absent, [], kinds=("code",), level=2)

    def test_a_requested_docs_or_ui_review_borrows_the_effective_code_row(self):
        from tests.decision_matrix_fixture import host as machine_host
        text = machine_host(["claude: levels 1-5; roles code-review, docs-review, ui-review", "codexalt: levels 3-3"])
        for kind in ("docs", "ui"):
            pick, = route.resolve_reviews("claude", text, [], kinds=(kind,), level=2)
            self.assertEqual((pick.kind, pick.effective, pick.run.agent, pick.selected), (kind, "code", "codexalt", 3))

    def test_no_matrix_preserves_capability_and_same_family_routes_without_borrowing(self):
        for present, authors, expected in ((("claude", "codex"), ["claude"], ("codex", "capability")),
                                          (("claude",), ["claude"], ("claude", "same-family")),
                                          (("claude", "codex", "antigravity"), ["claude", "codex"],
                                           ("antigravity", "capability"))):
            with self.subTest(present=present):
                pick, = route.resolve_reviews(authors, host(present), [], kinds=("code",), level=2)
                self.assertEqual((pick.family, pick.reason), expected)
                self.assertEqual((pick.level, pick.selected, pick.borrowed, pick.cell), (2, 2, False, None))

    def test_rejected_matrix_preserves_an_in_level_route_without_authorizing_a_fallback(self):
        from tests.decision_matrix_fixture import host as machine_host
        for band in ("2-2", "3-3"):
            text = machine_host(["claude: levels 1-5; roles code-review", f"codexalt: levels {band}"])
            source = route.dm.source_state(text, b"{")
            if band == "2-2":
                pick, = route.resolve_reviews("claude", text, [], kinds=("code",), level=2, source=source)
                self.assertEqual((pick.family, pick.selected), ("codex", 2))
            else:
                with self.assertRaises(route.NoFallbackFamily):
                    route.resolve_reviews("claude", text, [], kinds=("code",), level=2, source=source)

    def test_codex_review_availability_follows_its_matrix_installs(self):
        now = qp.now()
        def line(label, remaining):
            return (f"Quota codex/{label}: measured {qp.stamp(now)}; codex weekly: {remaining}% remaining, "
                    f"resets {qp.stamp(now + timedelta(days=1))}")
        only_extra = ("## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n"
                      "- claude: levels 1-5\n- codexalt: levels 1-5; roles code-review\n")
        both = only_extra.replace("- codexalt:", "- codex: levels 1-5\n- codexalt:")
        # The only Codex matrix line is depleted; a healthy, unassigned default home does not make Codex available.
        self.assertIn("codex", route.review_blocked(host() + only_extra, [line("default", 80), line("alt", 2)],
                                                    "code-review", current=now))
        # A healthy eligible extra keeps Codex available while the default home is depleted.
        self.assertNotIn("codex", route.review_blocked(host() + both, [line("default", 2), line("alt", 80)],
                                                       "code-review", current=now))
        self.assertIn("codex", route.review_blocked(host() + both, [line("default", 2), line("alt", 2)],
                                                    "code-review", current=now))

    def test_multiple_claude_installs_and_spent_pools(self):
        now = qp.now()
        def line(label, remaining, group="week-all", window="weekly"):
            return f"Quota claude/{label}: measured {qp.stamp(now)}; {group} {window}: {remaining}% remaining, resets {qp.stamp(now + timedelta(hours=1))}"
        session_spent = line("default", 0, "session", "5h")
        self.assertEqual(route.blocked_families([session_spent], now), {"claude"})
        self.assertEqual(route.blocked_families([session_spent, line("alt", 50)], now), set())
        self.assertEqual(route.blocked_families([line("default", 1), line("other", 50)], now), set())
        self.assertEqual(route.blocked_families([line("default", 1), line("other", 0)], now), {"claude"})
        self.assertEqual(route.blocked_families([line("default", 0, "week-model")], now), set())
        self.assertEqual(route.blocked_families([line("default", 10)], now), set())

    def test_a_weekly_floor_raises_the_line_for_that_installs_weekly_pools_only(self):
        now = qp.now()
        reset = qp.stamp(now + timedelta(hours=1))

        def line(remaining, window="weekly", floor=None):
            return (f"Quota claude/work: measured {qp.stamp(now)}; week-all {window}: {remaining}% remaining, "
                    f"resets {reset}" + (f"; weekly floor {floor}%" if floor else ""))
        self.assertEqual(route.blocked_families([line(14, floor=15)], now), {"claude"})
        self.assertEqual(qp.quota_state([line(14, floor=15)], "claude", current=now), "out")
        self.assertEqual(qp.quota_state([line(15, floor=15)], "claude", current=now), "ok")
        self.assertEqual(route.blocked_families([line(15, floor=15)], now), set())
        self.assertEqual(route.blocked_families([line(14)], now), set())
        self.assertEqual(route.blocked_families([line(14, window="5h", floor=15)], now), set())
        # Another install without a floor still keeps the family reachable.
        other = f"Quota claude/default: measured {qp.stamp(now)}; week-all weekly: 50% remaining, resets {reset}"
        self.assertEqual(route.blocked_families([line(14, floor=15), other], now), set())


OWNER_LINE = ("- antigravity: levels 1-5; works on design, video, image-generation, transcription; models "
              "gemini-4-argon-high then gemini-3.8-flash-high for security-review | gemini-4-hydrogen-high for design, "
              "video, three-d, image-generation, levels 4-5 | gemini-4-argon-high for implement, levels 4-5 | "
              "gemini-3.8-flash-high for code-review | gemini-3.8-flash-high for levels 3-4; roles {roles}")


def owner(roles="code-review, security-review"):
    return ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n"
            "- codex: levels 1-5; roles advisor\n" + OWNER_LINE.format(roles=roles) + "\n")


class ModelQuotaTest(ReviewRouteTestCase):
    def test_base_merge_keeps_quota_and_reachability_checks(self):
        import run_choice
        from tests.test_route_pick import BASE_MERGE_MATRIX, depleted, host as pick_host

        text = pick_host(BASE_MERGE_MATRIX)
        quota = depleted("codex")[0].replace("/default:", "/alt:")
        runs = run_choice.runs(text, [quota], "base-merge", 1, author="codex")
        self.assertEqual({run.agent: run.drop for run in runs},
                         {"claude": "not the author family", "claudealt": "not the author family",
                          "codexalt": "out of quota"})
        text = text.replace("| Claude Code | — | yes |", "| Claude Code | — | no |")
        runs = run_choice.runs(text, [], "base-merge", 1, author="codex")
        self.assertEqual(next(run.drop for run in runs if run.agent == "codexalt"), "unreachable from claude")

    """docs/specs/matrix-models.md: Antigravity's quota judged per review kind on the model its rules choose."""

    def agy(self, **pools):
        now = qp.now()
        body = "; ".join(f"{name.replace('_', '-')} 5h: {p}% remaining, resets {qp.stamp(now + timedelta(hours=1))}"
                         for name, p in pools.items())
        return [f"Quota agy/default: measured {qp.stamp(now)}; {body}"]

    def families(self, lines, text=None):
        rows = route.route("claude", host() + (text or owner()), lines)
        return rows[0][0], rows[1][0]

    def test_argon_alone_depleted_keeps_both_reviews(self):
        self.assertEqual(self.families(self.agy(argon=3, gemini=60)), ("antigravity", "antigravity"))
        self.assertNotIn("antigravity", route.review_blocked(host() + owner(), self.agy(argon=3, gemini=60), "security-review"))

    def test_gemini_depleted_moves_both_reviews(self):
        # The excluded Argon and Flash pins print a Gemini review cell, so the gemini pool decides both kinds.
        self.assertEqual(self.families(self.agy(argon=60, gemini=3)), ("codex", "codex"))
        hydrogen = owner().replace("gemini-4-argon-high then gemini-3.8-flash-high for security-review",
                                   "claude-opus-5-5-high for security-review")
        self.assertEqual(self.families(self.agy(claude_gpt=60, gemini=3), hydrogen), ("codex", "antigravity"))

    def test_both_depleted_or_a_marker_drops_it(self):
        self.assertEqual(self.families(self.agy(argon=3, gemini=3)), ("codex", "codex"))
        now = qp.now()
        marker = (f"Quota agy: rate-limit marker {qp.stamp(now - timedelta(minutes=5))}; "
                  f"out of quota until {qp.stamp(now + timedelta(hours=1))} (advisory)")
        self.assertEqual(self.families([marker] + self.agy(argon=60, gemini=60)), ("codex", "codex"))

    def test_default_choice_reads_the_review_cell_pool(self):
        text = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n- codex: levels 1-5; roles advisor\n"
                "- antigravity: levels 1-5; models gemini-4-argon-high for implement; roles code-review, security-review\n")
        self.assertEqual(self.families(self.agy(argon=60, gemini=60, other=3), text), ("antigravity", "antigravity"))
        self.assertEqual(self.families(self.agy(argon=60, gemini=3), text), ("codex", "codex"))

    def test_level_bound_rule_needs_the_level(self):
        text = ("## Assignment matrix\n\n- Consent: yes (2026-11-14)\n- Judge: host\n- codex: levels 1-5; roles advisor\n"
                "- antigravity: levels 1-5; models gemini-3.8-flash-high for code-review, levels 3-4; roles code-review\n")
        lines = self.agy(argon=3, gemini=60)
        self.assertEqual(route.route("claude", host() + text, lines, kinds=("code",), level=3)[0][0], "antigravity")
        # Without a level the rule cannot match, so the review cell's gemini pool decides.
        self.assertEqual(route.route("claude", host() + text, lines, kinds=("code",))[0][0], "antigravity")
        self.assertEqual(route.route("claude", host() + text, self.agy(argon=60, gemini=3), kinds=("code",))[0][0], "codex")

    def test_without_rules_the_review_cell_pool_decides(self):
        text = matrix(code="antigravity", security="antigravity", advisor="codex")
        self.assertEqual(self.families(self.agy(argon=3, gemini=60), text), ("antigravity", "antigravity"))
        self.assertEqual(self.families(self.agy(argon=60, gemini=3), text), ("codex", "codex"))
        # The family as a whole (the app, unset or default model) is out only when every pool is out.
        self.assertEqual(route.blocked_families(self.agy(argon=3, gemini=60)), set())
        self.assertEqual(route.blocked_families(self.agy(argon=3, gemini=3, claude_gpt=2)), {"antigravity"})

    def test_invalid_rule_routes_nothing(self):
        with self.assertRaises(ValueError):
            route.route("claude", host() + owner().replace("for code-review", "for reviewing"), [])


OPUS = {"claude": (3, True)}


class HigherModelRouteTest(ReviewRouteTestCase):
    """docs/specs/higher-model-reviews.md part F: a review role held by a higher model of the author's family."""

    FABLE = "claude-fable-5-2 for code-review, security-review, levels 4-5"

    def matrix(self, *lines):
        return "## Assignment matrix\n\n- Consent: yes (2026-12-04)\n- Judge: host\n" + "".join(f"- {x}\n" for x in lines)

    def work(self, rules=FABLE, roles="code-review, security-review", *more):
        more = more or ("codex: levels 1-5; roles ui-review, docs-review",)
        return host(("claude", "codex")) + self.matrix(
            "claude: levels 1-5", f"claudealt: levels 1-5; models {rules}; roles {roles}", *more)

    def quota(self, agent, label, percent, pool="week-all", floor=""):
        now = qp.now()
        return (f"Quota {agent}/{label}: measured {qp.stamp(now)}; {pool} weekly: {percent}% remaining, "
                f"resets {qp.stamp(now + timedelta(days=2))}{floor}")

    def pick(self, text, lines=(), author="claude", ranks=OPUS, level=4, kinds=("code", "security"), **more):
        return route.route(author, text, list(lines), ranks=ranks, level=level, kinds=kinds, **more)

    def test_the_holder_stays_and_the_row_names_its_run(self):
        row = ("claude", "agent", "assigned-higher-model-one-run-two-comments", "claudealt", "claude-fable-5-2", "effort=medium")
        spent = [self.quota("codex", "default", 0, pool="codex")]
        self.assertEqual(self.pick(self.work(), spent), [row, row])
        self.assertEqual(self.pick(self.work(), spent, kinds=("code",)), [row[:2] + ("assigned-higher-model",) + row[3:]])
        # No reading is unknown, which excludes nothing; the default install's quota says nothing about the holder.
        self.assertEqual(self.pick(self.work(), spent + [self.quota("claude", "default", 2)]), [row, row])
        # Fable counts without complete evidence of the author's model, unless it wrote part of the change.
        self.assertEqual(self.pick(self.work(), spent, ranks={"claude": (0, False)}), [row, row])

    def test_an_owner_marked_default_is_the_codex_review_pin(self):
        # Decision 46 leaves the level-5 code-review default as the only marked pin. Use a Terra author
        # so both Astra and Sol qualify by rank.
        from datetime import date
        data = {"schema": 1, "consent": "2026-12-07", "source": {"legacy_digest": None, "converted": None},
                "installs": {name: {"levels": [1, 5]} for name in ("claude", "codex")}, "rows": {}}
        text = host(("claude", "codex"))
        confirmed = route.dm.source_state(text, json.dumps(data).encode(), date(2026, 12, 9))
        self.assertEqual(confirmed.state, "matrix")
        terra = {"codex": (route.model_rank("codex", "gpt-6.1-terra"), True)}
        row = ("codex", "headless", "assigned-higher-model", "codex", "gpt-6.3-astra", "effort=medium")
        for kind in ("code", "security"):
            with self.subTest(kind=kind):
                self.assertEqual(self.pick(text, [self.quota("claude", "default", 0)],
                                           author="codex", ranks=terra, level=5, kinds=(kind,), source=confirmed),
                                 [row] if kind == "code" else [("codex", "headless", "same-family")])
        rows = self.pick(text, author="codex", ranks=terra, level=4, kinds=("code",), source=confirmed)
        self.assertEqual(rows[0][:3], ("claude", "agent", "assigned"))

    def test_state_none_keeps_the_owner_marked_codex_pin(self):
        # Code review B7 of PR 529: with neither file nor section the default rows still hold decision 37's pin, and
        # every other choice keeps the legacy order (the default rows' family order stays deferred).
        text = host(("claude", "codex"))
        none = route.dm.source_state(text, None)
        self.assertEqual(none.state, "none")
        terra = {"codex": (route.model_rank("codex", "gpt-6.1-terra"), True)}
        row = ("codex", "headless", "assigned-higher-model", "codex", "gpt-6.3-astra", "effort=medium")
        for kind in ("code", "security"):
            with self.subTest(kind=kind):
                self.assertEqual(self.pick(text, [self.quota("claude", "default", 0)],
                                           author="codex", ranks=terra, level=5, kinds=(kind,), source=none),
                                 [row] if kind == "code" else [("codex", "headless", "same-family")])
                self.assertEqual(self.pick(text, author="codex", ranks=terra, level=5, kinds=(kind,), source=none),
                                 [("claude", "agent", "capability")])
        rows = self.pick(text, author="codex", ranks=terra, level=4, kinds=("code",), source=none)
        self.assertEqual(rows[0][:3], ("claude", "agent", "capability"))
        # A Codex reading out of quota leaves the pin unusable.
        out = [self.quota("codex", "default", 0, pool="week-all")]
        rows = self.pick(text, out, author="codex", ranks=terra, level=5, kinds=("code",), source=none)
        self.assertNotEqual(rows[0][0], "codex")

    @staticmethod
    def confirmed(text, rows):
        from datetime import date
        data = {"schema": 1, "consent": "2026-12-07", "source": {"legacy_digest": None, "converted": None},
                "installs": {name: {"levels": [1, 5]} for name in ("claude", "codex", "antigravity")}, "rows": rows}
        source = route.dm.source_state(text, json.dumps(data).encode(), date(2026, 12, 9))
        assert source.state == "matrix", source.note
        return source

    def test_an_author_model_entry_never_hides_a_later_entry_of_its_install(self):
        # Code review B3 of PR 529: the author rule applies while the resolver selects among the family's entries, so
        # the Gemini candidate of the Antigravity install reviews a Claude change though a Claude-model candidate of
        # the same install comes first.
        def C(install, model, effort="medium"):
            return {"install": install, "model": model, "effort": effort}
        source = self.confirmed(host(), {"review.code": {"1-5": [
            C("antigravity", "claude-opus-5-5"), C("antigravity", "gemini-4-carbon"), C("codex", "gpt-6.2-sol")]}})
        self.assertEqual(self.pick(host(), author="claude", level=3, kinds=("code",), source=source),
                         [("antigravity", "headless", "assigned")])

    def cross_family_fixture(self, text):
        source = self.confirmed(text, {"review.code": {"1-4": {"default": True}, "5": [
            {"install": "codex", "model": "gpt-6.3-astra", "effort": "medium"},
            {"install": "claude", "model": "claude-fable-5-2", "effort": "medium"},
            {"install": "antigravity", "model": "gemini-4-carbon", "effort": "medium"}]}})
        return dict(author="codex", ranks={"codex": (3, True)}, level=5, kinds=("code",), source=source)

    def test_cross_family_reviewer_precedes_the_higher_role_pin(self):
        text = host()
        lines = [self.quota("claude", "default", 80)]
        self.assertEqual(self.pick(text, lines, **self.cross_family_fixture(text)),
                         [("claude", "agent", "capability")])

    def test_higher_role_pin_survives_unreachable_and_depleted_alternatives(self):
        from tests.decision_matrix_fixture import machine, reach
        text = machine() + reach(blocked=("antigravity",))
        lines = [self.quota("claude", "default", 0)]
        self.assertEqual(self.pick(text, lines, dispatcher="claude", **self.cross_family_fixture(text)),
                         [("codex", "headless", "assigned-higher-model", "codex", "gpt-6.3-astra", "effort=medium")])

    def test_a_docs_review_follows_the_dispatching_coordinator(self):
        # Code review B1 of PR 529: the docs owner is checked from the coordinator that dispatches, not the one the
        # host config records; Codex cannot reach Antigravity here, so its docs review takes the code route.
        from tests.decision_matrix_fixture import machine
        text = machine() + ("## Coordinators and reach\n\n| Coordinator | Claude Code | Codex | Antigravity | ZCode |\n"
                            "| --- | --- | --- | --- | --- |\n| Claude Code | — | yes | yes | yes |\n"
                            "| Codex | yes | — | no: blocked | yes |\n| Antigravity | yes | yes | — | yes |\n\n")
        source = self.confirmed(text, {"review.docs": {"1-5": [
            {"install": "antigravity", "model": "gemini-4-carbon", "effort": "medium"},
            {"install": "codex", "model": "gpt-6.2-sol", "effort": "medium"}]}})
        answer = {}
        rows = self.pick(text, author="claude", level=3, kinds=("docs",), source=source, answer=answer)
        self.assertEqual((rows, answer["effective"]), ([("antigravity", "headless", "assigned")], {"docs": "docs"}))
        answer = {}
        rows = self.pick(text, author="claude", level=3, kinds=("docs",), source=source, dispatcher="codex",
                         answer=answer)
        self.assertEqual(answer["effective"], {"docs": "code"})
        self.assertNotEqual(rows[0][0], "antigravity")

    def test_every_missing_condition_goes_to_another_family(self):
        reach = ("\n## Coordinators and reach\n\n| Coordinator | Claude Code | Codex | Antigravity |\n| --- | --- | --- | --- |\n"
                 "| Codex | no | — | yes |\n\n")
        text = self.work()
        cases = {
            "no level": (text, {"level": None}), "level without the rule": (text, {"level": 3}),
            "below the model's level": (self.work("claude-fable-5-2 for code-review, security-review"), {"level": 3}),
            "out of quota": (text, {"lines": [self.quota("claude", "alt", 2)]}),
            "below its floor": (text, {"lines": [self.quota("claude", "alt", 12, floor="; weekly floor 20%")]}),
            "same rank": (text, {"ranks": {"claude": (4, True)}}), "no evidence and no Fable": (
                self.work("claude-opus-5-5 for code-review, security-review"), {"ranks": {"claude": (0, False)}}),
            "an alias": (self.work("fable for code-review, security-review"), {}),
            "no pin": (host(("claude", "codex")) + self.matrix("claude: levels 1-5; roles code-review, security-review",
                                                               "codex: levels 1-5"), {"ranks": {"claude": (2, True)}}),
            "not the holder": (self.work(self.FABLE, "advisor", "codex: levels 1-5; roles code-review, security-review"), {}),
            "line outside the level": (text.replace("claudealt: levels 1-5", "claudealt: levels 1-3"), {}),
            "unreachable": (text + reach, {"dispatcher": "codex"}),
        }
        for name, (text, more) in cases.items():
            with self.subTest(name):
                rows = self.pick(text, **more)
                self.assertEqual({(len(r), r[0], "higher" in r[2]) for r in rows}, {(3, "codex", False)}, rows)
        # The picker replaces an excluded pin by a lower cell, so the holder would not run a higher model.
        astra = host(("claude", "codex")) + self.matrix("claude: levels 1-5", "codex: levels 1-5; models gpt-6-astra for "
                                                        "code-review, security-review; roles code-review, security-review")
        self.assertEqual({r[0] for r in self.pick(astra, author="codex", ranks={"codex": (3, True)})}, {"claude"})
        real = astra.replace("gpt-6-astra", "gpt-6.2-astra")
        spent = [self.quota("claude", "default", 0)]
        self.assertEqual(self.pick(real, spent, author="codex", ranks={"codex": (3, True)})[0][3:],
                         ("codex", "gpt-6.2-astra", "effort=high"))

    def test_docs_and_ui_never_take_the_code_role_s_exception(self):
        for more in (("codex: levels 1-5; roles ui-review, docs-review",), ("codex: levels 1-5",)):
            for kind in ("docs", "ui"):
                with self.subTest(more=more, kind=kind):
                    self.assertEqual(self.pick(self.work(self.FABLE, "code-review, security-review", *more), kinds=(kind,))[0][0], "codex")
        own = self.work("claude-fable-5-2 for ui-review", "ui-review", "codex: levels 1-5; roles code-review, security-review")
        self.assertEqual(self.pick(own, kinds=("code", "ui")), [
            ("codex", "headless", "assigned"),
            ("codex", "headless", "capability")])
        self.assertEqual(self.pick(own, [self.quota("codex", "default", 0, pool="codex")], kinds=("ui",)), [
            ("claude", "agent", "assigned-higher-model", "claudealt", "claude-fable-5-2", "effort=high")])

    def test_one_run_needs_one_install_and_one_model(self):
        both = "claude-mythos-5-2 for security-review, levels 5-5 | " + self.FABLE
        spent = [self.quota("codex", "default", 0, pool="codex")]
        rows = self.pick(self.work(both), spent, level=5)
        self.assertEqual([r[2:5] for r in rows], [("assigned-higher-model", "claudealt", "claude-fable-5-2"),
                                                  ("assigned-higher-model", "claudealt", "claude-mythos-5-2")])
        self.assertTrue(all(r[2].endswith("two-comments") for r in self.pick(self.work(both), spent, level=4)))
        # A Codex author: two Claude lines with their own pins, then one line with two pins, are two runs.
        split = host(("claude", "codex")) + self.matrix(
            "claude: levels 1-5; models claude-sonnet-5-5 for code-review; roles code-review",
            "claudealt: levels 1-5; models claude-opus-5-5 for security-review; roles security-review", "codex: levels 1-5")
        line = host(("claude", "codex")) + self.matrix("claude: levels 1-5; models claude-sonnet-5-5 for code-review | claude-opus-5-5 "
                                                       "for security-review, levels 4-5; roles code-review, security-review")
        for text in (split, line):
            for level in (None, 4):
                rows = self.pick(text, author="codex", ranks={}, level=level)
                self.assertEqual(rows, [("claude", "agent", "assigned")] * 2)
        self.assertEqual(self.pick(line, author="codex", ranks={}, level=3), [("claude", "agent", "assigned")] * 2)
        matching = line.replace("claude-sonnet-5-5 for code-review", "claude-sonnet-5-6 for code-review")
        self.assertEqual(self.pick(matching, author="codex", ranks={}, level=3),
                         [("claude", "agent", "assigned-one-run-two-comments")] * 2)
        # Without a pin the table's two models stay one run (owner decision, 04/12/2026).
        plain = host(("claude", "codex")) + self.matrix("codex: levels 1-5; roles code-review, security-review")
        for level in (None, 1, 2, 3, 4, 5):
            self.assertEqual(self.pick(plain, level=level), [("codex", "headless", "assigned-one-run-two-comments")] * 2)

    def test_a_fallback_names_one_family_for_every_kind(self):
        alone = self.work(self.FABLE, "code-review, security-review", "codex: levels 1-5; roles ui-review")
        spent = [self.quota("codex", "default", 2, "codex")]
        rows = self.pick(alone, spent, kinds=("code", "security", "ui"))
        self.assertEqual([(r[0], r[2].split("-one")[0]) for r in rows], [("claude", "same-family")] * 3)
        self.assertEqual({len(r) for r in rows}, {3})
        # Two author families, one kind on a higher pin: one family takes them all, whichever had a role.
        ranks = {"claude": (4, True), "codex": (3, True)}
        two = host(("claude", "codex")) + self.matrix(
            "claude: levels 1-5; roles security-review", "codex: levels 1-5; models gpt-6.2-astra for code-review; roles code-review")
        rows = self.pick(two, author=("claude", "codex"), ranks=ranks)
        self.assertEqual({(r[0], len(r)) for r in rows}, {("claude", 3)})
        self.assertEqual({r[0] for r in self.pick(two, [self.quota("claude", "default", 2)], author=("claude", "codex"), ranks=ranks)},
                         {"codex"})
        # An install whose line does not take the level, or that this coordinator cannot reach, goes last.
        short = host(("codex", "antigravity")) + self.matrix("codex: levels 1-5; roles code-review, security-review", "antigravity: levels 1-3")
        unreached = two + ("\n## Coordinators and reach\n\n| Coordinator | Claude Code | Codex |\n| --- | --- | --- |\n| Codex | no | — |\n")
        self.assertEqual({r[0] for r in self.pick(short, author=("codex", "antigravity"), ranks={})}, {"codex"})
        self.assertEqual({r[0] for r in self.pick(unreached, author=("claude", "codex"), ranks={"claude": (4, True), "codex": (4, True)},
                                                  dispatcher="codex")}, {"codex"})

    def test_a_ui_fallback_spends_the_code_review_pool(self):
        # A UI review that stays with its authors is run as a code review, so its own pin's spent pool does not matter.
        now = qp.now()
        text = host(("claude", "antigravity")) + self.matrix(
            "claude: levels 1-5", "antigravity: levels 1-5; models claude-opus-5-5 for ui-review; roles code-review, security-review")
        reset = qp.stamp(now + timedelta(hours=1))
        lines = [f"Quota agy/default: measured {qp.stamp(now)}; claude-gpt 5h: 2% remaining, resets {reset}; "
                 f"gemini 5h: 80% remaining, resets {reset}", self.quota("claude", "default", 2)]
        self.assertEqual({r[2] for r in self.pick(text, lines, author="antigravity")}, {"same-family-one-run-two-comments"})
        for ui in ("", "ui-review, "):  # the author family itself may hold the ui role
            rows = self.pick(text.replace("roles code", f"roles {ui}code"), lines, author="antigravity",
                             kinds=("code", "security", "ui"))
            self.assertEqual([(r[0], r[2].split("-one")[0]) for r in rows], [("antigravity", "same-family")] * 3)

    def test_no_single_fallback_family_stops_before_dispatch(self):
        kinds = ("code", "security", "ui")
        spent = [self.quota("codex", "default", 2, "codex")]
        # The only author family has quota, and no line that takes level 4: the picker would list nothing for it.
        for line, level, stops in (("antigravity: levels 1-3", 4, True), ("antigravity: levels 1-3", 3, False),
                                   ("antigravity: levels 1-3", None, False), ("antigravity: levels 1-5", 4, False)):
            text = host(("codex", "antigravity")) + self.matrix("codex: levels 1-5; roles code-review, security-review", line)
            with self.subTest(line=line, level=level):
                if stops:
                    with self.assertRaises(route.NoFallbackFamily):
                        self.pick(text, spent, author="antigravity", ranks={}, level=level, kinds=kinds)
                else:
                    rows = self.pick(text, spent, author="antigravity", ranks={}, level=level, kinds=kinds)
                    self.assertEqual({r[0] for r in rows}, {"antigravity"})
        # Nor does a family this coordinator cannot reach.
        reach = "\n## Coordinators and reach\n\n| Coordinator | Claude Code | Antigravity |\n| --- | --- | --- |\n| Claude Code | — | no |\n"
        with self.assertRaises(route.NoFallbackFamily):
            self.pick(text + reach, spent, author="antigravity", ranks={}, kinds=kinds, dispatcher="claude")
        self.assertTrue(self.pick(text + reach, spent, author="antigravity", ranks={}, kinds=kinds, dispatcher="codex"))

    def test_an_antigravity_higher_model_runs_where_its_model_can_be_chosen(self):
        text = host(("claude", "antigravity")) + self.matrix(
            "claude: levels 1-5", "antigravity: levels 1-5; model gemini-4-carbon-high; roles code-review, security-review")
        rows = self.pick(text, [self.quota("claude", "default", 0)], author="antigravity",
                         ranks={"antigravity": (2, True)})
        self.assertEqual(set(rows), {("antigravity", "headless", "assigned-higher-model-one-run-two-comments", "antigravity",
                                      "gemini-4-carbon-high", "effort=high")})
        # Every other Antigravity review is headless too (owner decision 09/12/2026).
        self.assertEqual({r[1] for r in self.pick(text)}, {"headless"})

    def test_pins_that_differ_in_their_effort_suffix_are_two_runs(self):
        def rows(pins):
            text = host(("claude", "antigravity")) + self.matrix(
                "claude: levels 1-5", f"antigravity: levels 1-5{pins}; roles code-review, security-review")
            return {r[2] for r in self.pick(text)}
        two, one = {"assigned"}, {"assigned-one-run-two-comments"}
        self.assertEqual(rows("; models gemini-4-neon-high for code-review | gemini-4-neon-low for security-review"), two)
        self.assertEqual(rows("; models gemini-4-neon-high for code-review"), two)
        # At level 4 the ceiling runs both of these at `high`; they are still two pins.
        self.assertEqual(rows("; models gemini-4-neon-high for code-review | gemini-4-neon-xhigh for security-review"), two)
        self.assertEqual(rows("; model gemini-4-neon-high"), one)
        self.assertEqual(rows("; model gemini-4-neon"), one)  # the table gives the effort, so one pin is one run
        self.assertEqual(rows(""), one)

    def test_borrowed_reviews_keep_distinct_pins_even_when_their_efforts_match(self):
        text = host(("claude", "antigravity")) + self.matrix(
            "claude: levels 1-5", "antigravity: levels 4-4; models gemini-4-neon-high for code-review | "
            "gemini-4-neon-xhigh for security-review; roles code-review, security-review")
        code, security = self.pick(text, level=3)
        self.assertEqual(code[2], security[2])
        self.assertEqual(code[2], "independence-level-band")
        self.assertEqual(code[3:8], security[3:8])

    def test_the_router_names_the_run_the_picker_prints(self):
        """F1: whatever the pin, the family's run is the first line the picker prints for it."""
        pins = ("", "; model claude-opus-5-5", "; model fable", "; model gpt-6-luna", "; model gpt-6-astra", "; model gpt-6.2-astra",
                "; model gemini-4-argon-high", "; models claude-fable-5-2 for {}, levels 4-5")
        for family in ("claude", "codex", "antigravity"):
            for kind in ("code", "security", "docs", "ui"):
                for pin in pins:
                    for level in range(1, 6):
                        role = kind + "-review"
                        text = host() + self.matrix(f"{family}: levels 1-5{pin.format(role)}; roles {role}", "zcode: levels 1-5")
                        run = route.family_run(route.dm.legacy_runs(text, [], role, level), family)
                        found = route_pick.lines(route_pick.pick(text, None, level, kind=role))[0].split()
                        self.assertEqual([run.agent, run.model, f"effort={run.effort}"], found[:3])
                        if family == "antigravity":
                            self.assertEqual(route.review_pools(text, family, kind, level),
                                             [route.quota_pool(family, run.model)])
                            self.assertEqual(route.quota_pool(family, run.model), route.quota_pool(family, found[1]))

    def test_fallback_evidence_reads_the_pool_of_the_replaced_pin(self):
        text = host() + self.matrix("codex: levels 1-5", "antigravity: levels 1-5; models gpt-6-luna for code-review; roles code-review")
        for level in (None, 1, 5):
            self.assertEqual(route.review_pools(text, "antigravity", "code", level), ["gemini"])

    def test_every_antigravity_review_cell_reads_one_pool(self):
        # `options` reads a cell as level 3 when the level is unknown.
        for kind in ("code-review", "security-review", "docs-review", "ui-review"):
            cells = route.dm.D["kinds"][route.dm.D["kind_alias"].get(kind, kind)]["antigravity"]
            self.assertEqual({route.quota_pool("antigravity", model) for model, _ in cells}, {"gemini"})


class SharedQuotaTest(ReviewRouteTestCase):
    """docs/specs/routing-resolver.md: one quota decision for routing and the merge check's fallback evidence."""

    def codex(self, five, weekly, floor=None):
        now = qp.now()
        return [f"Quota codex/default: measured {qp.stamp(now)}; codex 5h: {five}% remaining, resets "
                f"{qp.stamp(now + timedelta(hours=2))}; codex weekly: {weekly}% remaining, resets "
                f"{qp.stamp(now + timedelta(days=3))}" + (f"; weekly floor {floor}%" if floor else "")]

    def test_a_depleted_role_holder_hands_its_review_to_the_same_twin_the_picker_lists(self):
        # Code review of PR 470: `codex` holds code review and is out, `codexalt` holds security review with 20% left and
        # `codexthird` has 90%, but the first eligible matching line, `codexalt`, takes both reviews.
        now = qp.now()
        lines = [f"Quota codex/{label}: measured {qp.stamp(now)}; codex 5h: {left}% remaining, resets "
                 f"{qp.stamp(now + timedelta(hours=2))}" for label, left in (("default", 3), ("alt", 20), ("third", 90))]
        pin = "levels 1-5; model gpt-6.2-sol"
        text = host(("claude", "codex")) + (
            "## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n- claude: levels 1-5; roles advisor\n"
            f"- codex: {pin}; roles code-review\n- codexalt: {pin}; roles security-review\n- codexthird: {pin}\n")
        rows = route.route("claude", text, lines, level=3)
        self.assertEqual(rows, [("codex", "headless", "assigned-one-run-two-comments")] * 2)
        firsts = {kind: next(run.agent for run in route.dm.legacy_runs(text, lines, kind + "-review", 3)
                             if run.drop is None) for kind in ("code", "security")}
        self.assertEqual(firsts, {"code": "codexalt", "security": "codexalt"})

    def test_one_spent_window_puts_codex_out_and_routing_goes_same_family(self):
        # AC1: 5h 79% / weekly 2% is out (any pool the run spends), so a Claude author falls back to its own family.
        lines = self.codex(79, 2)
        self.assertEqual(qp.quota_state(lines, "codex"), "out")
        self.assertEqual(route.blocked_families(lines), {"codex"})
        rows = route.route("claude", host(("claude", "codex")) + matrix(code="codex", security="codex", advisor="claude"), lines)
        self.assertEqual([r[0] for r in rows], ["claude", "claude"])
        self.assertTrue(all(r[2].startswith("same-family") for r in rows))

    def test_the_decision_keeps_the_cached_precision(self):
        # Round-2 review of PR 418: the displayed precision keeps readings just under the threshold out.
        for fraction, text, state in ((.046, "4.6%", "out"), (.0496, "4.9%", "out"), (.05, "5%", "ok"),
                                      (.104, "10.4%", "ok"), (.29, "29%", "ok"), (1, "100%", "ok")):
            with self.subTest(fraction=fraction):
                self.assertEqual(qp.percent_text(fraction), text)
                self.assertEqual(qp.quota_state(self.codex(80, text[:-1]), "codex"), state)
        self.assertEqual(qp.quota_state(self.codex(80, "19.9", floor=20), "codex"), "out")
        self.assertEqual(qp.quota_state(self.codex(80, "20", floor=20), "codex"), "ok")

    def test_threshold_applies_to_implementation_and_review(self):
        text = host() + matrix(code="codex", security="codex", advisor="claude")
        for weekly, floor, threshold, expected in (
            (7, None, "", "ok"), (7, 5, "", "ok"),
            (7, None, "; threshold 10%", "out"), (4, 5, "", "out"), (15, 20, "", "out"),
        ):
            with self.subTest(weekly=weekly, floor=floor, threshold=threshold):
                lines = [self.codex(80, weekly, floor)[0] + threshold]
                self.assertEqual(qp.quota_state(lines, "codex"), expected)
                for kind in ("implement", "code-review"):
                    result = route_pick.pick(text, None, 3, author="claude", quota_lines=lines, kind=kind)
                    if expected == "out":
                        reason = "below weekly floor" if floor else "out of quota"
                        self.assertIn(("codex", reason), result.drops)
                    else:
                        self.assertIn("codex", [name for name, _ in result.survivors])

    def test_only_the_named_install_can_run_below_its_threshold_and_zero_still_drops(self):
        text = host() + matrix(code="codex", security="codex", advisor="claude")
        for left, expected in ((15, True), (0, False)):
            with self.subTest(left=left):
                lines = self.codex(80, left, floor=20)
                for allowed in ("claude", "codex"):
                    picked = route_pick.pick(text, None, 3, quota_lines=lines, quota_exception=allowed)
                    self.assertEqual(any(name == "codex" for name, _ in picked.survivors),
                                     expected and allowed == "codex")

    def test_app_model_parity_with_route_pick(self):
        # AC3: the app model's pool is unknown: out only when every pool is out, unknown when some are.
        now = qp.now()
        def agy(**pools):
            body = "; ".join(f"{n.replace('_', '-')} 5h: {v}% remaining, resets {qp.stamp(now + timedelta(hours=1))}"
                             for n, v in pools.items())
            return [f"Quota agy/default: measured {qp.stamp(now)}; {body}"]
        partly = agy(argon=3, gemini=60, claude_gpt=60)
        self.assertEqual(route.model_state(partly, "antigravity", "app"), "unknown")
        self.assertFalse(route.model_blocked(partly, "antigravity", "app"))
        self.assertTrue(route.model_blocked(partly, "antigravity", "gemini-4-argon-high"))
        spent = agy(argon=3, gemini=2, claude_gpt=1)
        self.assertTrue(route.model_blocked(spent, "antigravity", "app"))
        # The implementation picker reaches the same answer for the same reading.
        text = host() + ("## Assignment matrix\n\n- Consent: yes (2026-11-09)\n- Judge: host\n"
                         "- claude: levels 1-5\n- antigravity: levels 1-5; model app\n")
        result = route_pick.pick(text, None, 3, quota_lines=partly)
        self.assertIn("antigravity", [agent for agent, _ in result.survivors])
        result = route_pick.pick(text, None, 3, quota_lines=spent)
        self.assertIn(("antigravity", "out of quota"), result.drops)

    def test_expected_installs_need_every_reading(self):
        now = qp.now()
        line = self.codex(50, 2)[0]
        self.assertEqual(qp.quota_state([line], "codex", configured={"default"}), "out")
        self.assertEqual(qp.quota_state([line], "codex", configured={"default", "other"}), "unknown")
        self.assertEqual(qp.quota_state([], "codex", configured={"default"}), "unknown")
        self.assertEqual(qp.quota_state([line], "zcode"), "unknown")
        self.assertEqual(qp.quota_state([line], "codex", configured=set()), "out")  # unconfigured: the status lines
        self.assertEqual(qp.quota_state([line], "codex", configured=None), "out")
        marker = (f"Quota codex: rate-limit marker {qp.stamp(now - timedelta(minutes=5))}; "
                  f"out of quota until {qp.stamp(now + timedelta(hours=1))} (advisory)")
        self.assertEqual(qp.quota_state([marker], "codex", configured={"default"}), "out")


class VersionAuthorEvidenceTest(ReviewRouteTestCase):
    def test_ten_ranges_share_one_object_budget_across_worktrees(self):
        repo = VersionRepository(self)
        tree = repo.git("rev-parse", "HEAD^{tree}")
        history = [repo.base]
        for number in range(20):
            history.append(repo.git("commit-tree", tree, "-p", history[-1], "-m",
                                    f"Change {number}\n\nCo-Authored-By: Codex <noreply@example.com>"))
        linked = repo.root.parent / "linked"
        repo.git("worktree", "add", "--detach", str(linked), history[-1])
        _, common = route.git_dirs(repo.root)
        costs = []
        with mock.patch.dict(route.spent, {"bytes": 0}):
            for oid in history:
                route.git_object(common, oid)
                costs.append(route.spent["bytes"])
        with mock.patch.object(route, "MAX_LOOKUP_BYTES", costs[-1]), mock.patch.dict(route.spent, {"bytes": 0}):
            for index in range(11, 21):
                base, head = history[index - 1:index + 1]
                checkout = repo.root if index % 2 else linked
                self.assertEqual(route.author_evidence(checkout, bound(head, "codex"), base=base, head=head)[0],
                                 ("codex",))
                self.assertEqual(route.spent["bytes"], costs[index])

    def test_shared_history_matches_cold_reads_in_both_orders(self):
        repo = VersionRepository(self)
        tree = repo.git("rev-parse", "HEAD^{tree}")
        good = repo.git("commit-tree", tree, "-p", repo.base, "-m",
                        "Good\n\nCo-Authored-By: Claude Opus 5.5 <noreply@example.com>")
        malformed = repo.git("commit-tree", tree, "-p", good, "-m",
                             "Malformed\n\nCo-Authored-By: Unknown <noreply@example.com>")
        final = repo.git("commit-tree", tree, "-p", malformed, "-m",
                         "Final\n\nCo-Authored-By: Codex <noreply@example.com>")
        ranges = [(malformed, final, bound(final, "codex")), (repo.base, good, bound(good, "claude")),
                  (good, malformed, bound(malformed, "codex"))]
        script = """
import json
import sys

sys.path.insert(0, sys.argv[1])
import review_route as route

answers = []
for base, head, ledger in json.loads(sys.argv[3]):
    try:
        answers.append(route.author_evidence(sys.argv[2], ledger, base=base, head=head))
    except ValueError as error:
        answers.append(str(error))
print(json.dumps([answers, route.spent["bytes"]]))
"""

        def read(cases):
            run = subprocess.run([sys.executable, "-I", "-c", script, str(ROOT / "scripts"), str(repo.root),
                                  json.dumps(cases)], cwd=repo.root, env=repo.env, check=True, capture_output=True,
                                 text=True)
            return json.loads(run.stdout)

        cold = [read([case]) for case in ranges]
        expected = [answers[0] for answers, _ in cold]
        self.assertEqual([expected[0][0], expected[1][0], expected[2]],
                         [["codex"], ["claude"], "unverified or conflicting trailers"])
        for order in (range(3), reversed(range(3))):
            indexes = list(order)
            answers, cost = read([ranges[index] for index in indexes])
            self.assertEqual(answers, [expected[index] for index in indexes])
            self.assertEqual(cost, cold[0][1])

    def test_commit_evidence_stays_with_its_common_folder(self):
        repo = VersionRepository(self)
        other = repo.root.parent / "other"
        repo.git("clone", "--no-hardlinks", "--quiet", str(repo.root), str(other))
        tree = repo.git("rev-parse", "HEAD^{tree}")
        head = repo.git("commit-tree", tree, "-p", repo.base, "-m",
                        "Local change\n\nCo-Authored-By: Codex <noreply@example.com>")
        ledger = bound(head, "codex")
        with mock.patch.dict(route.spent, {"bytes": 0}):
            expected = route.author_evidence(repo.root, ledger, base=repo.base, head=head)
            with self.assertRaisesRegex(ValueError, "missing object"):
                route.author_evidence(other, ledger, base=repo.base, head=head)
            source = repo.root / ".git" / "objects" / head[:2] / head[2:]
            target = other / ".git" / "objects" / head[:2] / head[2:]
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(source.read_bytes())
            self.assertEqual(route.author_evidence(other, ledger, base=repo.base, head=head), expected)
            spent = route.spent["bytes"]
            self.assertEqual(route.author_evidence(other, ledger, base=repo.base, head=head), expected)
            self.assertEqual(route.spent["bytes"], spent)

    def test_long_history_fits_a_single_read_of_each_commit(self):
        repo = VersionRepository(self)
        tree = repo.git("rev-parse", "HEAD^{tree}")
        base = head = repo.base
        commits = [head]
        merge_heads = []
        for number in range(110):
            base = repo.git("commit-tree", tree, "-p", base, "-m", f"Base change {number}")
            head = repo.git("commit-tree", tree, "-p", head, "-m",
                            f"Release change {number}\n\nCo-Authored-By: Codex <noreply@example.com>")
            commits.extend((base, head))
            head = repo.git("commit-tree", tree, "-p", head, "-p", base, "-m", f"Merge base {number}")
            commits.append(head)
            merge_heads.append(head)
        reviewed = repo.git("rev-parse", f"{head}^1")
        ledger = bound(reviewed, "codex")
        _, common = route.git_dirs(repo.root)
        # Scale the byte limit to this fixture's real loose-object costs.
        with mock.patch.dict(route.spent, {"bytes": 0}):
            for oid in commits:
                route.git_object(common, oid)
            unique_bytes = route.spent["bytes"]
        for budget in (unique_bytes, unique_bytes - 1):
            route._commit_evidence.cache_clear()
            with self.subTest(budget=budget), mock.patch.object(route, "MAX_LOOKUP_BYTES", budget), \
                    mock.patch.dict(route.spent, {"bytes": 0}):
                args = dict(base=base, head=head, carried=[merge_heads[-1], reviewed])
                if budget == unique_bytes:
                    self.assertEqual(route.author_evidence(repo.root, ledger, **args)[0], ("codex",))
                else:
                    with self.assertRaisesRegex(ValueError, "object lookup budget"):
                        route.author_evidence(repo.root, ledger, **args)


class LocalEvidenceTest(ReviewRouteTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.home = account(self, self.base / "account")
        self.checkout = self.base / "checkout"
        self.checkout.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Synthetic Author")
        self.git("config", "user.email", "author@example.com")
        (self.checkout / "sample.txt").write_text("first\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "Add fixture\n\nCo-Authored-By: Codex <noreply@example.com>")
        self.first = self.git("rev-parse", "HEAD").strip()
        self.git("commit", "--allow-empty", "-qm", "Prepare fixture\n\nCo-Authored-By: Codex <noreply@example.com>")
        self.second = self.git("rev-parse", "HEAD").strip()
        self.bind("codex")

    def bind(self, family):
        head = self.git("rev-parse", "HEAD").strip()
        dr.write_data("ledger.jsonl", bound(head, family).encode())

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.checkout, check=True, capture_output=True, text=True,
                              env={"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}).stdout

    def test_cli_names_the_unbound_head_and_the_binding_command(self):
        dr.write_data("ledger.jsonl", bound(self.first, "codex").encode())
        with mock.patch.object(Path, "cwd", return_value=self.checkout), \
                mock.patch.object(route, "routing_host_text", return_value=host()), \
                contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(route.main(["--base", self.first, "--kind", "code"]), 2)
        self.assertIn("the reviewed head has no bound writer in the ledger", error.getvalue())
        self.assertIn(self.second, error.getvalue())
        self.assertIn("ledger.py bind-head --agent <writer-agent>", error.getvalue())

    def test_a_malformed_head_binding_keeps_the_general_cli_error(self):
        dr.write_data("ledger.jsonl", json.dumps(dict(event="bind", head=self.second, agent="codex")).encode())
        with mock.patch.object(Path, "cwd", return_value=self.checkout), \
                mock.patch.object(route, "routing_host_text", return_value=host()), \
                contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(route.main(["--base", self.first, "--kind", "code"]), 2)
        self.assertEqual(error.getvalue(), "cannot route: the range's authors, the host config or the pull request "
                                           "could not be established\n")

    def test_loose_packed_worktree_and_packet_match_git(self):
        self.assertEqual(route.author_family(self.checkout, base=self.first), "codex")
        (self.checkout / "sample.txt").write_text("first\nsecond\n")
        self.git("commit", "-qam", "Extend fixture\n\nCo-Authored-By: Claude <noreply@example.com>")
        head = self.git("rev-parse", "HEAD").strip()
        packet = route.build_packet(self.checkout, self.first, head, ["criterion"], ["decision"], ["consumer"])
        self.assertEqual(packet["diff_stat"], [{"file": "sample.txt", "added": 1, "removed": 0}])
        self.assertEqual(packet["acceptance_criteria"], ["criterion"])
        self.git("gc", "--prune=now")
        self.bind("claude")
        self.assertEqual(route.author_family(self.checkout, base=self.second), "claude")
        self.assertEqual(packet, route.build_packet(self.checkout, self.first, head, ["criterion"], ["decision"], ["consumer"]))
        linked = self.base / "linked"
        self.git("worktree", "add", "--detach", str(linked), "HEAD")
        self.assertEqual(route.author_family(linked, base=self.second), "claude")

    def test_packet_refuses_control_names_and_excessive_text_diff(self):
        name = self.checkout / "bad\nname.txt"
        name.write_text("unsafe name\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Add control name")
        head = self.git("rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "tree name"):
            route.build_packet(self.checkout, self.first, head, [], [], [])
        self.git("rm", str(name))
        (self.checkout / "sample.txt").write_text("line\n" * 1001)
        self.git("commit", "-qam", "Add excessive text diff")
        head = self.git("rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "text diff"):
            route.build_packet(self.checkout, self.first, head, [], [], [])

    def test_pack_deltas_binary_modes_and_gitlinks(self):
        # Similar large blobs force pack delta objects, not only full objects.
        original = "".join(f"synthetic line {i:04d} repeated content\n" for i in range(700))
        (self.checkout / "large.txt").write_text(original)
        (self.checkout / "binary.bin").write_bytes(b"first\0binary")
        self.git("add", ".")
        self.git("commit", "-qm", "Add synthetic data\n\nCo-Authored-By: Codex <noreply@example.com>")
        base = self.git("rev-parse", "HEAD").strip()
        (self.checkout / "large.txt").write_text(original.replace("line 0350", "line changed"))
        (self.checkout / "binary.bin").write_bytes(b"second\0binary")
        (self.checkout / "sample.txt").chmod(0o755)
        self.git("add", ".")
        self.git("update-index", "--add", "--cacheinfo", "160000," + base + ",dependency")
        self.git("commit", "-qm", "Change synthetic data\n\nCo-Authored-By: Claude <noreply@example.com>")
        head = self.git("rev-parse", "HEAD").strip()
        expected = route.build_packet(self.checkout, base, head, [], [], [])
        self.git("repack", "-adf", "--window=50", "--depth=20")
        self.git("prune-packed")
        actual = route.build_packet(self.checkout, base, head, [], [], [])
        self.assertEqual(actual, expected)
        by_name = {item["file"]: item for item in actual["diff_stat"]}
        self.assertEqual(by_name["large.txt"], dict(file="large.txt", added=1, removed=1))
        self.assertTrue(by_name["binary.bin"]["binary"])
        self.assertEqual(by_name["sample.txt"], dict(file="sample.txt", added=0, removed=0))
        self.assertIn("dependency", by_name)

    def test_no_guess_for_legacy_ledger_and_head_bound_fallback(self):
        self.git("commit", "--allow-empty", "-qm", "A human-authored fixture")
        head = self.git("rev-parse", "HEAD").strip()
        with self.assertRaises(ValueError):
            route.author_family(self.checkout, json.dumps({"agent": "codex", "project": "synthetic"}), base=self.first)
        with self.assertRaisesRegex(ValueError, "trailers"):
            route.author_family(self.checkout, bound(head, "antigravity"), base=self.second)

    def test_bound_heads_establish_every_contributing_family(self):
        # AC4/AC5: a Claude session bound its inner head, Codex bound the tip: both families wrote the range.
        dr.write_data("ledger.jsonl", (bound(self.second, "claude-session") + "\n").encode())
        self.git("commit", "--allow-empty", "-qm", "Claude part\n\nCo-Authored-By: Claude Opus 5.5 <noreply@example.com>")
        inner = self.git("rev-parse", "HEAD").strip()
        self.git("commit", "--allow-empty", "-qm", "Codex part\n\nCo-Authored-By: Codex <noreply@example.com>")
        tip = self.git("rev-parse", "HEAD").strip()
        ledger = "\n".join((
            bound(inner, "claude-session"),
            json.dumps({"event": "start", "id": "d1", "ts": T0, "kind": "implement", "agent": "codex"}),
            json.dumps({"event": "finish", "id": "d1", "ts": T1, "outcome": "deferred", "head": tip, "agent": "codex"})))
        self.assertEqual(route.author_families(self.checkout, ledger, base=self.second), ("claude", "codex"))
        with self.assertRaisesRegex(ValueError, "several"):
            route.author_family(self.checkout, ledger, base=self.second)
        rows = route.route(route.author_families(self.checkout, ledger, base=self.second),
                           host() + matrix(code="codex", security="codex", advisor="antigravity"), [])
        self.assertEqual([r[0] for r in rows], ["antigravity", "antigravity"])
        # The head itself must be bound; a trailer of a family bound outside the range refuses.
        with self.assertRaisesRegex(ValueError, "ledger author"):
            route.author_families(self.checkout, ledger.splitlines()[0], base=self.second)
        with self.assertRaisesRegex(ValueError, "trailers"):
            route.author_families(self.checkout, "\n".join(ledger.splitlines()[1:]), base=self.second)

    def test_author_evidence_reads_the_models_of_every_binding(self):
        # docs/specs/higher-model-reviews.md part C
        dr.write_data("ledger.jsonl", b"")
        self.git("commit", "--allow-empty", "-qm", "Part\n\nCo-Authored-By: Codex <noreply@example.com>")
        tip = self.git("rev-parse", "HEAD").strip()
        def evidence(*rows):
            ledger = "\n".join(json.dumps({"event": "bind", "ts": T0, "head": tip, "agent": "codex", **row})
                               for row in rows)
            return route.author_evidence(self.checkout, ledger, base=self.second)[1]["codex"]
        self.assertEqual(evidence({"model": "gpt-6.2-sol"}), (3, True))
        self.assertEqual(evidence({}), (0, False))
        self.assertEqual(evidence({}, {"model": "gpt-6.1-terra"}), (2, True))
        self.assertEqual(evidence({"model": ""}, {"model": "gpt-6.1-terra"}), (2, True))
        self.assertEqual(evidence({"model": "gpt-6.1-terra"}, {"model": "gpt-6.2-astra"}), (4, True))
        self.assertEqual(evidence({"model": "gpt-6.2-sol"}, {"model": "unknown"}), (3, False))
        self.assertEqual(evidence({"model": "astra"}), (4, False))  # round 2 of PR 450: an alias keeps its known rank

    def test_a_non_exempt_merge_needs_no_trailer(self):
        # A merge that changes the reviewed tree still needs a binding, but not a Co-Authored-By trailer.
        self.git("checkout", "-q", "-b", "upstream", self.first)
        self.git("commit", "--allow-empty", "-qm", "Upstream work")
        upstream = self.git("rev-parse", "HEAD").strip()
        self.git("checkout", "-q", "-")
        self.git("merge", "-q", "--no-ff", "--no-commit", "upstream")
        (self.checkout / "sample.txt").write_text("edited in the merge\n")
        self.git("commit", "-qam", "Merge upstream into the branch")
        merge = self.git("rev-parse", "HEAD").strip()
        ledger = bound(merge, "codex")
        self.assertEqual(route.author_families(self.checkout, ledger, base=upstream), ("codex",))
        self.assertEqual(route.author_family(self.checkout, ledger, base=upstream), "codex")
        # A non-merge commit without a trailer still refuses, and a merge's own trailer must be a bound family.
        self.git("commit", "--allow-empty", "-qm", "Untagged fix")
        tip = self.git("rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "trailers"):
            route.author_families(self.checkout, bound(tip, "codex"), base=upstream)
        self.git("reset", "-q", "--hard", merge)
        self.git("commit", "--amend", "-qm", "Merge upstream\n\nCo-Authored-By: Antigravity <noreply@example.com>")
        amended = self.git("rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "trailers"):
            route.author_families(self.checkout, bound(amended, "codex"), base=upstream)
        # An unsupported co-author line on a merge is not a trailerless merge.
        self.git("reset", "-q", "--hard", merge)
        self.git("commit", "--amend", "-qm", "Merge upstream\n\nCo-authored-by: Somebody <someone@example.com>")
        unsupported = self.git("rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "trailers"):
            route.author_families(self.checkout, bound(unsupported, "codex"), base=upstream)

    def test_posted_reviewers_need_a_posted_accepted_review_at_the_head(self):
        # Security review of PR 418: only a finish with review_posted counts, paired with a review start.
        ledger = records(
            {"event": "start", "id": "r1", "kind": "review", "agent": "codex"},
            {"event": "finish", "id": "r1", "outcome": "accepted", "reviewed_head": HEAD, "review_posted": True},
            {"event": "start", "id": "r2", "kind": "review", "agent": "subagent"},
            {"event": "finish", "id": "r2", "outcome": "rejected", "reviewed_head": HEAD, "review_posted": True},
            {"event": "start", "id": "r3", "kind": "review", "agent": "antigravity"},
            {"event": "finish", "id": "r3", "outcome": "accepted", "reviewed_head": HEAD},
            {"event": "start", "id": "r4", "kind": "review", "agent": "claude-session"},
            {"event": "finish", "id": "r4", "outcome": "accepted", "reviewed_head": "b" * 40, "review_posted": True})
        self.assertEqual(route.posted_reviewers(HEAD, ledger), {"codex"})
        self.assertEqual(route.posted_reviewers("b" * 40, ledger), {"claude"})
        # Round 16: a task label with a Unicode line separator, written raw by ledger.py, stays one record.
        labelled = "\n".join(json.dumps(r, ensure_ascii=False) for r in (
            {"event": "start", "ts": T0, "id": "u1", "kind": "review", "agent": "antigravity",
             "task": "label\u2028with\u0085separators\u2029"},
            {"event": "finish", "ts": T1, "id": "u1", "outcome": "accepted", "reviewed_head": HEAD,
             "review_posted": True}))
        self.assertEqual(route.posted_reviewers(HEAD, ledger + "\n" + labelled), {"codex", "antigravity"})
        for corrupt in (
                records({"event": "start", "id": "r9", "kind": "implement", "agent": "codex"},
                        {"event": "finish", "id": "r9", "outcome": "accepted", "reviewed_head": HEAD, "review_posted": True}),
                records({"event": "finish", "id": "r8", "outcome": "accepted", "reviewed_head": HEAD, "review_posted": True}),
                ledger + '\n{"event": "finish", "event": "start"}',
                ledger + "\nnot json",
                ledger + "\n[1]"):
            with self.subTest(corrupt=corrupt[-40:]), self.assertRaises(ValueError):
                route.posted_reviewers(HEAD, corrupt)
        # Merge check of PR 418: a repeated start id pairs no finish, so an old repeat at another head no longer
        # blocks every pull request, while a repeat at this head is doubtful evidence and refuses (round 13: it is
        # never dropped, so it still contests a comment and still poisons a head).
        def repeat(head):
            return records({"event": "start", "id": "old", "kind": "review", "agent": "codex"},
                           {"event": "start", "id": "old", "kind": "review", "agent": "claude"},
                           {"event": "finish", "id": "old", "outcome": "accepted", "reviewed_head": head,
                            "review_posted": True, "review_comments": [11]})
        other = repeat("b" * 40)
        self.assertEqual(route.posted_reviewers(HEAD, other + "\n" + ledger), {"codex"})
        self.assertEqual(route.posted_reviews(HEAD, other), {})
        for check in (route.posted_reviewers, route.posted_reviews):
            for corrupt in (repeat(HEAD), repeat(HEAD) + "\n" + ledger, other + "\n[1]",
                            other + "\n" + json.dumps({"event": "finish", "id": [1], "reviewed_head": HEAD})):
                with self.subTest(check=check.__name__, corrupt=corrupt[-40:]), self.assertRaises(ValueError):
                    check(HEAD, corrupt)

    def test_dispatch_kinds_read_the_routed_kinds_of_a_review_start(self):
        # docs/specs/review-scope.md I6: the kinds `ledger.py start --review-kind` recorded, for post_review.py and
        # merge_check.py to count each marker only for its own kind.
        ledger = records(
            {"event": "start", "id": "r1", "kind": "review", "agent": "codex", "review_kinds": ["code", "docs"]},
            {"event": "start", "id": "r2", "kind": "review", "agent": "codex", "pick_query": {"review_kind": "both"}},
            {"event": "start", "id": "r3", "kind": "review", "agent": "codex"},
            {"event": "start", "id": "r4", "kind": "review", "agent": "codex", "review_kinds": ["code", "lint"]},
            {"event": "start", "id": "r5", "kind": "review", "agent": "codex", "review_kinds": "code"})
        self.assertEqual(route.dispatch_kinds("r1", ledger), {"code", "docs"})
        self.assertEqual(route.dispatch_kinds("r2", ledger), {"code", "security"})
        self.assertIsNone(route.dispatch_kinds("r3", ledger))
        for dispatch in ("r4", "r5", "r9"):
            self.assertEqual(route.dispatch_kinds(dispatch, ledger), frozenset())
        pr_ = route.review_pr
        self.assertEqual(pr_.review_kinds("docs,code"), ("code", "docs"))
        self.assertEqual(pr_.review_kinds("ui"), ("ui",))
        for value in ("ui,code", "code,code", "code,", "", None, "lint"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                pr_.review_kinds(value)
        self.assertTrue(pr_.routed_for(None, "security"))
        self.assertFalse(pr_.routed_for(frozenset({"code"}), "docs"))  # code review B1 of PR 552: the literal kind
        self.assertEqual(pr_.routed_kinds({"review_kinds": None, "pick_query": {"review_kind": "code"}}), frozenset())
        # Code review B3 / security review B3 of PR 552: stored elements are literal kinds, never CLI syntax.
        for listed in (["both"], ["code,security"], ["code", "code"], ["ui", "code"], ["code", 1], ["Code"]):
            with self.subTest(listed=listed):
                self.assertEqual(pr_.routed_kinds({"review_kinds": listed}), frozenset())
        self.assertEqual(pr_.routed_kinds({"review_kinds": ["ui"]}), frozenset({"ui"}))
        self.assertEqual(pr_.routed_kinds({"pick_query": {"review_kind": "both"}}), frozenset({"code", "security"}))
        self.assertFalse(pr_.routed_for(frozenset({"docs"}), "code"))
        self.assertFalse(pr_.routed_for(frozenset(), "code"))

    def test_posted_reviews_tie_each_recorded_comment_to_its_dispatch(self):
        # Round-3 review of PR 418: the comments a dispatch recorded back markers, each to one dispatch only.
        ledger = records(
            {"event": "start", "id": "r1", "kind": "review", "agent": "codex", "model": "gpt-x"},
            {"event": "finish", "id": "r1", "outcome": "accepted", "reviewed_head": HEAD, "review_posted": True,
             "review_comments": [11, 12]},
            {"event": "start", "id": "r2", "kind": "review", "agent": "codex", "model": "gpt-y"},
            {"event": "finish", "id": "r2", "outcome": "accepted", "reviewed_head": HEAD, "review_posted": True},
            {"event": "start", "id": "r3", "kind": "review", "agent": "antigravity", "model": "gemini-4-neon"},
            {"event": "finish", "id": "r3", "outcome": "accepted", "reviewed_head": HEAD, "review_posted": True,
             "review_comments": [13]})
        # Keyed by each dispatch's evidence (part E8): no run reported a model, so Codex counts by family only and the
        # multi-family Antigravity run counts for no family.
        self.assertEqual(route.posted_reviews(HEAD, ledger), {(11, "codex"): (None, "r1"),
                                                              (12, "codex"): (None, "r1"),
                                                              (13, "unknown"): (None, "r3")})
        self.assertEqual(route.posted_reviewers(HEAD, ledger), {"codex", "antigravity"})
        claimed = ledger + "\n" + records(
            {"event": "start", "id": "r4", "kind": "review", "agent": "claude"},
            {"event": "finish", "id": "r4", "outcome": "accepted", "reviewed_head": HEAD, "review_posted": True,
             "review_comments": [12]})
        no_model = ledger.replace(', "model": "gemini-4-neon"', '')
        self.assertNotEqual(no_model, ledger)
        # Round 14 of PR 418: a dispatch at an older head, or one whose start repeats, that claims a comment counted
        # here makes it doubtful too; an older dispatch with its own comments does not.
        older = records({"event": "start", "id": "r5", "kind": "review", "agent": "claude"},
                        {"event": "finish", "id": "r5", "outcome": "accepted", "reviewed_head": "b" * 40,
                         "review_posted": True, "review_comments": [12]})
        repeated = records({"event": "start", "id": "r6", "kind": "review", "agent": "claude"},
                           {"event": "start", "id": "r6", "kind": "review", "agent": "claude"},
                           {"event": "finish", "id": "r6", "outcome": "accepted", "reviewed_head": "b" * 40,
                            "review_posted": True, "review_comments": [13]})
        self.assertEqual(len(route.posted_reviews(HEAD, older.replace("[12]", "[99]") + "\n" + ledger)), 3)
        nine = ledger.replace("[11, 12]", str(list(range(11, 20))))
        twice = ledger.replace("[13]", "[13, 13]")
        for corrupt in (nine, twice, claimed, older + "\n" + ledger, ledger + "\n" + older, repeated + "\n" + ledger, no_model,
                        ledger.replace("[13]", '["13"]'), ledger.replace("[13]", "13")):
            with self.subTest(corrupt=corrupt[-50:]), self.assertRaises(ValueError):
                route.posted_reviews(HEAD, corrupt)

    def test_evidence_records_need_the_fields_the_writer_writes(self):
        # Round-3 review of PR 418: an empty start id is corrupt, and a pair with a bad time, a finish before its
        # start or no known outcome neither binds a head nor posts a review.
        head = self.second
        with self.assertRaises(ValueError):
            route.posted_reviewers(HEAD, records({"event": "start", "id": "", "kind": "review", "agent": "codex"}))
        implement = {"event": "start", "id": "d1", "kind": "implement", "agent": "codex"}
        done = {"event": "finish", "id": "d1", "outcome": "accepted", "head": head, "agent": "codex"}
        self.assertEqual(route.author_families(self.checkout, records(implement, done), base=self.first), ("codex",))
        for start, finish in ((dict(implement, ts="t"), done), (implement, dict(done, ts="2026-12-01")),
                              (implement, dict(done, ts="2025-01-01T00:00:00+00:00")),
                              (implement, {k: v for k, v in done.items() if k != "outcome"}),
                              (implement, dict(done, outcome="great"))):
            with self.subTest(start=start, finish=finish), self.assertRaisesRegex(ValueError, "ledger author"):
                route.author_families(self.checkout, records(start, finish), base=self.first)
        review = {"event": "start", "id": "r1", "kind": "review", "agent": "codex"}
        posted = {"event": "finish", "id": "r1", "outcome": "accepted", "reviewed_head": HEAD, "review_posted": True}
        self.assertEqual(route.posted_reviewers(HEAD, records(review, posted)), {"codex"})
        for start, finish in ((dict(review, ts="t"), posted), (review, dict(posted, ts="2025-01-01T00:00:00+00:00"))):
            with self.subTest(start=start, finish=finish), self.assertRaises(ValueError):
                route.posted_reviewers(HEAD, records(start, finish))
        with self.assertRaises(ValueError):
            route.posted_reviewers(HEAD, records(review) + "\n" + json.dumps(dict(posted, id=["r1"], ts=T1)))

    def test_a_codex_trailer_may_name_its_model(self):
        # Release 0.3.5: "Co-Authored-By: Codex (<model>) <...>" made routing refuse a pull request twice.
        self.git("commit", "--allow-empty", "-qm", "Fixture\n\nCo-Authored-By: Codex (gpt-6.2-sol) <noreply@example.com>\n")
        tip = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(route.author_families(self.checkout, bound(tip, "codex"), base=self.second), ("codex",))

    def test_continued_trailers_and_parent_headers_are_read_whole(self):
        # Round-3 review of PR 418: a co-author trailer's continuation is part of its value, and duplicate or
        # malformed parent headers never make a commit a merge.
        self.git("commit", "--allow-empty", "-qm", "Fixture\n\nCo-Authored-By: Codex <noreply@example.com>\n x")
        tip = self.git("rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "trailers"):
            route.author_families(self.checkout, bound(tip, "codex"), base=self.second)
        self.git("reset", "-q", "--hard", self.second)
        parent = f"parent {self.first}\n".encode()
        tree, people = b"tree " + b"0" * 40 + b"\n", b"author a <a@x> 0 +0000\ncommitter a <a@x> 0 +0000\n"
        commit = tree + parent + parent + people + b"\nMerge"
        with self.assertRaisesRegex(ValueError, "parents"):
            route.commit_parents(commit)
        other = b"parent " + b"b" * 40 + b"\n"
        # Round 18: a parent outside its place after the tree, a missing tree, author or committer, an extra tree
        # or no message separator refuses too.
        for bad in (tree + b"parent nothex\n" + people + b"\nm", tree + b"parentx " + b"a" * 40 + b"\n" + people + b"\nm",
                    tree + b"".join(b"parent %040x\n" % i for i in range(route.MAX_PARENTS + 1)) + people + b"\nm",
                    tree + parent + people + other + b"\nm", tree + parent + b"author a <a@x> 0 +0000\n" + other
                    + b"committer a <a@x> 0 +0000\n\nm", parent + tree + people + b"\nm", parent + people + b"\nm",
                    tree + parent + b"committer a <a@x> 0 +0000\n\nm", tree + parent + people + tree + b"\nm",
                    tree + parent + people, b"tree x\n" + parent + people + b"\nm"):
            with self.subTest(bad=bad[-60:]), self.assertRaisesRegex(ValueError, "parents"):
                route.commit_parents(bad)
        self.assertEqual(route.commit_parents(tree + parent + people + b"\nm"), [self.first])
        self.assertEqual(route.commit_parents(tree + parent + other + people + b"gpgsig x\n y\n\nm"),
                         [self.first, "b" * 40])
        self.assertEqual(route.commit_parents(tree + people + b"\n"), [])
        # Round 19: an optional header whose name only starts with "tree" is valid, and an identity line must be whole.
        self.assertEqual(route.commit_parents(tree + parent + people + b"tree-note x\n\nm"), [self.first])
        # 0.3.6 follow-up of round 20: no optional header, continuation line included, holds a NUL byte.
        for header in (b"gpgsig x\x00\n", b"gpgsig x\n y\x00z\n", b"encod\x00ing x\n"):
            with self.subTest(header=header), self.assertRaisesRegex(ValueError, "parents"):
                route.commit_parents(tree + parent + people + header + b"\nm")
        for person in (b"author a\ncommitter a <a@x> 0 +0000\n", b"author a <a@x> 0 +0000\ncommitter a <a@x>\n",
                       b"author a <a@x> now +0000\ncommitter a <a@x> 0 +0000\n",
                       b"author a <a@x> 0 +0000 extra\ncommitter a <a@x> 0 +0000\n",
                       # Round 20: a space must separate the name from the email, and no field holds a NUL byte.
                       b"author a<a@x> 0 +0000\ncommitter a <a@x> 0 +0000\n",
                       b"author a\x00b <a@x> 0 +0000\ncommitter a <a@x> 0 +0000\n",
                       b"author a <a@x> 0 +0000\ncommitter a <a\x00@x> 0 +0000\n"):
            with self.subTest(person=person), self.assertRaisesRegex(ValueError, "parents"):
                route.commit_parents(tree + parent + person + b"\nm")

    def test_delta_reconstruction_counts_toward_the_budget(self):
        # Round-4 review of PR 418: the bytes a delta rebuilds are charged, not only the inflated ones.
        patch = bytes([3, 3, 3]) + b"xyz"  # base size 3, result size 3, insert three bytes
        self.assertEqual(route.delta(b"abc", patch), b"xyz")
        with mock.patch.object(route, "MAX_LOOKUP_BYTES", 2), mock.patch.dict(route.spent, {"bytes": 0}):
            with self.assertRaisesRegex(ValueError, "budget"):
                route.delta(b"abc", patch)

    def test_pack_listing_is_bounded_while_it_is_read(self):
        # Round-3 review of PR 418: the pack folder is read entry by entry and refuses past its cap.
        folder = self.base / "common" / "objects" / "pack"
        folder.mkdir(parents=True)
        for number in range(5):
            (folder / f"pack-{number}.keep").write_text("")
        with mock.patch.object(route, "MAX_PACK_ENTRIES", 4), self.assertRaisesRegex(ValueError, "pack entries"):
            route.git_object(self.base / "common", "a" * 40)
        with mock.patch.object(route, "MAX_PACK_ENTRIES", 5), self.assertRaisesRegex(ValueError, "missing object"):
            route.git_object(self.base / "common", "a" * 40)

    def test_only_well_formed_bindings_count_and_a_doubtful_one_refuses(self):
        # Security review of PR 418: a bare object with a head, a bind without its fields or an implementation finish
        # whose start does not match is doubtful, and a range holding a doubtful head refuses.
        head = self.second
        for ledger in (json.dumps({"head": head, "agent": "codex"}),
                       json.dumps({"event": "bind", "head": head, "agent": "codex"}),
                       json.dumps({"event": "bind", "ts": "t", "head": head, "agent": "gemini"}),
                       json.dumps({"event": "finish", "id": "d1", "head": head, "agent": "codex"}),
                       "\n".join((json.dumps({"event": "start", "id": "d1", "kind": "review", "agent": "codex"}),
                                  json.dumps({"event": "finish", "id": "d1", "head": head, "agent": "codex"}))),
                       "\n".join((json.dumps({"event": "start", "id": "d1", "kind": "implement", "agent": "claude"}),
                                  json.dumps({"event": "finish", "id": "d1", "head": head, "agent": "codex"})))):
            with self.subTest(ledger=ledger[:60]), self.assertRaisesRegex(ValueError, "ledger author"):
                route.author_families(self.checkout, ledger, base=self.first)
        # Round 13 of PR 418: an implementation finish whose start id repeats binds nothing and stays doubtful, so a
        # good binding of the same head beside it still refuses; a repeat at a head outside the range does not.
        repeated = "\n".join(json.dumps(r) for r in (
            {"event": "start", "ts": T0, "id": "d2", "kind": "implement", "agent": "codex"},
            {"event": "start", "ts": T0, "id": "d2", "kind": "implement", "agent": "codex"}))
        with self.assertRaisesRegex(ValueError, "ledger author"):
            route.author_families(self.checkout, "\n".join((bound(head, "claude-session"), repeated, json.dumps(
                {"event": "finish", "ts": T1, "id": "d2", "outcome": "accepted", "head": head, "agent": "codex"}))),
                base=self.first)
        self.assertEqual(route.author_families(self.checkout, "\n".join((bound(head, "codex"), repeated, json.dumps(
            {"event": "finish", "ts": T1, "id": "d2", "outcome": "accepted", "head": "c" * 40, "agent": "codex"}))),
            base=self.first), ("codex",))
        # A good binding beside a doubtful one for the same head still refuses.
        with self.assertRaisesRegex(ValueError, "ledger author"):
            route.author_families(self.checkout, bound(head, "codex") + "\n" + json.dumps({"head": head, "agent": "x"}),
                                  base=self.first)
        self.assertEqual(route.author_families(self.checkout, bound(head, "codex"), base=self.first), ("codex",))
        with self.assertRaises(ValueError):
            route.author_families(self.checkout, bound(head, "codex") + "\n{broken", base=self.first)

    def test_every_co_author_line_must_be_a_bound_family(self):
        # Security review of PR 418: an unsupported or malformed co-author line refuses, beside a recognized one too.
        for trailer in ("Co-Authored-By: Gemini <noreply@example.com>", "Co-authored-by:Codex <noreply@example.com>",
                        "co-authored-by: A Person <person@example.com>", "Co-Authored-By: Codex"):
            with self.subTest(trailer=trailer):
                self.git("commit", "--allow-empty", "-qm",
                         f"Fixture\n\nCo-Authored-By: Codex <noreply@example.com>\n{trailer}")
                tip = self.git("rev-parse", "HEAD").strip()
                with self.assertRaisesRegex(ValueError, "trailers"):
                    route.author_families(self.checkout, bound(tip, "codex"), base=self.second)
                self.git("reset", "-q", "--hard", self.second)

    def test_bindings_need_a_valid_time_and_one_ordered_finish(self):
        # Round-2 review of PR 418: a bind's time must be an ISO time with its offset, and a finish binds or posts only
        # when it is its dispatch's only finish and follows its start.
        head = self.second
        start = lambda kind, agent: json.dumps({"event": "start", "id": "d1", "ts": "2026-12-01T00:00:00+00:00",
                                                "kind": kind, "agent": agent})
        finish = lambda **extra: json.dumps({"event": "finish", "id": "d1", "ts": "2026-12-01T01:00:00+00:00",
                                             "outcome": "accepted", **extra})
        for ts in ("t", "2026-12-01", "2026-12-01T00:00:00", "", 5):
            ledger = json.dumps({"event": "bind", "ts": ts, "head": head, "agent": "codex"})
            with self.subTest(ts=ts), self.assertRaisesRegex(ValueError, "ledger author"):
                route.author_families(self.checkout, ledger, base=self.first)
        implement = finish(head=head, agent="codex")
        for ledger in ("\n".join((implement, start("implement", "codex"))),
                       "\n".join((start("implement", "codex"), implement, implement)),
                       "\n".join((start("implement", "codex"), implement, finish(head=head, agent="claude")))):
            with self.subTest(ledger=ledger[-60:]), self.assertRaisesRegex(ValueError, "ledger author"):
                route.author_families(self.checkout, ledger, base=self.first)
        # Legitimate records: a bind line as `ledger.py bind-head` writes it, and a paired implementation finish.
        self.assertEqual(route.author_families(self.checkout, bound(head, "codex"), base=self.first), ("codex",))
        self.assertEqual(route.author_families(self.checkout, "\n".join((start("implement", "codex"), implement)),
                                               base=self.first), ("codex",))
        review = finish(reviewed_head=HEAD, review_posted=True)
        self.assertEqual(route.posted_reviewers(HEAD, "\n".join((start("review", "codex"), review))), {"codex"})
        for ledger in ("\n".join((review, start("review", "codex"))),
                       "\n".join((start("review", "codex"), review, review))):
            with self.subTest(ledger=ledger[-60:]), self.assertRaises(ValueError):
                route.posted_reviewers(HEAD, ledger)

    def test_git_readers_bound_the_offset_header_and_the_lookup_work(self):
        # Round-2 review of PR 418: an offset-delta header longer than a 64-bit offset refuses, and past the cumulative
        # lookup budget the independence path refuses instead of reading on.
        pack = self.base / "bad.pack"
        pack.write_bytes(b"PACK\0\0\0\2\0\0\0\1" + bytes([0x60]) + b"\xff" * 20 + b"\0")
        pack.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "pack offset header"):
            route.packed_object(self.base, pack, 12, 0)
        with mock.patch.object(route, "MAX_LOOKUP_BYTES", 0), mock.patch.dict(route.spent, {"bytes": 0}):
            with self.assertRaisesRegex(ValueError, "budget"):
                route.author_families(self.checkout, bound(self.second, "codex"), base=self.first)
        self.assertEqual(route.author_families(self.checkout, bound(self.second, "codex"), base=self.first), ("codex",))

    def test_only_the_trailer_block_counts(self):
        # Round-2 review of PR 418: a co-author line in the body's prose neither supplies nor spoils a trailer; only
        # the last paragraph, when it is a trailer block, is read, and a mixed last paragraph refuses.
        prose = "Fixture\n\nWe paired as\nCo-Authored-By: Codex <noreply@example.com>\nduring the spike.\n\nCloses nothing."
        quoted = ("Fixture\n\nThe old commit said\nCo-Authored-By: Gemini <noreply@example.com>\nwhich we drop.\n\n"
                  "Co-Authored-By: Codex <noreply@example.com>")
        mixed = "Fixture\n\nPaired with\nCo-Authored-By: Codex <noreply@example.com>"
        for message, expected in ((prose, None), (quoted, ("codex",)), (mixed, None)):
            with self.subTest(message=message[-40:]):
                self.git("commit", "--allow-empty", "-qm", message)
                tip = self.git("rev-parse", "HEAD").strip()
                if expected is None:
                    with self.assertRaisesRegex(ValueError, "trailers"):
                        route.author_families(self.checkout, bound(tip, "codex"), base=self.second)
                else:
                    self.assertEqual(route.author_families(self.checkout, bound(tip, "codex"), base=self.second),
                                     expected)
                self.git("reset", "-q", "--hard", self.second)

    def test_spoofed_trailer_cannot_override_ledger(self):
        with self.assertRaisesRegex(ValueError, "trailers"):
            route.author_family(self.checkout, bound(self.second, "claude"), base=self.first)

    def test_indented_and_unclosed_fences_do_not_expose_roles(self):
        for fence in (" ```md", "  ~~~md", "   ````md"):
            with self.subTest(fence=fence):
                text = fence + "\n" + host(roles="- judge: jev") + "   " + fence.strip()[0] * 5 + "\n"
                self.assertEqual(config.read_roles(text), {"judge": "host"})
                self.assertEqual(config.section("```md\n" + host(), "Agents on this machine"), None)

    def test_mixed_range_and_missing_evidence_cannot_pick(self):
        self.git("commit", "--allow-empty", "-qm", "Spoof tip\n\nCo-Authored-By: Claude Opus 4.6 <noreply@example.com>")
        self.bind("claude")
        with self.assertRaisesRegex(ValueError, "trailers"):
            route.author_family(self.checkout, base=self.first)
        self.assertEqual(route.author_family(self.checkout, base=self.second), "claude")
        with self.assertRaises(ValueError):
            route.author_family(self.checkout, "", base=self.second)
        with self.assertRaises(ValueError):
            route.author_family(self.checkout)
        output = io.StringIO()
        dr.write_data("host.md", host(roles="- security review: codex").encode())
        with mock.patch.object(route.Path, "cwd", return_value=self.checkout), contextlib.redirect_stdout(output):
            self.assertEqual(route.main(["--base", self.first, "--security-trigger"]), 2)
        self.assertEqual(output.getvalue(), "")

    def test_crlf_model_trailer_and_conflicting_ledger(self):
        self.git("commit", "--allow-empty", "-qm", "Claude fixture\r\n\r\nCo-Authored-By: Claude Opus 4.6 <noreply@example.com>\r\n")
        self.bind("claude")
        self.assertEqual(route.author_family(self.checkout, base=self.second), "claude")
        ledger = dr.read_data("ledger.jsonl").decode()
        ledger += "\n" + bound(self.git("rev-parse", "HEAD").strip(), "codex")
        with self.assertRaises(ValueError):
            route.author_family(self.checkout, ledger, base=self.second)

    def test_metadata_symlink_fifo_owner_and_object_paths_refused(self):
        git = self.checkout / ".git"
        for name in ("HEAD", "objects"):
            path = git / name
            moved = git / (name + "-saved")
            path.rename(moved)
            path.symlink_to(moved, target_is_directory=moved.is_dir())
            with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                route.author_family(self.checkout, base=self.first)
            path.unlink()
            moved.rename(path)
        path = git / "HEAD"
        path.unlink()
        os.mkfifo(path)
        with self.assertRaises(ValueError):
            route.author_family(self.checkout, base=self.first)

    def test_quota_cache_depletion_and_marker_route_away(self):
        now = qp.now()
        cache = {"codex": {"default": {"source": qp.SOURCES["codex"], "measured": qp.stamp(now),
                 "groups": [{"name": "codex", "window": "5h", "remaining_fraction": .01,
                             "reset_time": qp.stamp(now + timedelta(hours=1))}]}}}
        # Fixture uses the probe's own allowed pool name, never provider output.
        cache["codex"]["default"]["groups"][0]["name"] = next(iter(qp.NAMES["codex"]))
        with qp.state_folder(create=True, writer=True) as folder:
            qp.write_json(folder, "quota.json", cache)
        rows = route.route("claude", host(roles="- code review: codex"), qp.status_lines())
        self.assertEqual(rows[0][0], "antigravity")
        with qp.state_folder(create=True, writer=True) as folder:
            qp.write_json(folder, "quota.json", {})
            qp.write_json(folder, "limits.json", {"claude": qp.stamp(now)})
        rows = route.route("codex", host(roles="- code review: claude"), qp.status_lines())
        self.assertEqual(rows[0][0], "antigravity")

    def test_a_cache_with_a_repeated_key_is_no_evidence(self):
        # Security review of PR 418: a repeated key would collapse silently; the cache is refused instead.
        now = qp.now()
        group = ('{"name": "codex", "window": "5h", "remaining_fraction": 0.01, "reset_time": "%s"}'
                 % qp.stamp(now + timedelta(hours=1)))
        raw = ('{"codex": {"default": {"source": "%s", "measured": "%s", "groups": [%s]}, "default": {}}}'
               % (qp.SOURCES["codex"], qp.stamp(now), group)).encode()
        with qp.state_folder(create=True, writer=True) as folder:
            dr.atomic_write(folder, "quota.json", raw)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                qp.read_json(folder, "quota.json")
        self.assertEqual(qp.status_lines(), ["Quota: unverified (no reading)."])
        self.assertEqual(qp.quota_state(qp.status_lines(), "codex"), "unknown")

    def test_canonical_reader_ignores_override_and_refuses_symlink(self):
        dr.write_data("host.md", (host() + matrix("jev")).encode())
        with mock.patch.dict(os.environ, {"ORCHESTRATION_HOST_CONFIG": str(self.base / "other.md")}):
            self.assertEqual(config.read_roles(config.host_text())["judge"], "jev")
        path = dr.consent_root() / "host.md"
        path.unlink()
        path.symlink_to(self.checkout / "sample.txt")
        self.assertEqual(config.host_text(), "")
        self.assertIs(route_pick.host_text, route.routing_host_text)
        for reader in (route_pick.host_text, route.routing_host_text):
            with self.assertRaises((OSError, ValueError)):
                reader()

    def test_main_no_process_no_socket_no_model_and_exact_lines(self):
        dr.write_data("host.md", host().encode())
        output = io.StringIO()
        with mock.patch.object(route.Path, "cwd", return_value=self.checkout), \
             mock.patch.object(socket, "socket", side_effect=AssertionError("socket forbidden")), \
             mock.patch.object(subprocess, "Popen", side_effect=AssertionError("process forbidden")), \
             mock.patch.object(os, "system", side_effect=AssertionError("shell forbidden")), \
             mock.patch.object(qp, "read_family", side_effect=AssertionError("quota read forbidden")), \
             contextlib.redirect_stdout(output):
            self.assertEqual(route.main(["--base", self.first]), 0)
        shared = ["claude agent capability-one-run-two-comments"] * 2 + ["dispatch claude review-kind=code,security"]
        self.assertEqual(output.getvalue().splitlines(), shared)
        output = io.StringIO()
        with mock.patch.object(route.Path, "cwd", return_value=self.checkout), contextlib.redirect_stdout(output):
            self.assertEqual(route.main(["--base", self.first, "--level", "3"]), 0)
        self.assertEqual(output.getvalue().splitlines(), shared)
        with mock.patch.object(route.Path, "cwd", return_value=self.checkout), contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            route.main(["--base", self.first, "--level", "9"])

    def test_main_prints_the_resolvers_refusal_for_a_rejected_file_without_a_section(self):
        # Code review B7 of PR 529: part E7's no-route line, not a generic error, and nothing is routed.
        dr.write_data("host.md", host().encode())
        dr.write_data("decision-matrix.json", b'{"schema": 1, "bogus": 1}')
        output, error = io.StringIO(), io.StringIO()
        with mock.patch.object(route.Path, "cwd", return_value=self.checkout), contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(error):
            self.assertEqual(route.main(["--base", self.first, "--level", "3"]), 2)
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("no route", lines[0])
        self.assertEqual(error.getvalue(), "")

    def test_kind_list_and_scope_on_a_higher_model_row(self):
        dr.write_data("host.md", host().encode())
        def run(*args):
            with mock.patch.object(route.Path, "cwd", return_value=self.checkout), \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                try:
                    code = route.main(["--base", self.first, *args])
                except SystemExit as stop:
                    code = stop.code
            return code, out.getvalue().splitlines(), err.getvalue()
        self.assertEqual(run("--kind", "ui,security,code")[1], ["claude agent capability-one-run-two-comments"] * 2
                         + ["claude agent capability", "dispatch claude review-kind=code,security"])
        self.assertEqual(run("--kind", "code,security,docs")[1], ["claude agent capability-one-run-three-comments"] * 3
                         + ["dispatch claude review-kind=code,security,docs"])
        for value in ("code,code", "code,other", "", "both,ui"):
            self.assertEqual(run("--kind", value)[0], 2)
        for base, reason in (("origin/main", "full ref name"), ("refs/heads/missing", "cannot route")):
            code, lines, error = run("--base", base)
            self.assertEqual((code, lines), (2, []))
            self.assertIn(reason, error)
        row = ("codex", "headless", "assigned-higher-model", "codex", "gpt-6.2-astra", "effort=high")
        with mock.patch.object(route, "route", return_value=[row]) as routed:
            code, lines, _ = run("--kind", "code", "--security-trigger", "--level", "4", "--coordinator", "codex")
        self.assertEqual((code, lines), (0, [" ".join(row)]))
        self.assertEqual((routed.call_args.kwargs["dispatcher"], set(routed.call_args.kwargs["ranks"])), ("codex", {"codex"}))
        with mock.patch.object(route, "route", side_effect=route.NoFallbackFamily("code, ui")):
            code, lines, err = run("--kind", "code,ui")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("dispatch nothing", err)

    def test_invalid_lane_and_missing_config_fail_without_output(self):
        output = io.StringIO()
        with mock.patch.object(route.Path, "cwd", return_value=self.checkout), contextlib.redirect_stdout(output):
            self.assertEqual(route.main(["--lane", "--security-trigger"]), 2)
            self.assertEqual(route.main(["--base", self.first]), 2)
        self.assertEqual(output.getvalue(), "")

    def test_each_refused_argument_is_named_on_standard_error(self):
        pr, repo = ["--pr", "7"], ["--repo", "owner/demo"]
        for args, line in (
                (["--lane", "--security-trigger"], "--lane cannot be combined with --security-trigger"),
                (pr, "--pr needs --repo <owner/name>"),
                ([*pr, "--repo", "demo"], "--repo needs the form <owner/name>"),
                (["--pr", "x7", *repo], "--pr needs a pull request number"),
                (repo, "--repo needs --pr <number>"),
                (["--owner-scope", "bar"], "--owner-scope needs --pr <number>"),
                (["--rounds"], "--rounds needs --pr <number>"),
                (["--checkpoint", "code:101"], "--checkpoint needs --owner-scope <delta|bar>"),
                ([*pr, *repo, "--diff"], "--diff needs --rounds"),
                ([*pr, *repo, "--rounds", "--owner-scope", "bar"], "--rounds cannot be combined with --owner-scope"),
                ([*pr, *repo, "--rounds", "--owner-scope", "bar", "--checkpoint", "code:101"],
                 "--rounds cannot be combined with --owner-scope")):
            with self.subTest(args=args), contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(route.main(args), 2)
                self.assertEqual((out.getvalue(), err.getvalue()), ("", f"cannot route: {line}\n"))

    def test_security_same_family_requires_decision(self):
        dr.write_data("host.md", host(("codex",)).encode())
        output = io.StringIO()
        with mock.patch.object(route.Path, "cwd", return_value=self.checkout), contextlib.redirect_stdout(output):
            self.assertEqual(route.main(["--base", self.first, "--security-trigger"]), 1)
        self.assertEqual(len(output.getvalue().splitlines()), 3)
        self.assertEqual(output.getvalue().splitlines()[-1], "dispatch codex review-kind=code,security")
        self.assertIn("same-family", output.getvalue())


class RoundCapTest(ReviewRouteTestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(route, "at_pull_request_head", return_value=True))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        account(self, Path(folder.name) / "account")
        authors = mock.patch.object(route, "author_evidence", return_value=(("codex",), {"codex": (3, True)}))
        authors.start()
        self.addCleanup(authors.stop)
        self.args = ["--base", HEAD, "--kind", "code", "--pr", "7", "--repo", "owner/demo"]

    def test_round_cap_counts_distinct_rework_heads_and_respects_owner_scope(self):
        CAP_2 = "## Reviews\n- Rework limit: 2\n"  # the default is 4 (docs/specs/review-rounds.md Q6)
        comments = [{"body": f"<!-- fnl-review kind={kind} head={head} verdict={verdict} -->\nReview text",
                     "includesCreatedEdit": edited, "author": {"login": author}, "url": url(index + 1)}
                    for index, (kind, head, verdict, edited, author) in enumerate((
                        ("code", HEAD, "REWORK", False, "reviewer"),
                        ("security", HEAD, "REWORK", False, "reviewer"),
                        ("docs", "b" * 40, "REWORK", False, "reviewer"),
                        ("code", "c" * 40, "APPROVE", False, "reviewer"),
                        ("code", "d" * 40, "REWORK", True, "reviewer"),
                        ("code", "e" * 40, "REWORK", False, "visitor")))]

        def fake_gh(argv, **kwargs):
            if argv[1:3] == ["pr", "view"]:
                return subprocess.CompletedProcess(argv, 0, json.dumps({"comments": comments, "headRefOid": HEAD}), "")
            permissions = {"repos/owner/demo/collaborators/reviewer/permission": "write",
                           "repos/owner/demo/collaborators/visitor/permission": "read"}
            return subprocess.CompletedProcess(argv, 0, permissions[argv[2]], "")

        with mock.patch.object(subprocess, "run", side_effect=fake_gh):
            # The latest counted REWORK across kinds is the docs marker, comment 3: the cap's checkpoint.
            for configured, scope, code, line in (
                (CAP_2, [], 1, "round cap: 2/2 checkpoint=docs:3"),
                (CAP_2, ["--owner-scope", "delta"], 1, "round cap: 2/2 checkpoint=docs:3"),
                (CAP_2, ["--owner-scope", "delta", "--checkpoint", "code:1"], 1, "round cap: 2/2 checkpoint=docs:3"),
                (CAP_2, ["--owner-scope", "delta", "--checkpoint", "docs:3"], 0, "claude agent capability-scope=delta"),
                (CAP_2, ["--owner-scope", "bar", "--checkpoint", "docs:3"], 0, "claude agent capability-scope=bar"),
                ("## Reviews\n- Rework limit: 3\n", [], 0, "claude agent capability"),
            ):
                with self.subTest(configured=configured, scope=scope), contextlib.redirect_stdout(io.StringIO()) as out:
                    dr.write_data("host.md", (host() + configured).encode())
                    self.assertEqual(route.main(self.args + scope), code)
                    # The round cap adds one advisory line naming the proportion check; a route is unchanged.
                    self.assertEqual(out.getvalue().splitlines(), [line] + ([route.PROPORTION_LINE] if code == 1 else []))
            # The cap answers before the base is looked at.
            dr.write_data("host.md", (host() + CAP_2).encode())
            bare = [word for index, word in enumerate(self.args) if "--base" not in self.args[max(index - 1, 0):index + 1]]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(route.main(bare), 1)
            self.assertEqual(out.getvalue(), "round cap: 2/2 checkpoint=docs:3\n" + route.PROPORTION_LINE + "\n")

    def test_proportion_line_names_the_goal_check_and_prints_only_on_the_two_refusals(self):
        self.assertIn("/advisor goal", route.PROPORTION_LINE)
        self.assertIn("proportion", route.PROPORTION_LINE)
        self.assertEqual(len(route.PROPORTION_LINE.splitlines()), 1)
        source = (ROOT / "scripts/review_route.py").read_text()
        self.assertEqual(source.count("print(PROPORTION_LINE)"), 1)

    def test_round_cap_refuses_to_route_with_a_full_comment_page(self):
        dr.write_data("host.md", host().encode())
        response = subprocess.CompletedProcess([], 0, json.dumps({"comments": [{"body": "note"}] * 100}), "")
        with mock.patch.object(subprocess, "run", return_value=response), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(route.main(self.args), 2)
        self.assertEqual(out.getvalue(), "")

class ReviewRoundsTest(ReviewRouteTestCase):
    """Baselines and record D (docs/specs/review-rounds.md 3.2, 5.2) on synthetic repositories."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        account(self, self.base / "account")
        self.checkout = self.base / "checkout"
        self.checkout.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Synthetic Author")
        self.git("config", "user.email", "author@example.com")
        self.m0 = self.commit("Add base", trailer=False, **{"README.md": "base\n", "CHANGELOG.md": "# Changes\n"})
        self.git("checkout", "-q", "-b", "pr")
        self.a = self.commit("Add app", **{"app.txt": "def run():\n    one\n    two\n    three\n"})
        self.h0 = self.commit("Add lib", **{"lib.txt": "library\nshared\nlines\n"})
        self.git("checkout", "-q", "main")
        self.m1 = self.commit("Add docs", trailer=False, **{"docs.md": "synthetic docs\n"})
        self.git("checkout", "-q", "pr")

    GIT_ENV = ("PATH", "HOME", "LC_ALL", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL")

    def git(self, *args, cwd=None):
        # A synthetic environment: nothing of the process environment but the search path (spec 12).
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(self.base), "LC_ALL": "C",
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        return subprocess.run(["git", *args], cwd=cwd or self.checkout, check=True, capture_output=True, text=True,
                              env=env).stdout

    def test_the_fixture_git_environment_is_synthetic(self):
        # Code review B7 of PR 530: compare variable names only, never values.
        names = []
        real = subprocess.run

        def spy(argv, *args, **kwargs):
            names.append(sorted((kwargs.get("env") or {}).keys()))
            return real(argv, *args, **kwargs)
        with mock.patch.object(subprocess, "run", side_effect=spy):
            self.git("rev-parse", "HEAD")
        self.assertEqual(names, [sorted(self.GIT_ENV)])

    def commit(self, message, trailer=True, cwd=None, **files):
        where = cwd or self.checkout
        for name, text in files.items():
            (where / name).write_text(text)
        self.git("add", "-A", cwd=where)
        self.git("commit", "-q", "--allow-empty", "-m",
                 message + ("\n\nCo-Authored-By: Codex <noreply@example.com>" if trailer else ""), cwd=where)
        return self.git("rev-parse", "HEAD", cwd=where).strip()

    def ledger(self, head=None, comments=(101,), **dispatch):
        return bound(head or self.h0, "codex") + "\n" + review_dispatch(head or self.h0, comments, **dispatch)

    def view(self, comments, h1, ledger="default", kind="code", tip=None):
        ledger = self.ledger() if ledger == "default" else ledger
        return route.kind_round(comments, lambda who: who == "reviewer", kind, h1, tip or self.m1, self.checkout, ledger)

    def amend(self):
        self.git("checkout", "-q", "-B", "amend", self.a)
        return self.commit("Add lib", **{"lib.txt": "library\nshared\nlines\nmore\n"})

    def squash(self):
        self.git("checkout", "-q", "-B", "squash", self.m0)
        return self.commit("Add app and lib", **{"app.txt": "def run():\n    one\n    2\n    three\n",
                                                 "lib.txt": "library\nshared\nlines\n"})

    def rebase(self):
        self.git("checkout", "-q", "-B", "rebase", self.m0)
        self.git("cherry-pick", self.h0)
        self.git("cherry-pick", self.a)
        return self.git("rev-parse", "HEAD").strip()

    def test_a_tied_baseline_narrows_an_amend_a_squash_and_a_rebase_onto_the_same_base(self):
        for make in (self.amend, self.squash, self.rebase):
            with self.subTest(make=make.__name__):
                h1 = make()
                view = self.view([marker(101, self.h0)], h1)
                self.assertEqual((view["scope"], view["baseline"], view["base"], view["next"]),
                                 ("narrowed", self.h0, self.m0, 2))
                self.assertEqual(view["diff"].decode(), self.git("diff", "--find-renames", "--function-context",
                                                                 self.h0, h1))
                self.assertEqual(view["open"], [(101, 1)])

    def test_a_security_part_keeps_its_findings_but_is_no_whole_baseline(self):
        part = marker(101, self.h0, kind="security", reviewer="claude model=claude-opus-5-5 part=1/2")
        view = self.view([part], self.amend(), kind="security")
        self.assertEqual((view["scope"], view["open"]), ("whole:no-baseline", [(101, 1)]))

    def test_any_base_movement_and_multiple_merge_bases_are_whole(self):
        # A base sync that changes only CHANGELOG.md still moves the merge base.
        self.git("checkout", "-q", "main")
        tip = self.commit("Note a change", trailer=False, **{"CHANGELOG.md": "# Changes\n- synthetic\n"})
        self.git("checkout", "-q", "pr")
        self.git("merge", "-q", "--no-edit", "main")
        merged = self.git("rev-parse", "HEAD").strip()
        self.git("checkout", "-q", "-B", "moved", tip)
        self.git("cherry-pick", self.a, self.h0)
        rebased = self.git("rev-parse", "HEAD").strip()
        for h1 in (merged, rebased):
            with self.subTest(h1=h1):
                view = self.view([marker(101, self.h0)], h1, tip=tip)
                self.assertEqual((view["scope"], view["baseline"], view["base"], view["diff"]),
                                 ("whole:base-moved", None, None, None))
        # Criss-cross: the new head and the base tip have two merge bases.
        self.git("checkout", "-q", "-B", "x", self.m0)
        x = self.commit("Add x", trailer=False, **{"x.txt": "x\n"})
        self.git("checkout", "-q", "-B", "y", self.m0)
        y = self.commit("Add y", trailer=False, **{"y.txt": "y\n"})
        self.git("checkout", "-q", "-B", "cross-base", x)
        self.git("merge", "-q", "--no-ff", "--no-edit", y)
        cross_tip = self.git("rev-parse", "HEAD").strip()
        self.git("checkout", "-q", "-B", "cross-head", y)
        self.git("merge", "-q", "--no-ff", "--no-edit", x)
        cross = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(len(self.git("merge-base", "--all", cross, cross_tip).split()), 2)
        self.assertEqual(self.view([marker(101, self.h0)], cross, tip=cross_tip)["scope"], "whole:base-moved")

    def test_an_ineligible_approve_never_displaces_an_eligible_rework_as_baseline(self):
        # Owner decisions, 11/12/2026: every marker is filtered by today's ledger tie before the latest is chosen, so
        # an APPROVE no dispatch recorded, or one whose dispatch ran another model, leaves the REWORK as baseline.
        h1 = self.amend()
        comments = [marker(101, self.h0), marker(102, self.h0, verdict="APPROVE", rulings=("101#B1",))]
        other = self.ledger() + "\n" + review_dispatch(self.h0, (102,), model="claude-sonnet-5-5", ident="r2")
        for name, ledger in (("no dispatch", self.ledger()), ("another model", other)):
            with self.subTest(name=name):
                view = self.view(comments, h1, ledger=ledger)
                self.assertEqual((view["scope"], view["baseline"]), ("narrowed", self.h0))
        # The same APPROVE tied to its own dispatch is eligible and decides; it qualifies the same baseline head.
        both = self.ledger(comments=(101, 102))
        self.assertEqual(self.view(comments, h1, ledger=both)["baseline"], self.h0)

    def test_the_open_ids_exclude_a_rework_the_merge_check_refuses(self):
        # Owner decision, 11/12/2026: the history walk uses one mode-independent filter, the tie to a posted dispatch.
        # An author-family REWORK (codex wrote the change, no higher model) tied to its dispatch opens its ids in every
        # mode; one whose dispatch ran another model opens none; with no ledger the state is unfiltered.
        h1 = self.amend()
        comments = [marker(101, self.h0), marker(102, self.h0, reviewer="codex model=gpt-6.2-sol")]
        ledger = self.ledger() + "\n" + review_dispatch(self.h0, (102,), agent="codex", model="gpt-6.2-sol", ident="r2")
        other = self.ledger() + "\n" + review_dispatch(self.h0, (102,), agent="codex", model="gpt-6.2-astra", ident="r2")
        reports = route.review_pr.reports(comments, lambda who: True, "code")
        with mock.patch.object(route, "author_evidence", return_value=(("codex",), {"codex": (3, True)})):
            self.assertEqual(self.view(comments, h1, ledger=ledger)["open"], [(101, 1), (102, 1)])
            eligible = route.history_eligibility(self.checkout, ledger, self.m1, h1)
            self.assertEqual([eligible(reports[i], "code", self.h0) for i in (0, 1)], [True, True])
            self.assertEqual(self.view(comments, h1, ledger=other)["open"], [(101, 1)])
            refused = route.history_eligibility(self.checkout, other, self.m1, h1)
            self.assertEqual([refused(reports[i], "code", self.h0) for i in (0, 1)], [True, False])
            # A marker no dispatch recorded yet is pending, so its REWORK keeps blocking.
            self.assertEqual(eligible(route.review_pr.reports([marker(103, self.h0)], lambda who: True, "code")[0],
                                      "code", self.h0), "pending")
        self.assertIsNone(route.history_eligibility(self.checkout, None, self.m1, h1))

    def test_unreadable_posting_records_leave_an_earlier_approve_pending_as_the_merge_check_does(self):
        # Posting records that raise ValueError for an earlier head count as none, as `merge_check.at_head` reads them,
        # so the brief and posting never let that APPROVE retire ids the merge check keeps open.
        h1 = self.amend()
        approve = route.review_pr.reports([marker(102, self.h0, verdict="APPROVE", rulings=("101#B1",))],
                                          lambda who: True, "code")[0]
        ledger = self.ledger(comments=(101, 102))
        with mock.patch.object(route, "posted_reviews", side_effect=ValueError("corrupt ledger")):
            self.assertEqual(route.history_eligibility(self.checkout, ledger, self.m1, h1)(approve, "code", self.h0),
                             "pending")
        broken = route.history_eligibility(None, None, None, h1, reviews_at=mock.Mock(side_effect=ValueError("bad")))
        self.assertEqual(broken(approve, "code", self.h0), "pending")

    def test_a_missing_baseline_is_fetched_once_by_sha_and_still_missing_is_whole(self):
        upstream = self.base / "upstream"
        self.git("clone", "-q", "--branch", "pr", str(self.checkout), str(upstream), cwd=self.base)
        self.git("config", "user.name", "Synthetic Author", cwd=upstream)
        self.git("config", "user.email", "author@example.com", cwd=upstream)
        remote = self.commit("Extend lib", cwd=upstream, **{"lib.txt": "library\nshared\nlines\nremote\n"})
        h1 = self.amend()
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("cat-file", "-e", remote)
        missing = "e" * 40
        fetches = []
        real = route.fetch_once
        with mock.patch.object(route, "fetch_once", side_effect=lambda *a: fetches.append(a[2]) or real(*a)):
            # No origin yet: nothing to fetch from.
            view = self.view([marker(101, remote)], h1, ledger=self.ledger(remote))
            self.assertEqual(view["scope"], "whole:missing-object")
            self.git("remote", "add", "origin", str(upstream))
            view = self.view([marker(101, missing)], h1, ledger=self.ledger(missing))
            self.assertEqual(view["scope"], "whole:missing-object")
            view = self.view([marker(101, remote)], h1, ledger=self.ledger(remote))
            self.assertEqual((view["scope"], view["baseline"], view["base"]), ("narrowed", remote, self.m0))
        self.assertEqual(fetches, [remote, missing, remote])
        self.git("cat-file", "-e", remote)  # fetched into the clone's own objects

    def test_a_read_only_round_never_fetches_and_a_missing_baseline_is_whole(self):
        # Code B4 of PR 526: the brief generator passes fetch=False, so nothing is written to the clone's objects.
        h1 = self.amend()
        missing = "e" * 40
        self.git("remote", "add", "origin", str(self.checkout))
        with mock.patch.object(route, "fetch_once") as fetch:
            view = route.kind_round([marker(101, missing)], lambda who: who == "reviewer", "code", h1, self.m1,
                                    self.checkout, self.ledger(missing), fetch=False)
        self.assertEqual(view["scope"], "whole:missing-object")
        fetch.assert_not_called()

    def test_the_comparison_runs_in_review_carrys_isolated_git(self):
        self.git("checkout", "-q", "-B", "renamed", self.h0)
        self.git("mv", "lib.txt", "library.txt")
        h1 = self.commit("Rename lib", **{"app.txt": "def run():\n    one\n    2\n    three\n"})
        clean = self.git("diff", "--find-renames", "--function-context", self.h0, h1)
        # Repository config, attributes and replace objects would each change a plain `git diff` here.
        self.git("config", "diff.noprefix", "true")
        self.git("config", "diff.renames", "false")
        self.git("config", "diff.context", "0")
        (self.checkout / ".git/info/attributes").write_text("* -diff\n")
        self.git("replace", h1, self.h0)
        self.assertNotEqual(self.git("diff", "--find-renames", "--function-context", self.h0, h1), clean)
        calls = []
        real = subprocess.run

        def spy(argv, *args, **kwargs):
            calls.append((argv, set((kwargs.get("env") or {}).keys())))
            return real(argv, *args, **kwargs)
        with mock.patch.object(subprocess, "run", side_effect=spy):
            base, diff = route.record_d(self.checkout, self.h0, h1, self.m1)
        self.assertEqual((base, diff.decode()), (self.m0, clean))
        self.assertIn("rename from lib.txt", clean)
        pinned = {"LC_ALL", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_ATTR_NOSYSTEM", "GIT_NO_LAZY_FETCH",
                  "GIT_NO_REPLACE_OBJECTS"}
        self.assertTrue(calls)
        for argv, names in calls:
            self.assertEqual(argv[0], "git")
            self.assertTrue(argv[1].startswith("--git-dir=") and str(self.checkout) not in argv[1], argv[:2])
            self.assertLessEqual(pinned, names)
            self.assertNotIn("GIT_DIR", names)

    def test_a_baseline_qualifies_only_by_the_current_ledger_tie_of_a_family_that_did_not_write_it(self):
        h1 = self.amend()
        tie = [marker(101, self.h0)]
        for name, comments, ledger, scope in (
            ("tied", tie, "default", "narrowed"),
            ("no local ledger", tie, None, "whole:no-ledger"),
            ("no dispatch", tie, bound(self.h0, "codex"), "whole:no-baseline"),
            ("another comment", tie, self.ledger(comments=(999,)), "whole:no-baseline"),
            ("dispatch at another head", tie, bound(self.h0, "codex") + "\n" + review_dispatch(h1, (101,)),
             "whole:no-baseline"),
            ("not accepted", tie, self.ledger(outcome="rejected"), "whole:no-baseline"),
            ("another family", tie, self.ledger(agent="antigravity", model="gemini-4-carbon"), "whole:no-baseline"),
            ("another model", tie, self.ledger(model="claude-sonnet-5-5"), "whole:no-baseline"),
            ("no reviewer line", [marker(101, self.h0, reviewer="")], "default", "whole:no-baseline"),
            ("author family", [marker(101, self.h0, reviewer="codex model=gpt-6.2-sol")],
             self.ledger(agent="codex", model="gpt-6.2-sol"), "whole:no-baseline"),
            # A same-family fallback by a higher model never qualifies a baseline either.
            ("higher model of the author", [marker(101, self.h0, reviewer="codex model=gpt-6.2-astra")],
             self.ledger(agent="codex", model="gpt-6.2-astra"), "whole:no-baseline"),
            # Security B3 of round 2: the baseline reads the dispatch's evidence as the merge gate does. An
            # Antigravity run with no observed model has an unknown family, and a marker naming a model the run did
            # not report earns nothing.
            ("unobserved multi-family run", [marker(101, self.h0, reviewer="antigravity")],
             self.ledger(agent="antigravity", model="claude-opus-5-5", actual=None), "whole:no-baseline"),
            ("unobserved multi-family run named by its model", [marker(101, self.h0, reviewer="claude")],
             self.ledger(agent="antigravity", model="claude-opus-5-5", actual=None), "whole:no-baseline"),
            ("marker model never reported", tie, self.ledger(actual=None), "whole:no-baseline"),
            ("observed through another transport", [marker(101, self.h0)],
             self.ledger(agent="antigravity", model="claude-opus-5-5"), "narrowed"),
            # A review under an owner exception counts only at its own head (security B3 of PR 526): a valid
            # exception naming a non-author family is never a baseline, by its marker or by its dispatch alone.
            ("owner exception on the marker", [marker(101, self.h0, reviewer="claude model=claude-opus-5-5 exception=301")],
             self.ledger(exception=301), "whole:no-baseline"),
            ("owner exception recorded by the dispatch only", tie, self.ledger(exception=301), "whole:no-baseline"),
        ):
            with self.subTest(name):
                self.assertEqual(self.view(comments, h1, ledger=ledger)["scope"], scope)

    def test_no_older_marker_or_round_stands_in_for_a_missed_baseline(self):
        h1 = self.amend()
        tied_older_round = self.ledger(self.a, comments=(101,)) + "\n" + bound(self.h0, "codex")
        view = self.view([marker(101, self.a), marker(102, self.h0)], h1, ledger=tied_older_round)
        self.assertEqual((view["scope"], view["next"]), ("whole:no-baseline", 3))
        # At the baseline head the latest marker decides, and a REWORK wins a tie on its creation time.
        same = "2026-12-01T03:00:00Z"
        for comments in ([marker(101, self.h0), marker(102, self.h0)],
                         [marker(101, self.h0, verdict="APPROVE", created=same), marker(102, self.h0, created=same)]):
            with self.subTest(comments=[c["url"][-3:] for c in comments]):
                self.assertEqual(self.view(comments, h1)["scope"], "whole:no-baseline")
        # A later APPROVE that rules the open ids is the latest marker, and its tie qualifies it.
        approve = marker(101, self.h0, verdict="APPROVE", rulings=["102#B1"], created="2026-12-01T03:00:00Z")
        self.assertEqual(self.view([marker(102, self.h0), approve], h1)["scope"], "narrowed")

    def test_a_docs_baseline_checks_the_literal_kind_of_the_marker_it_selects(self):
        # Code review B1 of PR 552 round 2: a code marker that decides the docs round qualifies only from a dispatch
        # routed for code; a docs-only dispatch never makes it a docs baseline.
        h1 = self.amend()
        for kinds, scope in ((["docs"], "whole:no-baseline"), (["code"], "narrowed"), (["code", "docs"], "narrowed")):
            with self.subTest(kinds=kinds):
                view = self.view([marker(101, self.h0)], h1, ledger=self.ledger(kinds=kinds), kind="docs")
                self.assertEqual(view["scope"], scope)

    def test_a_retry_at_an_earlier_reviewed_head_keeps_its_round(self):
        # Code review B1 of PR 530: back at the first reviewed head after another, the head keeps round 1 and the later
        # head is no baseline for it; at the second head only the first can be.
        h1 = self.amend()
        tied = self.ledger() + "\n" + self.ledger(h1, comments=(102,), ident="r2")
        comments = [marker(101, self.h0), marker(102, h1, rulings=["101#B1"])]
        view = self.view(comments, self.h0, ledger=tied)
        self.assertEqual((view["next"], view["scope"], view["baseline"]), (1, "whole:first-round", None))
        view = self.view(comments, h1, ledger=tied)
        self.assertEqual((view["next"], view["scope"], view["baseline"]), (2, "narrowed", self.h0))

    def test_the_baseline_marker_on_a_creation_time_tie_is_the_one_the_merge_check_keeps(self):
        # Code review B2 of PR 530: two approvals at one time, chosen as the merge check chooses. Since the owner
        # decisions of 11/12/2026 the untied one is filtered out first, so either tie qualifies the baseline (this
        # expectation flipped: the second approval's tie no longer leaves the round whole).
        h1 = self.amend()
        same = "2026-12-01T03:00:00Z"
        comments = [marker(101, self.h0, verdict="APPROVE", created=same),
                    marker(102, self.h0, verdict="APPROVE", created=same)]
        self.assertEqual(self.view(comments, h1, ledger=self.ledger(comments=(102,)))["scope"], "narrowed")
        self.assertEqual(self.view(comments, h1, ledger=self.ledger(comments=(101,)))["scope"], "narrowed")
        self.assertEqual(self.view(comments, h1, ledger=self.ledger(comments=(999,)))["scope"], "whole:no-baseline")

    def test_without_an_established_first_review_the_round_is_whole(self):
        h1 = self.amend()
        for comments in ([], [marker(101, h1)], [marker(101, self.h0, edited=True)],
                         [marker(101, self.h0, login="visitor")]):
            with self.subTest(comments=comments):
                view = self.view(comments, h1)
                self.assertEqual((view["scope"], view["next"], view["baseline"]), ("whole:first-round", 1, None))

    def rounds(self, h1, comments, *extra):
        pr = {"comments": comments, "headRefOid": h1, "baseRefOid": self.m1}
        with mock.patch.object(route.review_pr, "read_pull_request", return_value=pr), \
                mock.patch.object(route.review_pr, "writer_check", return_value=lambda who: who == "reviewer"), \
                mock.patch.object(route.Path, "cwd", return_value=self.checkout), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = route.main(["--rounds", "--pr", "7", "--repo", "owner/demo", *extra])
        return code, out.getvalue()

    def test_rounds_limits_large_delta_and_keeps_every_open_finding(self):
        delta = "".join(f"+Synthetic changed line {i:03d} added for review scope\n" for i in range(100))
        view = dict(next=2, latest=self.h0, known=True, count=1, baseline=self.h0, base=self.m0,
                    scope="narrowed", open=[], unresolved=[], diff=delta.encode())
        with mock.patch.object(route, "kind_round", return_value=view):
            code, short = self.rounds(self.h0, [], "--kind", "code", "--diff")
            self.assertEqual(code, 0)
            self.assertLessEqual(len(short.encode()), 4096)
            self.assertTrue(short.startswith("round code:"))
            self.assertTrue(short.rstrip().endswith("use --full."))
            full = self.rounds(self.h0, [], "--kind", "code", "--diff", "--full")
            self.assertTrue(full[1].endswith(delta))
            view["open"] = [(1234567890, i + 1) for i in range(160)]
            code, blocked = self.rounds(self.h0, [], "--kind", "code", "--diff")
            self.assertEqual(code, full[0])
            self.assertGreater(len(blocked.encode()), 4096)
            self.assertEqual([line for line in blocked.splitlines() if line.startswith("open ")],
                             [f"open code: 1234567890#B{i + 1} none" for i in range(160)])

    def test_rounds_reports_its_default_kinds(self):
        with contextlib.redirect_stderr(io.StringIO()) as notice:
            code, out = self.rounds(self.h0, [])
        self.assertEqual(code, 0)
        self.assertEqual([line.split(":", 1)[0] for line in out.splitlines()], ["round code", "round security"])
        self.assertEqual(notice.getvalue(), "--rounds uses code and security by default. Use --kind to select kinds.\n")

    def test_rounds_prints_each_kind_and_its_open_findings_and_routes_nothing(self):
        h1 = self.amend()
        dr.write_data("ledger.jsonl", self.ledger().encode())
        comments = [marker(101, self.h0, count=2), marker(102, self.a, kind="security", count=None)]
        code, out = self.rounds(h1, comments, "--kind", "code,security,ui")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            f"round code: next=2 latest={self.h0[:12]} count=2 baseline={self.h0} base={self.m0} scope=narrowed",
            f"open code: 101#B1 {url(101)}",
            f"open code: 101#B2 {url(101)}",
            f"round security: next=2 latest={self.a[:12]} count=unknown baseline=none base=none scope=whole:no-baseline",
            f"unresolved security: 102 {url(102)}",
            "round ui: next=1 latest=none count=none baseline=none base=none scope=whole:first-round"])
        code, out = self.rounds(h1, comments, "--kind", "code,security", "--diff")
        delta = self.git("diff", "--find-renames", "--function-context", self.h0, h1)
        self.assertEqual(code, 0)
        self.assertTrue(out.endswith(f"delta code: {self.h0}..{h1}\n" + delta), out)
        self.assertEqual(out.count("delta "), 1)
        dr.write_data("ledger.jsonl", b"not json\n")
        code, out = self.rounds(h1, comments, "--kind", "code")
        self.assertEqual((code, out.splitlines()[0].split(" scope=")[-1]), (2, "whole:no-ledger"))
        for extra in (["--owner-scope", "delta"], ["--owner-scope", "delta", "--checkpoint", "code:101"]):
            self.assertEqual(self.rounds(h1, comments, *extra), (2, ""))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(route.main(["--diff", "--base", self.m0]), 2)
            self.assertEqual(route.main(["--rounds"]), 2)
        self.assertEqual(out.getvalue(), "")


class RoutingStopTest(ReviewRouteTestCase):
    """The per-kind stop and its checkpoint-scoped continuation (docs/specs/review-rounds.md 6.1-6.3)."""

    def setUp(self):
        self.enterContext(mock.patch.object(route, "at_pull_request_head", return_value=True))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        account(self, Path(folder.name) / "account")
        authors = mock.patch.object(route, "author_evidence", return_value=(("codex",), {"codex": (3, True)}))
        authors.start()
        self.addCleanup(authors.stop)
        dr.write_data("host.md", host().encode())

    def run_route(self, comments, *extra, head=HEAD, kinds="code,security"):
        pr = {"comments": comments, "headRefOid": head}
        with mock.patch.object(route.review_pr, "read_pull_request", return_value=pr), \
                mock.patch.object(route.review_pr, "writer_check", return_value=lambda who: True), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = route.main(["--base", HEAD, "--kind", kinds, "--pr", "7", "--repo", "owner/demo", *extra])
        # The shared dispatch line (docs/specs/review-scope.md I6) follows the rows of a route; the callers compare the rows.
        lines = [line for line in out.getvalue().splitlines() if not line.startswith("dispatch ")]
        # A stop or the round cap ends with exactly one advisory line naming the proportion check (advisor-goal-and-verify
        # I.5); a route prints none. The callers compare the rest unchanged.
        if code == 1:
            self.assertEqual(lines[-1], route.PROPORTION_LINE)
            lines = lines[:-1]
        self.assertNotIn(route.PROPORTION_LINE, lines)
        return code, lines

    STALLED = [marker(101, HEAD, count=2), marker(102, HEAD, count=2),
               marker(201, HEAD, kind="security", count=1), marker(202, HEAD, kind="security", count=1)]
    CODE_STOP = "stop: code attempt 1 2 blocking, attempt 2 2 blocking checkpoint=code:102"
    SECURITY_STOP = "stop: security attempt 1 1 blocking, attempt 2 1 blocking checkpoint=security:202"

    def test_each_stop_routes_nothing_until_a_continuation_names_its_checkpoint(self):
        self.assertEqual(self.run_route(self.STALLED), (1, [self.CODE_STOP, self.SECURITY_STOP]))
        scope = ["--owner-scope", "delta"]
        self.assertEqual(self.run_route(self.STALLED, *scope), (1, [self.CODE_STOP, self.SECURITY_STOP]))
        self.assertEqual(self.run_route(self.STALLED, *scope, "--checkpoint", "code:102"), (1, [self.SECURITY_STOP]))
        self.assertEqual(self.run_route(self.STALLED, *scope, "--checkpoint", "security:202"), (1, [self.CODE_STOP]))
        code, lines = self.run_route(self.STALLED, *scope, "--checkpoint", "code:102", "--checkpoint", "security:202")
        self.assertEqual(code, 0)
        self.assertTrue(lines and all(line.endswith("-scope=delta") for line in lines), lines)
        # Only the requested kinds stop routing.
        self.assertEqual(self.run_route(self.STALLED, kinds="security"), (1, [self.SECURITY_STOP]))

    def test_a_continuation_scope_marks_only_the_kinds_whose_stop_it_lifted(self):
        # Code review B4 of PR 530: a stale or unrelated checkpoint lifts nothing, so its route carries no scope.
        scope = ["--owner-scope", "delta"]
        for head, checkpoints, expected in (
            ("b" * 40, ["code:102"], ["", ""]),  # the checkpoint is not at this head
            (HEAD, ["code:999"], None),  # names no current stop: both stops still hold
        ):
            with self.subTest(head=head[:4], checkpoints=checkpoints):
                code, lines = self.run_route(self.STALLED, *scope, *sum((["--checkpoint", c] for c in checkpoints), []),
                                             head=head)
                if expected is None:
                    self.assertEqual((code, lines), (1, [self.CODE_STOP, self.SECURITY_STOP]))
                else:
                    self.assertEqual(code, 0)
                    self.assertEqual(len(lines), 2)
                    self.assertFalse(any("-scope=" in line for line in lines), lines)
        # Only code stopped: a continuation naming it scopes the code route, never the security one.
        code_only = self.STALLED[:2] + [marker(201, HEAD, kind="security", count=2)]
        code, lines = self.run_route(code_only, *scope, "--checkpoint", "code:102")
        self.assertEqual(code, 0)
        self.assertEqual(["-scope=delta" in line for line in lines], [True, False])

    def test_a_new_head_clears_the_stops(self):
        code, lines = self.run_route(self.STALLED, head="b" * 40)
        self.assertEqual(code, 0)
        self.assertFalse(any(line.startswith("stop") for line in lines), lines)

    def test_a_checkpoint_needs_an_owner_scope_and_a_well_formed_value(self):
        self.assertEqual(self.run_route(self.STALLED, "--checkpoint", "code:102"), (2, []))
        for value in ("code", "code:0", "code:x", "lint:102", "code:102 "):
            with self.subTest(value=value), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                route.main(["--base", HEAD, "--pr", "7", "--repo", "owner/demo", "--owner-scope", "bar",
                            "--checkpoint", value])

    def test_the_round_cap_is_a_separate_ceiling_with_its_own_checkpoint(self):
        dr.write_data("host.md", (host() + "## Reviews\n- Rework limit: 2\n").encode())
        # Two REWORK heads (the cap), a falling code count (no code stop), a stalled security pair at the head, and
        # the latest REWORK across kinds is code 102.
        comments = [marker(101, "c" * 40, count=2, created="2026-12-01T01:00:00Z"),
                    marker(201, HEAD, kind="security", created="2026-12-01T01:01:00Z"),
                    marker(202, HEAD, kind="security", created="2026-12-01T01:02:00Z"),
                    marker(102, HEAD, count=1, created="2026-12-01T01:03:00Z")]
        cap = "round cap: 2/2 checkpoint=code:102"
        scope = ["--owner-scope", "bar"]
        self.assertEqual(self.run_route(comments), (1, [self.SECURITY_STOP, cap]))
        self.assertEqual(self.run_route(comments, *scope, "--checkpoint", "security:202"), (1, [cap]))
        self.assertEqual(self.run_route(comments, *scope, "--checkpoint", "code:102"), (1, [self.SECURITY_STOP]))
        code, lines = self.run_route(comments, *scope, "--checkpoint", "code:102", "--checkpoint", "security:202")
        self.assertEqual(code, 0)
        self.assertTrue(lines and all(line.endswith("-scope=bar") for line in lines), lines)
        # The default limit is 4: two REWORK heads route.
        dr.write_data("host.md", host().encode())
        self.assertEqual(self.run_route(comments, kinds="code")[0], 0)



def exception(cid, head, kind="code", reviewer="claude", login="owner", edited=False):
    """An owner exception comment (docs/specs/review-scope.md D1 rule 2)."""
    return {"body": f"<!-- fnl-exception kind={kind} head={head} reviewer={reviewer} -->\nWait no longer.",
            "includesCreatedEdit": edited, "author": {"login": login}, "createdAt": "2026-12-09T01:00:00Z",
            "url": url(cid)}


class VersionRouteTest(ReviewRouteTestCase):
    def setUp(self):
        self.repo = VersionRepository(self)
        self.repo.settings()
        self.enterContext(mock.patch.object(Path, "cwd", return_value=self.repo.root))
        self.enterContext(mock.patch.object(route, "version_gate", return_value=gate))
        self.enterContext(mock.patch.object(route, "routing_host_text", return_value=host()))
        self.enterContext(mock.patch.object(route, "held_lines", return_value=([], set())))
        self.enterContext(mock.patch.object(route, "head_exceptions", return_value={}))
        self.enterContext(mock.patch.object(route, "author_evidence", return_value=(("codex",), {})))
        self.enterContext(mock.patch.object(route.quota_probe, "routing_evidence", return_value=([], {})))
        self.enterContext(mock.patch.object(route, "route", return_value=[("claude", "agent", "capability")]))
        self.enterContext(mock.patch.object(route.review_pr, "gh", self.repo.gh))
        self.enterContext(mock.patch.multiple(gate, gh=self.repo.gh, permission=lambda *_: True,
                                              adoption_at=lambda *_: (False, False), ledger_walk=lambda *_: None))

    def route(self, number, kind):
        out, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(error), \
                mock.patch.object(route, "at_pull_request_head", return_value=True):
            code = route.main(["--kind", kind, "--pr", str(number), "--repo", self.repo.slug,
                               "--base", self.repo.base])
        return code, out.getvalue().splitlines(), error.getvalue()

    def test_route_refuses_a_short_base_or_a_checkout_at_another_head(self):
        self.repo.unit(2, {"code.py": "unit\n"})
        for base, checkout, cause, fix in (
            (self.repo.base[:12], self.repo.root, "full commit SHA", "git rev-parse"),
            (self.repo.base, self.repo.root.parent, "pull request's worktree", "git worktree list"),
            (self.repo.base, self.repo.root, "pull request's worktree", "git worktree list"),
        ):
            with self.subTest(cause=cause), mock.patch.object(Path, "cwd", return_value=checkout), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                code = route.main(["--kind", "code", "--pr", "2", "--repo", self.repo.slug, "--base", base])
                self.assertEqual(code, 2)
                self.assertIn(cause, err.getvalue())
                self.assertIn(fix, err.getvalue())

    def test_grouped_unit_routes_code_only_once_raised_or_base_requires_full(self):
        import project_store
        self.repo.commit({"AGENTS.md": "# Instructions\n"})
        project_store.write_setting(self.repo.root, "unit-review", "light")
        unit = self.repo.unit(2, {"auth/login.py": "line\n" * 2000})
        code, lines, err = self.route(2, "code")
        self.assertEqual((code, len(lines), err), (1, 1, ""), lines)
        self.assertIn("version review", lines[0])
        self.assertIn("Unit review level: Large", lines[0])
        unit["body"] = "Unit review level: Large"
        self.assertEqual(self.route(2, "code")[:2], (0, ["claude agent capability"]))

        unit["body"] = ""
        for branch in ("test-fix/v1.2.3/failing-test", "security-fix/v1.2.3/finding"):
            unit["headRefName"] = branch
            self.assertEqual(self.route(2, "code")[:2], (0, ["claude agent capability"]))

        self.repo.commit({"AGENTS.md": "Unit reviews: full\n"})
        self.repo.unit(3, {"AGENTS.md": "# Full line removed in this pull request\n"})
        self.assertEqual(self.route(3, "code")[:2], (0, ["claude agent capability"]))

    def test_unit_security_refuses_until_the_router_marker_adds_it(self):
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["isDraft"] = True
        self.assertTrue(self.route(2, "security")[1][0].startswith("build:"))
        unit["isDraft"] = False
        code, lines, _ = self.route(2, "security")
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("unit-review:"), lines)
        unit["body"] = "<!-- fnl-router depth=MIN trigger=none add=security -->"
        self.assertEqual(self.route(2, "security")[:2], (0, ["claude agent capability"]))

    def test_grouped_unit_routes_after_counted_rework_with_a_rewritten_body(self):
        import project_store
        self.repo.commit({"AGENTS.md": "# Instructions\n"})
        project_store.write_setting(self.repo.root, "unit-review", "light")
        unit = self.repo.unit(2, {"code.py": "unit\n"})
        unit["body"] = "Rewritten description"
        unit["comments"] = [gate_comment(gate_report("ui", "REWORK", unit["baseRefOid"]))]
        self.assertEqual(self.route(2, "code"), (0, ["claude agent capability"], ""))

    def test_routes_a_version_with_301_changed_files(self):
        self.repo.commit({f"file{i}.py": "line\n" for i in range(301)})
        self.repo.release([])
        self.repo.receipt()
        self.assertEqual(self.route(1, "security")[:2], (0, ["claude agent capability"]))

    def test_route_prints_the_known_pull_request_read_failure(self):
        self.repo.unit(2, {"code.py": "unit\n"})["comments"] = None
        self.assertEqual(self.route(2, "code"), (2, [], "cannot route: incomplete pull request data\n"))

    def test_rounds_use_every_part_as_one_security_baseline(self):
        head, parts, _, ledger = self.repo.security_fix()
        release = self.repo.release(parts[:])
        with (mock.patch.object(route, "local_ledger", return_value=ledger),
              mock.patch.object(route, "author_evidence", return_value=(("claude",), {})),
              mock.patch.object(route.review_pr, "writer_check", return_value=lambda _: True)):
            for complete in (True, False):
                with self.subTest(complete=complete), contextlib.redirect_stdout(io.StringIO()) as out:
                    args = ["--rounds", "--pr", "1", "--repo", self.repo.slug, "--kind", "security"]
                    self.assertEqual(route.main(args), 0)
                    lines = out.getvalue().splitlines()
                    self.assertIn(f"baseline={head}" if complete else "scope=whole:no-baseline", lines[0])
                    self.assertIn("open security: 101#B1", lines[1])
                    if complete:
                        self.assertIn("open security: 102#B1", lines[2])
                release["comments"] = parts[:1]

    def test_rounds_require_the_whole_version_after_an_incomplete_split(self):
        ledger = self.repo.security_chain()
        with (mock.patch.object(route, "local_ledger", return_value=ledger),
              mock.patch.object(route, "author_evidence", return_value=(("claude",), {})),
              mock.patch.object(route.review_pr, "writer_check", return_value=lambda _: True),
              contextlib.redirect_stdout(io.StringIO()) as out):
            args = ["--rounds", "--pr", "1", "--repo", self.repo.slug, "--kind", "security"]
            self.assertEqual(route.main(args), 0)
        self.assertIn("baseline=none base=none scope=whole:no-baseline", out.getvalue())

    def test_version_security_waits_for_the_full_run_and_code_lists_only_gaps(self):
        self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        release = self.repo.release([])
        code, lines, _ = self.route(1, "security")
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("version-test:"), lines)
        self.repo.receipt()
        unit = self.repo.unit(3, {"other.py": "open unit\n"})
        self.assertTrue(self.route(1, "security")[1][0].startswith("build:"))
        unit["state"] = "CLOSED"
        release["isDraft"] = True
        self.assertTrue(self.route(1, "security")[1][0].startswith("version-security:"))
        release["isDraft"] = False
        self.assertEqual(self.route(1, "security")[:2], (0, ["claude agent capability"]))
        code, lines, _ = self.route(1, "code")
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("version-security:"), lines)
        uncovered = self.repo.commit({"later.py": "uncovered\n"})
        self.repo.release([])
        unit["state"] = "OPEN"
        code, lines, _ = self.route(1, "code")
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("build:"), lines)
        unit["state"] = "CLOSED"
        code, lines, _ = self.route(1, "code")
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("version-test:"), lines)
        self.repo.receipt()
        self.assertEqual(self.route(1, "code"), (0, ["claude agent capability"], f"uncovered commit: {uncovered[:12]}\n"))

    def test_security_routing_finishes_missing_parts_before_an_open_fix(self):
        head = self.repo.land(self.repo.unit(2, {"code.py": "unit\n"}))
        first = gate_comment(gate_report("security", "REWORK", head).replace("model=synthetic", "part=1/2"))
        release = self.repo.release([first])
        self.repo.receipt()
        fix = self.repo.unit(3, {"code.py": "fix\n"})
        fix["headRefName"] = "security-fix/v1.2.3/finding"
        self.assertEqual(self.route(1, "security")[:2], (0, ["claude agent capability"]))
        result, lines, _ = self.route(1, "code")
        self.assertEqual(result, 1)
        self.assertTrue(lines[0].startswith("version-security:"))
        self.assertIn("missing part 2/2", lines[0])
        release["comments"].append(
            gate_comment(gate_report("security", "APPROVE", head).replace("model=synthetic", "part=2/2")))
        self.assertTrue(self.route(1, "security")[1][0].startswith("security-fix:"))


class OnePullRequestPerSpecTest(ReviewRouteTestCase):
    """docs/specs/review-scope.md C3: drafts, local integration of tasks and their author families."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        account(self, self.base / "account")
        self.checkout = self.base / "checkout"
        self.checkout.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Synthetic Author")
        self.git("config", "user.email", "author@example.com")
        self.main = self.commit("Add base", None, **{"app.txt": "one\ntwo\n"})
        self.git("checkout", "-q", "-b", "spec")  # the integration branch, seeded by the writing family

    def git(self, *args):
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(self.base), "LC_ALL": "C",
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        return subprocess.run(["git", *args], cwd=self.checkout, check=True, capture_output=True, text=True,
                              env=env).stdout

    TRAILERS = {"codex": "Codex <noreply@example.com>", "claude": "Claude Opus 5.5 <noreply@example.com>"}

    def commit(self, message, family="codex", **files):
        for name, text in files.items():
            (self.checkout / name).write_text(text)
        self.git("add", "-A")
        trailer = f"\n\nCo-Authored-By: {self.TRAILERS[family]}" if family else ""
        self.git("commit", "-q", "--allow-empty", "-m", message + trailer)
        return self.git("rev-parse", "HEAD").strip()

    def task(self, name, family="codex", **files):
        """A task on its own sub-branch cut from the integration branch."""
        self.git("checkout", "-q", "-b", name, "spec")
        head = self.commit(f"Do {name}", family, **files)
        self.git("checkout", "-q", "spec")
        return head

    def test_a_draft_routes_nothing_and_says_why(self):
        dr.write_data("host.md", host().encode())
        with mock.patch.object(route, "author_evidence", return_value=(("codex",), {})), \
                mock.patch.object(route, "at_pull_request_head", return_value=True):
            for draft, code, lines in ((True, 1, [route.DRAFT_LINE]), (False, 0, ["claude agent capability"])):
                pr = {"comments": [], "headRefOid": HEAD, "isDraft": draft}
                with self.subTest(draft=draft), \
                        mock.patch.object(route.review_pr, "read_pull_request", return_value=pr) as read, \
                        mock.patch.object(route.review_pr, "writer_check", return_value=lambda who: True), \
                        contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(route.main(["--base", HEAD, "--kind", "code", "--pr", "7", "--repo", "owner/demo"]),
                                     code)
                    self.assertEqual(out.getvalue().splitlines(), lines)
                    self.assertIn("isDraft", read.call_args.args[2])

    def test_two_tasks_of_one_family_integrated_locally_have_that_family_alone(self):
        self.task("t1", **{"one.txt": "first task\n"})
        self.task("t2", **{"two.txt": "second task\n"})
        self.git("merge", "-q", "--ff-only", "t1")
        self.git("rebase", "-q", "spec", "t2")
        self.git("checkout", "-q", "spec")
        self.git("merge", "-q", "--ff-only", "t2")
        head = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(route.author_families(self.checkout, bound(head, "codex"), base=self.main), ("codex",))

    def test_a_task_by_a_second_family_routes_away_from_both(self):
        self.task("t1", **{"one.txt": "first task\n"})
        self.git("merge", "-q", "--ff-only", "t1")
        inner = self.git("rev-parse", "HEAD").strip()
        self.task("t2", "claude", **{"two.txt": "second task\n"})
        self.git("merge", "-q", "--ff-only", "t2")
        head = self.git("rev-parse", "HEAD").strip()
        ledger = bound(inner, "codex") + "\n" + bound(head, "claude-session")
        authors = route.author_families(self.checkout, ledger, base=self.main)
        self.assertEqual(authors, ("claude", "codex"))
        rows = route.route(authors, host() + matrix(code="codex", security="codex", advisor="antigravity"), [])
        self.assertEqual([row[0] for row in rows], ["antigravity", "antigravity"])

    def test_a_non_fast_forward_integration_bound_to_the_writing_family_keeps_it_alone(self):
        self.task("t1", **{"app.txt": "one\ntwo\nfirst task\n"})
        self.task("t2", **{"app.txt": "one\ntwo\nsecond task\n"})
        self.git("merge", "-q", "--ff-only", "t1")
        conflicted = subprocess.run(["git", "merge", "-q", "--no-ff", "t2"], cwd=self.checkout, capture_output=True,
                                    env={"PATH": os.environ.get("PATH", os.defpath), "HOME": str(self.base),
                                         "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
        self.assertNotEqual(conflicted.returncode, 0)  # the conflict is resolved in the merge commit
        (self.checkout / "app.txt").write_text("one\ntwo\nfirst task\nsecond task\n")
        self.git("add", "app.txt")
        self.git("commit", "-q", "--no-edit")
        merge = self.git("rev-parse", "HEAD").strip()
        tasks = bound(self.git("rev-parse", "t1").strip(), "codex")
        self.assertEqual(route.author_families(self.checkout, tasks + "\n" + bound(merge, "codex"), base=self.main),
                         ("codex",))
        with self.assertRaisesRegex(ValueError, "ledger author"):
            route.author_families(self.checkout, tasks, base=self.main)


def host_quota(family="codex", label="default", percent=80, age=0, corroborated=True):
    current = qp.now()
    measured = qp.stamp(current - timedelta(minutes=age))
    reset = qp.stamp(current + timedelta(hours=1))
    lines = [f"Quota {family}/{label}: measured {measured}; session 5h: {percent}% remaining, resets {reset};"
             f" threshold 10%"]
    if corroborated:
        lines.append(f"Fresh cached quota {family}/{label}: {measured}")
    return lines


class QuotaAvailabilityTest(ReviewRouteTestCase):
    ALTERNATE = host(("claude", "codex")) + HigherModelRouteTest().matrix(
        "codex: levels 1-5; model gpt-6.2-sol; roles code-review",
        "codexalt: levels 1-5; model gpt-6.2-sol", "claude: levels 1-5; roles advisor")

    def cli(self, text, lines, *, probe, source=None):
        with mock.patch.object(route, "routing_host_text", return_value=text), \
                mock.patch.object(route, "author_evidence", return_value=(("claude",), {})), \
                mock.patch.object(route.dm, "load_source", return_value=source or route.dm.source_state(text, None)), \
                mock.patch.object(qp, "config", return_value={"codex": {}} if probe else {}), \
                mock.patch.object(qp, "routing_evidence", return_value=(lines, {})), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            result = route.main(["--base", HEAD, "--kind", "code", "--level", "3"])
        return result, out.getvalue().splitlines(), err.getvalue()

    def test_unread_role_install_drops_to_the_next_install_only_with_probe_on(self):
        lines = host_quota(label="alt", percent=10)
        before = self.cli(self.ALTERNATE, lines, probe=False)
        self.assertEqual(before[0], 0)
        self.assertEqual(before[1][0].split()[3], "codex")
        self.assertEqual(len(before[1]), 1)
        result, output, err = self.cli(self.ALTERNATE, lines, probe=True)
        self.assertEqual((result, err), (0, ""))
        self.assertEqual(output[0].split()[3], "codexalt")
        self.assertEqual(output[1:], ["drop codex: quota unread"])

    def test_ledger_review_pick_accepts_the_same_eligible_install(self):
        import ledger

        args = SimpleNamespace(review_kind="code", author=["claude"], author_model=None, exception=None, retry=False,
                               level=3, coordinator=None, agent="codex", selected_level=None, pick_kind=None,
                               model="gpt-6.2-sol", effort=None, retry_from=None)
        source = route.dm.source_state(self.ALTERNATE, None)
        with mock.patch.object(qp, "config", return_value={"codex": {}}), \
                mock.patch.object(route_pick, "routing_evidence", return_value=(host_quota(label="alt"), {})):
            result, assignment = ledger.review_pick(args, "codex", "codexalt", self.ALTERNATE, source, None, dict)
        self.assertEqual(assignment.run.agent, "codexalt")
        self.assertEqual(result.survivors[0][0], "codexalt")
        self.assertIn(("codex", "quota unread"), result.drops)

    def test_unread_reviewers_are_unavailable_in_matrix_and_default_routes(self):
        text = host(("claude", "codex"))
        confirmed = HigherModelRouteTest.confirmed(text, {"review.code": {"1-5": [
            {"install": "codex", "model": "gpt-6.2-sol", "effort": "medium"}]}})
        for source in (None, confirmed):
            with self.subTest(confirmed=bool(source)):
                code, out, err = self.cli(text, [], probe=True, source=source)
                self.assertEqual(code, 2)
                self.assertIn("unavailable", err)
                self.assertIn("quota unread", err)
                self.assertIn("drop codex: quota unread", out)
                self.assertTrue(all(row in ("drop codex: quota unread", "drop claude: quota unread") for row in out))

    def test_an_unread_alternative_opens_no_same_family_or_owner_exception(self):
        text = host(("claude", "codex")) + matrix(code="codex", advisor="claude")
        for exceptions, reason in ((None, "same-family"), ({"code": ("claude", 301)}, "owner-exception-301")):
            for level in (None, 3):
                with self.subTest(reason=reason, level=level):
                    kwargs = dict(level=level, kinds=("code",), exceptions=exceptions)
                    fresh = host_quota("claude") + host_quota("codex", percent=0)
                    stale = host_quota("claude") + host_quota("codex", percent=0, age=31)
                    self.assertEqual(route.route("claude", text, stale, **kwargs)[0][2], reason)
                    self.assertEqual(route.route("claude", text, fresh, quota_enabled=True, **kwargs)[0][2], reason)
                    with self.assertRaisesRegex(ValueError, "quota unread"):
                        route.route("claude", text, stale, quota_enabled=True, **kwargs)

    def test_an_unread_alternative_opens_no_higher_model_exception(self):
        fixture = HigherModelRouteTest()
        text = fixture.work()
        lines = host_quota("claude", label="alt") + host_quota("codex", age=31, percent=0)
        self.assertEqual(fixture.pick(text, lines, kinds=("code",))[0][2], "assigned-higher-model")
        with self.assertRaisesRegex(ValueError, "quota unread"):
            fixture.pick(text, lines, kinds=("code",), quota_enabled=True)


class HostSubagentRouteTest(ReviewRouteTestCase):
    MODEL = route.dm.legacy_choice("codex", None, "code-review", 3)[0]
    ROUTE = ("subagent", "codex", f"model={MODEL}")
    EXCEPTION = ("claude", "agent", "owner-exception-301")
    MACHINE = host(("claude",)).replace("## Agent roles", "Coordinator: Codex\n\n## Agent roles")

    def pick(self, lines, text=None, **query):
        return route.route(query.pop("authors", "claude"), text or self.MACHINE, lines,
                           kinds=("code",), exceptions={"code": ("claude", 301)}, **query)[0]

    def test_uses_explicit_coordinator_or_host_after_normal_routes(self):
        self.assertEqual(self.pick(host_quota()), self.ROUTE)
        self.assertEqual(self.pick(host_quota(), host(("claude",)), dispatcher="codex"), self.ROUTE)
        self.assertEqual(self.pick(host_quota(), dispatcher="claude"), self.EXCEPTION)
        self.assertEqual(self.pick(host_quota(), authors=("claude", "codex")), self.EXCEPTION)

    def test_other_independent_candidate_precedes_subagent_or_requires_a_quota_drop(self):
        machine = self.MACHINE.replace("| Antigravity | no |", "| Antigravity | yes |")
        self.assertEqual(self.pick(host_quota(), machine)[0], "antigravity")  # unknown quota is still a candidate
        self.assertEqual(self.pick(host_quota() + host_quota("agy", percent=0), machine), self.ROUTE)
        unreachable = machine + ("\n## Coordinators and reach\n\n| Coordinator | Antigravity |\n"
                                 "| --- | --- |\n| Codex | no |\n")
        self.assertEqual(self.pick(host_quota(), unreachable), self.ROUTE)

    def test_requires_a_current_above_threshold_reading_on_the_hosts_install(self):
        for lines in ([], host_quota(age=16), host_quota(percent=10), host_quota(percent=0),
                      host_quota(label="alt"), host_quota(corroborated=False), host_quota(age=-1)):
            with self.subTest(lines=lines):
                self.assertEqual(self.pick(lines), self.EXCEPTION)

    def test_cli_prints_the_host_route(self):
        with tempfile.TemporaryDirectory() as root:
            account(self, Path(root) / "account")
            dr.write_data("host.md", self.MACHINE.encode())
            with mock.patch.object(route, "author_evidence", return_value=(("claude",), {})), \
                    mock.patch.object(qp, "routing_evidence", return_value=(host_quota(), {})), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(route.main(["--base", HEAD, "--kind", "code", "--level", "3"]), 0)
            self.assertEqual(out.getvalue().splitlines(), [" ".join(self.ROUTE)])


class OwnerExceptionRouteTest(ReviewRouteTestCase):
    """docs/specs/review-scope.md D3 for `review_route.py --pr`."""

    def setUp(self):
        self.enterContext(mock.patch.object(route, "at_pull_request_head", return_value=True))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        account(self, Path(folder.name) / "account")
        authors = mock.patch.object(route, "author_evidence", return_value=(("codex",), {"codex": (3, True)}))
        authors.start()
        self.addCleanup(authors.stop)
        dr.write_data("host.md", host(("codex",)).encode())  # no other family present: only the same-family route

    def run_route(self, comments, login="owner", kinds="code,security", owner_file=None):
        pr = {"comments": comments, "headRefOid": HEAD, "isDraft": False, "state": "OPEN"}
        with mock.patch.object(route.review_pr, "gh", github(pr, owner_answer(pr, owner_file))), \
                mock.patch.object(route.review_pr, "writer_check", return_value=lambda who: True), \
                mock.patch.object(route.review_pr, "host_login", return_value=login) as who, \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = route.main(["--base", HEAD, "--kind", kinds, "--pr", "7", "--repo", "owner/demo"])
        return code, out.getvalue().splitlines(), err.getvalue(), who.call_count

    # One dispatch carries both reviews of the one family (docs/specs/review-scope.md I6).
    SAME = ["codex headless same-family-one-run-two-comments"] * 2 + ["dispatch codex review-kind=code,security"]

    def test_no_exception_keeps_the_same_family_route_and_reads_no_login(self):
        self.assertEqual(self.run_route([]), (0, self.SAME, "", 0))

    def test_an_exception_at_the_head_routes_its_kind_to_the_named_family(self):
        code, lines, _, reads = self.run_route([exception(301, HEAD)])
        self.assertEqual((code, lines, reads), (0, ["claude agent owner-exception-301", "codex headless same-family"], 1))

    def test_an_older_head_another_account_or_an_unreadable_login_is_ignored(self):
        for comments, login in (([exception(301, "b" * 40)], "owner"),
                                ([exception(301, HEAD, login="org-admin")], "owner"),
                                ([exception(301, HEAD, edited=True)], "owner"),
                                ([exception(301, HEAD)], None)):
            with self.subTest(comments=comments[0]["author"], login=login):
                self.assertEqual(self.run_route(comments, login)[:2], (0, self.SAME))
        # On an organization-owned repository the logged-in account is accepted, whatever its role.
        self.assertEqual(self.run_route([exception(301, HEAD, login="org-admin")], "org-admin")[1][0],
                         "claude agent owner-exception-301")

    def test_the_owner_file_on_the_default_branch_must_name_the_account(self):
        # docs/specs/hosted-exceptions.md rule 6; the fixture's `owner` has the ID 1001.
        for owner_file, routed in (("1001\n", True), ("1002\n", False), ("owner\n", False)):
            with self.subTest(owner_file=owner_file):
                lines = self.run_route([exception(301, HEAD)], owner_file=owner_file)[1]
                self.assertEqual(lines[0] == "claude agent owner-exception-301", routed, lines)

    def test_an_exception_may_name_an_author_family(self):
        # Q7, owner decision 10/12/2026: the owner may let the author's own family review under an exception.
        code, lines, err, _ = self.run_route([exception(301, HEAD, reviewer="codex")], kinds="code")
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].startswith("codex ") and lines[0].endswith("owner-exception-301"), lines)
        self.assertNotIn("refused", err)

    def test_an_independent_reviewer_with_quota_goes_first(self):
        dr.write_data("host.md", host().encode())
        self.assertEqual(self.run_route([exception(301, HEAD, reviewer="antigravity")], kinds="code")[:2],
                         (0, ["claude agent capability"]))


if __name__ == "__main__":
    unittest.main()
