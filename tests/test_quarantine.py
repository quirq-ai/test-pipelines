import datetime as dt

import pytest

from qqresults import cli, quarantine, sink
from qqresults.model import CaseVerdict, Run, Verdict

TODAY = dt.date(2026, 12, 28)
ISSUE = "https://github.com/quirq-ai/xo-space/issues/12"


def entry(tid="t::a", issue=ISSUE, added="2026-12-20", expires="2027-01-02", extra=""):
    return f'[[test]]\nid = "{tid}"\nissue = "{issue}"\nadded = "{added}"\nexpires = "{expires}"\n{extra}'


def failing(*tests):
    return Verdict(run_id="r", passed=False, counts={"EXPECTED": 3, "UNEXPECTED": len(tests)},
                   tests=[CaseVerdict(t, "UNEXPECTED", "still fails") for t in tests],
                   reason=f"{len(tests)} unexpected test(s)")


def test_a_quarantined_failure_does_not_fail_the_run_and_is_counted():
    q = quarantine.parse(entry(), TODAY)
    v = quarantine.apply(failing("t::a"), q, TODAY)
    assert v.passed and v.counts == {"EXPECTED": 3, "QUARANTINED": 1}
    assert v.tests[0].status == "QUARANTINED" and "until 2027-01-02" in v.tests[0].reason
    assert ISSUE in v.tests[0].reason


def test_other_failures_still_fail():
    v = quarantine.apply(failing("t::a", "t::b"), quarantine.parse(entry(), TODAY), TODAY)
    assert not v.passed and v.counts["UNEXPECTED"] == 1 and v.reason == "1 unexpected test(s)"


def test_an_expired_quarantine_fails_the_run_even_when_the_test_passes():
    q = quarantine.parse(entry(expires="2026-12-27"), TODAY)
    ok = Verdict(run_id="r", passed=True, counts={"EXPECTED": 4})
    v = quarantine.apply(ok, q, TODAY)
    assert not v.passed and "expired on 2026-12-27" in v.reason
    v = quarantine.apply(failing("t::a"), q, TODAY)                  # and its failure counts again
    assert not v.passed and v.tests[0].status == "UNEXPECTED"


def test_the_expiry_day_itself_still_holds():
    assert quarantine.apply(failing("t::a"), quarantine.parse(entry(expires="2026-12-28"), TODAY),
                            TODAY).passed


@pytest.mark.parametrize("text, problem", [
    (entry(issue=""), "needs an `issue`"),
    (entry(issue="see slack"), "GitHub issue URL"),
    (entry(added="2026-12-01", expires="2026-12-30"), "more than max_days"),
    (entry(added="2026-12-29", expires="2027-01-01"), "after today"),
    (entry(expires="2026-12-19"), "before added"),
    (entry(expires="soon"), "must be a date"),
    (entry() + "\n" + entry(), "listed twice"),
    (entry(extra='owner = "me"\n'), "unknown key"),
    ('[[test]]\nissue = "x"\n', "needs the test `id`"),
    ("[other]\n", "unknown table"),
    ("not = [toml", "not TOML"),
])
def test_a_bad_entry_fails_the_run(text, problem):
    q = quarantine.parse(text, TODAY)
    assert any(problem in p for p in q.problems), q.problems
    assert not quarantine.apply(Verdict(run_id="r", passed=True, counts={"EXPECTED": 1}), q, TODAY).passed


def test_needs_issue_off_allows_an_entry_without_one():
    assert quarantine.parse(entry(issue=""), TODAY, needs_issue=False).problems == []


def test_no_file_is_no_quarantine(tmp_path):
    q = quarantine.load(tmp_path / "missing.toml", TODAY)
    assert q.entries == {} and q.problems == []


def test_no_results_stays_a_failure_whatever_is_quarantined():
    v = Verdict(run_id="r", passed=False, counts={}, reason="no test results were found; a missing "
                "signal is not a pass")
    out = quarantine.apply(v, quarantine.parse(entry(), TODAY), TODAY)
    assert not out.passed and out.reason.startswith("no test results")


def test_add_writes_an_entry_that_parses_and_refuses_a_second(tmp_path):
    f = tmp_path / "infra" / "quarantine.toml"
    e = quarantine.add(f, "tests.test_x::test_y", ISSUE, TODAY, 7, reason="timing")
    assert e.expires == dt.date(2027, 1, 4)
    q = quarantine.load(f, TODAY)
    assert q.problems == [] and q.entries["tests.test_x::test_y"].issue == ISSUE
    with pytest.raises(quarantine.QuarantineError, match="already quarantined"):
        quarantine.add(f, "tests.test_x::test_y", ISSUE, TODAY, 7)
    with pytest.raises(quarantine.QuarantineError, match="max_days"):
        quarantine.add(f, "tests.test_x::test_z", ISSUE, TODAY, 15)
    with pytest.raises(quarantine.QuarantineError, match="issue URL"):
        quarantine.add(f, "tests.test_x::test_z", "nope", TODAY, 3)
    with pytest.raises(quarantine.QuarantineError, match="cannot be listed"):
        quarantine.add(f, 'a"b', ISSUE, TODAY, 3)


def test_cli_check_and_add(tmp_path, capsys):
    f = tmp_path / "q.toml"
    assert cli.main(["quarantine", "add", "--file", str(f), "--test", "t::a", "--issue", ISSUE,
                     "--days", "3", "--today", "2026-12-28"]) == 0
    assert cli.main(["quarantine", "check", "--file", str(f), "--today", "2026-12-31"]) == 0
    assert cli.main(["quarantine", "check", "--file", str(f), "--today", "2027-01-01"]) == 1
    assert "expired on 2026-12-31" in capsys.readouterr().err


JUNIT = """<testsuite><testcase classname="t" name="a"><failure message="LookupError: x"/></testcase>
<testcase classname="t" name="b"/></testsuite>"""


def test_the_sink_applies_the_repos_list(tmp_path):
    (tmp_path / "r.xml").write_text(JUNIT)
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "quarantine.toml").write_text(entry())
    run = Run.from_dict({"id": "local/demo/1", "repo": "o/demo", "commit": "a" * 40, "kind": "postsubmit",
                         "finished_at": "2026-12-28T10:00:00Z"})
    _, b = sink.sink(run, ["r.xml"], tmp_path, tmp_path / "out", quarantine_file="infra/quarantine.toml",
                     today=TODAY)
    assert b.verdict.passed and b.verdict.counts == {"EXPECTED": 1, "QUARANTINED": 1}
    _, b = sink.sink(run, ["r.xml"], tmp_path, tmp_path / "out2", quarantine_file="infra/quarantine.toml",
                     today=dt.date(2027, 1, 3))
    assert not b.verdict.passed and "expired" in b.verdict.reason
    with pytest.raises(sink.SinkError, match="relative"):
        sink.sink(run, ["r.xml"], tmp_path, tmp_path / "out3", quarantine_file="../q.toml", today=TODAY)


def _git(d, *a):
    import subprocess
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                          check=True, capture_output=True, text=True).stdout.strip()


def test_a_change_cannot_quarantine_the_test_it_breaks(tmp_path):
    # Audit S4: the list comes from the change's own checkout, so only entries its base has apply.
    (tmp_path / "r.xml").write_text(JUNIT)
    (tmp_path / "infra").mkdir()
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "r.xml")
    _git(tmp_path, "commit", "-q", "-m", "base")
    base = _git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "infra" / "quarantine.toml").write_text(entry())
    run = Run.from_dict({"id": "local/demo/1", "repo": "o/demo", "commit": "a" * 40, "kind": "gate",
                         "finished_at": "2026-12-28T10:00:00Z"})
    _, b = sink.sink(run, ["r.xml"], tmp_path, tmp_path / "out", quarantine_file="infra/quarantine.toml",
                     today=TODAY, base_commit=base)
    assert not b.verdict.passed and b.verdict.counts.get("UNEXPECTED") == 1
    # Once the entry is on the base, it applies.
    _git(tmp_path, "add", "infra/quarantine.toml")
    _git(tmp_path, "commit", "-q", "-m", "quarantine t::a")
    landed = _git(tmp_path, "rev-parse", "HEAD")
    _, b = sink.sink(run, ["r.xml"], tmp_path, tmp_path / "out2", quarantine_file="infra/quarantine.toml",
                     today=TODAY, base_commit=landed)
    assert b.verdict.passed and b.verdict.counts == {"EXPECTED": 1, "QUARANTINED": 1}
    # Audit R3: a base that cannot be read fails the verdict but keeps the run's results.
    _, b = sink.sink(run, ["r.xml"], tmp_path, tmp_path / "out3", quarantine_file="infra/quarantine.toml",
                     today=TODAY, base_commit="f" * 40)
    assert not b.verdict.passed and "not in the checkout" in b.verdict.reason
    assert b.verdict.counts.get("UNEXPECTED") == 1 and (tmp_path / "out3").is_dir()
    # The change.base_sha path, the one real pull requests use.
    run_b = Run.from_dict({"id": "local/demo/2", "repo": "o/demo", "commit": "a" * 40, "kind": "presubmit",
                           "finished_at": "2026-12-28T10:00:00Z",
                           "change": {"repo": "o/demo", "number": 1, "base_sha": landed,
                                      "head_sha": "a" * 40}})
    _, b = sink.sink(run_b, ["r.xml"], tmp_path, tmp_path / "out4", quarantine_file="infra/quarantine.toml",
                     today=TODAY)
    assert b.verdict.passed and b.verdict.counts == {"EXPECTED": 1, "QUARANTINED": 1}


def test_with_no_base_only_a_post_submit_run_uses_its_own_list(tmp_path):
    # Audit R4: with no base known, a change could quarantine the test it breaks.
    (tmp_path / "r.xml").write_text(JUNIT)
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "quarantine.toml").write_text(entry())
    for kind in ("presubmit", "gate"):
        run = Run.from_dict({"id": "local/demo/1", "repo": "o/demo", "commit": "a" * 40, "kind": kind,
                             "finished_at": "2026-12-28T10:00:00Z"})
        _, b = sink.sink(run, ["r.xml"], tmp_path, tmp_path / f"out-{kind}",
                         quarantine_file="infra/quarantine.toml", today=TODAY)
        assert not b.verdict.passed and b.verdict.counts.get("UNEXPECTED") == 1
        assert "no base commit known" in b.verdict.reason


def test_a_passing_verdict_does_not_keep_a_stale_unexpected_count():
    v = Verdict(run_id="r", passed=False, counts={"EXPECTED": 3, "UNEXPECTED": 1},
                tests=[CaseVerdict("t::a", "UNEXPECTED", "still fails")],
                reason="1 unexpected test(s); a note")
    out = quarantine.apply(v, quarantine.parse(entry(), TODAY), TODAY)
    assert out.passed and out.reason == "a note"


def test_an_unreadable_base_does_not_fail_a_change_with_nothing_to_quarantine(tmp_path):
    # Audit T6: no list, or no failing test, means the base's list could change nothing.
    (tmp_path / "r.xml").write_text('<testsuite name="s"><testcase classname="t" name="a"/></testsuite>')
    _git(tmp_path, "init", "-q")
    run = Run.from_dict({"id": "local/demo/1", "repo": "o/demo", "commit": "a" * 40, "kind": "gate",
                         "finished_at": "2026-12-28T10:00:00Z"})
    _, b = sink.sink(run, ["r.xml"], tmp_path, tmp_path / "out", quarantine_file="infra/quarantine.toml",
                     today=TODAY, base_commit="f" * 40)
    assert b.verdict.passed and "not in the checkout" in b.verdict.reason
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "quarantine.toml").write_text(entry())
    _, b = sink.sink(run, ["r.xml"], tmp_path, tmp_path / "out2", quarantine_file="infra/quarantine.toml",
                     today=TODAY, base_commit="f" * 40)
    assert b.verdict.passed
