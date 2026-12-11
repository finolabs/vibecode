#!/usr/bin/env python3
"""Build the status dashboard's data from the usage events and the dispatch ledger.

  run      write data.js and dashboard.html into the state folder (--open shows the page,
           --throttle SECONDS skips the work when data.js is newer than that). One rebuild runs at
           a time and a run waits its turn, so the files never go back to an older snapshot.
  consent  record the user's consent and retention (30, 90 or 365 days)
  purge    delete the recorded events, data.js and dashboard.html (needs --yes)
  antigravity-hook  add (or --remove) the plugin's hook group in the user's own Antigravity hooks.json,
           with an absolute path to the script and a backup of the file (needs --yes)

The page reads data.js; a browser will not read local JSON from a page, but it loads a
sibling script. Nothing is sent anywhere. Dates are the machine's local dates.
"""

from decimal import Decimal
import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import importlib.util
import json
import math
import os
import re
import shlex
import shutil
import stat
import sys
import time
import threading
import webbrowser
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # -I leaves the script folder off the path
import fnl_metrics as fm  # noqa: E402
import agent_processes as ap  # noqa: E402
import project_progress as pp  # noqa: E402
import parallel_slots as ps  # noqa: E402

SKILLS = HERE.parent.parent
PAGE = HERE.parent / "assets/dashboard.html"
LEDGER = SKILLS / "delegate/scripts/ledger.py"
QUOTA_PROBE = SKILLS / "delegate/scripts/quota_probe.py"
WEEKS = 12
REVIEWS_SHOWN = 12
NO_CONSENT = "consent not given (run /setup)"
NO_EVENTS = "no events recorded yet"
ROUTER_SKILL = "coding-router"
HOOK_GROUP = "finolabs-vibecode"
AGY_TOOLS = "run_command|write_to_file|replace_file_content|multi_replace_file_content"
NO_DELEGATE = "the delegate skill is not installed"
LEDGER_UNREADABLE = "ledger could not be read"
NO_FINISHED = "no finished runs in this period"
METRICS_OFF = "metrics are off (FNL_METRICS=off)"
# Events written by commands, not hooks: kept out of every session-based number.
SESSIONLESS = ("merge_gate", "merge", "heavy_job")
SCORECARD_ROWS, QUOTA_ROWS, HEAVY_DAYS = 80, 40, 14
THROUGHPUT_ROWS = 8
SCORECARD_KEYS = ("kind", "level", "runner", "model", "effort", "runs", "first_pass", "rework", "escalations", "small")
QUOTA_KEYS = ("family", "pool", "model", "effort", "pairs", "median_pp", "small")
QUOTA_REASONS = ("no_snapshot", "stale", "no_later_reading", "window_reset", "overlap")
# The closed sets of fnl_metrics.py, read from it when it has them.
BLOCK_REASONS = getattr(fm, "BLOCK_REASONS", ("no-review", "rework-verdict", "independence", "fallback", "router-marker",
                                              "checks", "write-access", "merge-state", "unknown"))
HEAVY_OUTCOMES = getattr(fm, "HEAVY_OUTCOMES", ("ran", "gave-up-memory", "gave-up-timeout", "denied"))
HEAVY_RAN_RESULTS = ("ok", "failed", "stopped", "start-failed")


def local_date(ts):
    return datetime.fromisoformat(ts).astimezone().date()


def load_ledger():
    if not LEDGER.exists():
        return None
    spec = importlib.util.spec_from_file_location("fnl_ledger", LEDGER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def week_of(day, start):
    """Index 0..WEEKS-1 of the week a date falls in, counted from the period start, or None."""
    index = (day - start).days // 7
    return index if 0 <= index < WEEKS else None


def ratio(num, den):
    return num / den if den else None


def ledger_metrics(ledger, start, usage_start=None):
    """(delegation rows, overall first pass, weekly first pass with None for empty weeks, finished runs, runs handed off)."""
    rows = ledger.summary_rows(keys=("agent", "model", "grade"), since=start.isoformat())
    delegation = [{"agent": r["agent"], "model": r["model"], "grade": r["grade"], "runs": r["n"], "first_pass": r["first_pass"],
                   "quota": r["quota"], "error": r["error"], "median_min": round(r["median_min"]) if r["median_min"] is not None else "-", "rework": round(r["rework"], 1), "accepted_unverified": r["accepted_unverified"]}
                  for r in rows]
    runs = sum(r["n"] for r in rows)
    starts, finishes = ledger.load()
    done, good = [0] * WEEKS, [0] * WEEKS
    late = getattr(ledger, "closed_late", lambda finish: False)  # closed late as cancelled: no verdict on the run
    for dispatch_id, s in starts.items():
        f = finishes.get(dispatch_id)
        # Deferred runs never started (a desktop `blocked`): no verdict on the run either (owner, 28/11/2026).
        w = week_of(local_date(s["ts"]), start) if f and not late(f) and f.get("outcome") != "deferred" else None
        if w is not None:
            done[w] += 1
            good[w] += f["outcome"] == "accepted" and f["rework_rounds"] == 0
    handoff_start = max(start, usage_start) if usage_start is not None else start
    handed_off = sum(s["kind"] == "implement" and s["agent"] != "subagent" and s["reason"] != "fallback-failure"
                     and local_date(s["ts"]) >= handoff_start for s in starts.values())
    return delegation, ratio(sum(r["first_pass"] * r["n"] for r in rows), runs), [ratio(g, d) for g, d in zip(good, done)], runs, handed_off


def kept_metrics(events, by_sid, handed_off):
    """Tasks coordinators kept, beside implementation runs handed off (None when the ledger is unread); None when neither exists."""
    groups = defaultdict(lambda: [0, 0])
    for e in events:
        if e["event"] == "kept":
            host = next((x["host"] for x in by_sid[e["sid"]] if x["event"] == "session_start"), "unknown")
            group = groups[(host, e["reason"], e["route_by"])]
            group[0] += 1
            group[1] += e["tasks"]
    if not groups and not (handed_off and events and fm.enabled()):  # with nothing recording, no receipt does not mean nothing was kept
        return None
    rows = [{"coordinator": c, "reason": r, "route_by": b, "receipts": n, "tasks": t} for (c, r, b), (n, t) in sorted(groups.items())]
    return {"receipts": sum(r["receipts"] for r in rows), "tasks": sum(r["tasks"] for r in rows), "handed_off": handed_off, "rows": rows}


def relay_metrics(events):
    """Relayed reviews per reviewer family and kind, with the records that authorized them; None when none."""
    groups = defaultdict(Counter)
    for e in events:
        if e["event"] == "relay":
            groups[(e["reviewer"], e["kind"])][e["authority"]] += 1
    return [{"reviewer": r, "kind": k, "relays": sum(c.values()), "authority": dict(sorted(c.items()))}
            for (r, k), c in sorted(groups.items())] or None


def judge_metrics(events, route_rows, has_judge_route, ledger_note):
    """Closed receipt counts and a separate ledger association; never join a site to a file or run."""
    receipts = [e for e in events if e["event"] == "judge"]
    if not receipts and not has_judge_route:
        return None
    block = {"receipts": len(receipts), "outcome_association": route_rows,
             "note": "" if receipts else "No receipts were recorded.",
             "outcome_note": "" if route_rows else ledger_note}
    if receipts:
        uses = Counter((e["site"], e["grader"]) for e in receipts)
        answers = [e for e in receipts if e["grader"] == "judge"]
        validated = [e for e in answers if e["result"] == "validated"]
        followed = sum(e["followed"] == "yes" for e in validated)
        block.update({
            "use": [{"site": site, "grader": grader, "count": count}
                    for (site, grader), count in sorted(uses.items())],
            "usable_answers": {"validated": len(validated), "calls": len(answers),
                               "share": ratio(len(validated), len(answers))},
            "followed": {"yes": followed, "validated": len(validated), "share": ratio(followed, len(validated))},
        })
    return block


def nearest_rank(values, q):
    """Nearest-rank percentile on the ascending list: values[ceil(q * n) - 1]; None for no values."""
    values = sorted(values)
    if not values:
        return None
    return values[min(len(values), max(1, math.ceil(round(q * len(values), 9)))) - 1]


def ledger_gap(ledger_note):
    """The missing reason for a ledger view: the ledger's own failure, else no finished runs."""
    return ledger_note if ledger_note in (NO_DELEGATE, LEDGER_UNREADABLE) else NO_FINISHED


def scorecard_metrics(ledger, start):
    """Model x effort rows from the ledger's own reader, at most SCORECARD_ROWS in its order; None without rows
    or with an older ledger that lacks the reader or either display mapping (never a raw model or install)."""
    if ledger is None or not all(hasattr(ledger, name) for name in ("scorecard_rows", "display_model", "display_runner")):
        return None
    rows = ledger.scorecard_rows(since=start.isoformat(), model_key=ledger.display_model, runner_key=ledger.display_runner)
    if not rows:
        return None
    return {"rows": [{key: row[key] for key in SCORECARD_KEYS} for row in rows[:SCORECARD_ROWS]],
            "effort_unset": sum(row["runs"] for row in rows if row["effort"] == "unset"),
            "truncated": max(0, len(rows) - SCORECARD_ROWS)}


def quota_spend_metrics(ledger, start):
    """Median pool drop per dispatch from the ledger's own reader, at most QUOTA_ROWS rows; None when no finished
    run was judged measured or unmeasured, or with an older ledger that lacks the reader or the model mapping.
    Quota rows carry the closed family word and no runner, so the reader gets no runner_key."""
    if ledger is None or not all(hasattr(ledger, name) for name in ("quota_rows", "display_model")):
        return None
    block = ledger.quota_rows(since=start.isoformat(), model_key=ledger.display_model)
    unmeasured = {reason: int(block["unmeasured"].get(reason, 0)) for reason in QUOTA_REASONS}
    measured = int(block["measured"])
    if measured + sum(unmeasured.values()) == 0:
        return None
    rows = block["rows"]
    return {"rows": [{key: row[key] for key in QUOTA_KEYS} for row in rows[:QUOTA_ROWS]],
            "measured": measured, "unmeasured": unmeasured, "unreadable": int(block.get("unreadable", 0)),
            "truncated": max(0, len(rows) - QUOTA_ROWS)}


def event_time(event):
    return datetime.fromisoformat(event["ts"])


def pr_key(event):
    return event["repo"], event["pr"]


def earliest_merges(events):
    merges = {}
    for event in sorted((e for e in events if e["event"] == "merge"), key=event_time):
        merges.setdefault(pr_key(event), event)
    return merges


def merge_gate_metrics(events, start):
    """Merge-check runs, block reasons, rework rounds, approve-to-merge minutes and merges with derived overrides.
    Uses every retained event and returns None without a merge_gate or merge event. Merges count once per (repo, pr), the earliest;
    deduplication and the joins run over all retained events before the period filter. Joins only by repository
    code and pull request number."""
    at = event_time
    all_gates = sorted((e for e in events if e["event"] == "merge_gate"), key=at)
    counted = earliest_merges(events)
    if not all_gates and not counted:
        return None
    gates = [e for e in all_gates if local_date(e["ts"]) >= start]
    merges = [m for m in counted.values() if local_date(m["ts"]) >= start]
    weeks = [{"runs": 0, "passed": 0} for _ in range(WEEKS)]
    reasons = dict.fromkeys(BLOCK_REASONS, 0)
    rounds_by_pr = {}
    for e in gates:
        w = week_of(local_date(e["ts"]), start)
        if w is not None:
            weeks[w]["runs"] += 1
            weeks[w]["passed"] += e["passed"] is True
        for reason in set(e["reasons"]):
            if reason in reasons:
                reasons[reason] += 1
        # An UNKNOWN run with no review kinds can carry a placeholder for an unavailable count.
        if "rounds" in e and (e["kinds"] or e["reasons"] != ["unknown"]):
            rounds_by_pr[(e["repo"], e["pr"])] = e["rounds"]
    rounds = list(rounds_by_pr.values())
    gates_by_pr, reviews = defaultdict(list), defaultdict(list)
    for e in all_gates:
        gates_by_pr[pr_key(e)].append(e)
    for e in events:
        if e["event"] == "review":
            reviews[pr_key(e)].append(e)
    waits, first_waits = [], []
    counts = dict(auto=0, owner=0, override=0, unchecked=0)
    for m in merges:
        key, when = (m["repo"], m["pr"]), at(m)
        if m["via"] in ("auto", "owner"):
            counts[m["via"]] += 1
        earlier = [g for g in gates_by_pr[key] if at(g) < when]
        if not earlier:
            counts["unchecked"] += 1
        elif earlier[-1]["passed"] is False:
            counts["override"] += 1
        seen = [r for r in reviews[key] if at(r) < when]
        if seen:
            first_waits.append(int((when - min(map(at, seen))).total_seconds() // 60))
        approved = [at(r) for r in seen if r["verdict"] == "APPROVE"]
        if approved:
            waits.append(int((when - max(approved)).total_seconds() // 60))
    return {"runs": len(gates), "passed": sum(e["passed"] is True for e in gates),
            "prs": len({(e["repo"], e["pr"]) for e in gates}), "weeks": weeks, "reasons": reasons,
            "rounds": {"n": len(rounds), "p50": nearest_rank(rounds, .5), "p90": nearest_rank(rounds, .9)},
            "approve_to_merge": {"n": len(waits), "p50_min": nearest_rank(waits, .5), "p90_min": nearest_rank(waits, .9)},
            "first_review_to_merge": {"n": len(first_waits), "p50_min": nearest_rank(first_waits, .5),
                                      "p90_min": nearest_rank(first_waits, .9)},
            "merges": counts}


def distribution(values):
    measured = [v for v in values if v is not None]
    return {"n": len(measured), "p50": nearest_rank(measured, .5), "p90": nearest_rank(measured, .9)}


def review_rework_tokens(reviews, expected):
    """Sum complete, attributable attempt totals only. A merge count attests to the whole scope, not just posts."""
    if expected is None:
        return None
    measured = {}
    for review in reviews:
        attempt, tokens = review.get("review_attempt"), review.get("review_tokens")
        if attempt is None or attempt > expected:
            return None
        if tokens is not None and measured.setdefault(attempt, tokens) != tokens:
            return None
    return sum(measured.values()) if len(measured) == expected else None


def review_dispatches(events, starts):
    """Use retained session-start links, not project labels, paths, review URLs, or a guessed host."""
    sessions, targets, candidates = defaultdict(dict), defaultdict(set), []
    for e in events:
        if e["event"] == "session_start" and e.get("dispatch"):
            key, dispatch, ts = (e["repo"], e["sid"]), e["dispatch"], event_time(e)
            sessions[key][dispatch] = min(ts, sessions[key].get(dispatch, ts))
    for e in events:
        if e["event"] != "review":
            continue
        key, when = pr_key(e), event_time(e)
        links = sessions[(e["repo"], e["sid"])]
        if len(links) != 1:
            continue
        dispatch, started = next(iter(links.items()))
        row = starts.get(dispatch, {})
        if started <= when and row.get("kind") == "review":
            targets[dispatch].add(key)
            query = row.get("pick_query")
            candidates.append((key, dispatch, when, query if isinstance(query, dict) else {}))
    linked = defaultdict(dict)
    for key, dispatch, when, query in candidates:
        if len(targets[dispatch]) == 1 and (dispatch not in linked[key] or when < linked[key][dispatch][0]):
            linked[key][dispatch] = when, query
    return linked


def throughput_metrics(events, starts, start, today):
    """One earliest merge per (repo, pr). A bounded comparison of equal calendar windows and exactly matched cohorts."""
    merges = {key: e for key, e in earliest_merges(events).items() if start <= local_date(e["ts"]) <= today}
    if not merges:
        return None
    by_pr = defaultdict(lambda: defaultdict(list))
    linked = review_dispatches(events, starts)
    for e in sorted(events, key=event_time):
        if e["event"] not in ("review", "merge_gate", "heavy_job") or "pr" not in e:
            continue
        key = pr_key(e)
        if key in merges and event_time(e) < event_time(merges[key]):
            by_pr[key][e["event"]].append(e)

    half = ((today - start).days + 1) // 2
    after = today - timedelta(days=half - 1)
    before_end = start + timedelta(days=half - 1)
    cohorts, all_rows, route_pairs = defaultdict(lambda: ([], [])), [], Counter()
    routes_linked, unclassified, outside = 0, 0, 0
    split_samples = defaultdict(list)
    codes = {key: Counter() for key in ("slot_cause", "heavy_outcome", "receipt_proof", "budget_state", "strict_base", "behind")}
    for key, merge in merges.items():
        when, day = event_time(merge), local_date(merge["ts"])
        gates, reviews, heavy = (by_pr[key][kind] for kind in ("merge_gate", "review", "heavy_job"))
        observed = {}
        for g in gates:
            observed.update({field: g[field] for field in ("receipt_proof", "budget_state", "budget_s", "strict_base", "behind")
                             if field in g})
        kinds = next((tuple(g["kinds"]) for g in reversed(gates) if g["kinds"]), ())
        rounds = next((g["rounds"] for g in reversed(gates)
                       if "rounds" in g and (g["kinds"] or g["reasons"] != ["unknown"])), None)
        split_counts = {kind: count for g in gates for kind, count in g.get("splits", {}).items()}
        for kind in set(kinds) | {r["kind"] for r in reviews} | split_counts.keys():
            split_samples[kind].append((split_counts.get(kind), rounds))

        levels = set()
        for posted, query in linked[key].values():
            if posted >= when:
                continue
            routes_linked += 1
            requested, selected, nearest = (query.get(f) for f in ("requested_level", "selected_level", "nearest_level"))
            level = requested if requested is not None else query.get("level")  # older ledger pick metadata
            levels.add(level if type(level) is int and 1 <= level <= 5 else None)
            if (type(requested) is int and 1 <= requested <= 5 and type(selected) is int and 1 <= selected <= 5
                    and type(nearest) is bool and nearest == (requested != selected)):
                route_pairs[requested, selected, nearest] += 1
        level = next(iter(levels)) if len(levels) == 1 else None

        slot = max((r for r in reviews if "slot_wait_s" in r), key=lambda r: (r["slot_wait_s"], event_time(r)), default=None)
        if slot:
            codes["slot_cause"][slot["slot_wait_cause"]] += 1
        for outcome in {h["outcome"] for h in heavy}:
            codes["heavy_outcome"][outcome] += 1
        for field in ("receipt_proof", "budget_state", "strict_base", "behind"):
            if field in observed:
                value = observed[field] if field != "behind" else ("behind" if observed[field] else "not behind")
                codes[field][value] += 1
        first = reviews[0] if reviews else None
        approval = next((r for r in reversed(reviews) if r["verdict"] == "APPROVE"), None)
        row = {"slot_wait": slot["slot_wait_s"] if slot else None, "rounds": rounds,
               "heavy_wait": max((h["wait_s"] for h in heavy), default=None), "budget_time": observed.get("budget_s"),
               "first_wait": int((when - event_time(first)).total_seconds() // 60) if first else None,
               "approve_wait": int((when - event_time(approval)).total_seconds() // 60) if approval else None,
               "tokens": review_rework_tokens(reviews, merge.get("review_attempts"))}
        all_rows.append(row)
        if not half or before_end < day < after:
            outside += 1
        elif level is None or not kinds:
            unclassified += 1
        else:
            cohorts[key[0], kinds, level][int(day >= after)].append(row)

    def summarize(rows):
        return {"n": len(rows), **{field: distribution(r[field] for r in rows) for field in rows[0]}}

    matched = []
    unmatched = 0
    for (repo, kinds, level), (old, new) in sorted(cohorts.items()):
        if old and new:
            matched.append({"repo": repo, "kinds": list(kinds), "level": level,
                            "before": summarize(old), "after": summarize(new)})
        else:
            unmatched += len(old) + len(new)
    totals = summarize(all_rows)
    return {"n": totals["n"], "tokens": totals["tokens"], "unclassified": unclassified, "unmatched": unmatched,
            "outside": outside, "truncated": max(0, len(matched) - THROUGHPUT_ROWS), "cohorts": matched[:THROUGHPUT_ROWS],
            "windows": {"before": [start.isoformat(), before_end.isoformat()], "after": [after.isoformat(), today.isoformat()]} if half else None,
            "splits": {kind: {"eligible": len(samples), "counts": distribution(count for count, _ in samples),
                              "rounds": distribution(rounds for count, rounds in samples if count),
                              "with_splits": sum(bool(count) for count, _ in samples)} for kind, samples in split_samples.items()},
            "observations": {**{field: dict(counts) for field, counts in codes.items()},
                             **{field: totals[field] for field in ("slot_wait", "heavy_wait", "budget_time")},
                             "post_merge_budget_failures": None},
            "route": {"linked": routes_linked, "pairs": [{"requested": r, "selected": s, "nearest": nearest, "n": n}
                      for (r, s, nearest), n in sorted(route_pairs.items())]}}


def heavy_job_metrics(events, today):
    """Heavy-job outcomes, waits, run times and queue length over the last HEAVY_DAYS local days, oldest day first;
    None when the window holds no heavy_job event."""
    first = today - timedelta(days=HEAVY_DAYS - 1)
    jobs = [e for e in events if e["event"] == "heavy_job" and first <= local_date(e["ts"]) <= today]
    if not jobs:
        return None
    days = [{"date": (first + timedelta(days=i)).isoformat(), "ran": 0, "gave_up": 0, "denied": 0, "peak_queue": None}
            for i in range(HEAVY_DAYS)]
    outcomes = dict.fromkeys(HEAVY_OUTCOMES, 0)
    results = dict.fromkeys(HEAVY_RAN_RESULTS, 0)
    waits, runs, queues = [], [], []
    for e in jobs:
        day = days[(local_date(e["ts"]) - first).days]
        outcome, queue = e["outcome"], e["queue"]
        if outcome in outcomes:
            outcomes[outcome] += 1
        if outcome == "ran":
            day["ran"] += 1
            waits.append(e["wait_s"])
            if e["run_s"] is not None:
                runs.append(e["run_s"])
            if e["result"] in results:
                results[e["result"]] += 1
        elif outcome in ("gave-up-memory", "gave-up-timeout"):
            day["gave_up"] += 1
        elif outcome == "denied":
            day["denied"] += 1
        if type(queue) is int:
            queues.append(queue)
            day["peak_queue"] = queue if day["peak_queue"] is None else max(day["peak_queue"], queue)
    return {"days": days, "outcomes": outcomes, "results": results,
            "wait_s": {"n": len(waits), "p50": nearest_rank(waits, .5), "p90": nearest_rank(waits, .9)},
            "run_s": {"n": len(runs), "p50": nearest_rank(runs, .5), "p90": nearest_rank(runs, .9)},
            "peak_queue": max(queues) if queues else None}


def newer_ledger(target):
    """A ledger write bypasses the throttle; a missing or unreadable ledger does not."""
    try:
        root = fm.dr.consent_root()
        return root is not None and (root / "ledger.jsonl").stat().st_mtime_ns > target.stat().st_mtime_ns
    except OSError:
        return False


def freshness(events, generated):
    current = datetime.fromisoformat(generated)

    def age(ts):
        try:
            return max(0, int((current - datetime.fromisoformat(ts)).total_seconds()))
        except (ValueError, TypeError):
            return None

    hosts = {e["sid"]: e["host"] for e in events if e["event"] == "session_start"}
    latest = {}
    for e in events:
        host = hosts.get(e["sid"])
        if host is not None and (host not in latest or datetime.fromisoformat(e["ts"]) > datetime.fromisoformat(latest[host])):
            latest[host] = e["ts"]
    ledger_age = quota_age = None
    try:
        lines = fm.dr.read_data("ledger.jsonl", 16 * 1024 * 1024).decode("utf-8").splitlines()
        for line in reversed(lines):
            try:
                ledger_age = age(json.loads(line)["ts"])
            except (ValueError, TypeError, KeyError):
                continue
            if ledger_age is not None:
                break
    except (OSError, ValueError):
        pass
    try:
        cache = json.loads(fm.dr.read_data("state/quota/quota.json"))
        ages = [age(entry["measured"]) for labels in cache.values() for entry in labels.values()]
        quota_age = min((a for a in ages if a is not None), default=None)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return {"built_at": generated, "latest_event": latest, "ledger_age_seconds": ledger_age, "quota_age_seconds": quota_age}


def recent_snapshot():
    """Reuse the page's last bounded snapshot for ten seconds, even on a ledger rebuild.

    The file is data, never authority for consent or a command. Reconstruct only
    the fixed snapshot schema so a tampered page cannot supply process names.
    """
    try:
        path = fm.state_dir() / 'data.js'
        fd = os.open(path, os.O_RDONLY | fm.NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or info.st_size > 16 * 1024 * 1024):
                return None
            with os.fdopen(os.dup(fd), 'r') as stream:
                raw = stream.read(16 * 1024 * 1024 + 1)
        finally:
            os.close(fd)
        previous = json.loads(raw.removeprefix('window.FNL_DATA = ').removesuffix(';\n'))['running']
        snap = previous['snapshot']
        age = (fm.now() - datetime.fromisoformat(snap['time'])).total_seconds()
        if not 0 <= age < 10 or snap['reason'] not in ('', 'ps unavailable', 'ps failed', 'ps timed out', 'ps output too large'):
            return None
        result = ap.empty(snap['reason'], snap['time'])
        def count(value):
            if type(value) is not int or value < 0:
                raise ValueError('count')
            return value
        result['apps'] = {key: count(value) for key, value in snap['apps'].items() if key in ap.APPS}
        for row in previous['processes']:
            if row['family'] not in ap.ROOTS:
                return None
            result['processes'].append(dict(family=row['family'], elapsed_seconds=count(row['elapsed_seconds']),
                descendants={key: count(value) for key, value in row['descendants'].items() if key in ap.CHILDREN or key == 'other'}))
        return result
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def live_sessions(events, generated):
    """Counts only: recent event activity, not a process or session inventory."""
    current = datetime.fromisoformat(generated)
    families = ('claude', 'codex', 'antigravity')
    hosts = {e['sid']: e['host'] for e in events if e['event'] == 'session_start'}
    active = {family: set() for family in families}
    for event in events:
        host = hosts.get(event['sid'])
        at = pp.timestamp(event['ts'])
        if host in active and at is not None and 0 <= (current - at).total_seconds() < 900:
            active[host].add(event['sid'])
    return dict(window_minutes=15, **{family: min(99, len(active[family])) for family in families})


def weekly_floors():
    """{"<family>/<label>": percent} the user recorded under `## Quota probe` `Weekly floor`, read by the delegate
    skill's own parser (so an invalid section or a probe turned off gives none); {} when delegate is missing."""
    try:
        if not QUOTA_PROBE.exists():
            return {}
        spec = importlib.util.spec_from_file_location("fnl_quota_probe", QUOTA_PROBE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        floors = module.weekly_floors()
        return {k: v for k, v in floors.items() if isinstance(k, str) and type(v) is int and 10 <= v <= 95}
    except Exception:
        return {}


def quota_meters():
    """Project bounded pool metadata, preserving all three family placeholders.

    A weekly pool of an install with a recorded weekly floor carries `floor`, and `below_floor` when its remaining
    whole percent is under it and its reset lies ahead, as review_route.py counts that pool out of quota."""
    try:
        cache = json.loads(fm.dr.read_data('state/quota/quota.json', 262144))
    except (OSError, ValueError):
        cache = {}
    if not isinstance(cache, dict):
        cache = {}
    meters = []
    current = fm.now()
    floors = weekly_floors()
    for family in ('claude', 'codex', 'agy'):
        entries = cache.get(family, {})
        pools = []
        for label, entry in list(entries.items())[:4] if isinstance(entries, dict) else []:
            if not isinstance(entry, dict):
                continue
            floor = floors.get(f'{family}/{label}')
            measured = pp.timestamp(entry.get('measured'))
            groups = entry.get('groups')
            if measured is None or not isinstance(groups, list):
                continue
            resets = [pp.timestamp(g.get('reset_time')) for g in groups if isinstance(g, dict)]
            stale = measured > current or not resets or any(r is None or r <= current for r in resets)
            for group in groups[:64]:
                if len(pools) >= 8:
                    break
                if not isinstance(group, dict):
                    continue
                name, value = group.get('name'), group.get('remaining_fraction')
                if (not isinstance(name, str) or not name or len(name) > 80
                        or any(ord(c) < 32 or ord(c) == 127 for c in name)
                        or type(value) not in (int, float) or not 0 <= value <= 1):
                    continue
                reset = pp.timestamp(group.get('reset_time'))
                window = group.get('window')
                # The closed output shape carries the window in the pool display name.
                if window in ('5h', 'weekly') and not (name.startswith('week') or name in ('session', 'five-hour')):
                    name += ' / ' + window
                # Only Claude's all-models weekly pool uses the weekly floor.
                weekly = floor if window == 'weekly' and (family != 'claude' or name == 'week-all') else None
                pools.append(dict(name=name, remaining_fraction=value,
                    resets=reset.isoformat() if reset else None, measured=measured.isoformat(),
                    unverified=stale, floor=weekly,
                    # The reading's own value against the floor, as quota_probe.quota_state compares it (never a
                    # display rounding); a stale reading counts for nothing there, so it is never marked.
                    below_floor=bool(weekly and not stale and Decimal(repr(float(value))) * 100 < weekly
                                     and reset and reset > current)))
        meters.append(dict(agent=family, pools=pools))
    return meters


def previous_projects():
    """Read the last page as data only, bounded and owner-checked like the snapshot.

    Closed metadata keys and leaf values prevent a tampered file carrying free text
    forward. Labels are always resolved again from canonical host configuration.
    The active strip is never carried over: each refresh reconstructs its closed
    schema from validated events, even when repository snapshots are retained.
    """
    try:
        path = fm.state_dir() / 'data.js'
        fd = os.open(path, os.O_RDONLY | fm.NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or info.st_size > 16 * 1024 * 1024):
                return {}
            with os.fdopen(os.dup(fd), 'r') as stream:
                raw = stream.read(16 * 1024 * 1024 + 1)
        finally:
            os.close(fd)
        repositories = json.loads(raw.removeprefix('window.FNL_DATA = ').removesuffix(';\n'))['progress']['repositories']
        keys = {'source', 'recognition', 'ledger_join', 'work', 'ordinal', 'stages', 'stage', 'artifacts',
                'spec', 'plan', 'design', 'verify', 'ship', 'status_hint', 'status_mark', 'work_records', 'review_counts', 'code_final',
                'security_final', 'packages', *pp.STATES, 'features', 'feature', 'tasks', 'total', 'done',
                'phases', 'phase', 'stories', 'story', 'priority',
                'state', 'runs', 'sessions', 'id', 'host', 'first', 'last', 'agent', 'model', 'start', 'finish',
                'outcome', 'rework_rounds', 'elapsed_seconds', 'in_progress', 'labels_without_feature',
                'unlinked_runs', 'outcomes', 'sessions_without_task', 'active_24h', 'idle', 'running_now',
                'reviews', 'code', 'security', 'version', 'updated', 'reason', 'skipped', *pp.OUTCOMES, 'open', 'other'}
        enums = {'source': pp.SOURCES, 'stage': pp.STAGES, 'status_hint': pp.HINTS, 'status_mark': pp.STATUS_MARKS,
                 'state': (*pp.STATES, 'in progress', 'accepted, not ticked'),
                 'recognition': ('work-record', 'index', 'status', 'artifacts', 'checkbox', 'ledger', 'none'),
                 'ledger_join': ('configured', 'configured-empty', 'folder', 'none', 'unknown')}
        def clean(value, key='', depth=0):
            if depth > 9:
                raise ValueError('depth')
            if key == 'work_records':
                if (not isinstance(value, dict) or set(value) != {'skipped'}
                        or type(value['skipped']) is not int or not 0 <= value['skipped'] <= 10**12):
                    raise ValueError('record counts')
                return {'skipped': value['skipped']}
            if key in enums:
                if isinstance(value, str) and value in enums[key]:
                    return value
                raise ValueError('metadata')
            if isinstance(value, dict):
                return {k: clean(v, k, depth + 1) for k, v in value.items() if k in keys}
            if isinstance(value, list):
                if len(value) > 200:
                    raise ValueError('rows')
                return [clean(v, key, depth + 1) for v in value]
            if value is None or type(value) is bool or type(value) is int and 0 <= value <= 10**12:
                return value
            if isinstance(value, str):
                if key in ('first', 'last', 'start', 'finish', 'updated') and pp.timestamp(value):
                    return value
                if key == 'model' and pp.TOKEN.fullmatch(value):
                    return value
                if key == 'id' and pp.IDENT.fullmatch(value):
                    return value
                if key == 'story' and re.fullmatch(r'US[0-9]{1,3}', value):
                    return value
                if key == 'version' and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-dev)?', value):
                    return value
                if value in (*pp.AGENTS, *pp.HOSTS, *pp.OUTCOMES, *pp.STATES, 'other', 'unknown', 'open', 'todo', 'done', 'active',
                             'in progress', 'accepted, not ticked', 'APPROVE', 'REWORK', '', 'task file skipped',
                             'spec file skipped', 'unsafe task path', 'file limit', 'entry limit', 'feature limit', 'ledger unavailable',
                             'progress timed out', 'progress unavailable', 'no repository', 'settings need setup'):
                    return value
            raise ValueError('metadata')
        return {code: clean(row) for code, row in list(repositories.items())[-5:]
                if re.fullmatch(r'[0-9a-f]{8}', code) and isinstance(row, dict)}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def slot_metrics(cwd=None):
    """Closed numeric projection; unavailable capacity is null, never a fake five."""
    try:
        state = ps.status(cwd)
        limit = state['limit']
        if type(limit) is not int or not 1 <= limit <= 32 or set(state['families']) != set(ps.FAMILIES):
            raise ValueError('slots')
        rows = {}
        for family in ps.FAMILIES:
            row = state['families'][family]
            opened, cap = row['open'], row['cap']
            if (type(opened) is not int or not 0 <= opened <= ps.LEDGER_LIMIT
                    or (cap is not None and (type(cap) is not int or not 1 <= cap <= limit))):
                raise ValueError('slots')
            rows[family] = dict(open=opened, cap=cap)
        if state['source'] not in ('project settings', 'default'):
            raise ValueError('source')
        # The ledger name is a join key, never a label: show only a registered name or a user label.
        scope = state.get('scope')
        code = scope.get('code') if isinstance(scope, dict) else None
        project = canonical_labels(cwd).get(code) if isinstance(code, str) else None
        if not (isinstance(project, str) and re.fullmatch(r'[A-Za-z0-9 ._-]{1,40}', project)):
            project = None
        return dict(parallel_limit=limit, family_slots=rows, parallel_source=state['source'],
                    parallel_project=project)
    except ps.store.SettingsNeedSetup:
        return dict(parallel_limit=None, family_slots=None, parallel_source='settings need setup', parallel_project=None)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return dict(parallel_limit=None, family_slots=None, parallel_source='unknown', parallel_project=None)


def running_metrics(generated, events=(), cwd=None):
    snapshot = ap.empty('snapshot off')
    if fm.enabled() and ap.enabled():
        snapshot = recent_snapshot() or ap.snapshot()
    available = snapshot['reason'] == ''
    processes = snapshot.pop('processes')
    rows, note = [], ''
    ledger = load_ledger()
    if ledger is None:
        note = 'the delegate skill is not installed'
    else:
        try:
            starts, finishes = ledger.load()
            for dispatch_id, start in starts.items():
                if dispatch_id in finishes:
                    continue
                try:
                    age = max(0, (datetime.fromisoformat(generated) - datetime.fromisoformat(start['ts'])).total_seconds() / 60)
                    budget = start.get('budget_min')
                    if type(budget) is not int or budget <= 0:
                        budget = None
                    family = {'claude': 'claude', 'codex': 'codex', 'antigravity': 'agy'}.get(start['agent'])
                    rows.append({**{key: start[key] for key in ('agent', 'model', 'project', 'task', 'ts')},
                        'id': dispatch_id, 'age_min': round(age, 1), 'budget_min': budget,
                        'check_due': budget is not None and age >= budget / 2,
                        'liveness': 'unverified',
                        'no_process_found': available and family is not None and not any(p['family'] == family for p in processes)})
                except (ValueError, TypeError, KeyError):
                    continue
        except (OSError, ValueError, TypeError):
            note = 'ledger could not be read'
    families = {'antigravity': 'agy', 'claude': 'claude', 'codex': 'codex'}
    for process in processes:
        process['not_started_by_coordinator'] = not any(families.get(row['agent']) == process['family'] for row in rows) if not note else False
    return {'open': rows, 'processes': processes, 'snapshot': snapshot, 'ledger_note': note, 'quota': quota_meters(),
            'live': live_sessions([e for e in events if e['event'] not in SESSIONLESS], generated),**slot_metrics(cwd)}


def progress_metrics(events, running, cwd=None):
    if not fm.enabled():
        return None
    # collect owns the wall timer, including configuration and repo_code's local reads.
    # Replace the current repository and retain four other last-written snapshots.
    with_progress = pp.collect(cwd or os.getcwd(), None, events=events, records=load_ledger, repo_code=fm.repo_code)
    if with_progress['reason'] == 'progress off':
        return None
    code = with_progress.pop('repo', None)
    repositories = previous_projects()
    notice = False
    if code is not None:
        with_progress['running_now'] = len(running['processes']) if not running['snapshot']['reason'] else None
        reviews = {}
        for event in sorted(events, key=lambda e: e['ts']):
            if event['repo'] == code and event['event'] == 'review':
                reviews[event['kind']] = event['verdict']
        with_progress['reviews'] = reviews
        with_progress['version'] = pp.installed_version()
        with_progress['updated'] = fm.now().isoformat()
        repositories.pop(code, None)
        repositories[code] = with_progress
        repositories = dict(list(repositories.items())[-5:])
        notice = pp.notice('dashboard', with_progress['version'])
    labels = canonical_labels(cwd)
    for key, row in repositories.items():
        row['label'] = labels.get(key, '')
    result = {'current': code, 'repositories': repositories,
              'active': pp.active_projects(events, repositories, labels, fm.now()),
              'in_progress': sum(row.get('in_progress', 0) for row in repositories.values()), 'notice': notice}
    if code is None:
        result['reason'] = with_progress['reason']
    return result


def canonical_labels(cwd=None):
    """Registered folder names, with the user label of the repository at `cwd` from its own approved settings file.

    Other repositories' labels live in their own folders, so they show their registered names; with no repository
    root the registered names alone are used. host.md is never read for labels.
    """
    labels = pp.registered_projects()
    try:
        root = pp.find_root(cwd if cwd is not None else os.getcwd())
        label = pp.project_label(root) if root is not None else None
        if label:
            labels[pp.repository_code(root)] = label
    except (OSError, ValueError, UnicodeError, TypeError):
        pass
    return labels


def build(days=WEEKS * 7, cwd=None):
    today = datetime.now().astimezone().date()
    start = today - timedelta(days=days - 1)
    consent = fm.read_consent()
    recorded_events = fm.read_events()[0]
    # Command-written events stay out of every session-based number; only their own views read them.
    # A skill or agent line stored under its older `fnl-` name counts under the current name; a retired skill keeps its own.
    events = [{**e, "name": fm.stored_skill_name(e["name"])} if e["event"] == "skill" and fm.stored_skill_name(e["name"]) else
              {**e, "name": fm.agent_name(e["name"])} if e["event"] == "agent" and fm.agent_name(e["name"]) else e
              for e in recorded_events if e["event"] not in SESSIONLESS and local_date(e["ts"]) >= start]
    by_sid = defaultdict(list)
    for e in events:
        by_sid[e["sid"]].append(e)
    why = None if events else (NO_EVENTS if consent else NO_CONSENT)

    covered = missed = excluded = unclassified = with_edits = 0
    cov_week, eligible_week = [0] * WEEKS, [0] * WEEKS
    sessions_week, calls_week = [0] * WEEKS, [0] * WEEKS
    for evs in by_sid.values():
        evs.sort(key=lambda e: e["ts"])
        w = week_of(local_date(evs[0]["ts"]), start)
        if w is not None:
            sessions_week[w] += 1
        # A commit proves a change too: agents often write files through the shell, which no edit hook sees.
        edit = next((e["ts"] for e in evs if e["event"] in ("first_edit", "commit")), None)
        if edit is None:
            continue
        with_edits += 1
        starts = [e for e in evs if e["event"] == "session_start"]
        if any(e["dispatch"] for e in starts):
            excluded += 1
        elif not starts:
            unclassified += 1
        else:
            routed = next((e["ts"] for e in evs if e["event"] == "router" or (e["event"] == "skill" and e["name"] == ROUTER_SKILL)), None)
            hit = routed is not None and routed <= edit
            covered, missed = covered + hit, missed + (not hit)
            w = week_of(local_date(edit), start)
            if w is not None:
                eligible_week[w] += 1
                cov_week[w] += hit
    eligible = covered + missed

    uses = Counter((e["event"], e["name"]) for e in events if e["event"] in ("skill", "agent"))
    for e in events:
        if e["event"] in ("skill", "agent"):
            w = week_of(local_date(e["ts"]), start)
            if w is not None:
                calls_week[w] += 1
    use = [{"name": n, "kind": k, "count": c} for (k, n), c in sorted(uses.items(), key=lambda x: (-x[1], x[0][1]))[:10]]

    skill_names = {n for (k, n) in uses if k == "skill"}
    sizes = {n: (SKILLS / n / "SKILL.md").stat().st_size // 4 for n in skill_names if (SKILLS / n / "SKILL.md").is_file()}
    loads = Counter({n: c for (k, n), c in uses.items() if k == "skill" and n in sizes})
    sessions_loading = len({e["sid"] for e in events if e["event"] == "skill" and e["name"] in sizes})
    load = None
    if loads:
        top = sorted(loads, key=lambda n: -sizes[n] * loads[n])[:6]
        load = {"estimate": True, "avg_tokens_per_session": round(sum(sizes[n] * loads[n] for n in loads) / max(sessions_loading, 1)),
                "top": [{"name": n, "tokens": sizes[n], "loads": loads[n]} for n in top]}

    verdicts = defaultdict(list)
    for e in events:
        if e["event"] == "review":
            verdicts[(e["repo"], e["pr"])].append((e["ts"], e["verdict"]))
    groups = {key: sorted(v) for key, v in verdicts.items()}
    newest = sorted(groups.items(), key=lambda x: x[1][0][0], reverse=True)
    labels = canonical_labels(cwd)
    reviews =[{"repo": "repo-" + repo, "label": labels.get(repo, "repo " + repo[:4]),
                "pr": pr, "verdicts": [v for _, v in vs]} for (repo, pr), vs in newest[:REVIEWS_SHOWN]]
    review_stats = {"total": len(groups), "reworked": sum(any(v == "REWORK" for _, v in vs) for vs in groups.values())}
    depth = {d: [0, 0] for d in fm.DEPTHS}
    for e in events:
        if e["event"] != "router":
            continue
        after = [(vs[0][0], vs) for (repo, _), vs in groups.items() if repo == e["repo"] and vs[0][0] >= e["ts"]]
        if after:
            vs = min(after)[1]
            depth[e["depth"]][0] += 1
            depth[e["depth"]][1] += any(v == "REWORK" for _, v in vs)
    depth_rows = [{"depth": d, "receipts": r, "reworked": w} for d, (r, w) in depth.items() if r]

    per_day = Counter(local_date(e["ts"]).isoformat() for e in events)
    activity = [{"date": (start + timedelta(days=i)).isoformat(), "count": per_day.get((start + timedelta(days=i)).isoformat(), 0)} for i in range(days)]

    delegation, first_pass, fp_week, runs, handed_off = None, None, [None] * WEEKS, 0, None
    ledger_note = "the delegate skill is not installed"
    route_rows, has_judge_route, away, ledger, starts = [], False, None, None, {}
    if LEDGER.exists():
        try:
            usage_start = min((local_date(e["ts"]) for e in events), default=None)
            ledger = load_ledger()
            delegation, first_pass, fp_week, runs, handed_off = ledger_metrics(ledger, start, usage_start)
            starts, _ = ledger.load()
            has_judge_route = any(s.get("route_by") == "judge" and s["ts"][:10] >= start.isoformat()
                                  for s in starts.values())
            route_rows = [{"route_by": r["route_by"], "runs": r["n"], "first_pass": r["first_pass"], "small": r["n"] < 5}
                          for r in ledger.summary_rows(keys=("route_by",), since=start.isoformat())
                          if r["route_by"] in ("judge", "table")]
            # The away view: counts per lease only; the ledger holds no question or option text.
            away = ledger.away_rows(since=start.isoformat()) if hasattr(ledger, "away_rows") else None
            ledger_note = "%d runs" % runs if runs else NO_FINISHED
        except Exception:
            delegation, ledger_note = None, LEDGER_UNREADABLE
    # These dashboard metrics are published only with metrics consent and FNL_METRICS not off.
    # A failure in one builder leaves only that view empty.
    scorecard = quota_spend = merge_gate = heavy_jobs = throughput = None
    metrics_on = fm.enabled()
    off_reason = None if metrics_on else (METRICS_OFF if os.environ.get("FNL_METRICS", "").lower() == "off" else NO_CONSENT)
    if metrics_on:
        # The P1 readers go through the tolerant reader, so both blocks still publish when load() or
        # summary_rows() raised above on a malformed line (quota_spend then counts it as unreadable).
        if ledger is not None:
            try:
                scorecard = scorecard_metrics(ledger, start)
            except Exception:
                scorecard = None
            try:
                quota_spend = quota_spend_metrics(ledger, start)
            except Exception:
                quota_spend = None
        try:
            merge_gate = merge_gate_metrics(recorded_events, start)
        except Exception:
            merge_gate = None
        try:
            heavy_jobs = heavy_job_metrics(recorded_events, today)
        except Exception:
            heavy_jobs = None
        try:
            throughput = throughput_metrics(recorded_events, starts, start, today)
        except Exception:
            throughput = None

    missing = {}
    for key in ("activity", "router", "use", "load"):
        if why:
            missing[key] = why
    if events and not eligible:
        missing["router"] = "no session with an edit in this period"
    if events and not use:
        missing["use"] = "no skill or agent of this plugin used in this period"
    if events and not load:
        missing["load"] = "no skill of this plugin loaded in this period" if not skill_names else "skill files not found beside the status skill (install the whole plugin)"
    if not depth_rows:
        missing["depth"] = why or "no router receipt followed by a pull request review yet"
    if not reviews:
        missing["reviews"] = why or "no review comment recorded yet"
    if not delegation:
        missing["delegation"] = ledger_note
    if scorecard is None:
        missing["scorecard"] = off_reason or ledger_gap(ledger_note)
    if quota_spend is None:
        missing["quota_spend"] = off_reason or ledger_gap(ledger_note)
    if merge_gate is None:
        missing["merge_gate"] = off_reason or why or "no merge check recorded yet"
    if heavy_jobs is None:
        missing["heavy_jobs"] = off_reason or why or "no heavy job recorded in 14 days"
    if throughput is None:
        missing["throughput"] = off_reason or "no readable merged PR sample in this period"

    unverified = Counter()
    for row in delegation or []:
        unverified[row["agent"]] += row["accepted_unverified"]
    generated = fm.now().isoformat(timespec="seconds")
    running = running_metrics(generated, recorded_events, cwd)
    return {
        "progress": progress_metrics(events, running, cwd),
        "generated": generated,
        "freshness": freshness(events, generated),
        "running": running,
        "period": {"from": start.isoformat(), "to": today.isoformat(), "days": days},
        "sessions": {"total": len(by_sid), "with_edits": with_edits, "dispatch": excluded, "unclassified": unclassified},
        "errors": fm.errors_count(), "missing": missing,
        "kpi": {"router_coverage": ratio(covered, eligible), "sessions": len(by_sid) if events else None,
                "calls": sum(uses.values()) if events else None, "first_pass": first_pass,
                "spark": {"router_coverage": [ratio(c, n) for c, n in zip(cov_week, eligible_week)] if eligible else None,
                          "sessions": sessions_week if events else None, "calls": calls_week if events else None,
                          "first_pass": fp_week if first_pass is not None else None}},
        "router": {"covered": covered, "missed": missed, "excluded": excluded, "unclassified": unclassified, "eligible": eligible} if eligible else None,
        "use": use or None, "load": load, "depth": depth_rows or None, "delegation": delegation or None, "away": away or None, "kept": kept_metrics(events, by_sid, handed_off),
        "relays": relay_metrics(events),
        "accepted_unverified": [{"agent": agent, "count": count} for agent, count in sorted(unverified.items())],
        "judge": judge_metrics(events, route_rows, has_judge_route, ledger_note),
        "scorecard": scorecard, "quota_spend": quota_spend, "merge_gate": merge_gate, "heavy_jobs": heavy_jobs,
        "throughput": throughput,
        "reviews": reviews or None, "review_stats": review_stats if groups else None, "activity": activity if events else None,
        "sources": [
            {"name": "hooks", "ok": bool(events), "note": "%d events" % len(events) if events else (why or "")},
            {"name": "consent", "ok": consent is not None,
             "note": "given %s, kept %d days" % (consent["date"], consent["retention_days"]) if consent else "not given"},
            {"name": "ledger", "ok": bool(runs), "note": ledger_note},
        ],
    }


def js_text(data):
    """data.js: one assignment, ASCII only, with characters that could end or break a script escaped."""
    body = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return "window.FNL_DATA = " + body + ";\n"


LOCK_WAIT = 3.0  # seconds a run waits for a rebuild in progress; under the hook's 4 s (tool call) and 8 s (stop) timeouts
LOCK_POLL = 0.05


def take_lock(path, wait=None):
    """The descriptor holding the rebuild lock, or None when it stays held for `wait` seconds or cannot be used.

    The operating system owns the lock and drops it when the process ends, so a killed rebuild leaves nothing to
    clean up. The file is created with NOFOLLOW and mode 0600, must be a regular file, and is never removed (not
    even by purge): removing it while a holder has it would let a second process lock a new file. Windows has no
    fcntl and uses msvcrt; that path is untested."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | fm.NOFOLLOW | getattr(os, "O_NONBLOCK", 0), 0o600)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        deadline = time.monotonic() + (LOCK_WAIT if wait is None else wait)
        while True:
            try:
                try:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except ImportError:
                    import msvcrt
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return fd
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(LOCK_POLL)
    except OSError:
        os.close(fd)
        return None


def cmd_run(args):
    """Rebuild one run at a time. A run waits for one in progress and then rebuilds, so the run that reads the events last
    publishes last and the files never go back to an older snapshot. A throttled run skips when data.js is fresh once it
    holds the lock, which is also how two hooks that both passed the cheap age check end up rebuilding once."""
    folder = fm.ensure_dir(fm.state_dir(), follow=True)
    held = take_lock(folder / "refresh.lock")
    if held is None:
        if args.open and (folder / "dashboard.html").exists():  # a rebuild is under way; the page still opens
            print("dashboard %s · a rebuild is already running" % (folder / "dashboard.html"))
            webbrowser.open((folder / "dashboard.html").as_uri())
        return
    try:
        # Hooks supply --cwd/--throttle and never request registration. Register
        # before the throttle so an explicit status invocation names the repo.
        if getattr(args, "register_here", False) is True and not getattr(args, "cwd", None) and fm.enabled():
            pp.register_here(os.getcwd())
        if args.throttle is not None and (folder / "data.js").exists() and \
                fm.now().timestamp() - (folder / "data.js").stat().st_mtime < args.throttle and not newer_ledger(folder / "data.js"):
            return
        publish(folder, args)
    finally:
        os.close(held)  # closing the descriptor releases the lock


def publish(folder, args):
    target = folder / "data.js"
    data = build(cwd=args.cwd) if getattr(args, "cwd", None) else build()
    fm.atomic_write(target, js_text(data))
    fm.atomic_write(folder / "dashboard.js", PAGE.with_suffix(".js").read_bytes())
    fm.atomic_write(folder / "dashboard.html", PAGE.read_bytes())
    miss = sorted(data["missing"])
    last = fm.errors_last()
    print("dashboard %s · %s to %s · sessions %d · unclassified %d · writer errors %d%s%s" % (
        folder / "dashboard.html", data["period"]["from"], data["period"]["to"], data["sessions"]["total"],
        data["sessions"]["unclassified"], data["errors"], " (latest: %s)" % last if last else "",
        " · missing: " + ", ".join(miss) if miss else ""))
    if args.open:
        webbrowser.open((folder / "dashboard.html").as_uri())


def cmd_consent(args):
    if args.revoke:
        if not args.yes:
            sys.exit("consent: pass --yes once the user has confirmed")
        try:
            with fm.dr.data_folder("state") as folder:
                os.unlink("consent.json", dir_fd=folder)
        except FileNotFoundError:
            pass
        except ValueError:
            sys.exit("consent: invalid data root; nothing recorded")
        print("consent withdrawn: nothing is recorded until consent is given again")
        return
    if args.retention is None:
        sys.exit("consent: pass --retention DAYS, or --revoke")
    try:
        fm.write_consent(args.retention)
    except ValueError:
        sys.exit("consent: invalid data root; nothing recorded")
    print("consent recorded: events kept %d days" % args.retention)


def cmd_purge(args):
    if not args.yes:
        sys.exit("purge: pass --yes once the user has confirmed")
    # Each store is attempted on its own, so a failure in one never skips another or its warning.
    removed, incomplete = 0, []
    try:
        removed += fm.purge_store()  # events, markers, error and dashboard files
    except Exception:
        incomplete.append("purge: events in the state folder not fully purged; run purge again")
    for purge, line in ((fm.purge_tickets, "purge: ticket folder not fully purged; run purge again"),
                        (fm.purge_test_runs, "purge: kept test batches not fully purged; run purge again"),
                        (fm.purge_canonical,
                         "purge: events in the default state folder not fully purged; run purge again")):
        try:
            count, complete = purge()
            removed += count
        except Exception:
            complete = False
        if not complete:
            incomplete.append(line)
    try:
        with fm.dr.data_folder("state") as folder:
            fcntl.flock(folder, fcntl.LOCK_EX)
            os.unlink("projects.json", dir_fd=folder)
            removed += 1
    except (OSError, ValueError):
        pass
    print("purge: removed %d files" % removed)
    for line in incomplete:
        print(line)


def is_plugin_root(folder):
    """True when folder holds the finolabs-vibecode manifest and the hook script, so a path in some other tree is never written to the user's config."""
    try:
        manifest = json.loads((folder / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and manifest.get("name") == "finolabs-vibecode" and (folder / "scripts/metrics_hook.py").is_file()


def reject_constant(name):
    raise ValueError("%s is not valid JSON" % name)


def antigravity_group(script):
    def command(event):
        return "python3 -I %s --host antigravity --event %s" % (shlex.quote(str(script)), event)
    return {"SessionStart": [{"type": "command", "command": command("session_start"), "timeout": 10}],
            "PostToolUse": [{"matcher": AGY_TOOLS, "hooks": [{"type": "command", "command": command("post_tool_use"), "timeout": 5}]}]}


def cmd_antigravity_hook(args):
    """Merge one hook group into the user's Antigravity hooks.json, keeping every other group and a backup of the file."""
    if not args.yes:
        sys.exit("antigravity-hook: pass --yes once the user has confirmed the change to their hooks file")
    script = HERE.parents[2] / "scripts/metrics_hook.py"
    if not args.remove and not is_plugin_root(script.parent.parent):
        sys.exit("antigravity-hook: this skill is not inside the finolabs-vibecode plugin (no .claude-plugin/plugin.json named finolabs-vibecode "
                 "beside scripts/metrics_hook.py); install the whole plugin. Nothing changed.")
    path = Path(args.config).expanduser().resolve()  # a symlinked file is edited in place, not replaced by a regular file
    try:
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant) if path.exists() else {}
    except (OSError, ValueError) as error:
        sys.exit("antigravity-hook: cannot read %s as JSON (%s); nothing changed" % (path, error))
    if not isinstance(data, dict):
        sys.exit("antigravity-hook: %s is not a JSON object; nothing changed" % path)
    if args.remove:
        if HOOK_GROUP not in data:
            print("antigravity-hook: no %s group in %s" % (HOOK_GROUP, path))
            return
        data.pop(HOOK_GROUP)
    else:
        data[HOOK_GROUP] = antigravity_group(script.resolve())
    try:
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        text.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate escape in the user's file cannot be written as UTF-8
        text = json.dumps(data, indent=2) + "\n"
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".finolabs-backup-" + fm.now().strftime("%Y%m%d-%H%M%S-%f")))
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    fm.atomic_write(path, text)
    os.chmod(path, mode)
    print("antigravity-hook: %s the %s group in %s" % ("removed" if args.remove else "set", HOOK_GROUP, path))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="write data.js and dashboard.html")
    run.add_argument("--register-here", action="store_true", help="name this repository locally after metrics consent")
    run.add_argument("--open", action="store_true", help="show the page in the default browser")
    run.add_argument("--throttle", type=float, metavar="SECONDS", help="skip when data.js is newer than this")
    run.add_argument("--cwd", help="repository working folder supplied by a session hook")
    run.set_defaults(func=cmd_run)
    consent = sub.add_parser("consent", help="record consent and retention")
    consent.add_argument("--retention", type=int, choices=fm.RETENTIONS)
    consent.add_argument("--revoke", action="store_true", help="withdraw consent; recording stops, recorded events stay until purge")
    consent.add_argument("--yes", action="store_true", help="confirm consent withdrawal")
    consent.set_defaults(func=cmd_consent)
    purge = sub.add_parser("purge", help="delete recorded events and the dashboard files")
    purge.add_argument("--yes", action="store_true")
    purge.set_defaults(func=cmd_purge)
    agy = sub.add_parser("antigravity-hook", help="add or remove the hook group in the user's Antigravity hooks.json")
    agy.add_argument("--config", default="~/.gemini/config/hooks.json")
    agy.add_argument("--remove", action="store_true")
    agy.add_argument("--yes", action="store_true")
    agy.set_defaults(func=cmd_antigravity_hook)
    args = parser.parse_args()
    if args.command == "run":
        # Detached hooks have no parent timeout. This wall-clock watchdog also
        # covers lock waits and blocked I/O; process exit releases the OS lock.
        cap = threading.Timer(20, os._exit, args=(0,))
        cap.daemon = True
        cap.start()
        try:
            args.func(args)
        finally:
            cap.cancel()
    else:
        args.func(args)


if __name__ == "__main__":
    main()
