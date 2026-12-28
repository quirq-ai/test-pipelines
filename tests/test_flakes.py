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
    results = [Result(run_id=run.id, test_id=t, status="PASS" if s in ("EXPECTED", "FLAKY", "KNOWN_FLAKY") else "FAIL",
                      expected=s in ("EXPECTED", "FLAKY", "KNOWN_FLAKY")) for t, s in tests.items()]
    bad = [CaseVerdict(t, s) for t, s in tests.items() if s != "EXPECTED"]
    v = Verdict(run_id=run.id, passed=not any(s == "UNEXPECTED" for s in tests.values()),
                counts={}, tests=bad)
    d = tmp_path / "b" / str(n) / str(attempt)
    bundle.write(bundle.Bundle(run, results, v), d)
    st.import_dir(next(d.iterdir()))


def test_history_counts_flaky_runs_per_test_from_postsubmit_only(tmp_path):
    st = FileStore(tmp_path / "store")
    for n in range(10):
        status = "FLAKY" if n < 3 else "EXPECTED"
        put(st, tmp_path, n, "postsubmit", f"{n:040x}", {"t::a": status, "t::b": "EXPECTED"})
    put(st, tmp_path, 50, "presubmit", "f" * 40, {"t::pr": "UNEXPECTED"})            # never counted
    put(st, tmp_path, 52, "gate", "d" * 40, {"t::queued": "FLAKY", "t::b": "FLAKY"})  # may never land
    put(st, tmp_path, 53, "postsubmit", "c" * 40, {"t::b": "EXPECTED"}, role="retry")  # not a first run
    put(st, tmp_path, 51, "postsubmit", "e" * 40, {"t::b": "UNEXPECTED"})              # one job, two attempts:
    put(st, tmp_path, 51, "postsubmit", "e" * 40, {"t::b": "EXPECTED"}, attempt=2)    # failed, then passed
    h = flakes.history(st, "o/x", NOW)
    assert h["known_tests"] == ["t::a", "t::b"]
    assert h["known_flaky"] == [{"test": "t::a", "runs": 10, "flaky": 3, "rate_pct": 30.0}]
    stats = flakes.per_test(st, "o/x", "2026-12-14T00:00:00Z", "2026-12-28T12:00:00Z")
    assert (stats["t::b"].runs, stats["t::b"].flaky) == (11, 1)


def test_exonerated_then_unexpected_is_a_failure_not_a_flake(tmp_path):
    st = FileStore(tmp_path / "store")
    put(st, tmp_path, 1, "postsubmit", "e" * 40, {"t::b": "EXONERATED"})
    put(st, tmp_path, 1, "postsubmit", "e" * 40, {"t::b": "UNEXPECTED"}, attempt=2)
    stats = flakes.per_test(st, "o/x", "2026-12-14T00:00:00Z", "2026-12-28T12:00:00Z")
    assert (stats["t::b"].runs, stats["t::b"].flaky, stats["t::b"].failed) == (1, 0, 1)


def test_the_flake_rate_threshold_counts(tmp_path):
    th = flakes.Thresholds(min_runs=10, min_flaky_runs=3, min_flake_rate_pct=5.0)
    assert th.known_flaky(60, 3) is True           # exactly 5 %
    assert th.known_flaky(61, 3) is False          # under 5 %
    assert th.known_flaky(10, 2) is False


def test_too_few_runs_is_not_known_flaky(tmp_path):
    st = FileStore(tmp_path / "store")
    for n in range(4):
        put(st, tmp_path, n, "postsubmit", f"{n:040x}", {"t::a": "FLAKY"})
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


def flaky_with(*tests):
    return Verdict(run_id="r", passed=True, counts={"EXPECTED": 1, "FLAKY": len(tests)},
                   tests=[CaseVerdict(t, "FLAKY", "passed on retry") for t in tests],
                   reason="")


def test_a_known_flaky_flake_is_counted_apart(tmp_path):
    h = flakes.read(history_file(tmp_path), "o/x", NOW)
    v = flakes.exonerate_known(flaky_with("t::known"), h)
    assert v.passed and v.counts == {"EXPECTED": 1, "KNOWN_FLAKY": 1}
    assert "known flaky: 5 of 20 post-submit runs" in v.tests[0].reason


def test_a_known_flaky_test_that_fails_every_run_still_blocks(tmp_path):
    h = flakes.read(history_file(tmp_path), "o/x", NOW)
    v = flakes.exonerate_known(failing("t::known"), h)
    assert not v.passed and v.counts == {"EXPECTED": 1, "UNEXPECTED": 1}
    assert "not exonerated" in v.tests[0].reason


def test_a_whole_step_is_never_known_flaky(tmp_path):
    h = flakes.read(history_file(tmp_path, tests=("qq::test (x)",), flaky=("qq::test (x)",)), "o/x", NOW)
    v = flakes.exonerate_known(flaky_with("qq::test (x)"), h)
    assert v.counts == {"EXPECTED": 1, "FLAKY": 1}


def test_future_dated_history_knows_no_flakes(tmp_path):
    h = flakes.read(history_file(tmp_path, at="2026-12-28T13:00:00Z"), "o/x", NOW)
    assert h.known_flaky == {} and "older than" in h.note


@pytest.mark.parametrize("change, note", [
    ({"at": "2026-12-25T00:00:00Z"}, "older than 48 h"),
    ({"repo": "o/other"}, "is not qq-flake-history/1 for o/x"),
])
def test_a_stale_or_foreign_history_exonerates_nothing(tmp_path, change, note):
    h = flakes.read(history_file(tmp_path, **change), "o/x", NOW)
    assert note in h.note
    assert not flakes.exonerate_known(failing("t::known"), h).passed


def test_an_empty_history_finds_nothing_new():
    assert flakes.new_tests([Result(run_id="r", test_id="t::x", status="PASS", expected=True)],
                            flakes.History()) == []


def test_a_new_test_that_only_skipped_is_not_rerun_or_refused(tmp_path, state):
    # Audit R1: a skip never passes, so a skipped new test would fail every rerun.
    repo, _ = repo_with(tmp_path, "t::ok pass\n", "t::ok pass\nt::win skip\n")
    run = first_run(repo, tmp_path)
    h = flakes.read(history_file(tmp_path, tests=("t::ok",), flaky=()), "o/x", NOW)
    _, b = sink.sink(run, ["results/*.xml"], repo, tmp_path / "out", rerun_cmd=CMD, history=h)
    assert b.verdict.passed and not b.verdict.inputs
    assert flakes.new_tests([Result(run_id="r", test_id="t::win", status="SKIP", expected=True),
                             Result(run_id="r", test_id="t::new", status="PASS", expected=True)],
                            flakes.read(history_file(tmp_path, tests=("t::ok",), flaky=()), "o/x", NOW)
                            ) == ["t::new"]


def test_a_history_that_knows_no_test_says_the_new_test_check_is_off(tmp_path, state):
    # Audit R6: a repo with no post-submit run in the window.
    repo, _ = repo_with(tmp_path, "t::ok pass\n", "t::ok pass\nt::new late\n")
    run = first_run(repo, tmp_path)
    h = flakes.read(history_file(tmp_path, tests=(), flaky=()), "o/x", NOW)
    _, b = sink.sink(run, ["results/*.xml"], repo, tmp_path / "out", rerun_cmd=CMD, history=h)
    assert b.verdict.passed and "the new-test check is off" in b.verdict.reason


def test_a_known_flaky_run_counts_as_flaky_in_the_history(tmp_path):
    # Audit R5: KNOWN_FLAKY passed on a retry, so it must keep the test on the known-flaky list.
    st = FileStore(tmp_path / "store")
    for n in range(10):
        put(st, tmp_path, n, "postsubmit", f"{n:040x}",
            {"t::a": "KNOWN_FLAKY" if n < 5 else "EXPECTED"})
    stats = flakes.per_test(st, "o/x", "2026-12-14T00:00:00Z", "2026-12-28T12:00:00Z")
    assert (stats["t::a"].runs, stats["t::a"].flaky, stats["t::a"].failed) == (10, 5, 0)
    h = flakes.history(st, "o/x", NOW)
    assert h["known_flaky"] == [{"test": "t::a", "runs": 10, "flaky": 5, "rate_pct": 50.0}]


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


def test_a_new_test_that_fails_first_and_passes_on_retry_is_refused(tmp_path, state):
    # Audit M1a: the flakier the test, the likelier its first run fails.
    repo, _ = repo_with(tmp_path, "t::ok pass\n", "t::ok pass\nt::new flaky\n")
    run = first_run(repo, tmp_path)
    h = flakes.read(history_file(tmp_path, tests=("t::ok",), flaky=()), "o/x", NOW)
    _, b = sink.sink(run, ["results/*.xml"], repo, tmp_path / "out", rerun_cmd=CMD, history=h)
    assert not b.verdict.passed
    [c] = b.verdict.tests
    assert (c.test_id, c.status) == ("t::new", "UNEXPECTED") and "did not pass every run (FLAKY)" in c.reason
    assert not [i for i in b.verdict.inputs if "/newtest" in i]


def test_a_test_refused_in_the_queue_is_still_new_next_time(tmp_path, state):
    # Audit M1b: a failed merge-queue run never makes a test known.
    st = FileStore(tmp_path / "store")
    put(st, tmp_path, 1, "postsubmit", "a" * 40, {"t::ok": "EXPECTED"})
    put(st, tmp_path, 2, "gate", "b" * 40, {"t::ok": "EXPECTED", "t::new": "UNEXPECTED"})
    assert flakes.history(st, "o/x", NOW)["known_tests"] == ["t::ok"]


def test_a_new_test_with_no_result_in_a_rerun_is_refused_and_says_so():
    v = Verdict(run_id="r", passed=True, counts={"EXPECTED": 2}, tests=[], reason="")
    out = flakes.refuse_flaky_new(v, {"t::new": (0, 2, 5)})
    assert not out.passed and "had no result in 2 of 5 extra runs" in out.tests[0].reason


@pytest.mark.parametrize("on, status", [(True, "KNOWN_FLAKY"), (False, "FLAKY")])
def test_exonerate_known_flakes_switch(tmp_path, state, on, status):
    repo, _ = repo_with(tmp_path, "t::ok pass\nt::known flaky\n", "t::ok pass\nt::known flaky\n")
    run = first_run(repo, tmp_path)
    h = flakes.read(history_file(tmp_path), "o/x", NOW)
    _, b = sink.sink(run, ["results/*.xml"], repo, tmp_path / "out", rerun_cmd=CMD, history=h,
                     policy=Policy(exonerate_known_flakes=on))
    assert b.verdict.passed and [c.status for c in b.verdict.tests] == [status]


def test_flakes_write_warns_when_a_repo_has_no_post_submit_run(tmp_path, monkeypatch, capsys):
    # Audit R6: the card lists it, so an empty history never switches the check off unseen.
    from qqresults import cli
    w = tmp_path / "w.txt"
    monkeypatch.setenv("QQ_CONFIG_WARNINGS", str(w))
    FileStore(tmp_path / "store")
    assert cli.main(["flakes", "write", "--store", str(tmp_path / "store"), "--repo", "o/x"]) == 0
    assert "::warning::o/x: no post-submit run in 14 days" in capsys.readouterr().out
    assert "new-test check is off" in w.read_text()
