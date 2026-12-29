"""Scorecard v0: plan §8's metrics, computed from the results store, never typed by hand.

v0 measures what the store already holds and names, for every other metric, the item that will
make it measurable. A metric is never shown as zero when it was not measured.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from qqresults import compat, failures
from qqresults.model import FailureKind, Run, RunKind, Verdict, VerdictStatus
from qqresults.store import FileStore, RunFilter

VERIFYING = (RunKind.PRESUBMIT.value, RunKind.GATE.value, RunKind.POSTSUBMIT.value)


def red(run: Run, v: Verdict) -> bool | None:
    """Whether a run counts as red on the scorecard; None when it says nothing.

    A run with test results is red when its verdict failed. A run without any (a repo whose only
    check is a typecheck, or a job that broke before its tests) is red only when the job itself
    failed. A cancelled job (superseded by a newer push) says nothing.
    """
    if run.job_status == "cancelled":
        return None
    if run.results_found and v.counts:
        return not v.passed
    if run.job_status == "failure":
        return True
    if run.job_status == "success":
        return False
    return None   # no results and no job status: unknown, not counted


@dataclass
class Metric:
    name: str
    target: str
    value: float | None = None
    unit: str = ""
    detail: str = ""
    waiting_on: str = ""
    extra: dict[str, float] = field(default_factory=dict)   # e.g. p90 next to a p50 value       # why it is not measured yet, naming the item that will measure it

    @property
    def measured(self) -> bool:
        return self.value is not None


@dataclass
class Scorecard:
    generated_at: str
    since: str
    until: str
    repos: dict[str, list[Metric]] = field(default_factory=dict)
    not_measured: list[Metric] = field(default_factory=list)
    skipped: int = 0           # stored records that did not read and were left out
    collect: dict | None = None   # collect_status() of the collect before it, when given
    compat: dict | None = None    # compat.table(): the compatibility check's latest verdicts
    org: list[Metric] = field(default_factory=list)   # org_metrics(): read from other writers
    config_warnings: list[str] = field(default_factory=list)   # infra-config fallbacks this run

    def to_dict(self) -> dict:
        return asdict(self)


def parse_time(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def fmt_time(t: dt.datetime) -> str:
    return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _percentile(values: list[float], pct: int) -> float:
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[pct - 1]


def job_key(run: Run) -> str:
    """The run's id without its attempt number, so attempts of one job share a key."""
    parts = run.id.split("/")
    if run.backend == "github" and len(parts) >= 6 and parts[4] == str(run.attempt):
        return "/".join(parts[:4] + parts[5:])   # github/<owner>/<repo>/<run>/<attempt>/<job>[/name]
    return run.id


def workflow_key(run: Run) -> str:
    """The GitHub workflow run (one merge-group entry, all attempts) a job belongs to; else the
    run itself."""
    parts = run.id.split("/")
    if run.backend == "github" and len(parts) >= 6 and parts[4] == str(run.attempt):
        return "/".join(parts[:4])           # github/<owner>/<repo>/<run>
    return run.id


def gate_time(runs: list[tuple[Run, Verdict]]) -> Metric:
    """Queue entry to a green verdict, one sample per gate workflow run.

    All attempts of a run are one sample: "re-run failed jobs" makes an attempt that holds only
    the re-run jobs, and the wait counts from the first queue entry. A run is green when the
    latest attempt of each of its jobs is (red() as everywhere else; a job that says nothing,
    such as a cancelled one, is ignored), at the last of those jobs' finish. Red runs never
    reached green and are not counted.

    A job's queue time counts only when it precedes that job's own finish, so one job's bad clock
    cannot stretch its run's wait; collect also refuses one more than 24 h before GitHub created
    the workflow run (backends/github.py).
    """
    m = Metric("Gate time-to-green", "P1: p50 under 15 min, p90 under 30 min", unit="min")
    groups: dict[str, list[tuple[Run, Verdict]]] = {}
    for r, v in runs:
        if r.kind == RunKind.GATE:
            groups.setdefault(workflow_key(r), []).append((r, v))
    waits, red_runs, untimed, silent, late = [], 0, 0, 0, 0
    for jobs in groups.values():
        latest: dict[str, tuple[Run, Verdict]] = {}
        for r, v in jobs:
            if red(r, v) is None:             # a cancelled retry does not hide a red attempt
                continue
            k = job_key(r)
            if k not in latest or (r.attempt, r.finished_at) > (latest[k][0].attempt,
                                                                latest[k][0].finished_at):
                latest[k] = (r, v)
        states = [red(r, v) for r, v in latest.values()]
        if any(states):
            red_runs += 1
            continue
        if not states:
            silent += 1                       # every job cancelled or unknown
            continue
        stamped = [(parse_time(r.queued_at), r) for r, _ in jobs if r.queued_at]
        queued = [q for q, r in stamped if not r.finished_at or q <= parse_time(r.finished_at)]
        if stamped and not queued:
            late += 1                         # every queue time is after its job finished
            continue
        finished = [parse_time(r.finished_at) for (r, v), s in zip(latest.values(), states)
                    if s is False and r.finished_at]
        if not queued or not finished:
            untimed += 1
            continue
        waits.append((max(finished) - min(queued)).total_seconds() / 60)
    minutes = [w for w in waits if w >= 0]   # a clock or input error is not a negative wait
    dropped = len(waits) - len(minutes) + late
    notes = [note for n, note in [
        (red_runs, f"{red_runs} red gate run(s) not counted"),
        (untimed, f"{untimed} green run(s) without a queue time"),
        (silent, f"{silent} run(s) with no verdict (cancelled or unknown)"),
        (dropped, f"{dropped} run(s) queued after they finished, skipped")] if n]
    if not minutes:
        m.detail = "; ".join(notes)
        if untimed or not notes:
            m.waiting_on = "V0-GAT-04 records queue-entry time on gate runs"
        return m
    m.value = round(_percentile(sorted(minutes), 50), 1)
    m.extra = {"p50": m.value, "p90": round(_percentile(sorted(minutes), 90), 1)}
    m.detail = "; ".join([f"p50 {m.value} / p90 {m.extra['p90']} over {len(minutes)} green "
                          f"gate run{'s' if len(minutes) != 1 else ''}", *notes])
    return m


def push_before(run: Run) -> str:
    """The commit main was at before the push a post-submit run tested, or "" when unknown.

    The GitHub backend records a push's `before` as the run's base_commit; a scheduled or
    dispatched run has none, and a value like "<sha>^1" or the all-zero sha names no push.
    """
    b = run.base_commit
    return b if b and "^" not in b and b.strip("0") else ""


def push_order(befores: dict[str, str]) -> list[str] | None:
    """Commits in main's push order (each push goes from its before to its after), or None
    when the runs do not link every commit into one chain (a commit with no before after the
    first, two pushes from one commit, or a push the store has no run of)."""
    after: dict[str, str] = {}
    for commit, before in befores.items():
        if before in befores:
            if before in after:
                return None                    # a force push: two pushes from one commit
            after[before] = commit
    roots = [c for c, b in befores.items() if b not in befores]
    if len(roots) != 1:
        return None
    order = roots
    while order[-1] in after:
        order.append(after[order[-1]])
    return order if len(order) == len(befores) else None


def main_red(runs: list[tuple[Run, Verdict]], since: dt.datetime, until: dt.datetime) -> Metric:
    """Minutes main spent red: from the first red post-submit commit to the next green one.

    Commits are taken in main's push order (before -> after), so a slow green job on an older
    commit cannot end a red that a newer commit started. When the stored runs do not link the
    commits into one chain, they are ordered by when their jobs finished, and the detail says so.
    Only runs inside the window are read, so a red that began before it counts from the window's
    first red run. TODO(expert): carry main's state across the window edge.
    """
    m = Metric("Main-red time", "under 60 min/week", unit="min/week")
    commits: dict[str, dict[str, tuple[Run, Verdict]]] = defaultdict(dict)
    befores: dict[str, set[str]] = defaultdict(set)
    for r, v in runs:
        if r.kind != RunKind.POSTSUBMIT:
            continue
        befores[r.commit].add(push_before(r))  # a cancelled run still links the chain
        if not r.finished_at or red(r, v) is None:
            continue
        # A re-run of a failed job replaces it: keep only the latest attempt of each job.
        jobs = commits[r.commit]
        key = job_key(r)
        if key not in jobs or (r.attempt, r.finished_at) > (jobs[key][0].attempt, jobs[key][0].finished_at):
            jobs[key] = (r, v)
    if not commits:
        if stored := sum(1 for r, _ in runs if r.kind == RunKind.POSTSUBMIT):
            m.detail = unknown(stored, RunKind.POSTSUBMIT.value)
        else:
            m.waiting_on = "post-submit runs that store results (the sink on each repo's main)"
        return m
    # A commit is red as soon as its first job fails, and green once its last job has passed.
    states = {}
    for commit, jobs in commits.items():
        reds = [parse_time(r.finished_at) for r, v in jobs.values() if red(r, v)]
        states[commit] = ((min(reds), False) if reds
                          else (max(parse_time(r.finished_at) for r, _ in jobs.values()), True))
    chain = None
    if all(len(b) == 1 for b in befores.values()):   # else one commit was pushed from two
        chain = push_order({c: b.pop() for c, b in befores.items()})
    if chain:
        ordered = [states[c] for c in chain if c in states]
    else:
        ordered = sorted(states.values())
    red_since = None
    total = 0.0
    for at, green in ordered:
        if not green:   # the streak starts at its earliest red, which may be a newer commit's
            red_since = at if red_since is None else min(red_since, at)
        elif green and red_since is not None:
            # A newer commit's green may land before an older one's red: main was not red then.
            total += max((at - red_since).total_seconds(), 0)
            red_since = None
    if red_since is not None:
        total += (until - red_since).total_seconds()
    weeks = max((until - since).total_seconds() / (7 * 86400), 1 / 7)
    m.value = round(max(total, 0) / 60 / weeks, 1)
    m.detail = (f"{len(ordered)} post-submit commits"
                + ("" if chain else "; push chain unknown, ordered by job finish time")
                + ("; main is red now" if red_since else ""))
    return m


def flake_rate(runs: list[tuple[Run, Verdict]]) -> Metric:
    """Runs that passed only on retry: a FLAKY test inside the run (V0-TST-03), or a job that
    failed and then passed when re-run on the same commit (a later attempt)."""
    m = Metric("Flake rate", "under 1%", unit="%")
    stored = [(r, v) for r, v in runs if r.kind in VERIFYING]
    verifying = [(r, v) for r, v in stored if red(r, v) is not None]
    if not verifying:
        if stored:
            m.detail = unknown(len(stored), "presubmit, gate and post-submit")
        else:
            m.waiting_on = "presubmit, gate or post-submit runs in the store"
        return m
    attempts: dict[tuple[str, str], list[tuple[Run, Verdict]]] = defaultdict(list)
    for r, v in verifying:
        attempts[(job_key(r), r.commit)].append((r, v))
    flaky = 0
    for tries in attempts.values():
        tries.sort(key=lambda rv: rv[0].attempt)
        rerun_fixed = len(tries) > 1 and red(*tries[0]) and not red(*tries[-1])
        in_run = any(v.counts.get(VerdictStatus.FLAKY.value) or v.counts.get(VerdictStatus.KNOWN_FLAKY.value)
                     for _, v in tries)
        flaky += bool(rerun_fixed or in_run)
    m.value = round(100 * flaky / len(attempts), 2)
    m.detail = f"{flaky} of {len(attempts)} runs passed only on retry"
    return m


def unknown(stored: int, what: str) -> str:
    """The detail of a metric whose runs are stored but say nothing (cancelled or unknown)."""
    return (f"{stored} {what} runs stored, status unknown (cancelled, or no test results and no "
            "job status)")


def pass_rate(runs: list[tuple[Run, Verdict]], kind: str, name: str) -> Metric:
    m = Metric(name, "measured", unit="%")
    of_kind = [red(r, v) for r, v in runs if r.kind == kind]
    counted = [x for x in of_kind if x is not None]
    if not counted:
        if of_kind:
            m.detail = unknown(len(of_kind), kind)
        else:
            m.waiting_on = f"{kind} runs in the store"
        return m
    passed = counted.count(False)
    m.value = round(100 * passed / len(counted), 1)
    m.detail = f"{passed} of {len(counted)} {kind} runs passed"
    if len(counted) < len(of_kind):
        m.detail += f" ({len(of_kind) - len(counted)} cancelled or unknown not counted)"
    return m


# Plan §8's "failures fully recorded" counts held canaries, canary rollbacks, auto-reverts and
# fuzz findings. A red run is recorded too, but is not one of them.
RECORDED_KINDS = (FailureKind.CANARY_HELD.value, FailureKind.CANARY_ROLLBACK.value,
                  FailureKind.AUTO_REVERT.value, FailureKind.FUZZ.value)


# The one planted record that .github/workflows/failure-demo.yml reports and closes on every run
# (V0-TST-04's done-when). It is fixed here, by id, rather than marked by whoever reports it, so no
# pipeline can take its own open records out of the count.
DEMO_RECORDS = frozenset({
    failures.failure_id(FailureKind.CANARY_HELD.value, "quirq-ai/test-pipelines",
                        "planted-canary-demo-v0"),
})


def failures_recorded(states) -> Metric:
    """The share of failure records that link culprit, fix and covering test. Red runs and the
    planted demo record (DEMO_RECORDS) are left out. A security record (every fuzz finding) is
    stored without its values, so it is counted by id: its links are stored as withheld, which
    count as linked."""
    m = Metric("Failures fully recorded", "100%", unit="%")
    red_runs = sum(1 for st in states if st.record.kind not in RECORDED_KINDS)
    demos = sum(1 for st in states if st.record.kind in RECORDED_KINDS
                and st.record.id in DEMO_RECORDS)
    counted = {st.record.id: st for st in states
               if st.record.kind in RECORDED_KINDS and st.record.id not in DEMO_RECORDS}
    notes = [note for n, note in [(red_runs, f"{red_runs} red-run record(s) not counted"),
                                  (demos, f"{demos} demo record(s) not counted")] if n]
    note = f" ({'; '.join(notes)})" if notes else ""
    if not counted:
        m.waiting_on = ("held canary, rollback, auto-revert or fuzz records in the window "
                        "(none opened)" + note)
        return m
    closed = sum(1 for st in counted.values() if st.closed)
    withheld = sum(1 for st in counted.values() if st.security)
    m.value = round(100 * closed / len(counted), 1)
    m.detail = f"{closed} of {len(counted)} records link culprit, fix and covering test" + note
    if withheld:
        m.detail += f"; {withheld} security record(s) counted by id, their links withheld"
    return m


def missing_results(runs: list[tuple[Run, Verdict]]) -> Metric:
    m = Metric("Runs with no test results", "0", unit="runs")
    verifying = sum(1 for r, _ in runs if r.kind in VERIFYING)
    if not verifying:            # no runs is not zero runs without results
        m.waiting_on = "presubmit, gate or post-submit runs in the store"
        return m
    m.value = sum(1 for r, v in runs if r.kind in VERIFYING
                  and not (r.results_found and v.counts) and r.job_status != "cancelled")
    m.detail = (f"of {verifying} presubmit, gate and post-submit runs; a repo with no test "
                "reports (only a typecheck, say) shows up here, not as red")
    return m


# Plan §8 metrics this version cannot measure yet, and the work items (quirq-infra v0.md and
# v1.md) that will measure them.
NOT_MEASURED = [
    ("Repos behind the gate", "100% by end of P1", "V0-ORG-03 merge queue and V0-ONB-01/02 manifests"),
    ("Landed on a green merge result", "100% (enforced)", "V0-ORG-03 merge queue: gate runs on merge-group SHAs"),
    ("Time to revert a culprit", "mean under 30 min", "V0-GAR-03 auto-revert"),
    ("Expired quarantines", "0", "V1-TST-01 flake quarantine with expiry"),
    ("Cache hit rate", "at least 90% (P3+)", "V0-RBE-02 action cache with hit counters (V1-RBE-01 shared cache)"),
    ("Reproducibility", "100% of deterministic targets", "V1-TCH-01 reproducibility check"),
    ("Pinned and mirrored deps", "100%", "V0-SYN-03 pin check and V1-SYN-01 mirroring policy"),
    ("Release cadence", "canary daily", "V0-REL-03 daily canary"),
    ("Unattended canary days", "14 in a row by P5", "V0-REL-03 daily canary"),
    ("Canary hold or rollback time", "under 15 min", "V0-REL-03 daily canary and V1-REL-01 soak with health signals"),
    ("Postmortem action items closed", "at least 90%", "TODO(suraj): no item yet"),
    ("Fuzz finding turnaround", "under 24 h", "V1-REC-03 and V1-REC-04 fuzzing"),
    ("Intervention rate", "falling every month", "TODO(suraj): no item yet"),
    ("CI cost per landed change", "measured against the V0-ORG-04 ceiling", "V0-ORG-04 compute ceiling and billing data"),
]


PRECISION_SCHEMA = "qq-gardener-precision/1"
ROLLBACK_SCHEMA = "qq-rollback-time/1"
ROLLBACK_BUDGET_S = 600
_RFC3339_Z = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z")


def _read_json(path: Path) -> tuple[dict | None, str]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, ""
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return None, f"{path.name} does not read ({type(e).__name__})"
    return (doc, "") if isinstance(doc, dict) else (None, f"{path.name} is not an object")


def revert_precision(path: Path | None) -> Metric:
    """V1-GAR-02, from the gardener's ledger branch summary/precision.json: confirmed reverts over
    judged ones (confirmed + wrong), over all failure types. Not measured while the file is
    missing, unreadable, of another schema, or no revert has been judged yet."""
    m = Metric("Revert precision", "at least 90%", unit="%",
               waiting_on="V1-GAR-02 revert precision (gardener ledger summary/precision.json)")
    if path is None:
        m.detail = "not read"
        return m
    doc, why = _read_json(path)
    if doc is None:
        m.detail = why or "no summary/precision.json on the gardener's ledger branch yet"
        return m
    if doc.get("schema") != PRECISION_SCHEMA:
        m.detail = f"schema is not {PRECISION_SCHEMA}: the scorecard needs updating"
        return m
    c = (doc.get("by_kind") or {}).get("all") if isinstance(doc.get("by_kind"), dict) else None
    try:   # closed (never landed) and expired (no verdict in 14 days) are counted apart
        confirmed, wrong, pending = (int(c[k]) for k in ("confirmed", "wrong", "pending"))
        closed, expired = (int(c.get(k, 0)) for k in ("closed", "expired"))
    except (TypeError, KeyError, ValueError, AttributeError):
        m.detail = "by_kind.all is malformed"
        return m
    judged = confirmed + wrong
    m.detail = (f"{confirmed} confirmed, {wrong} wrong, {pending} pending"
                + "".join(f", {n} {k}" for k, n in (("closed", closed), ("expired", expired)) if n))
    if judged:
        m.value = round(100 * confirmed / judged, 1)
        m.waiting_on = ""
    return m


def rollback_time(folder: Path | None) -> Metric:
    """V0-REL-02, from release's release-state rollbacks/*.json (qq-rollback-time/1): the newest
    drill's seconds against the 10-minute budget, with the median of every rollback beside it.
    Not measured until a drill has run."""
    m = Metric("Rollback time", f"under {ROLLBACK_BUDGET_S // 60} min (drill)", unit="s",
               waiting_on="V0-REL-02 channel rollback drill (release rollbacks/ records)")
    if folder is None:
        m.detail = "not read"
        return m
    docs, bad = [], 0
    for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        doc, _ = _read_json(p)
        try:
            if doc is None or doc.get("schema") != ROLLBACK_SCHEMA:
                raise ValueError
            seconds = float(doc["seconds"])
            if (not math.isfinite(seconds) or seconds < 0
                    or not _RFC3339_Z.fullmatch(str(doc.get("finished_at")))):
                raise ValueError
            docs.append((doc["finished_at"], str(doc.get("trigger", "")), seconds))
        except (KeyError, TypeError, ValueError):
            bad += 1
    notes = [f"{bad} record(s) did not read"] if bad else []
    if not docs:
        m.detail = "; ".join(notes + ["no rollback recorded yet"])
        return m
    docs.sort()
    notes.append(f"median {statistics.median(s for _, _, s in docs):g} s over {len(docs)} rollback(s)")
    drills = [d for d in docs if d[1] == "drill"]
    if drills:
        m.value = drills[-1][2]
        m.waiting_on = ""
        notes.insert(0, f"newest drill {drills[-1][0]}")
    else:
        notes.append("no drill yet")
    m.detail = "; ".join(notes)
    return m


def recurring_classes(states, now: dt.datetime, rule=None) -> Metric:
    """V1-TST-04: failure classes seen same_class_count times in the recurrence window. Each has
    a qq-close-the-class issue in test-pipelines while it recurs."""
    from qqresults import recurrence
    rule = rule or recurrence.Rule()
    found = recurrence.find(states, now, rule)
    return Metric("Recurring failure classes", "0", value=len(found),
                  detail=(f"{rule.same_class_count}+ records in {rule.window_days} days; "
                          + (", ".join(rc.cls for rc in found) or "none")))


def org_metrics(store: FileStore, now: dt.datetime, precision: Path | None,
                rollbacks: Path | None, rule=None) -> list[Metric]:
    return [recurring_classes(store.failures(), now, rule), revert_precision(precision),
            rollback_time(rollbacks)]


def compute(store: FileStore, since: dt.datetime, until: dt.datetime,
            repos: list[str] | None = None) -> Scorecard:
    runs = [(r, v) for r, v in store.runs(RunFilter(since=fmt_time(since)))
            if r.finished_at <= fmt_time(until) and r.kind != RunKind.LOCAL
            and not r.parent    # retry and base runs count through their parent's verdict
            and r.role != "backfill"    # finished long after its commit landed
            and r.role not in compat.ROLES]   # the Compatibility table, not per-repo metrics
    by_repo: dict[str, list[tuple[Run, Verdict]]] = defaultdict(list)
    for r, v in runs:
        by_repo[r.repo].append((r, v))
    for repo in repos or []:
        by_repo.setdefault(repo, [])
    fails = defaultdict(list)
    for st in store.failures():
        if fmt_time(since) <= st.record.opened_at <= fmt_time(until):
            fails[st.record.repo].append(st)
            by_repo.setdefault(st.record.repo, [])
    card = Scorecard(generated_at=fmt_time(dt.datetime.now(dt.UTC)), since=fmt_time(since),
                     until=fmt_time(until))
    for repo in sorted(by_repo):
        rr = by_repo[repo]
        card.repos[repo] = [
            gate_time(rr),
            main_red(rr, since, until),
            flake_rate(rr),
            pass_rate(rr, RunKind.GATE.value, "Gate runs passed"),
            pass_rate(rr, RunKind.POSTSUBMIT.value, "Post-submit runs passed"),
            pass_rate(rr, RunKind.PRESUBMIT.value, "Presubmit runs passed"),
            missing_results(rr),
            failures_recorded(fails[repo]),
        ]
    card.not_measured = [Metric(n, t, waiting_on=w) for n, t, w in NOT_MEASURED]
    card.skipped = len(store.skipped)
    return card


def collect_status(path: Path) -> dict:
    """Whether the collect that `collect --report` logged to path read everything.

    Complete only when the report reads, names at least one repo, and every pass over every
    repo finished, listed its artifacts and skipped nothing. Artifacts refused because their run
    is not trusted (a fork's pull request) are listed apart and never make it incomplete: they
    are refused at every collect by design. A missing or unreadable report is incomplete: the
    card cannot tell what collect missed, so it must not look complete."""
    problems: list[str] = []
    lines: dict[str, list[dict]] = defaultdict(list)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        text = ""
        problems.append(f"no readable collect report ({type(e).__name__}): collect may not have run")
    bad = 0
    for line in text.splitlines():
        try:
            entry = json.loads(line)
            if not (isinstance(entry, dict) and isinstance(entry.get("repo"), str)):
                raise ValueError(line)
        except ValueError:
            bad += 1
            continue
        lines[entry["repo"]].append(entry)
    if bad:
        problems.append(f"{bad} line(s) of the collect report did not read")
    if not lines and not problems:
        problems.append("the collect report names no repo")
    repos = []
    for repo, entries in sorted(lines.items()):
        # One repo may be collected in several passes (several collect calls): each pass logs
        # a start and a finish, and the repo is incomplete if any pass was.
        done = [e for e in entries if e.get("finished") is True]
        started = len(entries) - len(done)
        reasons = [m for e in done for m in _reasons(e, "skipped")]
        refused = [m for e in done for m in _reasons(e, "refused", missing_ok=True)]
        repos.append({"repo": repo, "finished": len(done) >= max(started, 1),
                      "listed": all(e.get("listed", True) is True for e in done),
                      "skipped": len(reasons), "reasons": reasons,
                      "refused": len(refused), "refused_reasons": refused})
    complete = not problems and all(r["finished"] and r["listed"] and not r["skipped"]
                                    for r in repos)
    return {"complete": complete, "problems": problems, "repos": repos}


def _reasons(entry: dict, key: str, missing_ok: bool = False) -> list[str]:
    value = entry.get(key)
    if value is None and missing_ok:
        return []
    if not isinstance(value, list):
        return [f"unreadable {key} list"]
    return [" ".join(str(m).split()) for m in value]


MAX_REASONS = 5   # per repo on the card; --json keeps them all
MAX_REASON_CHARS = 300


def _code(reason: str) -> str:
    """A reason as inert inline code: it can carry an uploaded artifact's name."""
    text = reason.replace("`", "'")
    return f"`{text[:MAX_REASON_CHARS]}{'...' if len(text) > MAX_REASON_CHARS else ''}`"


def _listed(reasons: list[str]) -> str:
    more = len(reasons) - MAX_REASONS
    return "; ".join(map(_code, reasons[:MAX_REASONS])) + (f"; and {more} more" if more > 0 else "")


def collect_markdown(status: dict) -> list[str]:
    refused = [f"- {r['repo']}: {r['refused']} artifact(s) refused (not trusted): "
               + _listed(r["refused_reasons"]) for r in status["repos"] if r.get("refused")]
    if refused:
        refused = ["Refused by policy, not missed: runs collect does not trust, such as a fork's "
                   "pull request, are never stored.", ""] + refused + [""]
    if status["complete"]:
        return [f"Collect complete: every trusted artifact of {len(status['repos'])} repo(s) "
                "was read.", ""] + refused
    lines = ["## Collect incomplete", "",
             "The collect before this card did not read everything, so the runs it missed are "
             "not counted below and this card is partial. A skip from an API error, such as a "
             "rate limit, is retried by the next collect.", ""]
    lines += [f"- {p}" for p in status["problems"]]
    for r in status["repos"]:
        if not r["finished"]:
            lines.append(f"- {r['repo']}: collect did not finish")
        if not r["listed"]:
            lines.append(f"- {r['repo']}: its artifacts could not be listed: "
                         + _listed(r["reasons"]))
        elif r["skipped"]:
            lines.append(f"- {r['repo']}: {r['skipped']} artifact(s) skipped: "
                         + _listed(r["reasons"]))
    return lines + [""] + refused


def to_markdown(card: Scorecard) -> str:
    lines = [f"# quirq infra scorecard v0", "",
             f"Window {card.since} to {card.until}, generated {card.generated_at} from the results store.",
             ""]
    if card.collect is not None:
        lines += collect_markdown(card.collect)
    if card.config_warnings:
        lines += ["**Warnings:**", ""] + [f"- {w.replace('|', '/')}" for w in card.config_warnings] + [""]
    if card.skipped:
        lines += [f"{card.skipped} stored record(s) could not be read and were left out.", ""]
    if not card.repos:
        lines += ["No runs in the store for this window.", ""]
    for repo, metrics in card.repos.items():
        lines += [f"## {repo}", "", "| Metric | Value | Target | Detail |", "|---|---|---|---|"]
        for m in metrics:
            value = f"{m.value:g} {m.unit}".strip() if m.measured else "not measured"
            detail = m.detail if m.measured else "; ".join(
                filter(None, [m.detail, m.waiting_on and f"waiting on {m.waiting_on}"]))
            lines.append(f"| {m.name} | {value} | {m.target} | {detail} |")
        lines.append("")
    if card.org:
        lines += ["## Across the org", "", "| Metric | Value | Target | Detail |", "|---|---|---|---|"]
        for m in card.org:
            value = f"{m.value:g} {m.unit}".strip() if m.measured else "not measured"
            detail = m.detail if m.measured else "; ".join(
                filter(None, [m.detail, m.waiting_on and f"waiting on {m.waiting_on}"]))
            lines.append(f"| {m.name} | {value} | {m.target} | {detail} |")
        lines.append("")
    if card.compat is not None:
        lines += compat.markdown(card.compat)
    lines += ["## Not measured yet", "", "| Metric | Target | Waiting on |", "|---|---|---|"]
    lines += [f"| {m.name} | {m.target} | {m.waiting_on} |" for m in card.not_measured]
    return "\n".join(lines) + "\n"
