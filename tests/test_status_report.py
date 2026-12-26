"""Status reports read only synthetic project files and local dispatch records."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/status/scripts/status_report.py"


class StatusReportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.repo = self.folder / "sample"
        self.repo.mkdir()
        (self.repo / ".git").mkdir()
        self.home = account(self, self.folder / "home")
        self.data = self.home / ".finolabs/vibecode"
        self.data.mkdir(parents=True)
        self.host = self.data / "host.md"
        self.host.write_text("## Project progress\n\n- Project progress: on\n")

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def run_report(self, *args, script=SCRIPT):
        result = subprocess.run([sys.executable, "-I", str(script), *args],
                                cwd=self.repo, env={"PATH": os.defpath}, text=True,
                                capture_output=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def dispatch(self, number, **fields):
        return dict({"event": "start", "id": f"abc-{number}", "ts": "2020-01-01T00:00:00+00:00",
                     "project": "sample", "task": "002 T002", "kind": "implement", "grade": "easy",
                     "agent": "codex", "model": "gpt-6.1-sol", "reason": "routing", "budget_min": 30}, **fields)

    def ledger(self, *records):
        path = self.data / "ledger.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in records))
        path.chmod(0o600)

    def test_standalone_status_does_not_load_project_output_store(self):
        skill = self.repo / ".claude/skills/status"
        shutil.copytree(SCRIPT.parent, skill / "scripts")
        self.write(".claude/scripts/output_store.py", "raise AssertionError('loaded project module')\n")
        for command in ((skill / "scripts/status_report.py",), (skill / "scripts/usage.py", "purge", "--yes")):
            with self.subTest(script=command[0].name):
                result = self.run_report(*command[1:], script=command[0])
                self.assertNotIn("output_saving", result)
                self.assertNotIn("cut outputs or counters not fully purged", result)

    def test_output_saving_uses_session_and_seven_utc_days(self):
        today = int(time.time()) // 86400
        sid = hashlib.sha256(b"synthetic-session").hexdigest()[:16]
        counters = self.data / "state/output-cut-savings.json"
        counters.parent.mkdir(mode=0o700)
        records = {str(today): {sid: [100, 10, 3]},
                   str(today - 6): {"1" * 16: [50, 5, 2]},
                   str(today - 7): {sid: [30, 6, 1]},
                   str(today - 8): {sid: [80, 9, 4]}}
        counters.write_text(json.dumps(records))
        counters.chmod(0o600)
        display = ("Token saver (bytes)\n"
                   "This session: 130 kept out, 16 reopened, 4 added, 110 net.\n"
                   "Last 7 days: 150 kept out, 15 reopened, 5 added, 130 net.")
        self.assertIn(display, self.run_report("--table", "--session", "synthetic-session"))
        counters.write_text('{"invalid":')
        self.assertNotIn("output_saving", json.loads(self.run_report("--session", "synthetic-session")))
        counters.write_text(json.dumps({str(today): {sid: [2**63, 0, 0]}}))
        self.assertNotIn("output_saving", json.loads(self.run_report("--session", "synthetic-session")))

    def test_speckit_counts_ledger_scope_and_read_only_output(self):
        self.write("specs/001-completed/tasks.md", "- [x] T001 Example\n")
        self.write("specs/001-completed/quickstart-results.md", "Pass\n")
        self.write("specs/002-active/tasks.md", "- [x] T001 Example\n- [ ] T002 Example\n")
        self.write("specs/003-draft/spec.md", "Status: draft\n")
        self.ledger(self.dispatch(1), self.dispatch(2, project="other"), self.dispatch(3),
                    {"event": "finish", "id": "abc-3", "ts": "2020-01-01T00:01:00+00:00",
                     "outcome": "accepted", "rework_rounds": 0})
        before = {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}
        report = json.loads(self.run_report())
        self.assertNotIn("output_saving", report)
        self.assertRegex(report["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(report["source"], "speckit")
        self.assertEqual(report["features"], [
            {"name": "002-active", "done": 1, "total": 2, "state": "doing"},
            {"name": "003-draft", "done": 0, "total": None, "state": "no-tasks"},
            {"name": "001-completed", "done": 1, "total": 1, "state": "done"},
        ])
        self.assertEqual(report["totals"], {"features": 3, "done": 2, "total": 3, "open": 1})
        self.assertEqual(len(report["dispatches"]), 1)
        run = report["dispatches"][0]
        self.assertGreater(run.pop("age_min"), 30)
        self.assertEqual(run, {"id": "abc-1", "label": "002 T002", "agent": "codex", "budget_min": 30})
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()})

    def test_a_linked_worktree_reports_the_repository_dispatches(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Example", "-c", "user.email=dev@example.com",
                            "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, timeout=8,
                           env={"PATH": os.defpath, "HOME": str(self.home)})
        (self.repo / ".git").rmdir()
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "Start")
        linked = self.folder / "topic"
        git("worktree", "add", "-q", str(linked))
        self.ledger(self.dispatch(1), self.dispatch(2, project="topic"))
        self.repo = linked
        self.assertEqual([run["id"] for run in json.loads(self.run_report())["dispatches"]], ["abc-1"])

    def test_recent_dispatches_and_kept_tasks_use_existing_repository_records(self):
        now = datetime.now(timezone.utc)
        recent = now - timedelta(days=1)
        old = now - timedelta(days=8)
        self.ledger(self.dispatch(1, ts=recent.isoformat()), self.dispatch(2, ts=recent.isoformat()),
                    self.dispatch(3, ts=old.isoformat()), self.dispatch(4, ts=recent.isoformat(), project="other"),
                    self.dispatch(5, ts=recent.isoformat(), kind="review"),
                    {"event": "finish", "id": "abc-2", "ts": now.isoformat(), "outcome": "accepted", "rework_rounds": 0})
        state = self.data / "state"
        state.mkdir(mode=0o700)
        code = hashlib.sha256(str(self.repo).encode()).hexdigest()[:8]
        for at, repo, tasks in ((recent, code, 3), (recent, code, 2), (old, code, 10), (recent, "ffffffff", 10)):
            event = dict(ts=at.isoformat(timespec="milliseconds"), sid="session-1", repo=repo, event="kept",
                         tasks=tasks, reason="needs-context", route_by="table")
            with (state / f"events-{at:%Y-%m}.jsonl").open("a") as records:
                records.write(json.dumps(event) + "\n")

        self.assertIn("Delegation, last 7 days: 2 dispatched. Kept count needs usage metrics on.",
                      self.run_report("--table").splitlines())
        consent = state / "consent.json"
        consent.write_text(json.dumps(dict(date=now.date().isoformat(), retention_days=30)))
        consent.chmod(0o600)
        self.assertIn("Delegation, last 7 days: 5 kept, 2 dispatched.", self.run_report("--table").splitlines())

    def test_work_record_name_counts_and_table(self):
        self.write("docs/specs/ignored.md", "Status: draft\n")
        (self.repo / "docs/specs/unreadable.md").symlink_to("missing.md")
        self.write("docs/specs/part|one.md",
                   "Status: in progress\n\n## Plan\nExample\n\n## Tasks\n- [x] Example\n- [ ] Example\n")
        report = json.loads(self.run_report())
        self.assertEqual(report["source"], "work-record")
        self.assertEqual(report["features"], [{"name": "part|one.md", "done": 1, "total": 2, "state": "doing"}])
        self.assertIn("ledger", report["missing"])
        self.assertEqual(report["missing"]["tasks"], "work record skipped")
        self.assertIn(r"part\|one.md | 1/2 | doing", self.run_report("--table"))

    def test_documents_keep_index_order_and_do_not_count_metadata_as_tasks(self):
        self.write("docs/specs/index.md",
                   "| Spec | Status |\n| --- | --- |\n| [B](b.md) | in progress |\n| [A](a.md) | released |\n")
        self.write("docs/specs/a.md", "Status: released\n")
        self.write("docs/specs/b.md", "Status: in progress\n")
        report = json.loads(self.run_report())
        self.assertEqual(report["source"], "documents")
        self.assertEqual(report["features"], [
            {"name": "b.md", "done": 0, "total": None, "state": "no-tasks"},
            {"name": "a.md", "done": 0, "total": None, "state": "done"},
        ])
        self.assertNotIn("total", report["totals"])

    def test_standalone_missing_sources_and_progress_off(self):
        standalone = self.folder / "installed/status/scripts"
        standalone.mkdir(parents=True)
        for name in ("status_report", "dev_build_state", "project_progress", "data_root", "project_store",
                     "git_metadata", "settings", "run_env", "fnl_metrics"):
            shutil.copyfile(SCRIPT.with_name(name + ".py"), standalone / (name + ".py"))
        report = json.loads(self.run_report(script=standalone / SCRIPT.name))
        self.assertEqual(report["source"], "none")
        self.assertIn("reason", report)
        self.assertIn("delegate", report["missing"]["ledger"])
        self.assertEqual(report["delegation"], "Delegation, last 7 days: dispatched count unavailable. "
                         "Kept count needs usage metrics on.")
        self.assertNotIn("features", report)
        self.write("specs/001-unit/tasks.md", "- [x] T001 Example\n")
        self.host.write_text("## Project progress\n\n- Project progress: off\n")
        report = json.loads(self.run_report())
        self.assertEqual((report["source"], report["reason"]), ("none", "progress off"))
        self.assertNotIn("features", report)

    def test_the_report_names_this_projects_acceptances_without_a_receipt(self):
        def finish(number, **fields):
            return {"event": "finish", "id": f"abc-{number}", "ts": "2020-01-01T00:20:00+00:00", "outcome": "accepted",
                    "rework_rounds": 0, **fields}
        rows = [self.dispatch(1), self.dispatch(2), self.dispatch(3, project="other"),
                finish(1, accept_unverified=True, unverified_cause="cannot-run-here"), finish(2, accept_unverified=False),
                finish(3, accept_unverified=True)]
        self.ledger(*rows)
        line = "accepted without a receipt in sample: 1 of 2 implementations (50%), most often cannot-run-here"
        self.assertEqual(json.loads(self.run_report())["unverified"], line)
        self.assertIn(line + "\n", self.run_report("--table"))
        self.ledger(self.dispatch(2), rows[4])
        self.assertNotIn("unverified", json.loads(self.run_report()))

    def test_total_row_cap_and_safe_names(self):
        self.write("specs/001-<tag>\x01" + "x" * 65 + "/tasks.md", "- [ ] T001 Example\n")
        for number in range(2, 43):
            self.write(f"specs/{number:03}-unit/tasks.md", "- [ ] T001 Example\n")
        self.ledger(self.dispatch(1))
        report = json.loads(self.run_report())
        self.assertEqual(len(report["features"]) + len(report["dispatches"]), 40)
        self.assertEqual(report["omitted"], 3)
        self.assertEqual(report["totals"]["total"], 42)
        name = report["features"][0]["name"]
        self.assertEqual(name, ("001-<tag>" + "x" * 65)[:60])
        self.assertNotIn("<tag>", self.run_report("--table"))

    def test_widget_template_is_compact_and_keeps_names_as_text(self):
        widget = (ROOT / "skills/status/references/report.md").read_text().split("```html\n")[1].split("```")[0]
        self.assertLess(len(widget.encode()), 8000)
        self.assertIn("textContent", widget)
        self.assertNotIn("innerHTML", widget)
