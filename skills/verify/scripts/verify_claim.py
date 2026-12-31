#!/usr/bin/env python3
"""Verify an authorized JSON brief against a checkout; never accept work itself.

Brief: {"scope": ["relative/file"], "tests": [["executable", "arg"]],
"criteria": [{"id": "C1", "question": "English statement"}]}.
For document comparisons replace question with documents: two objects containing
path and question; compare their independently judged answers in code.
A heavy_run.py pass record covers exact argv or batch modules at the same clean head and checkout.
A dispatch test receipt also covers a brief when every test is exactly
`python3 -m unittest <module>...` and its latest run passed in full at the same clean head and checkout, at its top
level with no extra environment name (docs/specs/worker-mode.md); otherwise the tests run as listed.
In the shared sandbox, list at most two unittest modules per command.
"""
import argparse
from contextlib import contextmanager
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root
from heavy_gate_hook import UNREADABLE_UNITTEST_GROUP, unittest_targets
import judge
import record
from report_output import LIMIT as REPORT_LIMIT, bounded_lines
import run_env

LIMIT = 65536
HEAVY = Path(__file__).resolve().parent / "heavy_run.py"  # the heavy-job lock checks.py also launches through
GRACE = 10  # seconds of reading after the wrapper exits, and of margin past its own deadline handling
HEAVY_GRACE = 20  # heavy_run.py's own wait after its deadline: TERM to KILL, then KILL to giving up
TOTAL = 540  # seconds for all tests with their waits, so the whole command fits a host's 10-minute command limit
WAITED = ("verify_claim: %s; no pass was written. Next: run the same command again, without --again (tests that passed at "
          "this head are reused); after the third WAIT in a row, commit, report the receipt as pending and leave the check "
          "to the coordinator.")
NOT_RUN = {"75": "heavy-job lock wait cap", "76": "the command already passed", "77": "a pause is active"}  # heavy_run.py's reserved exits


REFUSAL_ERRORS = (OSError, ValueError, TypeError, subprocess.SubprocessError)
FULL_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class Refused(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        options = ("--brief", "--base", "--head", "--ledger-id", "--host-answers")
        for option in options:
            if message == f"argument {option}: expected one argument":
                raise Refused(f"missing value for {option}")
        raise Refused("invalid options")


@contextmanager
def refusal_stage(message):
    try:
        yield
    except Refused:
        raise
    except REFUSAL_ERRORS as error:
        error.verify_refusal = message
        raise


def read_json(path, limit, stage, name):
    """The JSON of one named input file; a refusal gives a fixed reason and never the path or the content."""
    try:
        return json.loads(judge.read_text(path, limit))
    except FileNotFoundError:
        reason = "is missing"
    except OSError:
        reason = "cannot be read"
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        reason = "is not JSON"
    except ValueError:
        reason = f"is over {limit} bytes"
    raise Refused(f"{stage}: the {name} file {reason}")


def uncommitted(status):
    """Counts and the next step for a `git status --porcelain` text that is not empty; no file name."""
    lines = status.splitlines()
    untracked = sum(line.startswith("?? ") for line in lines)
    return (f"tracked files modified: {len(lines) - untracked}, untracked files: {untracked}; commit them, or write "
            "generated files to a git-ignored folder")


def relative(value):
    return (isinstance(value, str) and bool(value) and not Path(value).is_absolute()
            and ".." not in Path(value).parts and not value.startswith("-") and "\x00" not in value)


def full_suite(argv):
    """Recognize direct and Python module runners; require explicit test selectors."""
    runner, args = Path(argv[0]).name, argv[1:]
    if re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?t?", runner):
        for index, arg in enumerate(args):
            if arg == "-m":
                runner, args = (args[index + 1], args[index + 2:]) if index + 1 < len(args) else ("", [])
                break
            module_flag = re.fullmatch(r"-[IBEOqsuUvVbPdiR]*m(.*)", arg)
            if module_flag:
                module = module_flag[1]
                runner, args = ((module, args[index + 1:]) if module else
                                ((args[index + 1], args[index + 2:]) if index + 1 < len(args) else ("", [])))
                break
            if arg in ("-c", "--"):
                return False  # custom commands remain the coordinator's coverage responsibility
    if runner not in ("pytest", "py.test", "unittest") and not runner.startswith("unittest."):
        return False
    if runner.startswith("unittest.") or "discover" in args:
        return True
    targets, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in ("-k", "-m", "--maxfail", "--tb", "--durations", "-p"):
            skip = True
        elif not arg.startswith("-"):
            targets.append(arg)
    return not targets or any(not re.search(r"(?:^|[/.])test_[A-Za-z0-9_]", arg) for arg in targets)


def names_wrapper(argv):
    """True when any argument names a heavy_run.py: a brief lists the bare test command, and the verifier adds the
    heavy-job lock itself; it never strips or rebuilds a wrapper launch, whose program and options it cannot vouch for."""
    return any(Path(arg).name == "heavy_run.py" for arg in argv)


def bad_brief(reason):
    return Refused("invalid brief: " + reason)


def brief_list(brief, name, limit=None):
    if not isinstance(brief[name], list):
        raise bad_brief(name + " is not a list")
    if limit is not None and len(brief[name]) > limit:
        raise bad_brief(f"{name} has over {limit} items")
    return enumerate(brief[name], 1)


def check_question(question, where):
    if not isinstance(question, str) or not question.strip():
        raise bad_brief(where + " has no question text")
    if len(question.encode("utf-8", "replace")) > judge.SITE_SCHEMAS["verification"]["question"]:
        raise bad_brief(where + " has a question over its limit")
    try:
        judge.payload(question, "")
    except ValueError:
        raise bad_brief(where + " has a question with a machine path or a secret-like value") from None


def load_brief(path, checkout="."):
    brief = read_json(path, LIMIT, "invalid brief", "brief")
    if not isinstance(brief, dict):
        raise bad_brief("the brief is not a JSON object")
    missing = [name for name in ("scope", "tests", "criteria") if name not in brief]
    if missing:
        raise bad_brief("missing field: " + ", ".join(missing))
    if len(brief) > 3:
        raise bad_brief("the brief has a field other than scope, tests and criteria")
    for number, item in brief_list(brief, "scope"):
        if not relative(item):
            raise bad_brief(f"scope item {number} is not a relative path")
    for number, argv in brief_list(brief, "tests", 100):
        if (not isinstance(argv, list) or not argv or
                not all(isinstance(a, str) and a and "\x00" not in a for a in argv)):
            raise bad_brief(f"tests item {number} is not a list of nonempty strings")
        if Path(argv[0]).name in ("sh", "bash", "zsh", "fish", "cmd", "powershell") or full_suite(argv):
            raise bad_brief(f"tests item {number} is a shell or a full suite")
        if "FNL_SHARED_SANDBOX_RUN" in os.environ and len(unittest_targets(argv) or []) > 2:
            raise Refused(UNREADABLE_UNITTEST_GROUP)
    for name in ("scope", "tests"):
        if not brief[name]:
            raise bad_brief(name + " is empty")
    seen = set()
    for number, criterion in brief_list(brief, "criteria", 50):
        where = f"criteria item {number}"
        if (not isinstance(criterion, dict) or not isinstance(criterion.get("id"), str)
                or not re.fullmatch(r"C[0-9]{1,4}", criterion["id"])):
            raise bad_brief(where + " has no id of the form C1")
        if criterion["id"] in seen:
            raise bad_brief(where + " repeats an id")
        seen.add(criterion["id"])
        if set(criterion) == {"id", "question"}:
            check_question(criterion["question"], where)
        elif set(criterion) == {"id", "documents"}:
            docs = criterion["documents"]
            if not isinstance(docs, list) or len(docs) != 2:
                raise bad_brief(where + " does not list two documents")
            for doc in docs:
                if not isinstance(doc, dict) or set(doc) != {"path", "question"} or not relative(doc["path"]):
                    raise bad_brief(where + " has a document without a relative path and a question")
                check_question(doc["question"], where)
        else:
            raise bad_brief(where + " needs an id and either question or documents")
    return brief


def signal_group(pid, number):
    try:
        os.killpg(pid, number)
    except ProcessLookupError:
        pass


HOLDER = re.compile(r"^(no test ran: .*) \(holder: .*, ([0-9]+) s running, ((?:this|another|an unknown) repository)\)$", re.M)


def wait_cause(output):
    """What heavy_run.py waited for when it gave up, from its own `no test ran:` line, as fixed words, with how long the
    lock's holder has run and whose it is."""
    found = re.search(r"^no test ran: (load|memory|free memory|the wait cap)?", output, re.M)
    cause = "waiting for " + {"load": "load", "memory": "memory", "free memory": "memory",
                              "the wait cap": "load, memory or the heavy-job lock"}.get(found and found[1], "the heavy-job lock")
    holder = HOLDER.search(output)
    if holder:
        seconds = int(holder[2])
        ran = f"{seconds} s" if seconds < 120 else f"{seconds // 60} min"
        cause += f"; the job that holds the heavy-job lock has run {ran} and belongs to {holder[3]}"
    return cause


def without_holder(output):
    """The wrapper's output without the holder's label and repository name, which can come from another project."""
    return HOLDER.sub(r"\1", re.sub(r"^heavy_run: waiting on .*\n?", "", output, flags=re.M))


def run_test(argv, checkout, timeout, label="verify test", *, again=False, within=None):
    """Launch one test through heavy_run.py's machine-wide lock, in the form checks.py uses, with `timeout` seconds as
    its maximum run time. No shell. Past the combined output cap the run fails, but the verifier sends no signal: a
    TERM could reach the wrapper before it installs its handler and leave the test unsupervised. Reading goes on and
    discards the output until the wrapper exits, at the latest at its own deadline, and the wrapper gets KILL only when
    it outlives `timeout` plus its own deadline handling (HEAVY_GRACE) plus GRACE after the cap. Reading never blocks:
    at end of output it waits for the wrapper, and it stops GRACE seconds after the wrapper exited even when a stray
    descendant still holds the pipe. `within` caps the wait and the test together, in seconds; a wrapper that outlives it
    and its own deadline handling gets KILL too."""
    launch = [sys.executable, "-I", str(HEAVY), "run", "--label", label, "--max-minutes", repr(timeout / 60)]
    if within is not None:
        launch.extend(("--total-seconds", repr(within)))
    if again:
        launch.extend(("--again", "verify_claim --again"))
    env = run_env.environment()
    if "FNL_SHARED_SANDBOX_RUN" in os.environ:
        env["FNL_SHARED_SANDBOX_RUN"] = ""
    process = subprocess.Popen([*launch, "--", *argv], cwd=checkout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               start_new_session=True, env=env)
    chunks, total, over, exited_at, ended = [], 0, False, None, False
    kill_at = None if within is None else time.monotonic() + within + HEAVY_GRACE + GRACE
    selector = selectors.DefaultSelector()
    try:
        selector.register(process.stdout, selectors.EVENT_READ)
        # Read on past the cap, so neither the wrapper nor the test blocks on a full pipe.
        while True:
            now = time.monotonic()
            if exited_at is None and process.poll() is not None:
                exited_at = now
            if exited_at is not None and (ended or now >= exited_at + GRACE):
                break  # the wrapper is gone; a descendant outside its group may keep the pipe open
            if kill_at is not None and exited_at is None and now >= kill_at:
                signal_group(process.pid, signal.SIGKILL)  # the wrapper outlived its own deadline handling
            if ended:
                time.sleep(0.05)  # end of output: a child can close stdout and keep running under the wrapper
                continue
            if not selector.select(timeout=0.05):
                continue
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                ended = True
                selector.unregister(process.stdout)
                continue
            total += len(chunk)
            if total > LIMIT and not over:
                over = True  # no TERM: the wrapper keeps supervising
                kill_at = min(kill_at or float("inf"), now + timeout + HEAVY_GRACE + GRACE)
            if not over:
                chunks.append(chunk)
        process.wait()
    finally:
        if process.poll() is None:
            signal_group(process.pid, signal.SIGTERM)
            process.wait()
        selector.close()
        process.stdout.close()
    output = b"".join(chunks).decode("utf-8", errors="replace")
    return process.returncode == 0 and not over, output, "limit" if over else str(process.returncode)


RECEIPT_OUTPUT = "Passed per the heavy_run.py test receipt of this dispatch at this head; not rerun.\n"


def brief_modules(argv):
    """The modules of a command in exactly the form heavy_run.py records, `python3 -m unittest <module>...`, else None.

    Any other form (`-I`, a path or another interpreter, an option) is a different command, so it reruns."""
    if (argv[:3] != ["python3", "-m", "unittest"] or not argv[3:]
            or not all(word.lower() != "discover" and record.TEST_MODULE.fullmatch(word) for word in argv[3:])):
        return None
    return argv[3:]


def open_start(dispatch):
    """Exactly one `start` record for the dispatch and no `finish` in the local ledger; read only."""
    import data_root as dr
    starts = finishes = 0
    for line in dr.read_data("ledger.jsonl", 16 * 1024 * 1024).decode("utf-8").split("\n"):
        if line.strip():
            rec = json.loads(line)  # a corrupt line raises: the caller reruns
            if isinstance(rec, dict) and rec.get("id") == dispatch:
                starts += rec.get("event") == "start"
                finishes += rec.get("event") == "finish"
    return starts == 1 and finishes == 0


def receipt_covers(tests, dispatch, head, checkout):
    """True only when heavy_run.py's test receipt covers every brief test at this clean head (worker-mode.md A4).

    Per module, the latest recorded run at this head and in this checkout that lists it must have run at the checkout's
    top level with no extra environment name, be clean before and after, exit 0, and have passed tests with none
    failed or skipped. Any doubt, missing piece or error is False, and the
    tests rerun as before."""
    try:
        wanted = [brief_modules(argv) for argv in tests]
        if not wanted or None in wanted:
            return False
        receipt = record.read_test_receipt(dispatch)
        if (not open_start(dispatch) or record.current_head(checkout) != head
                or record.git(checkout, "status", "--porcelain", "--untracked-files=all")):
            return False
        identity = record.checkout_identity(checkout)
        latest = {module: run for run in receipt["runs"] if run["head"] == head and run["checkout_id"] == identity
                  for module in run["modules"]}
        return all(module in latest and latest[module]["at_top"] and not latest[module]["extra_env"]
                   and latest[module]["clean_before"] and latest[module]["clean_after"]
                   and latest[module]["exit"] == 0 and latest[module]["failed"] == 0
                   and latest[module]["skipped"] == 0 and latest[module]["passed"] > 0
                   for modules in wanted for module in modules)
    except Exception:
        return False


def ask(question, evidence, identifier, source, answers):
    """The small host judge's saved answer, bound to this exact question and current evidence."""
    packet = answers.get(identifier)
    if (not isinstance(packet, dict) or "evidence_sha256" not in packet or "question" not in packet):
        out = judge.result()
    else:
        out = judge.check_host(packet, evidence, question)
    return dict(id=identifier, answer=out["answer"], source=out["source"], fallback=False)


BAD_ANSWER = "invalid evidence: a host answer has a wrong field or value"
JUDGE_WARNING = "judge validation: unvalidated; coordinator reads every no/insufficient"


def print_verification(items, verdict, full, *, warning=True, terminal=True):
    reserved = len(JUDGE_WARNING.encode()) + 1 if warning else 0
    if not full and sum(len(line.encode()) + 1 for line, _ in items) + reserved > REPORT_LIMIT:
        if terminal:
            items.pop()  # The verdict is first in a large report.
        print(verdict, flush=True)
        if warning:
            print(JUDGE_WARNING, file=sys.stderr)
        for line in bounded_lines(items, reserved=reserved + len(verdict.encode()) + 1):
            print(line)
    else:
        for line, _ in items[:-1] if terminal else items:
            print(line)
        if warning:
            print(JUDGE_WARNING, file=sys.stderr)
        if terminal:
            print(verdict)


def verify(brief, base, head, dispatch, checkout, source, answers, timeout=300, *, full=False,
           replace_receipt=False, again=False):
    items = []
    try:
        passed, requests = run_verification(brief, base, head, dispatch, checkout, source, answers, timeout, items,
                                            replace_receipt=replace_receipt, again=again)
    except Exception:
        # Keep any failures already established if a later read or receipt write fails.
        print_verification(items, "verify_claim: verification incomplete", full, warning=False, terminal=False)
        raise
    if requests is None:
        print("verify_claim: this dispatch already passed at this head and checkout. Use --again to rerun.")
        return passed, requests
    verdict = "PASS verification mechanics" if passed else "FAIL verification mechanics"
    items.append((verdict, True))
    print_verification(items, verdict, full)
    return passed, requests


def run_verification(brief, base, head, dispatch, checkout, source, answers, timeout, items, *,
                     replace_receipt=False, again=False):
    if dispatch is not None:
        with refusal_stage("invalid evidence: --ledger-id is not a dispatch id"):
            record.dispatch_id(dispatch)
    for rev in (base, head):
        if not FULL_REVISION.fullmatch(rev):
            raise Refused("invalid evidence: --base or --head is not a full commit id")
    mechanical = True
    def check(label, passed, detail):
        nonlocal mechanical
        mechanical &= passed
        items.append((f"{'PASS' if passed else 'FAIL'} {label}: {detail}", not passed or label != "scope"))
    def checkout_head():
        with refusal_stage("invalid checkout"):
            return record.current_head(checkout)

    check("head", checkout_head() == head, head)
    # Only an ancestor base gives the coordinator's intended change range.
    try:
        record.git(checkout, "merge-base", "--is-ancestor", base, head)
        ancestor = True
    except subprocess.CalledProcessError:
        ancestor = False
    check("base", ancestor, base)
    def check_clean(label, detail):
        with refusal_stage("invalid checkout"):
            status = record.git(checkout, "status", "--porcelain", "--untracked-files=all")
        check(label, not status, uncommitted(status) if status else detail)
    check_clean("clean checkout", "committed bytes only")
    with refusal_stage("invalid evidence: git could not compare --base with --head"):
        changed = record.git(checkout, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", base, head, "--")
    paths = [p for p in changed.split("\x00") if p]
    outside = [p for p in paths if not any(fnmatch.fnmatchcase(p, pattern) for pattern in brief["scope"])]
    check("scope", not outside, json.dumps(outside if outside else paths))
    brief_digest = evidence_id({key: brief[key] for key in ("tests", "criteria")})
    if replace_receipt and dispatch is not None:
        if mechanical and not again and not any(names_wrapper(argv) for argv in brief["tests"]):
            try:
                prior = record.read_verification(dispatch)
            except (OSError, ValueError):
                prior = None
            if (prior and prior["head"] == head and prior["checkout_id"] == record.checkout_identity(checkout)
                    and prior.get("brief_digest") == brief_digest
                    and prior["tests"] == prior["mechanical"] == "passed"):
                return True, None
        with refusal_stage("invalid receipt storage"):
            retire(dispatch)
    with refusal_stage("invalid evidence: git could not compare --base with --head"):
        diff = record.git(checkout, "diff", "--no-ext-diff", "--no-textconv", "--stat", base, head, "--")
    outputs, tests_passed, waited, stopped, not_run = [], True, False, None, None
    deadline = time.monotonic() + TOTAL - HEAVY_GRACE - GRACE  # leaves the last wrapper its own deadline handling
    reused = not again and dispatch is not None and receipt_covers(brief["tests"], dispatch, head, checkout)
    if reused:  # the worker's own recorded run stands in for the rerun; the receipt below is written as before
        for index in range(1, len(brief["tests"]) + 1):
            check(f"test {index}", True, "exit=0 receipt")
            items.append((RECEIPT_OUTPUT.removesuffix("\n"), False))
            outputs.append(f"Test {index}: PASS\n{RECEIPT_OUTPUT}")
    passes = record.recorded_passes() if not (reused or again) else {}
    run_options = {"again": True} if again else {}

    def recorded(argv, entries):
        state = record.pass_checkout(checkout) if entries and not names_wrapper(argv) else None
        if not state or state[2] != head:
            return None
        if record.pass_key(state, argv) in entries:
            return "exact brief argv"
        modules = brief_modules(argv)
        if modules and all(record.pass_key(state, [sys.executable, "-m", "unittest", module],
                                          record.BATCH_MODULE_PASS) in entries for module in modules):
            return "whole batch modules"
        return None

    def reuse_pass(index, evidence):
        check(f"test {index}", True, f"exit=0 pass record ({evidence})")
        outputs.append(f"Test {index}: PASS per the heavy_run.py pass record at this head ({evidence})")

    for index, argv in enumerate([] if reused else brief["tests"], 1):
        if evidence := recorded(argv, passes):
            reuse_pass(index, evidence)
            continue
        within = deadline - time.monotonic()
        if stopped or within <= 0:
            mechanical, waited, stopped = False, True, stopped or "the tests were running"
            items.append((f"WAIT test {index}: no test ran (time limit)", True))
            outputs.append(f"Test {index}: WAIT\n")
            continue
        try:
            passed, output, code = ((False, "Test names heavy_run.py; list the bare command; refused", "refused")
                                    if names_wrapper(argv) else run_test(argv, checkout, timeout, f"verify test {index}",
                                                                         within=within, **run_options))
        except OSError:
            passed, output, code = False, "Test executable unavailable", "unavailable"
        if code == "76" and not again and (evidence := recorded(argv, record.recorded_passes())):
            reuse_pass(index, evidence)
            continue
        if code in ("75", "124") and time.monotonic() >= deadline:
            stopped = wait_cause(output) if code == "75" else "the tests were running"
        wait = code in NOT_RUN or stopped is not None
        if wait:  # heavy_run.py maps a command's own reserved exit to 1
            mechanical, waited = False, True
            not_run = f"no test ran while {wait_cause(output)}" if code == "75" else f"no test ran ({NOT_RUN.get(code)})"
            output = without_holder(output)
            why = "the test did not finish (time limit)" if code == "124" else (
                "no test ran (time limit)" if stopped else f"no test ran ({NOT_RUN[code]})")
            items.append((f"WAIT test {index}: {why}", True))
        else:
            check(f"test {index}", passed, f"exit={code}")
            tests_passed &= passed
        items.extend((line, wait or not passed) for line in output.removesuffix("\n").split("\n"))
        outputs.append(f"Test {index}: {'WAIT' if wait else 'PASS' if passed else 'FAIL'}\n{output}")
    check("final head", checkout_head() == head, head)
    check_clean("final checkout", "no test-induced changes")
    evidence = json.dumps({"head": head, "diff_summary": diff, "test_results": outputs}, ensure_ascii=False)
    requests, criteria = {}, []
    for criterion in brief["criteria"]:
        cid = criterion["id"]
        pieces = [(cid, criterion["question"], evidence)] if "question" in criterion else []
        if "documents" in criterion:
            for i, doc in enumerate(criterion["documents"], 1):
                # Read each document independently from the named commit, never a working file.
                blob = f"{head}:{doc['path']}"
                with refusal_stage("invalid evidence: a compared document is not in the head commit"):
                    size = int(record.git(checkout, "cat-file", "-s", blob))
                try:
                    text = record.git(checkout, "show", blob) if size <= LIMIT else None
                except UnicodeDecodeError:
                    text = None  # Invalid UTF-8 is unavailable evidence, never a partial judgment.
                pieces.append((f"{cid}.{i}", doc["question"], text))
        judged = []
        for identifier, question, supplied in pieces:
            if supplied is None or len(supplied.encode()) > LIMIT:
                # Never judge truncated evidence or lose the run's failure receipt.
                check(f"{identifier} evidence", False, "unavailable or exceeds byte limit; judgment insufficient")
                answer = dict(id=identifier, answer="insufficient", source="host", fallback=False)
            else:
                requests[identifier] = {"question": question, "evidence": supplied,
                                        "evidence_sha256": hashlib.sha256(supplied.encode()).hexdigest()}
                with refusal_stage(BAD_ANSWER):
                    answer = ask(question, supplied, identifier, source, answers)
            judged.append(answer)
            criteria.append(answer)
            line = f"{identifier}: {answer['answer']} source={answer['source']} fallback={str(answer['fallback']).lower()}"
            items.append((line, answer["answer"] != "yes"))
        if len(judged) == 2:
            values = [a["answer"] for a in judged]
            # Two yes answers support alignment; two no answers do not prove agreement.
            combined = "yes" if values == ["yes", "yes"] else "no" if "no" in values else "insufficient"
            criteria.append(dict(id=cid, answer=combined, source="host", fallback=any(a["fallback"] for a in judged)))
            items.append((f"{cid}: {combined} (document answers compared in code)", combined != "yes"))
    if waited:
        items.append((WAITED % (f"stopped at its time limit while {stopped}" if stopped else not_run), True))
    if dispatch is not None:
        with refusal_stage("invalid receipt storage"):
            record.write_verification(dispatch, head, "failed" if not tests_passed else "not-run" if waited else "passed",
                                      "passed" if mechanical else "failed", criteria, checkout, evidence_id(requests),
                                      brief_digest=brief_digest)
    return mechanical, requests




def write_packet(path, requests):
    """Publish an owner-only local artifact atomically, without replacing a file."""
    path = Path(path)
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temporary = ".verify-" + os.urandom(12).hex()
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=folder)
        with os.fdopen(fd, "w") as stream:
            json.dump(requests, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path.name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        os.fsync(folder)
    finally:
        try:
            os.unlink(temporary, dir_fd=folder)
        except FileNotFoundError:
            pass
        os.close(folder)

def evidence_id(requests):
    return hashlib.sha256(json.dumps(requests, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def complete_host(requests, answers, dispatch, head, checkout, *, full=False):
    """Attach checked host judgments to the exact test run without rerunning tests."""
    with refusal_stage("invalid receipt storage"):
        receipt = record.read_verification(dispatch)
    with refusal_stage("invalid checkout"):
        current = record.current_head(checkout)
        identity = record.checkout_identity(checkout)
        dirty = record.git(checkout, "status", "--porcelain", "--untracked-files=all")
    for wrong, reason in (
            (current != head, "--head is not the checkout's head"),
            (receipt["head"] != head or receipt["checkout_id"] != identity,
             "the last run's receipt is for another head or checkout"),
            (dirty, "the checkout is not clean; " + uncommitted(dirty)),
            (not isinstance(requests, dict) or receipt["evidence_id"] != evidence_id(requests),
             "the --complete-host packet is not the one of the last run")):
        if wrong:
            raise Refused("invalid evidence: " + reason)
    criteria = []
    for item in receipt["criteria"]:
        identifier = item["id"]
        if identifier in requests and item["source"] == "host":
            request = requests[identifier]
            with refusal_stage(BAD_ANSWER):
                out = ask(request["question"], request["evidence"], identifier, "host", answers)
            out["fallback"] = item["fallback"]
            criteria.append(out)
        else:
            criteria.append(item.copy())
    indexed = {item["id"]: item for item in criteria}
    items = []
    for item in criteria:
        first, second = indexed.get(item["id"] + ".1"), indexed.get(item["id"] + ".2")
        if first and second:
            values = [first["answer"], second["answer"]]
            item["answer"] = "yes" if values == ["yes", "yes"] else "no" if "no" in values else "insufficient"
        line = f"{item['id']}: {item['answer']} source={item['source']} fallback={str(item['fallback']).lower()}"
        items.append((line, item["answer"] != "yes"))
    with refusal_stage("invalid receipt storage"):
        record.write_verification(dispatch, head, receipt["tests"], receipt["mechanical"], criteria,
                                  checkout, receipt["evidence_id"], brief_digest=receipt.get("brief_digest"))
    passed = receipt["mechanical"] == "passed"
    print_verification(items, "PASS host completion" if passed else "FAIL host completion", full, terminal=False)
    return passed

def retire(dispatch):
    """Retire the dispatch's earlier receipt as checks.py run --dispatch does: one unlink, or, where the folder is
    read-only (inside the shared sandbox), the run's own receipt emptied in place, which reads as no receipt. A missing
    one is fine."""
    record.dispatch_id(dispatch)
    with data_root.data_folder("state/verification", create=True, private=True) as folder:
        try:
            os.unlink(dispatch + ".json", dir_fd=folder)
        except FileNotFoundError:
            pass
        except PermissionError:
            record.write_own_file(folder, dispatch + ".json", b"")


def named_dispatches(argv):
    """Every valid dispatch id the arguments name with --ledger-id, read without the parser, which can exit first."""
    named = []
    for index, arg in enumerate(argv):
        value = argv[index + 1] if arg == "--ledger-id" and index + 1 < len(argv) else (
            arg.split("=", 1)[1] if arg.startswith("--ledger-id=") else None)
        if value is not None:
            try:
                named.append(record.dispatch_id(value))
            except ValueError:
                pass
    return list(dict.fromkeys(named))


def retire_all(named):
    """Best effort for a refusal: retire every named dispatch's receipt; a failure leaves the refusal as it is."""
    for dispatch in named:
        try:
            retire(dispatch)
        except (OSError, ValueError):
            pass


def default_dispatch(argv):
    """Use the worker dispatch only when the command line omits --ledger-id."""
    if any(arg == "--ledger-id" or arg.startswith("--ledger-id=") for arg in argv):
        return None
    value = os.environ.get("FNL_DISPATCH_ID")
    if value is not None:
        try:
            return record.dispatch_id(value)
        except ValueError:
            pass
    return None


def main():
    argv = sys.argv[1:]
    implicit = default_dispatch(argv)
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--brief")
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--ledger-id", default=implicit, help="dispatch for the receipt (defaults to FNL_DISPATCH_ID)")
    parser.add_argument("--again", action="store_true", help="run tests again at this head")
    parser.add_argument("--checkout", default=".")
    parser.add_argument("--judge", choices=("jev", "host"), help="jev is retired and reads as host")
    parser.add_argument("--host-answers", help="JSON object keyed by criterion id")
    parser.add_argument("--requests-out", help="private local host request packet; contains evidence, never a receipt")
    parser.add_argument("--complete-host", help="complete the exact saved request packet without rerunning tests")
    parser.add_argument("--full", action="store_true", help="print all verification detail")
    named = [implicit] if implicit else named_dispatches(argv)

    def refuse(message):
        retire_all(named)
        print("verify_claim: refused; " + message, file=sys.stderr)
        return 2

    try:
        args = parser.parse_args(argv)
        required = ("head", "ledger_id", "host_answers") if args.complete_host else ("brief", "base", "head")
        missing = ["--" + name.replace("_", "-") for name in required if not getattr(args, name)]
        if missing:
            return refuse("missing " + ", ".join(missing))
        for name in ("base", "head"):
            value = getattr(args, name)
            if value and not FULL_REVISION.fullmatch(value) and (name, value) != ("head", "HEAD"):
                return refuse(f"invalid evidence: --{name} is not a full commit id")
        answers = (read_json(args.host_answers, 8 * 1024 * 1024, "invalid evidence", "--host-answers")
                   if args.host_answers else {})
        if not isinstance(answers, dict):
            return refuse("invalid evidence: the --host-answers file is not a JSON object")
        if args.complete_host:
            if args.requests_out or args.brief or args.base or args.judge or args.again:
                return refuse("invalid options for --complete-host")
            requests = read_json(args.complete_host, 8 * 1024 * 1024, "invalid evidence", "--complete-host")
            return 0 if complete_host(requests, answers, args.ledger_id, args.head, args.checkout, full=args.full) else 1
        with refusal_stage("invalid brief"):
            brief = load_brief(args.brief, args.checkout)
        with refusal_stage("invalid checkout"):
            head = record.current_head(args.checkout)
        if args.head not in ("HEAD", head):
            return refuse("invalid evidence: --head is not the checkout's head")
        passed, requests = verify(brief, args.base, head, args.ledger_id, args.checkout,
                                  judge.judge_source(args.judge), answers, full=args.full,
                                  replace_receipt=True, again=args.again)
        if args.requests_out and requests is not None:
            with refusal_stage("invalid evidence: the --requests-out file exists or cannot be written"):
                write_packet(args.requests_out, requests)
        return 0 if passed else 1
    except Refused as error:
        return refuse(str(error))
    except REFUSAL_ERRORS as error:
        return refuse(getattr(error, "verify_refusal", "invalid evidence: a read of the checkout or the records failed"))


if __name__ == "__main__":
    raise SystemExit(main())
