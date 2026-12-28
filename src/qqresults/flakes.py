"""Known flakes and new tests, from the store's history (V1-TST-02, V1-TST-03).

The scorecard job writes one history file per repo into the store (derived/flakes/<owner>/<repo>.json,
recomputed on every collect, so the write-once check allows it to change):

    {"schema": "qq-flake-history/1", "repo": "quirq-ai/xo-space", "generated_at": "...Z",
     "window_days": 14, "thresholds": {...}, "known_tests": ["tests.t::a", ...],
     "known_flaky": [{"test": "tests.t::b", "runs": 20, "flaky": 4, "rate_pct": 20.0}]}

It reads only the repo's gate and post-submit runs (code that passed review, never a pull
request's presubmit), first runs only (`role` ""), within window_days. Per test, a run is one job
on one commit, all its attempts together; it is flaky when the test was FLAKY in the run (passed on
a retry), or failed in one attempt and passed in another. A test is known flaky when it has at
least min_runs runs, min_flaky_runs of them flaky, and a flake rate of at least
min_flake_rate_pct (infra-config flakes.toml [exoneration]).

The sink reads the file (`history`): a known-flaky test that still fails after the retries and
the base comparison is KNOWN_FLAKY, which does not fail the change and is counted (when flakes.toml
[verdict] exonerate_known_flakes). A history older than MAX_AGE_HOURS exonerates nothing. A test
that passed but is not in known_tests is new: with a rerun command it is run new_test_runs more
times, and one failure there makes it UNEXPECTED (V1-TST-03). Without a history nothing is new and
nothing is known flaky, and the verdict says so.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from qqresults.errors import Error
from qqresults.model import CaseVerdict, RunKind, Verdict, VerdictStatus

SCHEMA = "qq-flake-history/1"
MAX_AGE_HOURS = 48       # the scorecard job runs every 6 hours
COUNTED_KINDS = (RunKind.GATE.value, RunKind.POSTSUBMIT.value)


class FlakesError(Error):
    pass


@dataclass(frozen=True)
class Thresholds:
    window_days: int = 14
    min_runs: int = 10
    min_flaky_runs: int = 3
    min_flake_rate_pct: float = 5.0

    def known_flaky(self, runs: int, flaky: int) -> bool:
        return (runs >= self.min_runs and flaky >= self.min_flaky_runs
                and 100 * flaky / runs >= self.min_flake_rate_pct)


@dataclass
class TestStats:
    runs: int = 0
    flaky: int = 0
    failed: int = 0           # runs whose every attempt failed it

    @property
    def rate_pct(self) -> float:
        return round(100 * self.flaky / self.runs, 2) if self.runs else 0.0


def _job_key(run) -> str:
    from qqresults.scorecard import job_key
    return job_key(run)


def per_test(store, repo: str, since: str, until: str) -> dict[str, TestStats]:
    """Each test's runs, flaky runs and failed runs in the repo's gate and post-submit runs."""
    from qqresults.store import RunFilter

    groups: dict[tuple[str, str], list] = defaultdict(list)
    for r, v in store.runs(RunFilter(repo=repo, since=since)):
        if r.finished_at > until or r.role or r.kind not in COUNTED_KINDS or not r.results_found:
            continue
        groups[(_job_key(r), r.commit)].append((r, v))
    stats: dict[str, TestStats] = defaultdict(TestStats)
    for tries in groups.values():
        seen: dict[str, set[str]] = defaultdict(set)    # test -> {"pass", "fail", "flaky"}
        for r, v in tries:
            not_expected = {c.test_id: c.status for c in v.tests}
            try:
                tested = {x.test_id for x in store.results(r.id)}
            except Error:
                continue
            for t in tested:
                s = not_expected.get(t)
                seen[t].add("flaky" if s == VerdictStatus.FLAKY.value else
                            "pass" if s in (None, VerdictStatus.EXONERATED.value) else "fail")
        for t, outcomes in seen.items():
            st = stats[t]
            st.runs += 1
            if "flaky" in outcomes or {"pass", "fail"} <= outcomes:
                st.flaky += 1
            elif outcomes == {"fail"}:
                st.failed += 1
    return dict(stats)


def history(store, repo: str, now: dt.datetime, th: Thresholds = Thresholds()) -> dict:
    until = now.astimezone(dt.UTC)
    since = until - dt.timedelta(days=th.window_days)
    fmt = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    stats = per_test(store, repo, fmt(since), fmt(until))
    return {"schema": SCHEMA, "repo": repo, "generated_at": fmt(until), "window_days": th.window_days,
            "thresholds": {"min_runs": th.min_runs, "min_flaky_runs": th.min_flaky_runs,
                           "min_flake_rate_pct": th.min_flake_rate_pct},
            "known_tests": sorted(stats),
            "known_flaky": [{"test": t, "runs": s.runs, "flaky": s.flaky, "rate_pct": s.rate_pct}
                            for t, s in sorted(stats.items()) if th.known_flaky(s.runs, s.flaky)]}


def history_path(store_root: Path, repo: str) -> Path:
    owner, name = repo.split("/", 1)
    return Path(store_root) / "derived" / "flakes" / owner / f"{name}.json"


@dataclass
class History:
    repo: str = ""
    generated_at: str = ""
    known_tests: frozenset[str] = frozenset()
    known_flaky: dict[str, dict] = field(default_factory=dict)
    note: str = ""            # why it exonerates nothing, or "" when it is usable


def read(path: Path, repo: str, now: dt.datetime) -> History:
    """The repo's history as the sink uses it. A file that is missing, unreadable, for another
    repo or stale exonerates nothing (note says why); a missing file also knows no tests."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return History(note="no flake history: no test is known flaky or new")
    except (OSError, ValueError) as e:
        return History(note=f"flake history unreadable ({type(e).__name__}): no test is known flaky or new")
    ok = (isinstance(data, dict) and data.get("schema") == SCHEMA and data.get("repo") == repo
          and isinstance(data.get("generated_at"), str)
          and isinstance(data.get("known_tests"), list)
          and all(isinstance(t, str) for t in data["known_tests"])
          and isinstance(data.get("known_flaky"), list)
          and all(isinstance(f, dict) and isinstance(f.get("test"), str) for f in data["known_flaky"]))
    if not ok:
        return History(note=f"flake history is not {SCHEMA} for {repo}: no test is known flaky or new")
    try:
        at = dt.datetime.strptime(data["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.UTC)
    except ValueError:
        return History(note="flake history has no valid generated_at: no test is known flaky or new")
    h = History(repo, data["generated_at"], frozenset(data["known_tests"]),
                {f["test"]: f for f in data["known_flaky"]})
    age = now.astimezone(dt.UTC) - at
    if age > dt.timedelta(hours=MAX_AGE_HOURS) or age < -dt.timedelta(minutes=5):
        h.known_flaky = {}
        h.note = (f"flake history from {data['generated_at']} is older than {MAX_AGE_HOURS} h: "
                  "no test is known flaky")
    return h


def _recount(v: Verdict, tests: list[CaseVerdict], reasons_extra: list[str]) -> Verdict:
    counts: dict[str, int] = defaultdict(int)
    for k, n in v.counts.items():
        if k == VerdictStatus.EXPECTED.value:
            counts[k] += n
    for c in tests:
        counts[c.status] += 1
    # EXPECTED tests are not listed in v.tests; a test moved out of EXPECTED (a new test that
    # failed a rerun) takes one from it.
    moved = sum(1 for c in tests if c.test_id not in {x.test_id for x in v.tests})
    counts[VerdictStatus.EXPECTED.value] -= moved
    counts = {k: n for k, n in counts.items() if n > 0}
    unexpected = counts.get(VerdictStatus.UNEXPECTED.value, 0)
    no_results = v.reason.startswith("no test results")
    rest = [r for r in v.reason.split("; ") if r and not r.endswith("unexpected test(s)")]
    reasons = ([f"{unexpected} unexpected test(s)"] if unexpected and not no_results else []) + rest
    reasons += reasons_extra
    return Verdict(run_id=v.run_id, passed=not no_results and unexpected == 0,
                   counts=dict(sorted(counts.items())), tests=tests,
                   reason="; ".join(dict.fromkeys(reasons)), inputs=v.inputs)


def exonerate_known(v: Verdict, h: History) -> Verdict:
    """Every still-UNEXPECTED test the history calls known flaky becomes KNOWN_FLAKY."""
    tests, moved = [], 0
    for c in v.tests:
        f = h.known_flaky.get(c.test_id)
        if c.status == VerdictStatus.UNEXPECTED.value and f is not None:
            tests.append(CaseVerdict(c.test_id, VerdictStatus.KNOWN_FLAKY.value, (
                f"known flaky: {f.get('flaky')} of {f.get('runs')} gate and post-submit runs flaky "
                f"(history {h.generated_at})" + (f"; {c.reason}" if c.reason else ""))))
            moved += 1
        else:
            tests.append(c)
    if not moved:
        return v
    return _recount(v, tests, [])


def new_tests(results, h: History) -> list[str]:
    """The tests that passed in this run and that the history has never seen run on main."""
    if not h.known_tests:
        return []
    passed = sorted({r.test_id for r in results if r.status == "PASS" and r.expected})
    return [t for t in passed if t not in h.known_tests]


def refuse_flaky_new(v: Verdict, failed: dict[str, tuple[int, int]], cut: str = "") -> Verdict:
    """Each new test that failed any of its reruns (test -> (failures, reruns)) is UNEXPECTED."""
    tests = list(v.tests) + [CaseVerdict(t, VerdictStatus.UNEXPECTED.value, (
        f"new test is flaky: failed {k} of {n} extra runs before landing (V1-TST-03)"))
        for t, (k, n) in sorted(failed.items()) if k]
    if not failed or not any(k for k, _ in failed.values()):
        return v if not cut else Verdict(run_id=v.run_id, passed=v.passed, counts=v.counts,
                                         tests=v.tests, reason="; ".join(x for x in (v.reason, cut) if x),
                                         inputs=v.inputs)
    out = _recount(v, tests, [cut] if cut else [])
    return Verdict(run_id=out.run_id, passed=False, counts=out.counts, tests=out.tests,
                   reason=out.reason, inputs=out.inputs)
