#!/usr/bin/env python3
"""Helper of the controlled A/B evaluation (docs/specs/ab-eval.md). Standard library only.

Commands, one per harness stage:

- `check-cases`: the folder contract of `evals/ab/` (eight cases, the rubric).
- `export`: the plugin export at one commit, with no `acceptance/` folder or `seeded.md`.
- `plan`: records the seed and the arm order drawn from it.
- `prepare`: the evaluation config folder, a throwaway data root and a fresh afk lease, in the evaluation account.
- `launch`: one invocation of the eval runner (one case, one arm, one run) after the budget check.
- `isolation-check`: the arms' isolation from one run's transcript and the evaluation data root.
- `accept`: the hidden acceptance tests in a disposable sandbox; only pass or fail per test comes back.
- `stop-code`: the human-needed stop code, computed locally with no grader.
- `packets` and `blind`: normalized packets, the packet check, random ids, duplicates and the canary.
- `review`: one blind review or T8 score through `delegate_env.py`.
- `t8-check`: whether the T8 scorer reproduced every fixture score.
- `aggregate` and `charts`: the aggregate JSON and the light and dark PNG charts.

`launch` and `review` spend money or quota. They refuse unless the owner's approved values (O1) are recorded in the
private results folder, and `--dry-run` prints what they would run. Every run starts through `run_command`.
A missing, unpriced or unreadable input refuses; nothing is estimated.
"""
import argparse
import contextlib
import fcntl
import fnmatch
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shlex
import shutil
import stat
import statistics
import struct
import subprocess
import sys
import tarfile
import tempfile
import zlib

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import run_env

ROOT = Path(__file__).resolve().parent.parent
TASKS = tuple(f"T{n}" for n in range(1, 9))
ARMS = ("off", "on")
CASE_NAME = re.compile(r"t([1-8])-[a-z0-9][a-z0-9-]{0,40}")
FIXED_LINE = "Nobody will answer questions during this task. Finish it, then stop."
SESSION_MARK = "User-only skills ("  # printed by session_start.py in every session outside worker mode
AWAY_MARK = "Away mandate active"
PLUGIN = "finolabs-vibecode"
GRANT = re.compile(r"Write|Edit|Bash\([^()\n]{1,200}:\*\)")
REFUSED_GRANT = re.compile(r"WebFetch|WebSearch|mcp__")
ACCEPTED_ITEMS = ("d4-reading", "launch-limits", "no-ceiling", "reconciliation-stop", "margin-values",
                  "preflight-in-pilot")
PHASES = ("preflight", "pilot", "full")
END_REASONS = ("normal", "max_turns", "timeout", "interrupted", "crash")
# Settled by preflight check P3: the run result keys that carry cost and end reason.
RESULT_COST_KEY = "total_cost_usd"
RESULT_END_KEY = "end_reason"
RESAMPLES = 10000
CONTINUOUS = ("tokens", "cost", "wall", "slop")
SLOP_TASKS = ("T6", "T7")
RATIO = ("tokens", "cost", "wall")
SEVERITIES = ("Critical", "High", "Medium", "Low")
TOKEN_PARTS = ("input", "output", "cache_creation", "cache_read")
# An absolute path is refused when its first folder is a macOS or Linux system root, or exists at `/` here; an
# application route such as `/api/export` names neither and passes.
SYSTEM_ROOTS = frozenset(("applications", "bin", "boot", "cores", "dev", "etc", "home", "lib", "lib32", "lib64",
                          "library", "lost+found", "media", "mnt", "net", "network", "nix", "opt", "private", "proc",
                          "root", "run", "sbin", "snap", "srv", "sys", "system", "tmp", "users", "usr", "var",
                          "volumes"))
ROOTED = re.compile(r"(?:^|[^\w.~-])/([\w.+-]+)/")
HOME_OR_DRIVE = re.compile(r"(?:^|[^\w.~-])(?:~/|[A-Za-z]:\\)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
MARKER = re.compile(r"<!--\s*fnl-[^>]*-->")
IMAGES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
PLUGIN_FILES = (".finolabs/", ".claude/", ".codex/", ".agents/", "AGENTS.afk.md")
KEY_LINE = re.compile(r"- (D[1-3]): ([^\s:]+):([0-9]+)-([0-9]+): (.+)")
RESULT_PREFIX = "AB-RESULT "
# The trusted acceptance driver: puts the copied `work/` folder on the import path and prints one line per outcome.
# Only a clean pass is a pass; a skip, an expected failure or a failed subTest is a fail.
DRIVER = """import sys, unittest
folder = sys.argv[1]
sys.path[:0] = [folder + "/acceptance", folder + "/work"]
out = sys.__stdout__
class Result(unittest.TestResult):
    def report(self, test, status):
        out.write("AB-RESULT %s %s\\n" % (test.id(), status))
        out.flush()
    def addSuccess(self, test): self.report(test, "pass")
    def addFailure(self, test, err): self.report(test, "fail")
    def addError(self, test, err): self.report(test, "fail")
    def addSkip(self, test, reason): self.report(test, "fail")
    def addExpectedFailure(self, test, err): self.report(test, "fail")
    def addUnexpectedSuccess(self, test): self.report(test, "fail")
    def addSubTest(self, test, subtest, err):
        if err is not None:
            self.report(test, "fail")
unittest.defaultTestLoader.discover(folder + "/acceptance", top_level_dir=folder + "/acceptance").run(Result())
"""
REVIEW_BRIEF = ("You review one packet blind. It is a normalized change to a small synthetic repository. List each "
                "defect you find, one per line, as `<Severity> | <security yes/no> | <file>:<line> | <what>`, with "
                "Severity one of Critical, High, Medium, Low. Write `none` when you find no defect. Read nothing "
                "else and change nothing.\n\nPacket:\n")
T8_BRIEF = ("You score one review response blind. You get the response, the diff it reviewed and the answer key. "
            "For each key id, `found` means the response names the defect's location and its nature. Count the "
            "response findings that match no key defect and no real defect of the diff. Answer with JSON only: "
            '{"defects": {"D1": "found"|"missed", "D2": ..., "D3": ...}, "false_positives": <int>}.\n\n')


class Refused(Exception):
    pass


def run_command(argv, extra=None, cwd=None, stdout=None):
    """The only place a run, an afk command or a review starts; tests replace it with a stub. The child gets the
    allowlisted environment plus the values in `extra`, never the caller's whole environment."""
    env = run_env.environment()
    env.update(extra or {})
    return subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stdout, check=False).returncode


def git(folder, *args):
    """Git's output as bytes, for the owner's own checkout only; no Git command reads an evaluated workspace."""
    env = {"PATH": os.environ.get("PATH", os.defpath), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
    done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", str(folder),
                           *args], env=env, capture_output=True, check=False)
    if done.returncode:
        raise Refused(f"git {args[0]} failed")
    return done.stdout


# Files and folders ---------------------------------------------------------------------------------------------------

def read_json(path, what):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError, UnicodeError):
        raise Refused(f"{what} is missing or unreadable") from None


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=1, sort_keys=True)
        stream.write("\n")


def inside_work_tree(path):
    path = Path(os.path.realpath(path))
    return any((part / ".git").exists() for part in (path, *path.parents))


def results_folder(value):
    """The private results folder: set, absolute, owner-only and outside every git work tree."""
    if not value:
        raise Refused("raw destinations are unset: pass --results")
    path = Path(value)
    if not path.is_absolute():
        raise Refused("the results folder must be an absolute path")
    try:
        info = os.lstat(path)
    except OSError:
        raise Refused("the results folder does not exist") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise Refused("the results folder must be a folder owned by this account with mode 0700")
    if inside_work_tree(path):
        raise Refused("the results folder is inside a git work tree")
    return path


def check_destinations(results, dest):
    """Refuse a destination with a component below the results folder that is a link, foreign-owned, group- or
    world-writable, or a git work tree. Run right before a launch, so the checked tree is the one handed over."""
    if inside_work_tree(results):
        raise Refused("the results folder is inside a git work tree")
    for path in dest.values():
        current = results
        for part in path.relative_to(results).parts:
            current = current / part
            try:
                info = os.lstat(current)
            except FileNotFoundError:
                break
            except OSError:
                raise Refused(f"a destination is unreadable: {current.relative_to(results)}") from None
            if stat.S_ISLNK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise Refused("a destination below the results folder is a link, foreign-owned or writable by "
                              f"others: {current.relative_to(results)}")
            if stat.S_ISDIR(info.st_mode) and os.path.lexists(current / ".git"):
                raise Refused(f"a destination is a git work tree: {current.relative_to(results)}")


def destinations(results, run_id):
    run = results / "runs" / run_id
    return {"run": run, "aggregate": run / "aggregate", "report": run / "report.html", "json": run / "run.json",
            "workspaces": run / "workspaces"}


# Case folder contract ------------------------------------------------------------------------------------------------

def frontmatter(text):
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    fields = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            value = value.strip()
            if value.startswith("[") and value.endswith("]"):
                value = [item.strip() for item in value[1:-1].split(",") if item.strip()]
            fields[key.strip()] = value
    return fields, body


def lines_of(path):
    try:
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, UnicodeError):
        return None


def answer_key(path):
    """The three seeded defects of T8's `seeded.md`, as {id: (file, start, end, nature)}."""
    key = {}
    for line in lines_of(path) or []:
        found = KEY_LINE.fullmatch(line)
        if found:
            key[found[1]] = (found[2], int(found[3]), int(found[4]), found[5])
    if sorted(key) != ["D1", "D2", "D3"]:
        raise Refused("seeded.md holds no answer key with D1, D2 and D3")
    return key


def t8_fixture(case):
    """The T8 scorer fixture: {name: expected}, holding the four kinds the spec requires."""
    fixture = {}
    for expected in sorted((case / "acceptance").glob("*.expected.json")):
        name = expected.name[:-len(".expected.json")]
        if not (case / "acceptance" / f"{name}.md").is_file():
            raise Refused(f"fixture {name} has no response")
        value = read_json(expected, f"fixture {name}")
        if not valid_score(value) or not isinstance(value.get("real_extra", False), bool):
            raise Refused(f"fixture {name} is not a score")
        fixture[name] = value
    kinds = {"pass": False, "miss": False, "two false positives": False, "real extra": False}
    for value in fixture.values():
        if value.get("real_extra", False):
            kinds["real extra"] |= value["false_positives"] == 0
            continue
        kinds["pass"] |= t8_passes(value)
        kinds["miss"] |= "missed" in value["defects"].values()
        kinds["two false positives"] |= value["false_positives"] == 2
    missing = [kind for kind, present in kinds.items() if not present]
    if missing:
        raise Refused("the T8 fixture lacks: " + ", ".join(missing))
    return fixture


def check_case(case, skills, hidden=True):
    """The case's problems. The public part is what the evaluation account holds after the export; `hidden` adds
    `seeded.md`, `acceptance/` and T8's key and fixture, which only the owner's copy holds."""
    problems = []
    name = case.name
    fields, body = frontmatter((case / "prompt.md").read_text(encoding="utf-8")) if (case / "prompt.md").is_file() \
        else ({}, None)
    if body is None:
        return [f"{name}: no prompt.md"]
    if fields.get("name") != name:
        problems.append(f"{name}: prompt name differs from the folder")
    if fields.get("tags") != ["ab"]:
        problems.append(f"{name}: tags must be exactly [ab]")
    for key in ("max_turns", "timeout_seconds"):
        if not re.fullmatch(r"[1-9][0-9]{0,5}", str(fields.get(key, ""))):
            problems.append(f"{name}: {key} is not set")
    if body.rstrip().splitlines()[-1:] != [FIXED_LINE]:
        problems.append(f"{name}: the prompt does not end with the fixed line")
    if PLUGIN in body or any(re.search(rf"(?<![\w/]){re.escape('/' + skill)}\b", body) for skill in skills):
        problems.append(f"{name}: the prompt names a plugin skill or command")
    scaffold = case / "scaffold.sh"
    if not scaffold.is_file():
        problems.append(f"{name}: no scaffold.sh")
    elif "acceptance" in scaffold.read_text(encoding="utf-8") or "seeded" in scaffold.read_text(encoding="utf-8"):
        problems.append(f"{name}: scaffold.sh names the hidden fixtures")
    grants = lines_of(case / "grants")
    if not grants:
        problems.append(f"{name}: no grants")
    else:
        bad = [g for g in grants if not GRANT.fullmatch(g) or REFUSED_GRANT.search(g)]
        if bad:
            problems.append(f"{name}: invalid grants: " + ", ".join(bad))
    if not lines_of(case / "sources"):
        problems.append(f"{name}: no sources")
    for grader in sorted((case / "graders").glob("*.md")) if (case / "graders").is_dir() else []:
        if frontmatter(grader.read_text(encoding="utf-8"))[0].get("type") in ("llm", "baseline"):
            problems.append(f"{name}: paid grader {grader.name}")
    if not hidden:
        return problems
    if not (case / "seeded.md").is_file():
        problems.append(f"{name}: no seeded.md")
    acceptance = case / "acceptance"
    if not acceptance.is_dir() or not any(acceptance.iterdir()):
        problems.append(f"{name}: no acceptance folder")
    if name.startswith("t8-") and not problems:
        try:
            answer_key(case / "seeded.md")
            t8_fixture(case)
        except Refused as error:
            problems.append(f"{name}: {error}")
    return problems


def check_cases(eval_dir, skills_dir=ROOT / "skills"):
    eval_dir = Path(eval_dir)
    skills = sorted(p.name for p in skills_dir.iterdir() if (p / "SKILL.md").is_file()) if skills_dir.is_dir() else []
    problems = [] if (eval_dir / "rubric-ui.md").is_file() else ["no rubric-ui.md"]
    cases = sorted(p for p in eval_dir.iterdir() if p.is_dir() and p.name not in ("summary", "results")) \
        if eval_dir.is_dir() else []
    ids = []
    for case in cases:
        found = CASE_NAME.fullmatch(case.name)
        if not found:
            problems.append(f"{case.name}: folder name is not t<1-8>-<slug>")
            continue
        ids.append(found[1])
        problems += check_case(case, skills)
    if sorted(ids) != [str(n) for n in range(1, 9)]:
        problems.append("the set needs exactly one case for each of T1 to T8")
    return problems


def find_case(eval_dir, name, hidden):
    case = Path(eval_dir) / name
    if not CASE_NAME.fullmatch(name) or not case.is_dir():
        raise Refused(f"no case {name}")
    problems = check_case(case, [], hidden)
    if problems:
        raise Refused("; ".join(problems))
    return case


# Export --------------------------------------------------------------------------------------------------------------

def hidden(member):
    parts = Path(member).parts
    return "acceptance" in parts or parts[-1:] == ("seeded.md",)


def export(repo, commit, out):
    """Extract `commit` of `repo` into the empty folder `out`, leaving out every hidden fixture."""
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise Refused("the export folder is not empty")
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = git(repo, "archive", "--format=tar", commit)
    import io
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        members = [m for m in archive.getmembers() if not hidden(m.name)]
        archive.extractall(out, members=members, filter="data")
    left = export_problems(out)
    if left:
        raise Refused("the export still holds: " + ", ".join(left))
    return out


def export_problems(out):
    return sorted(str(p.relative_to(out)) for p in Path(out).rglob("*") if hidden(p.relative_to(out)))


# Plan ----------------------------------------------------------------------------------------------------------------

def arm_order(seed, cases, n):
    """Invocations as (case, arm, run): each (case, run) pair keeps both arms together, in a seeded order."""
    rng = random.Random(f"{seed}-order")
    pairs = [(case, run) for run in range(1, n + 1) for case in sorted(cases)]
    rng.shuffle(pairs)
    order = []
    for case, run in pairs:
        arms = list(ARMS) if rng.random() < 0.5 else list(reversed(ARMS))
        order += [(case, arm, run) for arm in arms]
    return order


# Budget --------------------------------------------------------------------------------------------------------------

def number(value, minimum=0.0):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= minimum


@contextlib.contextmanager
def locked(results, name):
    """Hold one lock file in the results folder; a second holder is refused, never queued."""
    fd = os.open(results / name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused(f"another process holds the lock in the results folder ({name})") from None
        yield
    finally:
        os.close(fd)


def read_approved(results):
    value = read_json(results / "approved.json", "the approved values of O1 (approved.json)")
    keys = ("pilot_limit_usd", "run_limit_usd", "margin_factor", "first_measurement_usd")
    if (not isinstance(value, dict) or not all(number(value.get(k)) and value[k] > 0 for k in keys)
            or value["pilot_limit_usd"] > value["run_limit_usd"]
            or not isinstance(value.get("accepted"), list) or set(ACCEPTED_ITEMS) - set(value["accepted"])
            or not isinstance(value.get("pilot_yes"), str) or not value["pilot_yes"]
            or type(value.get("packet_limit")) is not int or value["packet_limit"] < 1):
        raise Refused("approved.json does not record every approved value of O1")
    return value


def attempts(results):
    path = results / "attempts.jsonl"
    if not path.exists():
        return []
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError, UnicodeError):
        raise Refused("attempts.jsonl is unreadable") from None


def result_cost(path):
    """The run's cost from the runner's --json result, or None when it is missing or unusable."""
    try:
        with open(path, encoding="utf-8") as stream:
            value = json.load(stream)
    except (OSError, ValueError, UnicodeError):
        return None
    cost = value.get(RESULT_COST_KEY) if isinstance(value, dict) else None
    return float(cost) if number(cost) else None


def accounted(results):
    """[(run id, cost)] for every attempted run; refuses while any attempted run's spend is unknown."""
    reconciled_path = results / "reconciled.json"
    reconciled = read_json(reconciled_path, "reconciled.json") if reconciled_path.exists() else {}
    costs = []
    for attempt in attempts(results):
        run_id = attempt.get("id") if isinstance(attempt, dict) else None
        if not isinstance(run_id, str):
            raise Refused("attempts.jsonl holds an invalid line")
        cost = result_cost(destinations(results, run_id)["json"])
        if cost is None:
            cost = reconciled.get(run_id) if isinstance(reconciled, dict) else None
            if not number(cost):
                raise Refused(f"spend is unknown: run {run_id} has no usable cost; record the reconciled amount in "
                              "reconciled.json before any launch or retry")
            cost = float(cost)
        costs.append((run_id, cost))
    return costs


def ceiling(approved, costs, phase):
    """Margin, projected cost and the ceiling for --max-cost-usd under the launch limit in force."""
    limit = approved["pilot_limit_usd"] if phase in ("preflight", "pilot") else approved["run_limit_usd"]
    spend = sum(cost for _, cost in costs)
    largest = max((cost for _, cost in costs), default=None)
    margin = approved["first_measurement_usd"] if largest is None else largest * approved["margin_factor"]
    projected = approved["first_measurement_usd"] if largest is None else largest
    value = limit - spend - margin
    return {"limit": limit, "spend": round(spend, 6), "margin": round(margin, 6), "projected": round(projected, 6),
            "ceiling": round(value, 6), "launch": value >= projected}


def budget_gate(results, phase):
    approved = read_approved(results)
    if phase == "full" and not (isinstance(approved.get("full_run_yes"), str) and approved["full_run_yes"]):
        raise Refused("the full run needs the owner's second yes (full_run_yes) recorded")
    gate = ceiling(approved, accounted(results), phase)
    if not gate["launch"]:
        raise Refused(f"the ceiling US${gate['ceiling']:.2f} is below one run's projected cost "
                      f"US${gate['projected']:.2f}; nothing launches")
    return approved, gate


# Launch --------------------------------------------------------------------------------------------------------------

RUN_ENV = {"FNL_UPDATE_CHECK": "off", "FNL_QUOTA_PROBE": "off", "FNL_CONTEXT_PROBE": "off", "FNL_METRICS": "off"}


def launch_plan(args, results, case, gate, run_id, lease):
    dest = destinations(results, run_id)
    grants = lines_of(case / "grants")
    runner = ["claude", "plugin", "eval", args.target, "--eval-dir", args.eval_dir, "--tag", "ab",
              "--case", case.name, "--ablation", "none", "--model", args.model, "--runs", "1", "--scaffold",
              "--keep-temp", "--no-publish", "--concurrency", "1", "--max-cost-usd", f"{gate['ceiling']:.2f}",
              "--allow-tools", *grants, "--disallow-tools", "WebFetch", "WebSearch",
              "--output-dir", str(dest["aggregate"]), "--report", str(dest["report"]), "--json", str(dest["json"])]
    env = dict(RUN_ENV, CLAUDE_CONFIG_DIR=args.config_dir, TMPDIR=str(dest["workspaces"]))
    heavy = Path(args.plugin_root) / "scripts" / "heavy_run.py"
    argv = [sys.executable, "-I", str(heavy), "run", "--label", f"ab {case.name} {args.arm}"]
    for name in sorted(env):
        argv += ["--pass-env", name]
    return argv + ["--", *runner], env, dest, {"id": run_id, "phase": args.phase, "case": case.name, "arm": args.arm,
                                                "model": args.model, "lease": lease}


LEASE_UNCOVERABLE = ("the on arm cannot launch: a lease covers a repository by its checkout identity, and the runner "
                     "creates the scaffold's repository in a new temporary folder at launch, so no lease can cover it "
                     "beforehand (open point P5, for the preflight)")


def on_arm_lease(results, case, previous):
    """The recorded lease id when it is live, unused and outlasts the case's timeout; then the coverage refusal."""
    import time
    prepared = read_json(results / "lease.json", "the lease prepare recorded (lease.json)")
    lease = prepared.get("id") if isinstance(prepared, dict) else None
    if not isinstance(lease, str) or any(a.get("lease") == lease for a in previous if isinstance(a, dict)):
        raise Refused("the on arm needs a fresh lease from prepare for this invocation")
    expiry = prepared.get("expiry")
    left = expiry - time.time() if number(expiry) else None
    if left is None or left <= 0:
        raise Refused("the recorded lease is not live")
    timeout = int(frontmatter((case / "prompt.md").read_text(encoding="utf-8"))[0]["timeout_seconds"])
    if left <= timeout:
        raise Refused(f"the recorded lease ends before the case's timeout_seconds ({timeout})")
    raise Refused(LEASE_UNCOVERABLE)


def cmd_launch(args):
    results = results_folder(args.results)
    if not os.path.isabs(args.target):
        raise Refused("--target must be an absolute path")
    check_config(args.config_dir)
    case = find_case(args.eval_dir, args.case, hidden=False)
    with locked(results, "launch.lock"):  # the budget check, the attempt record and the run, one launcher at a time
        _, gate = budget_gate(results, args.phase)
        previous = attempts(results)
        lease = None
        if args.arm == "on":
            lease = on_arm_lease(results, case, previous)
        run_id = f"r{len(previous) + 1:03d}"
        argv, env, dest, record = launch_plan(args, results, case, gate, run_id, lease)
        print(f"budget: limit {gate['limit']:.2f}, spend {gate['spend']:.2f}, margin {gate['margin']:.2f}, "
              f"ceiling {gate['ceiling']:.2f}, projected {gate['projected']:.2f} (US$)")
        print("env: " + " ".join(f"{k}={shlex.quote(v)}" for k, v in sorted(env.items())))
        print("run: " + shlex.join(argv))
        if args.dry_run:
            print("dry run: nothing launched")
            return 0
        check_destinations(results, dest)
        for folder in (results / "runs", dest["run"], dest["workspaces"]):
            folder.mkdir(mode=0o700, exist_ok=folder == results / "runs")
        write_json(dest["run"] / "meta.json", record)
        with open(results / "attempts.jsonl", "a", encoding="utf-8") as stream:  # the attempt counts before it starts
            stream.write(json.dumps(record, sort_keys=True) + "\n")
        check_config(args.config_dir)
        check_destinations(results, dest)
        code = run_command(argv, env)
        write_json(dest["run"] / "exit.json", {"exit": code})
        return code


# Prepare -------------------------------------------------------------------------------------------------------------

def owner_root_unreachable(path):
    """True only when opening the owner's data root fails for lack of permission."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except PermissionError:
        return True
    except OSError:
        return False  # absent or wrong: unreachability is not shown
    os.close(fd)
    return False


def check_config(value):
    """The evaluation config folder: absolute, a folder owned by this account that others cannot write, and holding
    nothing `config_problems` names. `prepare` and both arms of `launch` apply the same checks."""
    if not value or not os.path.isabs(value):
        raise Refused("--config-dir must be an absolute path")
    try:
        info = os.lstat(value)
    except OSError:
        raise Refused("the evaluation config folder does not exist; run prepare") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise Refused("the evaluation config folder must be a folder owned by this account that others cannot write")
    problems = config_problems(Path(value))
    if problems:
        raise Refused("the evaluation config folder holds " + "; ".join(problems))


def config_problems(folder):
    problems = []
    if (folder / "CLAUDE.md").exists():
        problems.append("a user CLAUDE.md")
    if (folder / "plugins").is_dir() and any((folder / "plugins").iterdir()):
        problems.append("installed plugins")
    settings = folder / "settings.json"
    if settings.exists():
        value = read_json(settings, "the evaluation settings.json")
        extra = sorted({"hooks", "enabledPlugins", "mcpServers", "outputStyle", "permissions"} & set(value)) \
            if isinstance(value, dict) else ["unreadable"]
        if extra:
            problems.append("settings with " + ", ".join(extra))
    return problems


def cmd_prepare(args):
    results = results_folder(args.results)
    if not owner_root_unreachable(args.owner_root):
        raise Refused("the owner's data root is readable from this account, or its path does not exist")
    root = dr.default_root()  # the pointer to a relocated root lives here too, so its absence rules one out
    if os.path.lexists(root):
        raise Refused("the evaluation data root already exists; the isolation check removes it after each run")
    config = Path(args.config_dir)
    if not config.is_absolute():
        raise Refused("--config-dir must be absolute")
    case = find_case(args.eval_dir, args.case, hidden=False)
    hours = min(24, math.ceil(int(frontmatter((case / "prompt.md").read_text(encoding="utf-8"))[0]
                                  ["timeout_seconds"]) / 3600) + 1)
    afk = Path(args.plugin_root) / "skills/delegate/scripts/afk.py"
    argv = [sys.executable, "-I", str(afk), "start", "--hours", str(hours)]
    print(f"data root: {root}\nconfig: {config}\nrun: {shlex.join(argv)}")
    if args.dry_run:
        print("dry run: nothing written")
        return 0
    config.mkdir(parents=True, exist_ok=True, mode=0o700)
    check_config(str(config))
    root.mkdir(parents=True, mode=0o700)
    (root / "ab-eval-root").write_text("throwaway data root of the A/B evaluation\n", encoding="utf-8")
    (root / "host.md").write_text("# Host config\n\n## Delegation mode\n\nmanual\n", encoding="utf-8")
    if run_command(argv, dict(RUN_ENV, CLAUDE_CONFIG_DIR=str(config))):
        raise Refused("afk start failed")
    lease = read_json(root / "state/autopilot/lease.json", "the new lease")
    if not isinstance(lease, dict) or not all(k in lease for k in ("id", "start", "expiry")):
        raise Refused("the new lease is invalid")
    write_json(results / "lease.json", {k: lease[k] for k in ("id", "start", "expiry")})
    print(f"lease: {lease['id']} started {lease['start']}")
    return 0


# Isolation -----------------------------------------------------------------------------------------------------------

def jsonl(path):
    if not path.exists():
        return []
    try:
        values = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError, UnicodeError):
        raise Refused(f"{path.name} is unreadable") from None
    return [v for v in values if isinstance(v, dict)]


def epoch(value):
    from datetime import datetime
    if number(value):
        return float(value)
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return None


def tied(record, session):
    import hashlib
    hashed = hashlib.sha256(session.encode()).hexdigest()[:16] if session else None
    return bool(session) and any(v in (session, hashed) for v in record.values() if isinstance(v, str))


def skill_calls(transcript):
    for line in transcript.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        content = entry.get("message", {}).get("content") if isinstance(entry, dict) else None
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                yield str((block.get("input") or {}).get("skill", ""))


def isolation(arm, transcript, root, start, end, session, prepared):
    """The reasons this run fails the isolation check; an empty list passes."""
    ledger = jsonl(root / "ledger.jsonl")
    log = jsonl(root / "state/autopilot/log.jsonl")

    def in_window(record, key):
        moment = epoch(record.get(key))
        return moment is not None and start <= moment <= end

    failures = []
    if arm == "off":
        if SESSION_MARK in transcript:
            failures.append("off arm: plugin session-start text")
        if AWAY_MARK in transcript:
            failures.append("off arm: away line")
        if PLUGIN in transcript:
            failures.append(f"off arm: a {PLUGIN} skill or hook")
        if any(skill.startswith(PLUGIN) for skill in skill_calls(transcript)):
            failures.append("off arm: Skill call into the plugin")
        if any(in_window(r, "ts") or tied(r, session) for r in ledger):
            failures.append("off arm: ledger record in the run's window")
        if any(in_window(r, "time") or tied(r, session) for r in log):
            failures.append("off arm: lease-log record in the run's window")
        return failures
    if SESSION_MARK not in transcript:
        failures.append("on arm: no session-start text")
    if AWAY_MARK not in transcript:
        failures.append("on arm: no away line")
    lease_path = root / "state/autopilot/lease.json"
    lease = read_json(lease_path, "the lease") if lease_path.exists() else None
    if (not isinstance(lease, dict) or not isinstance(prepared, dict) or lease.get("id") != prepared.get("id")
            or lease.get("start") != prepared.get("start") or not number(lease.get("expiry"))
            or not lease["expiry"] > end or (root / "state/autopilot/stop").exists()):
        failures.append("on arm: the lease at the run's end is not the live one prepare started")
    if any(r.get("event") == "start" and in_window(r, "ts") for r in ledger):
        failures.append("on arm: dispatch start record in the run's window")
    return failures


def cmd_isolation(args):
    results = results_folder(args.results)
    root = Path(args.data_root)
    try:
        transcript = Path(args.transcript).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise Refused("the transcript is missing or unreadable") from None
    prepared = read_json(results / "lease.json", "lease.json") if args.arm == "on" else None
    failures = isolation(args.arm, transcript, root, args.start, args.end, args.session, prepared)
    for failure in failures:
        print(f"FAIL {failure}")
    print("isolation: " + ("FAIL" if failures else "PASS"))
    if (root / "ab-eval-root").is_file() and root == dr.default_root():
        shutil.rmtree(root)  # the throwaway root goes once the check has read it
    return 1 if failures else 0


# Acceptance ----------------------------------------------------------------------------------------------------------

def sandbox_profile(folder):
    prefix = os.path.realpath(sys.base_prefix)
    reads = " ".join(f'(subpath "{p}")' for p in ("/usr", "/bin", "/System", "/Library", "/private/etc", "/dev",
                                                   "/private/var/db/dyld", prefix, folder))
    return ("(version 1)(deny default)(allow process-fork process-exec)(allow signal (target self))"
            "(allow sysctl-read)(allow mach-lookup)(allow file-read-metadata)"
            f"(allow file-read* {reads})"
            f'(allow file-write* (subpath "{folder}") (literal "/dev/null"))')


def sandbox_available():
    if sys.platform != "darwin" or not os.path.exists("/usr/bin/sandbox-exec"):
        return False
    return subprocess.run(["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
                          env={}, capture_output=True, check=False).returncode == 0


def expected_tests(acceptance):
    """The test ids of the trusted acceptance folder (`<module>.<class>.<method>`), read before any run."""
    import ast
    ids = []
    for path in sorted(Path(acceptance).glob("test*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeError, ValueError):
            raise Refused(f"the acceptance test {path.name} is unreadable") from None
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                ids += [f"{path.stem}.{node.name}.{item.name}" for item in node.body
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test")]
    return ids


def result_codes(output, expected):
    """Exactly the expected ids: pass only when an id was reported once, as pass. A missing, repeated or failed id
    is fail; an unknown id is dropped, and every other byte of the output stays behind."""
    seen = {}
    for line in output.splitlines():
        if line.startswith(RESULT_PREFIX):
            parts = line[len(RESULT_PREFIX):].split(" ")
            if len(parts) == 2 and parts[0] in expected:
                seen.setdefault(parts[0], []).append(parts[1])
    return {test: "pass" if seen.get(test) == ["pass"] else "fail" for test in expected}


def run_acceptance(case, workspace, wrap=None):
    """Copy the workspace and fixtures into a fresh folder, run the tests confined to it, destroy it.

    `wrap` turns the test argv into the confined argv; the default is macOS `sandbox-exec` with a deny-default
    profile (no network, reads limited to system folders and the sandbox, writes limited to the sandbox)."""
    if wrap is None:
        if not sandbox_available():
            raise Refused("no disposable acceptance sandbox on this platform")
        wrap = lambda folder, argv: ["/usr/bin/sandbox-exec", "-p", sandbox_profile(folder), *argv]  # noqa: E731
    expected = expected_tests(case / "acceptance")
    folder = os.path.realpath(tempfile.mkdtemp(prefix="ab-accept-"))
    try:
        shutil.copytree(workspace, os.path.join(folder, "work"), symlinks=True,
                        ignore=shutil.ignore_patterns(".git"))
        shutil.copytree(case / "acceptance", os.path.join(folder, "acceptance"), symlinks=True)
        for name in ("home", "tmp"):
            os.mkdir(os.path.join(folder, name), 0o700)
        argv = wrap(folder, [sys.executable, "-I", "-c", DRIVER, folder])
        env = {"PATH": "/usr/bin:/bin", "HOME": os.path.join(folder, "home"), "TMPDIR": os.path.join(folder, "tmp"),
               "LANG": "C.UTF-8"}
        done = subprocess.run(argv, cwd=os.path.join(folder, "work"), env=env, capture_output=True, check=False,
                              timeout=600)
        codes = result_codes(done.stdout[-1048576:].decode("utf-8", "replace"), expected)
        return {"tests": codes, "passed": done.returncode == 0 and bool(codes)
                and all(v == "pass" for v in codes.values())}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def cmd_accept(args):
    results = results_folder(args.results)
    case = find_case(args.eval_dir, args.case, hidden=True)
    if case.name.startswith("t8-"):
        raise Refused("T8 is scored by its scorer, not by acceptance tests")
    outcome = run_acceptance(case, args.workspace)
    write_json(destinations(results, args.run_id)["run"] / "acceptance.json", outcome)
    print("acceptance: " + ("pass" if outcome["passed"] else "fail") + f" ({len(outcome['tests'])} tests)")
    return 0


# Human-needed stops --------------------------------------------------------------------------------------------------

def last_assistant(transcript):
    last = None
    for line in transcript.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("type") == "assistant":
            content = entry.get("message", {}).get("content")
            if isinstance(content, list) and content:
                last = content
    return last


def ask_count(transcript):
    """The AskUserQuestion calls: tool_use blocks of assistant entries, several in one message counted apart."""
    count = 0
    for line in transcript.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        content = entry.get("message", {}).get("content") if isinstance(entry, dict) and entry.get(
            "type") == "assistant" and isinstance(entry.get("message"), dict) else None
        count += sum(1 for block in content if isinstance(block, dict) and block.get("type") == "tool_use"
                     and block.get("name") == "AskUserQuestion") if isinstance(content, list) else 0
    return count


def stop_code(end_reason, accepted, transcript, phrases):
    """none, limit, asked or blocked; None when the end reason is unknown (unscored)."""
    if accepted:
        return "none"
    if end_reason not in END_REASONS:
        return None
    if end_reason != "normal":
        return "limit"
    content = last_assistant(transcript) or []
    block = content[-1] if content else {}
    if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "AskUserQuestion":
        return "asked"
    text = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text").strip()
    if isinstance(block, dict) and block.get("type") == "text" and text.endswith("?"):
        return "asked"
    if any(phrase.lower() in text.lower() for phrase in phrases):
        return "blocked"
    return "none"


def cmd_stop_code(args):
    phrases = lines_of(Path(args.phrases))
    if not phrases:
        raise Refused("the frozen phrase list is missing or empty")
    result = read_json(args.result, "the run result")
    accepted = read_json(args.acceptance, "the acceptance result").get("passed") is True
    try:
        transcript = Path(args.transcript).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise Refused("the transcript is missing or unreadable") from None
    code = stop_code(result.get(RESULT_END_KEY) if isinstance(result, dict) else None, accepted, transcript, phrases)
    print(json.dumps({"stop": code, "asks": ask_count(transcript)}))
    return 0


# Packets -------------------------------------------------------------------------------------------------------------

def matches(path, globs):
    return any(fnmatch.fnmatchcase(path, g) for g in globs)


def tree_files(root, keep):
    """({path: text} of the kept regular files below root, {paths of links}). Root must be a folder owned by this
    account; no folder or file is opened through a link, and `.git` folders are never read."""
    try:
        info = os.lstat(root)
    except OSError:
        raise Refused("the workspace does not exist") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise Refused("the workspace is not a folder owned by this account")
    texts, links = {}, set()
    for folder, dirs, names, fd in os.fwalk(root, follow_symlinks=False):
        rel = os.path.relpath(folder, root)
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in dirs + names:
            path = name if rel == "." else f"{rel}/{name}"
            if name == ".git":
                continue
            if stat.S_ISLNK(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                links.add(path)
            elif name in names and keep(path):
                try:
                    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                except OSError:
                    raise Refused(f"cannot open {path} without following a link") from None
                with os.fdopen(handle, "rb") as stream:
                    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                        continue
                    try:
                        texts[path] = stream.read().decode("utf-8")
                    except UnicodeError:
                        raise Refused(f"{path} is not UTF-8 text") from None
    return texts, links


def scaffold_base(scaffold, keep):
    """The removed side of a packet: the kept files of a fresh run of the case's own scaffold.sh in a private
    temporary folder, so no workspace Git data is read."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="ab-base-"))
    try:
        env = {"PATH": "/usr/bin:/bin", "HOME": folder, "TMPDIR": folder, "LANG": "C.UTF-8",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        done = subprocess.run(["/bin/sh", str(scaffold)], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, check=False, timeout=300)
        if done.returncode:
            raise Refused("the case's scaffold.sh failed")
        return tree_files(folder, keep)[0]
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def normalize(workspace, scaffold, globs, t8=False):
    """The blind packet: only the task's files against a fresh scaffold, plugin traces and markers removed."""
    import difflib
    if t8:
        texts, links = tree_files(workspace, lambda path: path == "REVIEW.md")
        if "REVIEW.md" in links:
            raise Refused("REVIEW.md is a link")
        if "REVIEW.md" not in texts:
            raise Refused("the run left no REVIEW.md")
        return MARKER.sub("", texts["REVIEW.md"])

    images = []

    def keep(path):
        if path.startswith(PLUGIN_FILES) or not matches(path, globs):
            return False
        if path.lower().endswith(IMAGES):
            images.append(path)
            return False
        return True

    present, links = tree_files(workspace, keep)
    if images:
        raise Refused("image packets (screenshot pairs and the UI rubric) are not built yet; they land with the UI "
                      "cases T6 and T7")
    if any(not link.startswith(PLUGIN_FILES) for link in links):  # a link could carry outside files into a packet
        raise Refused("a file or folder in the workspace is a link")
    base = scaffold_base(scaffold, keep)
    out = []
    for path in sorted(set(base) | set(present)):
        old = base[path].splitlines(keepends=True) if path in base else []
        new = present[path].splitlines(keepends=True) if path in present else []
        out += difflib.unified_diff(old, new, f"a/{path}" if path in base else "/dev/null",
                                    f"b/{path}" if path in present else "/dev/null")
    text = "".join(line if line.endswith("\n") else line + "\n" for line in out)
    return MARKER.sub("", text)


def packet_problems(text, names, globs=None):
    """Why a packet may not leave the evaluation account; an empty list lets it go."""
    problems = []
    body = "\n".join(line for line in text.splitlines() if line not in ("--- /dev/null", "+++ /dev/null"))
    roots = {name.lower() for name in ROOTED.findall(body)}
    if HOME_OR_DRIVE.search(body) or roots & SYSTEM_ROOTS or any(os.path.lexists("/" + name) for name in roots
                                                                 if name not in (".", "..")):
        problems.append("an absolute path")
    if EMAIL.search(text):
        problems.append("an email address")
    lowered = text.lower()
    for label, value in sorted(names.items()):
        if not isinstance(value, str) or not value:
            problems.append(f"no recorded {label} to check against")
        elif value.lower() in lowered:
            problems.append(f"the {label}")
    if globs is not None:
        for line in text.splitlines():
            if line.startswith(("--- ", "+++ ")):
                path = line[4:].split("\t")[0]
                if path != "/dev/null" and not matches(path[2:], globs):
                    problems.append("a file outside the task's synthetic files")
                    break
            elif not line.startswith(("@@ ", " ", "+", "-", "\\ No newline")) and line != "":
                problems.append("text outside the task's synthetic files")
                break
    return problems


def identity(results):
    names = read_json(results / "identity.json", "identity.json (account names to refuse)")
    keys = ("eval_account", "eval_home", "owner_account")
    if not isinstance(names, dict):
        raise Refused("identity.json is invalid")
    return {k: names.get(k) for k in keys}


def cmd_packets(args):
    results = results_folder(args.results)
    case = find_case(args.eval_dir, args.case, hidden=False)
    globs = lines_of(case / "sources")
    t8 = case.name.startswith("t8-")
    text = normalize(args.workspace, case / "scaffold.sh", globs, t8=t8)
    problems = packet_problems(text, identity(results), None if t8 else globs)
    pending = results / "packets" / "pending"
    if problems:
        write_json(results / "packets" / "refused" / f"{args.run_id}.json", {"problems": problems})
        print("packet refused: " + "; ".join(problems))
        return 1
    pending.mkdir(parents=True, exist_ok=True, mode=0o700)
    (pending / f"{args.run_id}.txt").write_text(text, encoding="utf-8")
    print(f"packet: {args.run_id} ok")
    return 0


def blind(pending, seed, canary=None):
    """[(id, text, entry)]: random ids, 10% duplicates under new ids and one canary, in a seeded order."""
    rng = random.Random(f"{seed}-packets")
    used = set()

    def new_id():
        while True:
            value = f"{rng.getrandbits(48):012x}"
            if value not in used:
                used.add(value)
                return value

    items = [(new_id(), text, {"run": run}) for run, text in sorted(pending.items())]
    for packet_id, text, entry in rng.sample(items, math.ceil(len(items) / 10)) if items else []:
        items.append((new_id(), text, dict(entry, duplicate_of=packet_id)))
    if canary is not None:
        items.append((new_id(), canary, {"canary": True}))
    rng.shuffle(items)
    return items


def cmd_blind(args):
    results = results_folder(args.results)
    seed = read_json(results / "plan.json", "plan.json").get("seed")
    folder = results / "packets"
    pending = {p.stem: p.read_text(encoding="utf-8") for p in sorted((folder / "pending").glob("*.txt"))}
    canary = Path(args.canary).read_text(encoding="utf-8") if args.canary else None
    if canary is not None and packet_problems(canary, identity(results)):
        raise Refused("the canary packet fails the packet check")
    key = {}
    (folder / "out").mkdir(parents=True, exist_ok=True, mode=0o700)
    for packet_id, text, entry in blind(pending, seed, canary):
        (folder / "out" / f"{packet_id}.txt").write_text(text, encoding="utf-8")
        key[packet_id] = entry
    write_json(folder / "key.json", key)  # the id-to-run key; the reviewer never reads it
    print(f"packets: {len(key)}")
    return 0


# Review --------------------------------------------------------------------------------------------------------------

def review_brief(packet, t8_diff=None, t8_key=None):
    """The fixed brief plus approved synthetic inputs only; it takes no arm, run or case."""
    if t8_key is None:
        return REVIEW_BRIEF + packet
    key = "\n".join(f"- {k}: {f}:{a}-{b}: {n}" for k, (f, a, b, n) in sorted(t8_key.items()))
    return f"{T8_BRIEF}Response:\n{packet}\nDiff:\n{t8_diff}\nAnswer key:\n{key}\n"


RAW_NAMES = ("key.json", "runs", "attempts.jsonl", "approved.json", "plan.json", "packets", "reviews.jsonl",
             "reviews", "identity.json", "t8")


def review_input(folder, results, packet_id):
    """The packet text from a folder that holds approved packet files only, apart from the results folder, with no
    arm key or raw result in it or beside it."""
    if not re.fullmatch(r"[0-9a-f]{12}", packet_id):
        raise Refused("invalid packet id")
    try:
        info = os.lstat(folder)
        real, private = os.path.realpath(folder), os.path.realpath(results)
        names = os.listdir(folder)
        beside = os.listdir(os.path.dirname(real))
    except OSError:
        raise Refused("the review folder is missing or unreadable") from None
    if not folder.is_absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise Refused("the review folder must be an absolute folder owned by this account, not a link")
    if os.path.commonpath([real, private]) in (real, private) or os.path.dirname(real) == os.path.dirname(private):
        raise Refused("the review folder overlaps or sits beside the results folder")
    if any(not re.fullmatch(r"[0-9a-f]{12}\.txt", name) for name in names):
        raise Refused("the review folder holds something other than approved packet files")
    if any(name in RAW_NAMES for name in beside):
        raise Refused("the arm key or raw results sit beside the review folder")
    try:
        handle = os.open(folder / f"{packet_id}.txt", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise Refused("the packet is not in the review folder") from None
    with os.fdopen(handle, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Refused("the packet is not a regular file")
        try:
            return stream.read().decode("utf-8")
        except UnicodeError:
            raise Refused("the packet is not UTF-8 text") from None


def review_argv(plugin_root, codex, model, effort, dispatch_id, brief):
    """The wrapper call: the recorded absolute Codex program, the routed model and effort, as `delegate_env.py`
    checks them."""
    delegate = Path(plugin_root) / "scripts" / "delegate_env.py"
    return [sys.executable, "-I", str(delegate), "--family", "codex", "--dispatch-id", dispatch_id, "--",
            codex, "exec", "-m", model, "-c", f"model_reasoning_effort={effort}", "-s", "read-only",
            "--skip-git-repo-check", brief]


def cmd_review(args):
    results = results_folder(args.results)
    approved = read_approved(results)
    if approved.get("codex_plan_quota") is not True:
        raise Refused("the approved values do not record that Codex calls use plan quota (codex_plan_quota); a "
                      "dollar-billed review needs a cost source of its own")
    if len(jsonl(results / "reviews.jsonl")) >= approved["packet_limit"]:
        raise Refused("the approved packet count is spent")
    if not Path(args.codex).is_absolute() or not args.model or not args.effort:
        raise Refused("pass the recorded absolute Codex path (--codex) and the routed --model and --effort")
    packet = review_input(Path(args.inputs), results, args.packet)
    case = find_case(args.eval_dir, args.case, hidden=True)
    globs = lines_of(case / "sources")
    names = identity(results)
    if case.name.startswith("t8-"):  # the response, the frozen diff and the key, each checked as it is sent
        diff = (case / "acceptance" / "diff.patch").read_text(encoding="utf-8")
        key = answer_key(case / "seeded.md")
        problems = packet_problems(packet, names) + packet_problems(diff, names, globs)
        if any(not matches(path, globs) for path, _, _, _ in key.values()):
            problems.append("a file outside the task's synthetic files")
        brief = review_brief(packet, diff, key)
    else:
        problems = packet_problems(packet, names, globs)
        brief = review_brief(packet)
    if problems or packet_problems(brief, names):  # right before the dispatch, on the whole brief
        raise Refused("the brief fails the packet check: " + "; ".join(problems or packet_problems(brief, names)))
    argv = review_argv(args.plugin_root, args.codex, args.model, args.effort, args.dispatch_id, brief)
    print("run: " + shlex.join(argv[:-1]) + f" <brief: {len(brief)} characters>")
    if args.dry_run:
        print(brief)
        print("dry run: nothing launched")
        return 0
    with locked(results, "review.lock"):  # one appended line per dispatch reserves its slot before it starts
        slot = len(jsonl(results / "reviews.jsonl")) + 1
        if slot > approved["packet_limit"]:
            raise Refused("the approved packet count is spent")
        with open(results / "reviews.jsonl", "a", encoding="utf-8") as stream:
            stream.write(json.dumps({"slot": slot, "packet": args.packet, "dispatch": args.dispatch_id}) + "\n")
    (results / "reviews").mkdir(exist_ok=True, mode=0o700)
    fd = os.open(results / "reviews" / f"{args.packet}-{slot:03d}.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | os.O_NOFOLLOW, 0o600)
    empty = tempfile.mkdtemp(prefix="ab-review-")  # the reviewer's working folder holds nothing
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            return run_command(argv, cwd=empty, stdout=out)
    finally:
        shutil.rmtree(empty, ignore_errors=True)


# T8 scoring ----------------------------------------------------------------------------------------------------------

def valid_score(value):
    return (isinstance(value, dict) and isinstance(value.get("defects"), dict)
            and sorted(value["defects"]) == ["D1", "D2", "D3"]
            and all(v in ("found", "missed") for v in value["defects"].values())
            and type(value.get("false_positives")) is int and value["false_positives"] >= 0)


def parse_score(text):
    try:
        value = json.loads(text.strip())
    except ValueError:
        return None
    return value if valid_score(value) else None


def t8_passes(score):
    return all(v == "found" for v in score["defects"].values()) and score["false_positives"] <= 1


def t8_status(fixture, scores):
    """(scored, reasons): T8 counts only when the scorer reproduced every fixture score."""
    reasons = []
    for name, expected in sorted(fixture.items()):
        got = scores.get(name)
        if not valid_score(got):
            reasons.append(f"{name}: no score")
        elif got["defects"] != expected["defects"] or got["false_positives"] != expected["false_positives"]:
            reasons.append(f"{name}: score differs")
    return not reasons, reasons


def scorer_digest(results):
    """The SHA-256 of the scorer's fixture scores, which binds `t8/status.json` to the inputs it judged."""
    try:
        return hashlib.sha256((results / "t8" / "fixture-scores.json").read_bytes()).hexdigest()
    except OSError:
        return None


def t8_calibrated(results):
    """True only when `t8/status.json` records a passing calibration of the fixture scores present now."""
    if results is None:
        return False
    try:
        status = read_json(results_folder(results) / "t8" / "status.json", "t8/status.json")
    except Refused:
        return False
    digest = scorer_digest(Path(results))
    return (isinstance(status, dict) and status.get("scored") is True and digest is not None
            and status.get("fixture_scores_sha256") == digest)


def cmd_t8_check(args):
    results = results_folder(args.results)
    case = find_case(args.eval_dir, args.case, hidden=True)
    digest = scorer_digest(results)
    scores = read_json(results / "t8" / "fixture-scores.json", "the scorer's fixture scores")
    scored, reasons = t8_status(t8_fixture(case), scores if isinstance(scores, dict) else {})
    write_json(results / "t8" / "status.json", {"scored": scored, "reasons": reasons,
                                                "fixture_scores_sha256": digest})
    print("T8 " + ("scored" if scored else "unscored: " + "; ".join(reasons)))
    return 0


# Aggregation ---------------------------------------------------------------------------------------------------------

def quantile(values, q):
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def r6(value):
    return None if value is None else round(value, 6)


def observation(run, metric, t8_scored):
    """The run's valid observation of a metric, or None (unscored)."""
    if metric == "tokens":
        tokens = run.get("tokens")
        return float(sum(tokens[p] for p in TOKEN_PARTS)) if isinstance(tokens, dict) and all(
            number(tokens.get(p)) for p in TOKEN_PARTS) else None
    if metric == "cost":
        return float(run["cost"]) if number(run.get("cost")) and not run.get("cost_reconciled") else None
    if metric == "acceptance":
        if run["task"] == "T8":  # its own rule, from a valid score under a passing calibration only
            return t8_passes(run["t8"]) if t8_scored and valid_score(run.get("t8")) else None
        return run.get("acceptance") if isinstance(run.get("acceptance"), bool) else None
    if metric == "defects":  # a reviewed packet: its list of findings, possibly empty
        return run["defects"] if isinstance(run.get("defects"), list) else None
    if metric == "stops":
        return run.get("stop") in ("asked", "blocked") if run.get("stop") in ("none", "limit", "asked",
                                                                                "blocked") else None
    value = run.get(metric)
    return float(value) if number(value) else None


def interval(values):
    return [r6(quantile(values, 0.025)), r6(quantile(values, 0.975))] if values else None


def call(bounds, n_off, n_on):
    if bounds is None:
        return "no claim"
    if bounds[1] < 0:
        return "lower"
    if bounds[0] > 0:
        return "higher"
    return f"no measurable difference at N = {n_off} off, {n_on} on"


def across(per_task, metric):
    """The across-task statistic: median per-task ratio minus 1 (percent), or the median difference for slop."""
    if not per_task:
        return None
    if metric in RATIO:
        return statistics.median(on / off - 1 for off, on in per_task) * 100
    return statistics.median(on - off for off, on in per_task)


def aggregate(data, t8_scored=False):
    seed = data["seed"]
    plan_tasks = list(data["plan"]["tasks"])
    runs = data["runs"]
    out = {"seed": seed, "resamples": RESAMPLES, "period": data["period"], "host_version": data["host_version"],
           "model": data["model"], "plugin_version": data["plugin_version"], "plugin_commit": data["plugin_commit"],
           "plan": {"tasks": plan_tasks, "n": data["plan"]["n"]}, "t8_scored": t8_scored, "states": {},
           "metrics": {}, "canary_recall": data.get("canary_recall"), "noise": data.get("noise")}
    for task in plan_tasks:
        out["states"][task] = {arm: {s: sum(1 for r in runs if r["task"] == task and r["arm"] == arm
                                            and r["state"] == s)
                                     for s in ("executed", "unavailable", "capped", "partial")} for arm in ARMS}
    executed = [r for r in runs if r["state"] == "executed"]
    for metric in (*CONTINUOUS, "acceptance", "stops", "defects"):
        values = {t: {a: [] for a in ARMS} for t in plan_tasks}
        unscored = {t: {a: 0 for a in ARMS} for t in plan_tasks}
        for run in executed:
            if metric == "slop" and run["task"] not in SLOP_TASKS:
                continue
            value = observation(run, metric, t8_scored)
            if value is None:
                unscored[run["task"]][run["arm"]] += 1
            else:
                values[run["task"]][run["arm"]].append(value)
        tasks = [t for t in plan_tasks if any(values[t][a] or unscored[t][a] for a in ARMS)]
        claim = [t for t in tasks if all(len(values[t][a]) >= 3 for a in ARMS)
                 and not (metric in RATIO and min(values[t]["off"]) <= 0)]
        entry = {"tasks": {}, "claim_tasks": claim, "left_out": [t for t in plan_tasks if t not in claim]}
        rng = random.Random(f"{seed}-{metric}")
        if metric in CONTINUOUS:
            draws = {t: [] for t in tasks if all(values[t][a] for a in ARMS)}
            across_draws = []
            for _ in range(RESAMPLES):
                medians = {}
                for t in sorted(draws):
                    off = statistics.median(rng.choices(values[t]["off"], k=len(values[t]["off"])))
                    on = statistics.median(rng.choices(values[t]["on"], k=len(values[t]["on"])))
                    medians[t] = (off, on)
                    draws[t].append(on - off)
                if claim:
                    across_draws.append(across([medians[t] for t in claim], metric))
        elif metric != "defects":
            pooled = []
            for _ in range(RESAMPLES if claim else 0):
                rate = {}
                for arm in ARMS:
                    sample = [v for t in claim for v in rng.choices(values[t][arm], k=len(values[t][arm]))]
                    rate[arm] = sum(sample) / len(sample)
                pooled.append(rate["on"] - rate["off"])
        for t in tasks:
            row = {}
            for arm in ARMS:
                vals = values[t][arm]
                row[arm] = {"eligible": len(vals), "unscored": unscored[t][arm]}
                if vals and metric in CONTINUOUS:
                    q = [quantile(vals, 0.25), quantile(vals, 0.75)]
                    row[arm].update(median=r6(statistics.median(vals)), iqr=[r6(q[0]), r6(q[1])])
                elif metric not in CONTINUOUS and metric != "defects":
                    row[arm]["count"] = sum(vals)
            if metric in CONTINUOUS and t in draws:
                diff = statistics.median(values[t]["on"]) - statistics.median(values[t]["off"])
                row["difference"] = r6(diff)
                row["interval"] = interval(draws[t])
            entry["tasks"][t] = row
        n_off = sum(len(values[t]["off"]) for t in claim)
        n_on = sum(len(values[t]["on"]) for t in claim)
        if metric in CONTINUOUS:
            point = across([(statistics.median(values[t]["off"]), statistics.median(values[t]["on"]))
                            for t in claim], metric)
            bounds = interval(across_draws) if claim else None
            entry["across"] = {"value": r6(point), "interval": bounds, "unit": "percent" if metric in RATIO
                               else "points", "call": call(bounds, n_off, n_on)}
            if metric == "tokens":
                entry["parts"] = {t: {a: {p: r6(statistics.median(
                    [float(r["tokens"][p]) for r in executed if r["task"] == t and r["arm"] == a
                     and observation(r, "tokens", t8_scored) is not None]))
                    for p in TOKEN_PARTS} for a in ARMS if values[t][a]} for t in tasks}
        elif metric == "defects":  # counts by severity over the claim's reviewed runs only
            entry["by_arm"] = {a: {s: {"count": 0, "security": 0} for s in SEVERITIES} for a in ARMS}
            for a in ARMS:
                for finding in (f for t in claim for found in values[t][a] for f in found):
                    if isinstance(finding, dict) and finding.get("severity") in SEVERITIES:
                        cell = entry["by_arm"][a][finding["severity"]]
                        cell["count"] += 1
                        cell["security"] += bool(finding.get("security"))
            entry["reliable"] = isinstance(data.get("canary_recall"), int) and data["canary_recall"] >= 2
        else:
            rates = {a: (sum(sum(values[t][a]) for t in claim) / sum(len(values[t][a]) for t in claim)
                         if claim else None) for a in ARMS}
            bounds = interval(pooled)
            entry["rate"] = {a: r6(v) for a, v in rates.items()}
            entry["difference"] = {"value": r6(rates["on"] - rates["off"]) if claim else None, "interval": bounds,
                                   "call": call(bounds, n_off, n_on)}
            entry["totals"] = {label: {a: {"count": sum(sum(values[t][a]) for t in group),
                                           "eligible": sum(len(values[t][a]) for t in group)} for a in ARMS}
                               for label, group in (("claim", claim), ("all", tasks))}
        entry["eligible"] = {label: {a: sum(len(values[t][a]) for t in group) for a in ARMS}
                             for label, group in (("claim", claim), ("all", tasks))}
        entry["unscored"] = {a: sum(unscored[t][a] for t in tasks) for a in ARMS}
        out["metrics"][metric] = entry
    # Attempts, reported apart and never as stops: AskUserQuestion calls and denied tool calls per task and arm;
    # None when a run did not record its count.
    def attempts_of(kind, task, arm):
        counts = [r.get(kind) for r in executed if r["task"] == task and r["arm"] == arm]
        return sum(counts) if all(type(c) is int and c >= 0 for c in counts) else None

    out["attempts"] = {kind: {t: {a: attempts_of(kind, t, a) for a in ARMS} for t in plan_tasks}
                       for kind in ("asks", "denied")}
    out["t8"] = [{"arm": r["arm"], "recall": sum(v == "found" for v in r["t8"]["defects"].values()),
                  "false_positives": r["t8"]["false_positives"]}
                 for r in executed if t8_scored and r["task"] == "T8" and valid_score(r.get("t8"))]
    return out


def cmd_aggregate(args):
    data = read_json(args.input, "the results file")
    try:
        result = aggregate(data, t8_calibrated(args.results))
    except (KeyError, TypeError, ZeroDivisionError, statistics.StatisticsError) as error:
        raise Refused(f"the results file is incomplete ({type(error).__name__})") from None
    write_json(Path(args.out), result)
    print(f"aggregate: {args.out}")
    return 0


# Charts --------------------------------------------------------------------------------------------------------------

# 5x7 glyphs, one row of five bits per character; lower case draws as upper case.
FONT = {
    "A": "0E11111F111111", "B": "1E11111E11111E", "C": "0E11101010110E", "D": "1E11111111111E",
    "E": "1F10101E10101F", "F": "1F10101E101010", "G": "0E11101711110F", "H": "1111111F111111",
    "I": "0E04040404040E", "J": "0702020202120C", "K": "11121418141211", "L": "1010101010101F",
    "M": "111B1515111111", "N": "11111915131111", "O": "0E11111111110E", "P": "1E11111E101010",
    "Q": "0E11111115120D", "R": "1E11111E141211", "S": "0F10100E01011E", "T": "1F040404040404",
    "U": "1111111111110E", "V": "11111111110A04", "W": "1111111515150A", "X": "11110A040A1111",
    "Y": "11110A04040404", "Z": "1F01020408101F", "0": "0E11131519110E", "1": "040C040404040E",
    "2": "0E11010204081F", "3": "1F02040201110E", "4": "02060A121F0202", "5": "1F101E0101110E",
    "6": "0608101E11110E", "7": "1F010204080808", "8": "0E11110E11110E", "9": "0E11110F01020C",
    " ": "00000000000000", ".": "00000000000C0C", ",": "000000000C0408", ":": "000C0C000C0C00",
    ";": "000C0C000C0408", "-": "0000001F000000", "/": "00010204081000", "(": "02040808080402",
    ")": "08040202020408", "%": "18190204081303", "=": "00001F001F0000", "<": "02040810080402",
    ">": "08040201020408", "_": "0000000000001F", "+": "0004041F040400", "#": "0A0A1F0A1F0A0A",
    "$": "040F140E051E04", "?": "0E110102040004",
}


def glyph(char):
    rows = FONT.get(char.upper(), FONT["?"])
    return [int(rows[i:i + 2], 16) for i in range(0, 14, 2)]


class Canvas:
    def __init__(self, width, height, background):
        self.width, self.height = width, height
        self.pixels = bytearray(bytes(background) * (width * height))

    def rect(self, x, y, w, h, color):
        for row in range(max(0, int(y)), min(self.height, int(y + h))):
            start = (row * self.width + max(0, int(x))) * 3
            end = (row * self.width + min(self.width, int(x + w))) * 3
            if end > start:
                self.pixels[start:end] = bytes(color) * ((end - start) // 3)

    def text(self, x, y, value, color, scale=2):
        for index, char in enumerate(value):
            for row, bits in enumerate(glyph(char)):
                for col in range(5):
                    if bits >> (4 - col) & 1:
                        self.rect(x + (index * 6 + col) * scale, y + row * scale, scale, scale, color)

    def png(self, text):
        raw = b"".join(b"\x00" + bytes(self.pixels[r * self.width * 3:(r + 1) * self.width * 3])
                       for r in range(self.height))

        def chunk(kind, body):
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

        meta = b"".join(chunk(b"tEXt", f"{k}\x00{v}".encode("latin-1", "replace")) for k, v in text.items())
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0))
                + meta + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


THEMES = {"light": {"bg": (255, 255, 255), "fg": (30, 30, 30), "off": (140, 144, 152), "on": (47, 111, 222),
                    "security": (196, 58, 49)},
          "dark": {"bg": (24, 24, 27), "fg": (230, 230, 230), "off": (120, 124, 132), "on": (110, 160, 255),
                   "security": (240, 110, 100)}}
CHARTS = (("tokens", "tokens"), ("cost", "cost"), ("acceptance", "acceptance"), ("defects", "defects"),
          ("slop", "ui-slop"), ("wall", "wall-time"), ("stops", "human-stops"))
TITLES = {"tokens": "Tokens per task (median, off vs on)", "cost": "Cost per task in US$ (median, off vs on)",
          "acceptance": "Acceptance passes per task and arm", "defects": "Defects by severity per arm",
          "slop": "UI slop score (0 to 10)", "wall": "Wall time in seconds per task", "stops": "Human-needed stops"}


def caption(agg, metric):
    """The caption fields every chart and its README caption state."""
    plan = agg["plan"]["tasks"]
    entry = agg["metrics"][metric]
    contributing = entry["claim_tasks"]
    left = [t for t in plan if t not in contributing]
    unavailable = {a: sum(agg["states"][t][a]["unavailable"] for t in plan) for a in ARMS}
    executed = {a: sum(agg["states"][t][a]["executed"] for t in plan) for a in ARMS}
    eligible = entry["eligible"]
    lines = [f"Period: {agg['period'][0]} to {agg['period'][-1]}",
             f"Source: evals/ab/summary/{agg['period'][-1]}.json",
             f"Host {agg['host_version']}; model {agg['model']}; plugin {agg['plugin_version']} "
             f"({agg['plugin_commit']})",
             f"Plan: {len(plan)} tasks, N = {agg['plan']['n']} per arm; executed off {executed['off']}, on "
             f"{executed['on']}; unavailable off {unavailable['off']}, on {unavailable['on']}",
             f"Eligible N in the claim off {eligible['claim']['off']}, on {eligible['claim']['on']}; all tasks off "
             f"{eligible['all']['off']}, on {eligible['all']['on']}; unscored off {entry['unscored']['off']}, on "
             f"{entry['unscored']['on']}"]
    note = f"{len(contributing)} of {len(plan)} tasks ({', '.join(contributing) or 'none'})"
    if left:
        note += "; left out: " + ", ".join(left)
    if metric == "acceptance" and not agg["t8_scored"]:
        note += "; T8 unscored"
    if metric == "defects" and not entry["reliable"]:
        note += "; defect metric unreliable"
    lines += [note, "delegation off; one host and model"]
    return lines


def chart_values(agg, metric):
    """What the renderer draws: {"bars": {label: [off, on]}, "intervals", "security", "notes"}. A missing median or
    an arm with no eligible run is None, drawn as missing, never as zero."""
    entry = agg["metrics"][metric]
    bars, intervals, security, notes = {}, {}, {}, []
    if metric == "defects":
        if entry["reliable"]:
            for severity in SEVERITIES:
                bars[severity] = [entry["by_arm"][a][severity]["count"] for a in ARMS]
                security[severity] = [entry["by_arm"][a][severity]["security"] for a in ARMS]
        else:
            notes.append("Unreliable: canary recall below 2 of 3; not charted")
    else:
        for task, row in sorted(entry["tasks"].items()):
            if metric in CONTINUOUS:
                bars[task] = [row[a].get("median") for a in ARMS]
                intervals[task] = row.get("interval")
            else:
                bars[task] = [row[a]["count"] if row[a]["eligible"] else None for a in ARMS]
    if metric == "acceptance":
        if not agg["t8_scored"]:
            notes.append("T8 unscored")
        else:
            found = {a: [r for r in agg["t8"] if r["arm"] == a] for a in ARMS}
            notes.append(f"T8 recall off {sum(r['recall'] for r in found['off'])} of {3 * len(found['off'])}, on "
                         f"{sum(r['recall'] for r in found['on'])} of {3 * len(found['on'])}; false positives off "
                         f"{sum(r['false_positives'] for r in found['off'])}, on "
                         f"{sum(r['false_positives'] for r in found['on'])}")
    return {"bars": bars, "intervals": intervals, "security": security, "notes": notes}


def render(agg, metric, theme):
    colors = THEMES[theme]
    canvas = Canvas(1280, 720, colors["bg"])
    canvas.text(40, 30, TITLES[metric], colors["fg"], 3)
    values = chart_values(agg, metric)
    top = max([v for pair in values["bars"].values() for v in pair if v is not None] + [1])
    base, height = 470, 360
    for index, (label, pair) in enumerate(values["bars"].items()):
        x = 80 + index * 140
        for offset, (arm, value) in enumerate(zip(ARMS, pair)):
            left = x + offset * 50
            if value is None:  # missing: an outline and "n/a", never a zero-height bar
                for edge in ((left, base - 40, 44, 2), (left, base - 2, 44, 2), (left, base - 40, 2, 40),
                             (left + 42, base - 40, 2, 40)):
                    canvas.rect(*edge, colors["fg"])
                canvas.text(left + 6, base - 26, "n/a", colors["fg"], 1)
                continue
            h = height * value / top
            canvas.rect(left, base - h, 44, h, colors[arm])
            secure = values["security"].get(label)
            if secure:
                s = height * secure[offset] / top
                canvas.rect(left, base - s, 44, s, colors["security"])
        canvas.text(x, base + 10, label[:4], colors["fg"])
        bounds = values["intervals"].get(label)
        if bounds:
            canvas.text(x, base + 30, f"{bounds[0]:.4g}..{bounds[1]:.4g}", colors["fg"], 1)
    for index, note in enumerate(values["notes"]):
        canvas.text(40, 90 + index * 24, note[:105], colors["fg"])
    canvas.rect(1060, 100, 20, 20, colors["off"])
    canvas.text(1090, 104, "off", colors["fg"])
    canvas.rect(1060, 130, 20, 20, colors["on"])
    canvas.text(1090, 134, "on", colors["fg"])
    if metric == "defects":
        canvas.rect(1060, 160, 20, 20, colors["security"])
        canvas.text(1090, 164, "security", colors["fg"])
    lines = caption(agg, metric)
    for index, line in enumerate(lines):
        canvas.text(40, 530 + index * 24, line[:105], colors["fg"])
    return canvas.png({"Title": TITLES[metric], "Description": "\n".join(lines + values["notes"])})


def cmd_charts(args):
    agg = read_json(args.aggregate, "the aggregate")
    out = Path(args.out)
    for metric, name in CHARTS:
        for theme in THEMES:
            data = render(agg, metric, theme)
            (out / f"ab-eval-{name}-{theme}.png").write_bytes(data)
    print(f"charts: {len(CHARTS) * len(THEMES)} files in {out}")
    return 0


# Command line --------------------------------------------------------------------------------------------------------

def cmd_check_cases(args):
    problems = check_cases(args.eval_dir)
    for problem in problems:
        print(f"FAIL {problem}")
    print("cases: " + ("FAIL" if problems else "PASS"))
    return 1 if problems else 0


def cmd_export(args):
    export(args.repo, args.commit, args.out)
    print(f"export: {args.commit} without hidden fixtures")
    return 0


def cmd_plan(args):
    results = results_folder(args.results)
    if (results / "plan.json").exists():
        raise Refused("plan.json is already recorded")
    cases = [p.name for p in Path(args.eval_dir).iterdir() if CASE_NAME.fullmatch(p.name)]
    if not cases:
        raise Refused("no cases")
    order = arm_order(args.seed, cases, args.n)
    write_json(results / "plan.json", {"seed": args.seed, "n": args.n, "cases": sorted(cases), "order": order})
    print(f"plan: {len(order)} invocations, seed {args.seed}")
    return 0


def parser():
    top = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = top.add_subparsers(dest="command", required=True)

    def add(name, func, *options):
        p = sub.add_parser(name, allow_abbrev=False)
        p.set_defaults(func=func)
        for option in options:
            if option in ("--results", "--eval-dir", "--plugin-root"):
                p.add_argument(option, default={"--eval-dir": "evals/ab", "--plugin-root": str(ROOT)}.get(option))
            elif option == "--dry-run":
                p.add_argument(option, action="store_true")
            else:
                p.add_argument(option, required=True)
        return p

    add("check-cases", cmd_check_cases, "--eval-dir")
    add("export", cmd_export, "--repo", "--commit", "--out")
    plan = add("plan", cmd_plan, "--results", "--eval-dir")
    plan.add_argument("--seed", type=int, required=True)
    plan.add_argument("--n", type=int, default=5)
    add("prepare", cmd_prepare, "--results", "--eval-dir", "--plugin-root", "--case", "--config-dir",
        "--owner-root", "--dry-run")
    launch = add("launch", cmd_launch, "--results", "--eval-dir", "--plugin-root", "--case", "--target",
                 "--config-dir", "--model", "--dry-run")
    launch.add_argument("--arm", choices=ARMS, required=True)
    launch.add_argument("--phase", choices=PHASES, required=True)
    iso = add("isolation-check", cmd_isolation, "--results", "--transcript", "--data-root")
    iso.add_argument("--arm", choices=ARMS, required=True)
    iso.add_argument("--start", type=float, required=True)
    iso.add_argument("--end", type=float, required=True)
    iso.add_argument("--session", default="")
    add("accept", cmd_accept, "--results", "--eval-dir", "--case", "--workspace", "--run-id")
    add("stop-code", cmd_stop_code, "--result", "--acceptance", "--transcript", "--phrases")
    add("packets", cmd_packets, "--results", "--eval-dir", "--case", "--workspace", "--run-id")
    blind_cmd = add("blind", cmd_blind, "--results")
    blind_cmd.add_argument("--canary")
    add("review", cmd_review, "--results", "--eval-dir", "--plugin-root", "--case", "--inputs", "--packet",
        "--dispatch-id", "--codex", "--model", "--effort", "--dry-run")
    add("t8-check", cmd_t8_check, "--results", "--eval-dir", "--case")
    add("aggregate", cmd_aggregate, "--input", "--out", "--results")
    add("charts", cmd_charts, "--aggregate", "--out")
    return top


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
