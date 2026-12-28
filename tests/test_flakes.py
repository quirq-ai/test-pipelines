import datetime as dt
import json

import pytest

from qqresults import bundle, flakes, sink
from qqresults.model import CaseVerdict, Result, Run, Verdict
from qqresults.policy import Policy
from qqresults.store import FileStore

from test_retry import CMD, first_run, repo_with, state  # noqa: F401  (fixture)

NOW = dt.datetime(2026, 12, 28, 12, tzinfo=dt.UTC)


def put(st, tmp_path, n, kind, commit, tests, attempt=1, job="unit", role="", finished="2026-12-27T10:00:00Z"):
    """Store one run: tests is {test id: status in the verdict}, EXPECTED ones passed."""
    run = Run(id=f"github/o/x/{n}/{attempt}/{job}", repo="o/x", kind=kind, commit=commit, backend="github",
              attempt=attempt, finished_at=finished, role=role)
    results = [Result(run_id=run.id, test_id=t, status="PASS" if s in ("EXPECTED", "FLAKY") else "FAIL",
                      expected=s in ("EXPECTED", "FLAKY")) for t, s in tests.items()]
    bad = [CaseVerdict(t, s) for t, s in tests.items() if s != "EXPECTED"]
    v = Verdict(run_id=run.id, passed=not any(s == "UNEXPECTED" for s in tests.values()),
                counts={}, tests=bad)
    d = tmp_path / "b" / str(n) / str(attempt)
    bundle.write(bundle.Bundle(run, results, v), d)
    st.import_dir(next(d.iterdir()))


def test_history_counts_flaky_runs_per_test_from_gate_and_postsubmit_only(tmp_path):
    st = FileStore(tmp_path / "store")
    for n in range(10):
        status = "FLAKY" if n < 3 else "EXPECTED"
        put(st, tmp_path, n, "postsubmit", f"{n:040x}", {"t::a": status, "t::b": "EXPECTED"})
    put(st, tmp_path, 50, "presubmit", "f" * 40, {"t::pr": "UNEXPECTED"})            # never counted
    put(st, tmp_path, 51, "postsubmit", "e" * 40, {"t::b": "UNEXPECTED"})              # one job, two attempts:
    put(st, tmp_path, 51, "postsubmit", "e" * 40, {"t::b": "EXPECTED"}, attempt=2)    # failed, then passed
    h = flakes.history(st, "o/x", NOW)
    assert h["known_tests"] == ["t::a", "t::b"]
    assert h["known_flaky"] == [{"test": "t::a", "runs": 10, "flaky": 3, "rate_pct": 30.0}]
    stats = flakes.per_test(st, "o/x", "2026-12-14T00:00:00Z", "2026-12-28T12:00:00Z")
    assert (stats["t::b"].runs, stats["t::b"].flaky) == (11, 1)


def test_too_few_runs_is_not_known_flaky(tmp_path):
    st = FileStore(tmp_path / "store")
    for n in range(4):
        put(st, tmp_path, n, "gate", f"{n:040x}", {"t::a": "FLAKY"})
    assert flakes.history(st, "o/x", NOW)["known_flaky"] == []
    assert flakes.history(st, "o/x", NOW, flakes.Thresholds(min_runs=4))["known_flaky"][0]["test"] == "t::a"


def history_file(tmp_path, at="2026-12-28T06:00:00Z", repo="o/x", tests=("t::ok", "t::known"),
                 flaky=("t::known",)):
    p = tmp_path / "history.json"
    p.write_text(json.dumps({"schema": flakes.SCHEMA, "repo": repo, "generated_at": at, "window_days": 14,
                             "thresholds": {}, "known_tests": list(tests),
                             "known_flaky": [{"test": t, "runs": 20, "flaky": 5, "rate_pct": 25.0}
                                             for t in flaky]}))
    return p


def failing(*tests):
    return Verdict(run_id="r", passed=False, counts={"EXPECTED": 1, "UNEXPECTED": len(tests)},
                   tests=[CaseVerdict(t, "UNEXPECTED", "still fails on retry") for t in tests],
                   reason=f"{len(tests)} unexpected test(s)")


def test_a_known_flaky_failure_does_not_block_and_is_counted(tmp_path):
    h = flakes.read(history_file(tmp_path), "o/x", NOW)
    v = flakes.exonerate_known(failing("t::known"), h)
    assert v.passed and v.counts == {"EXPECTED": 1, "KNOWN_FLAKY": 1}
    assert "known flaky: 5 of 20" in v.tests[0].reason
    v = flakes.exonerate_known(failing("t::known", "t::other"), h)
    assert not v.passed and v.counts["UNEXPECTED"] == 1


@pytest.mark.parametrize("change, note", [
    ({"at": "2026-12-25T00:00:00Z"}, "older than 48 h"),
    ({"repo": "o/other"}, "is not qq-flake-history/1 for o/x"),
])
def test_a_stale_or_foreign_history_exonerates_nothing(tmp_path, change, note):
    h = flakes.read(history_file(tmp_path, **change), "o/x", NOW)
    assert note in h.note
    assert not flakes.exonerate_known(failing("t::known"), h).passed


def test_no_history_says_so(tmp_path):
    h = flakes.read(tmp_path / "missing.json", "o/x", NOW)
    assert h.note.startswith("no flake history") and not h.known_tests


def test_a_planted_flaky_new_test_is_refused(tmp_path, state):
    # V1-TST-03 done-when: t::new passes in the run, then fails one of its extra runs.
    repo, _ = repo_with(tmp_path, "t::ok pass\n", "t::ok pass\nt::new late\n")
    run = first_run(repo, tmp_path)
    h = flakes.read(history_file(tmp_path, tests=("t::ok",), flaky=()), "o/x", NOW)
    _, b = sink.sink(run, ["results/*.xml"], repo, tmp_path / "out", rerun_cmd=CMD, history=h)
    assert not b.verdict.passed
    [c] = b.verdict.tests
    assert (c.test_id, c.status) == ("t::new", "UNEXPECTED")
    assert "new test is flaky: failed 1 of 5 extra runs" in c.reason
    assert b.verdict.counts == {"EXPECTED": 1, "UNEXPECTED": 1}
    assert len([i for i in b.verdict.inputs if "/newtest" in i]) == 5


def test_a_steady_new_test_lands_and_known_tests_are_not_rerun(tmp_path, state):
    repo, _ = repo_with(tmp_path, "t::ok pass\n", "t::ok pass\nt::new pass\n")
    run = first_run(repo, tmp_path)
    h = flakes.read(history_file(tmp_path, tests=("t::ok",), flaky=()), "o/x", NOW)
    _, b = sink.sink(run, ["results/*.xml"], repo, tmp_path / "out", rerun_cmd=CMD, history=h,
                     policy=Policy(new_test_runs=2))
    assert b.verdict.passed and len(b.verdict.inputs) == 2


def test_over_max_new_tests_only_the_first_are_rerun_and_it_says_so(tmp_path, state):
    repo, _ = repo_with(tmp_path, "t::ok pass\n", "t::ok pass\nt::a pass\nt::b pass\nt::c late\n")
    run = first_run(repo, tmp_path)
    h = flakes.read(history_file(tmp_path, tests=("t::ok",), flaky=()), "o/x", NOW)
    _, b = sink.sink(run, ["results/*.xml"], repo, tmp_path / "out", rerun_cmd=CMD, history=h,
                     policy=Policy(max_new_tests=2))
    assert b.verdict.passed and "3 new tests, over max_new_tests (2)" in b.verdict.reason
