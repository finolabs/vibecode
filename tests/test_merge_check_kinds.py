"""Tests for skills/review-gate/scripts/merge_check.py: the review kinds the changed files need."""

import json
import unittest

from tests.merge_check_fixture import (
    ADOPTED, OLD, ROUTED, WRITERS, VersionRepository, comment, files, kinds_of, marker, mc, no_read, pr, regular,
    run_cli)

STATIC_DIAGRAMS = "\nDiagram sources: static\n"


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

    def test_deleted_ui_needs_code_and_security_only(self):
        for name in ("web/app.tsx", "theme/tokens.json", "tailwind.config.ts"):
            with self.subTest(name=name):
                self.assertEqual(self.floor(files(name, status="removed")), {"code", "security"})
        diagram = files("docs/diagrams/release.html", status="removed")
        self.assertEqual(mc.required_kinds(diagram, no_read, regular, static_diagrams=True)[0], {"code", "security"})

    def test_renames_keep_ui_from_either_name(self):
        for old, new in (("src/app.tsx", "src/app.js"), ("src/app.js", "src/app.tsx")):
            with self.subTest(old=old, new=new):
                moved = [{"filename": new, "previous_filename": old, "status": "renamed"}]
                self.assertEqual(self.floor(moved), {"code", "security", "ui"})

    def test_design_tokens_need_an_eligible_extension(self):
        for name in ("internal/services/tokens.go", "config/design-tokens.py", "tokens/readme.md",
                     "src/design-tokens/README", "themes/tokens/design.png"):
            with self.subTest(name=name):
                self.assertEqual(self.floor(files(name)), {"code", "security"})
        for suffix in ("css", "scss", "sass", "less", "json", "js", "mjs", "cjs", "ts", "tsx", "yaml", "yml", "toml"):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.floor(files(f"theme/design-tokens.{suffix}", f"theme/tokens/color.{suffix}")),
                                 {"code", "security", "ui"})

    def test_unknown_files_and_statuses_need_code_and_security(self):
        for entries in (files("Makefile"), files("assets/logo.svg"), files(".gitignore"), files("data.bin"),
                        files("README.md", status="changed"), files("README.md", status="copied"), [],
                        [{"status": "modified"}], [{"filename": "", "status": "modified"}]):
            with self.subTest(entries=entries):
                self.assertEqual(self.floor(entries), {"code", "security"})

    def test_diagram_sources_are_ui_unless_the_base_declares_them_static(self):
        for base_files, head_files, expected in (
                ({}, {}, "code security ui"),
                ({}, {"CLAUDE.md": STATIC_DIAGRAMS}, "code security ui"),
                ({"CLAUDE.md": STATIC_DIAGRAMS}, {"CLAUDE.md": "Diagram sources: executable"}, "docs ui"),
                ({"AGENTS.md": STATIC_DIAGRAMS}, {}, "docs ui"),
                ({"AGENTS.md": "Diagram sources: Static"}, {}, "code security ui"),
                ({"AGENTS.md": STATIC_DIAGRAMS + "Diagram sources: executable"}, {}, "code security ui"),
                ({"CLAUDE.md": STATIC_DIAGRAMS, "AGENTS.md": STATIC_DIAGRAMS}, {}, "code security ui"),
                ({"AGENTS.md": "```md\n" + STATIC_DIAGRAMS + "```\n"}, {}, "code security ui"),
                ({"AGENTS.md": "<!--\n" + STATIC_DIAGRAMS + "-->\n"}, {}, "code security ui"),
                ({"CLAUDE.md": STATIC_DIAGRAMS, "AGENTS.md": b"\xff"}, {}, "code security ui"),
                ({"AGENTS.md": {"error": "HTTP 502: Bad Gateway"}}, {}, "code security ui")):
            with self.subTest(base=base_files, head=head_files):
                result = run_cli(pr(), "--kinds", files="docs/diagrams/x.html,docs/diagrams/y.htm,README.md",
                                 base_files=base_files, head_files=head_files)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn(f"kinds: {expected} (", result.stdout)

    def test_diagram_policy_still_requires_regular_files_and_direct_paths(self):
        for changed, modes, expected in (
                ("docs/diagrams/x.js", "", "code security"),
                ("docs/diagrams/sub/x.html", "", "code security ui"),
                ("docs/diagrams/x.html,scripts/a.py", "", "code security ui"),
                ("docs/diagrams/x.html", "docs/diagrams/x.html=120000", "code security ui")):
            with self.subTest(changed=changed, modes=modes):
                result = run_cli(pr(), "--kinds", files=changed, modes=modes,
                                 base_files={"CLAUDE.md": STATIC_DIAGRAMS})
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn(f"kinds: {expected} (", result.stdout)

    def test_local_release_floor_uses_the_base_commit(self):
        from review_brief import version_changes

        repo = VersionRepository(self)
        name = "docs/diagrams/x.html"
        unit = repo.unit(2, {name: "<p>Example</p>\n", "CLAUDE.md": STATIC_DIAGRAMS})
        repo.git("switch", "-q", "main")
        base = repo.commit({"AGENTS.md": STATIC_DIAGRAMS})
        repo.git("switch", "-q", repo.branch)
        release = dict(repo.release(), headRefOid=unit["headRefOid"])
        for ref, expected in ((repo.base, {"code", "security", "ui"}), (base, {"docs", "ui"})):
            with self.subTest(base=ref):
                release["baseRefOid"] = ref
                _, entries, _ = version_changes(repo.root, release)
                self.assertEqual(dict(entries)[name], expected)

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

    def test_a_diagram_change_outside_the_release_diagram_pull_request_prints_a_note(self):
        # docs/specs/review-scope.md Q5: a note, never a gate, in --kinds and in the deciding modes.
        note = "note  this pull request changes docs/diagrams/"
        for flags in ((), ("--kinds",)):
            for names, base_files, head_files, noted in (
                    ("docs/diagrams/flow.html,scripts/a.py", {"CLAUDE.md": STATIC_DIAGRAMS}, {}, True),
                    ("docs/diagrams/flow.html,scripts/a.py", {}, {"CLAUDE.md": STATIC_DIAGRAMS}, False),
                    ("docs/diagrams/flow.html,assets/flow-dark.png,README.md,docs/specs/release-0.4.0.md",
                     {"CLAUDE.md": STATIC_DIAGRAMS}, {}, False),
                    ("scripts/a.py", {"CLAUDE.md": STATIC_DIAGRAMS}, {}, False)):
                with self.subTest(flags=flags, names=names, base=base_files):
                    result = run_cli(pr(), *flags, files=names, base_files=base_files, head_files=head_files)
                    self.assertEqual(note in result.stdout, noted, result.stdout)
                    self.assertEqual(result.returncode, int(not flags and names.startswith("docs/diagrams/")),
                                     result.stdout)
        renamed = [{"filename": "docs/old.md", "previous_filename": "docs/diagrams/flow.html", "status": "renamed"}]
        self.assertIsNone(mc.diagram_note(renamed))
        self.assertIn(note, mc.diagram_note(renamed, static_diagrams=True))

    def test_one_pr_per_unit_note_preserves_merge_result(self):
        note = "note: one unit takes one pull request"
        current = {"number": 7, "isDraft": False, "baseRefName": "main", "state": "OPEN",
                   "author": {"login": "owner"}}
        same_base = dict(current, number=8)
        unrelated = [current, dict(current, number=9, isDraft=True),
                     dict(current, number=10, baseRefName="other"),
                     dict(current, number=11, author={"login": "someone"}),
                     dict(current, number=12, state="CLOSED")]
        for comments, verdict, code in (([comment(marker("docs", "APPROVE"))], "MERGE OK", 0),
                                        ([], "MERGE BLOCKED", 1)):
            data = dict(pr(comments=comments, body=ROUTED), baseRefName="main")
            baseline = run_cli(data, base_files={"CLAUDE.md": ADOPTED}, open_prs=unrelated)
            self.assertEqual(baseline.returncode, code, baseline.stdout)
            self.assertIn(verdict, baseline.stdout)
            self.assertNotIn(note, baseline.stdout)
            failed = run_cli(data, base_files={"CLAUDE.md": ADOPTED})
            self.assertEqual((failed.returncode, failed.stdout), (code, baseline.stdout))
            result = run_cli(data, base_files={"CLAUDE.md": ADOPTED},
                             open_prs=[same_base, dict(same_base, number=13), *unrelated])
            self.assertEqual(result.returncode, code, result.stdout)
            note_lines = [line for line in result.stdout.splitlines() if line.startswith(note)]
            self.assertEqual(len(note_lines), 1, result.stdout)
            self.assertEqual(result.stdout.replace(note_lines[0] + "\n", ""), baseline.stdout)

    def test_query_modes_do_not_call_release_or_unit_advisories(self):
        from unittest.mock import patch
        from tests.test_merge_check_auto import AutoMergeFlagTest
        data = dict(pr(comments=[comment(marker("docs", "APPROVE"))], body=ROUTED), baseRefName="main")
        compare = lambda repo, base, head, number: (files("docs/a.md"), OLD)  # noqa: E731
        for flags in (("--kinds",), ("--lane",), ("--ci-context", "merge-check")):
            with self.subTest(flags=flags), patch.object(mc, "release_flow_note") as release, \
                    patch.object(mc, "unit_note") as unit:
                AutoMergeFlagTest.main(self, data, *flags, compare=compare)
                release.assert_not_called()
                unit.assert_not_called()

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
        with_ui = pr(comments=[comment(marker("docs", "APPROVE")), comment(marker("ui", "APPROVE"))])
        result = run_cli(with_ui, files="docs/diagrams/x.html")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("BLOCK security review", result.stdout)
        result = run_cli(with_ui, files="docs/diagrams/x.html", base_files={"CLAUDE.md": STATIC_DIAGRAMS})
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == "__main__":
    unittest.main()
