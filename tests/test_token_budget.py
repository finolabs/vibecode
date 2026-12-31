"""The plugin's token load stays within the ceilings of docs/specs/token-budget.md.

Every count is decoded characters / 4 in quarter units, the method of
`test_session_start_load_is_measured_from_the_files` in tests/test_manifests.py. Each ceiling is the spec's
baseline (tree 21a5377d) x 1.10, written here as a literal number so that raising one is a visible diff.
Surfaces the spec marks unverified or not measurable (user-only flags on other hosts, host framing, local
state, the session id line, the async project-progress notice, Codex's silent tool events) are not asserted.
"""
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# select-tests: reads skills/**/*.md
ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SKILLS = ROOT / "skills"

# Session start by host (spec "Session start by host"). A ceiling of 0 keeps a silent hook silent.
STARTUP_CEILINGS = {
    "model-invocable skill descriptions": 1239.7,    # 1,127
    "native agent descriptions (Claude Code)": 284.625,  # 258.75
    "session_start.py stdout": 1091.25,              # Includes the try-before-asking rule.
    "update_check.py stdout": 47.85,                 # 43.5
    "metrics_hook.py startup stdout (Claude Code)": 0,
    "metrics_hook.py --host codex startup stdout": 0,
    "proof_nudge.py start stdout (Claude Code)": 0,
    "rules/AGENTS.md (Antigravity)": 886.75,        # 775.75
}
SUBTOTAL_CEILINGS = {
    "Claude Code session start": 2646.875,  # 2,406.25
    "Codex session start": 2362.25,         # 2,147.50
    "Antigravity session start": 2093.025,  # 1,902.75
}

# The root instruction file loads in every session of this repository. Long rule text belongs in docs/rules/.
ROOT_INSTRUCTIONS_CEILING = 15062  # Characters; includes the owner-approved title hook row.

# The startup hooks each row runs: (script, arguments, whether it must print text), and the rows each host's
# manifest runs at session start. A manifest whose startup handlers differ from these fails the manifest test.
STARTUP_HOOKS = {
    "session_start.py stdout": ("session_start.py", (), True),
    "update_check.py stdout": ("update_check.py", (), True),
    "metrics_hook.py startup stdout (Claude Code)": ("metrics_hook.py", (), False),
    "metrics_hook.py --host codex startup stdout": ("metrics_hook.py", ("--host", "codex"), False),
    "proof_nudge.py start stdout (Claude Code)": ("proof_nudge.py", ("start",), False),
}
HOST_STARTUP = {
    ".claude-plugin": [
        ("session_start.py stdout", "startup|resume|clear|compact"),
        ("update_check.py stdout", "startup"),
        ("metrics_hook.py startup stdout (Claude Code)", None),
        ("proof_nudge.py start stdout (Claude Code)", None),
    ],
    ".codex-plugin": [
        ("session_start.py stdout", None),
        ("update_check.py stdout", "startup"),
        ("metrics_hook.py --host codex startup stdout", None),
    ],
    ".antigravity-plugin": [],
}

# Per-prompt and per-tool hooks: the largest fixed model-facing message (spec "Per-prompt and per-tool hooks").
# Coverage limit: these are measured from the hooks' source constants, not from their emission sites, so text a
# hook appends where it prints is not counted (spec "CI follow-up").
HOOK_CEILINGS = {
    "compact_nudge.py --host codex (Codex prompt)": 34.1,    # 31
    "open_dispatch_nudge.py fixed text": 41.8,               # 38
    "metrics_hook.py router reminder": 46.2,                 # 42
    "merge_notice_hook.py": 114.95,                          # 104.5
    "auto_gate_hook.py": 92.25,                              # Subagent Skill denial includes the planning route.
    "away_gate_hook.py": 41.8,                               # 38
    "heavy_gate_hook.py": 59.4,                              # 54
    "compact_stop_hook.py": 28.325,                          # 25.75
}

# Review instruction loads, including the pull request protocol only for a pull request.
# Ceilings for new comparisons are the observed loads at 07cb5f77.
CODE_PR = ["review/SKILL.md", "review/references/code.md", "review/references/pull-requests.md"]
CODE_PR_REFERENCES = ["review/references/routing-and-posting.md", "review/references/reviewers.md",
                      "review/references/convergence.md", "review/references/posting-setup.md",
                      "review/references/review-brief.md", "review/references/rework.md"]
UI_WEB = ["review/SKILL.md", "review/references/ui/review.md",
          "review/references/ui/visual-evidence.md", "review/references/ui/anti-slop.md",
          "review/references/ui/responsive.md", "review/references/ui/accessibility.md"]
REVIEW_SCENARIOS = {
    "code review of a pull request": (13826.75, [*CODE_PR, *CODE_PR_REFERENCES]),
    "code and security review": (15243.75, [*CODE_PR, *CODE_PR_REFERENCES, "review/references/security.md"]),
    "UI review": (7663.25, [*UI_WEB, "review/references/ui/reviewer.md"]),
    "improve a screen": (11196.5, [*UI_WEB, "review/references/ui/understand.md",
                             "review/references/ui/change.md", "review/references/ui/improve.md"]),
}

# Task scenarios (spec "Task scenarios"): files under skills/ counted once per path; SKILL.md counts its body.
SCENARIOS = {
    # Measured with the Markdown role, release scale and test scope guidance.
    "small fix through coding-router": (6807.0, [
        "coding-router/SKILL.md",
        "coding-router/references/proportion.md",
        "coding-router/references/workflows/none.md",
        "verify/SKILL.md",
        "verify/references/proportion.md",
    ]),
    # Combined 5-hour routing, handover, and host-role guidance.
    # Measured with the release scale, light-unit merge authority and host Markdown guidance.
    "delegated code review through delegate, then review": (44508.0, [
        "delegate/SKILL.md",
        "delegate/references/entry.md",
        "delegate/references/delegation-mode.md",
        "delegate/references/loop.md",
        "delegate/references/grade.md",
        "delegate/references/route.md",
        "delegate/references/capabilities-and-budget.md",
        "delegate/references/models.md",
        "delegate/references/agents.md",
        "delegate/references/agents/codex.md",
        "delegate/references/budget-and-liveness.md",
        "delegate/references/where-files-go.md",
        "delegate/references/ledger.md",
        "delegate/references/accept.md",
        "handoff/SKILL.md",
        "handoff/references/brief-template.md",
        "tidy/SKILL.md",
        "tidy/references/titles.md",
        *CODE_PR,
        "review/references/routing-and-posting.md",
        "review/references/reviewers.md",
        "review/references/convergence.md",
        "review/references/posting-setup.md",
        "review/references/rework.md",
        "verify/SKILL.md",
    ]),
    "release pass through versioning": (17894.75, [  # Includes the 0.4.8 upgrade notes: five actions the release asks of users, one with its trust condition.
        "versioning/SKILL.md",
        "plugin-packaging/references/readme.md",
        "update/references/upgrades.json",
    ]),
}

# The scenarios' explicit conditional paths: measured on their own, never added to a scenario total.
CONDITIONAL_CEILINGS = {
    "coding-router/references/workflows/speckit.md": 1891.725,    # 1,719.75
    "coding-router/references/workflows/mattpocock.md": 724.25,  # Measured with the Markdown role.
    "coding-router/references/workflows/superpowers.md": 661.0,  # Measured with the Markdown role.
    "coding-router/references/decisions.md": 217.75,              # Includes the reason for an owner task.
    "coding-router/references/checkpoint.md": 269.775,            # 245.25
    "coding-router/references/pr-marker.md": 411.125,             # 373.75
    "verify/references/checks.md": 2578.675,
    "verify/references/ci.md": 1609.575,                          # 1,463.25
    "verify/references/proportion.md": 831.25,                    # Release scale guidance for unit test plans.
    "verify/references/accepting.md": 1147.575,
    "verify/references/judgments.md": 924.55,                     # 840.5
    "tidy/SKILL.md": 1717.65,                                     # 1,561.5
    "tidy/references/titles.md": 1642.85,                         # 1,493.5
    "tidy/references/handover.md": 959.25,                        # Includes the handover code and check guidance.
    "tidy/references/knowledge.md": 1163.8,                       # 1,058
    "tidy/references/context-pressure.md": 1745.7,                # 1,587
    "commit-messages/SKILL.md": 1290.575,
    "commit-messages/references/branches.md": 1489.4,
    "review/references/code.md": 2870,
    "review/references/routing-and-posting.md": 5318.775,
    "review/references/reviewers.md": 3230,
    "review/references/convergence.md": 1036.75,             # 942.5
    "review/references/merge-check.md": 5796.75,  # The auto-merge procedure points to the separate light-unit gate.
    "review/references/security.md": 1571.35,                     # 1,428.5
    "review/references/ui/review.md": 2979.9,
    "delegate/references/agents/claude-code.md": 1366.75,         # 1,242.5
    "delegate/references/agents/antigravity.md": 3663.275,        # 3,330.25
    "delegate/references/agents/zcode.md": 1191.025,              # 1,082.75
    "delegate/references/host-template.md": 4178.075,             # 3,798.25
    "delegate/references/dispatch.md": 1763.85,
    "delegate/references/parallel-dispatch.md": 2330.625,         # 2,118.75
    "delegate/references/heavy-jobs.md": 384.45,
    "delegate/references/handover-after-an-interrupted-run.md": 70.95,  # 64.5
    "delegate/references/route-judgment.md": 611.325,             # 555.75
    "delegate/references/coordinator-sessions.md": 1509.2,
    "plugin-packaging/SKILL.md": 2344.65,                         # 2,131.5
}

# The spec's isolated startup profile: an empty home as working folder and as the password database's home,
# a literal environment, `{}` on stdin, and an installed version fixture with no detached fetch.
CHILD = (
    "import importlib, os, pwd, runpy, sys\n"
    "home, scripts, script, output_store_path = sys.argv[1:5]\n"
    "pwd.getpwuid = lambda uid: pwd.struct_passwd(('demo', '', uid, os.getgid(), '', home, '/bin/sh'))\n"
    "sys.path.insert(0, scripts)\n"
    "sys.argv = [script, *sys.argv[5:]]\n"
    "if output_store_path:\n"
    "    importlib.import_module('output_store').__file__ = output_store_path\n"
    "if script.endswith('/update_check.py'):\n"
    "    module = importlib.import_module('update_check')\n"
    "    module.start_fetch = lambda: None\n"
    "    module.installed_version = lambda: '0.4.0'\n"
    "    sys.exit(module.main(sys.argv[1:]))\n"
    "runpy.run_path(script, run_name='__main__')\n"
)


def size(text):
    return len(text) / 4


def frontmatter(path):
    _, head, body = path.read_text(encoding="utf-8").split("---", 2)
    return head, body


def description(head):
    line = next(l for l in head.splitlines() if l.startswith("description: "))
    return line[len("description: "):].strip('"')


def skill_file(relative):
    path = SKILLS / relative
    return size(frontmatter(path)[1]) if path.name == "SKILL.md" else size(path.read_text(encoding="utf-8"))


def required(name, items):
    if not items:
        raise AssertionError(f"{name}: none found")
    return items


def checkout_free_base(candidates=None):
    """A temporary base with no .git entry in it or any parent, so session_start.py finds no checkout."""
    for base in candidates or (tempfile.gettempdir(), "/tmp"):
        path = Path(os.path.realpath(base))
        if not any(os.path.lexists(folder / ".git") for folder in (path, *path.parents)):
            return str(path)
    raise AssertionError("no temporary folder outside a checkout")


def hook_text(script, *args, event=None, saved_outputs=0, output_store_path=""):
    with tempfile.TemporaryDirectory(dir=checkout_free_base()) as home:
        if saved_outputs:
            store = Path(home) / ".finolabs/vibecode/state/output"
            digest = hashlib.sha256(event["session_id"].encode()).hexdigest()[:16]
            folder = store / ("0" * 16 + "-" + digest)
            store.mkdir(mode=0o700, parents=True)
            folder.mkdir(mode=0o700)
            for number in range(1, saved_outputs + 1):
                record = folder / f"{number}-git-log.txt"
                record.write_bytes(b"synthetic output\n" * 400)
                record.chmod(0o600)
        env = {"HOME": home, "PATH": "/usr/bin:/bin", "CLAUDE_PLUGIN_ROOT": str(ROOT)}
        done = subprocess.run([sys.executable, "-I", "-S", "-c", CHILD, home, str(SCRIPTS), str(SCRIPTS / script),
                               output_store_path, *args],
                              input=json.dumps(event or {}), capture_output=True, text=True,
                              env=env, cwd=home, timeout=30)
    if done.returncode != 0:
        raise AssertionError(f"{script} exited {done.returncode}")
    return done.stdout


def hook_stdout(script, *args, expect_output=False):
    text = hook_text(script, *args)
    if expect_output and not text.strip():
        raise AssertionError(f"{script} printed nothing")
    return size(text)


def constants(script):
    """Module-level string constants and every bytes literal of a hook, read without importing it."""
    tree = ast.parse((SCRIPTS / script).read_text(encoding="utf-8"))
    names = {node.targets[0].id: node.value.value for node in tree.body
             if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
             and isinstance(node.value, ast.Constant)}
    literals = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, bytes)]
    return names, literals


def deny_reason(raw):
    return json.loads(raw)["hookSpecificOutput"]["permissionDecisionReason"]


def measure_startup():
    skills = [frontmatter(p)[0] for p in sorted(SKILLS.glob("*/SKILL.md"))]
    eligible = required("eligible skill descriptions",
                        [head for head in skills if "\ndisable-model-invocation: true\n" not in head])
    agents = required("agent files", [frontmatter(p)[0] for p in sorted((ROOT / "agents").glob("*.md"))])
    rows = {row: hook_stdout(script, *args, expect_output=prints)
            for row, (script, args, prints) in STARTUP_HOOKS.items()}
    return {
        "model-invocable skill descriptions": sum(size(description(head)) for head in eligible),
        "native agent descriptions (Claude Code)": sum(size(description(head)) for head in agents),
        **rows,
        "rules/AGENTS.md (Antigravity)": size((ROOT / "rules/AGENTS.md").read_text(encoding="utf-8")),
    }


def manifest_startup_calls(folder):
    """(script, arguments) of every SessionStart handler a host manifest names."""
    manifest = json.loads((ROOT / folder / "plugin.json").read_text(encoding="utf-8"))
    if "hooks" not in manifest:
        return []
    hooks = json.loads((ROOT / manifest["hooks"]).read_text(encoding="utf-8"))["hooks"]
    calls = []
    for group in hooks.get("SessionStart", []):
        for hook in group["hooks"]:
            if "args" in hook:
                script, *args = hook["args"]
                calls.append((Path(script).name, tuple(args), group.get("matcher")))
                continue
            match = re.search(r'/scripts/([\w.]+\.py)"([^;]*)', hook["command"])
            if not match:
                raise AssertionError(f"{folder}: unreadable startup command")
            args = tuple(arg for arg in match[2].split() if ">" not in arg)
            calls.append((match[1], args, group.get("matcher")))
    return calls


def subtotals(rows):
    shared = rows["model-invocable skill descriptions"] + rows["session_start.py stdout"] + rows["update_check.py stdout"]
    return {
        "Claude Code session start": shared + rows["native agent descriptions (Claude Code)"]
        + rows["metrics_hook.py startup stdout (Claude Code)"] + rows["proof_nudge.py start stdout (Claude Code)"]
        + output_health_size(),
        "Codex session start": shared + rows["metrics_hook.py --host codex startup stdout"],
        "Antigravity session start": rows["model-invocable skill descriptions"] + rows["rules/AGENTS.md (Antigravity)"],
    }


def output_health_size():
    warning = constants("output_cut_hook.py")[0]["WARNING"]
    return size(warning.format(error="PermissionError"))


def measure_hooks():
    nudge, _ = constants("compact_nudge.py")
    dispatch, _ = constants("open_dispatch_nudge.py")
    merge, _ = constants("merge_notice_hook.py")
    away, _ = constants("away_gate_hook.py")
    heavy, _ = constants("heavy_gate_hook.py")
    auto, _ = constants("auto_gate_hook.py")
    host = auto["HOST_STEP"] + auto["OWNER_STEP"] + auto["START_HELP"]
    subagent = auto["SUBAGENT_STEP"] + auto["START_HELP"]
    return {
        "compact_nudge.py --host codex (Codex prompt)": size(nudge["MESSAGE"]),
        "open_dispatch_nudge.py fixed text": size(dispatch["LINE"].replace("{count}", "").replace("{ids}", "")),
        "metrics_hook.py router reminder": size(constants("metrics_hook.py")[0]["REMINDER"]),
        "merge_notice_hook.py": max(size(merge[k]) for k in ("LINE", "MANUAL_LINE", "OFF_LINE")),
        "auto_gate_hook.py": max(
            size(auto["START"]),
            size(auto["SKILL"] + auto["HOST_STEP"] + auto["START_HELP"] + auto["SKILL_ROUTE"]),
            size(auto["SUBAGENT_SKILL"] + subagent + auto["SKILL_ROUTE"]),
            size(auto["SPLIT_BRANCH_WRITE"]),
            size(auto["SPLIT_MOVING_WRITE"]),
            *(size(auto[key] + host) for key in ("WRITE", "PAUSE", "OBSERVED", "MARKDOWN_NOTICE")),
            *(size(auto[key] + subagent) for key in ("SUBAGENT_WRITE", "PAUSE", "OBSERVED", "MARKDOWN_NOTICE")),
        ),
        "away_gate_hook.py": size(deny_reason(away["MESSAGE"])),
        "heavy_gate_hook.py": size(deny_reason(heavy["MESSAGE"])),
        "compact_stop_hook.py": size(constants("compact_stop_hook.py")[0]["MESSAGE"]),
    }


class TokenBudgetTest(unittest.TestCase):
    def check(self, measured, ceilings):
        self.assertEqual(sorted(measured), sorted(ceilings))
        over = [f"{name}: measured {measured[name]:,} tokens, limit {limit:,}"
                for name, limit in ceilings.items() if measured[name] > limit]
        self.assertEqual(over, [], "token budget exceeded:\n" + "\n".join(over))

    def test_session_start_by_host_stays_within_its_ceilings(self):
        rows = measure_startup()
        self.check(rows, STARTUP_CEILINGS)
        self.check(subtotals(rows), SUBTOTAL_CEILINGS)
        self.assertLessEqual(rows["session_start.py stdout"] + output_health_size(),
                             STARTUP_CEILINGS["session_start.py stdout"])

    def test_compaction_with_five_saved_outputs_fits_the_stored_output_ceiling(self):
        event = {"source": "compact", "session_id": "00000000-0000-4000-8000-000000000001"}
        # Keep at least the rows that fit at 5627b4cd, within the same token ceilings.
        for directory_width, row_count, ceiling in ((40, 5, 1183.25), (80, 3, 1183.75)):
            output_store = Path("/fixture") / ("x" * directory_width) / "output_store.py"
            command_path = output_store.with_name("output.py")
            with self.subTest(command_path_length=len(str(command_path))):
                text = hook_text("session_start.py", "--output-cut-health", event=event, saved_outputs=5,
                                 output_store_path=str(output_store))
                self.assertLessEqual(size(text), ceiling)
                self.assertIn(f"{command_path} find --session {event['session_id']}", text)
                rows = next(line for line in text.splitlines() if line.startswith("Stored outputs:"))
                self.assertGreaterEqual(rows.count("git-log 6800 B"), row_count)

    def test_root_instructions_stay_under_their_ceiling(self):
        text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text), ROOT_INSTRUCTIONS_CEILING, "move long rule text to docs/rules/ and point to it")

    def test_startup_handlers_match_the_host_manifests(self):
        for folder, rows in HOST_STARTUP.items():
            expected = []
            for row, matcher in rows:
                script, args, _ = STARTUP_HOOKS[row]
                if folder == ".claude-plugin" and script == "session_start.py":
                    args = ("--output-cut-health",)
                expected.append((script, args, matcher))
            self.assertCountEqual(manifest_startup_calls(folder), expected, folder)

    def test_per_prompt_and_per_tool_hook_messages_stay_within_their_ceilings(self):
        self.check(measure_hooks(), HOOK_CEILINGS)

    def test_task_scenarios_stay_within_their_ceilings(self):
        scenarios = {**SCENARIOS, **REVIEW_SCENARIOS}
        required("task scenarios", scenarios)
        totals = {name: sum(skill_file(p) for p in required(name, paths)) for name, (_, paths) in scenarios.items()}
        for name, (_, paths) in scenarios.items():
            self.assertEqual(len(set(paths)), len(paths), f"{name}: a file is counted twice")
        self.check(totals, {name: limit for name, (limit, _) in scenarios.items()})

    def test_conditional_scenario_files_stay_within_their_ceilings(self):
        required("conditional ceilings", CONDITIONAL_CEILINGS)
        self.check({p: skill_file(p) for p in CONDITIONAL_CEILINGS}, CONDITIONAL_CEILINGS)

    def test_setup_upgrade_note_keeps_the_approval_model(self):
        upgrades = json.loads((SKILLS / "update/references/upgrades.json").read_text(encoding="utf-8"))
        note = next(entry["text"] for release in upgrades["versions"] for entry in release["items"]
                    if entry["id"] == "0.4.1/setup-three-commands")
        self.assertIn("One table, one yes.", note)
        self.assertIn("A prompt per grant. Preview Git", note)


class GuardTest(unittest.TestCase):
    def test_an_expected_hook_output_that_is_empty_fails(self):
        with self.assertRaisesRegex(AssertionError, "printed nothing"):
            hook_stdout("proof_nudge.py", "start", expect_output=True)

    def test_an_empty_required_collection_fails(self):
        with self.assertRaisesRegex(AssertionError, "agent files: none found"):
            required("agent files", [])

    def test_a_temporary_base_inside_a_checkout_is_refused(self):
        with self.assertRaisesRegex(AssertionError, "outside a checkout"):
            checkout_free_base([str(ROOT)])
        base = Path(checkout_free_base())
        self.assertFalse(any(os.path.lexists(folder / ".git") for folder in (base, *base.parents)))


if __name__ == "__main__":
    unittest.main()
