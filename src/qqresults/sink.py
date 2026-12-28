"""The result sink: JUnit reports from one job become one run bundle."""
from __future__ import annotations

import glob
from pathlib import Path

import datetime as dt

from qqresults import bundle, flakes, junit, quarantine, retry, verdict
from qqresults.errors import Error
from qqresults.model import Result, Run
from qqresults.policy import Policy


class SinkError(Error):
    pass


def find_reports(patterns: list[str], root: Path) -> list[Path]:
    """Every file matching any pattern (relative to root, `**` allowed), sorted, without repeats."""
    found: set[Path] = set()
    for pattern in patterns:
        if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            raise SinkError(f"report glob {pattern!r} must be relative to the workspace, "
                            "without '..'")
        for match in glob.glob(pattern, root_dir=root, recursive=True):
            path = root / match
            if path.is_file():
                found.add(path)
    return sorted(found)


def sink(run: Run, patterns: list[str], root: Path, out: Path, rerun_cmd: str = "",
         policy: Policy = Policy(), base_commit: str = "",
         setup: str = "", keep_raw: bool = False, quarantine_file: str = "",
         today: dt.date | None = None,
         history: flakes.History | None = None) -> tuple[Path, bundle.Bundle]:
    """Write the run's bundle under out. With rerun_cmd, failed tests are first retried and
    compared with base (retry.py), and those runs are written next to it. keep_raw also keeps
    each <testcase> element, captured output included, in every Result (junit.parse). With
    quarantine_file (relative to root), the repo's quarantine list applies (quarantine.py). With
    a history (flakes.py), known-flaky failures are KNOWN_FLAKY, and with rerun_cmd too, new
    tests are rerun before they may land."""
    reports = find_reports(patterns, root)
    results: list[Result] = []
    for path in reports:
        rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
        results.extend(junit.parse_file(path, run.id, source=rel, keep_raw=keep_raw))
    if not reports:
        run = Run.from_dict({**run.to_dict(), "results_found": False})
    if rerun_cmd:
        checked = retry.recheck(run, results, rerun_cmd, root, policy, base_commit, setup=setup,
                                keep_raw=keep_raw)
        for extra in checked.retries + checked.bases:
            bundle.write(extra, out)
        v = checked.verdict
    else:
        v = verdict.compute(run, results)
    if history is not None:
        notes = [history.note] if history.note else []
        if rerun_cmd and policy.new_test_runs:
            v, extra, note = _check_new_tests(run, results, v, history, rerun_cmd, root, policy,
                                              keep_raw)
            for b in extra:
                bundle.write(b, out)
            notes += [note] if note else []
        if policy.exonerate_known_flakes:
            v = flakes.exonerate_known(v, history)
        if notes:
            v = _with_note(v, "; ".join(notes))
    if quarantine_file:
        if Path(quarantine_file).is_absolute() or ".." in Path(quarantine_file).parts:
            raise SinkError(f"quarantine file {quarantine_file!r} must be relative to the workspace, "
                            "without '..'")
        today = today or dt.datetime.now(dt.UTC).date()
        q = quarantine.load(root / quarantine_file, today, policy.quarantine_max_days,
                            policy.quarantine_needs_issue, source=quarantine_file)
        v = quarantine.apply(v, q, today)
    b = bundle.Bundle(run, results, v)
    return bundle.write(b, out), b


def _with_note(v, note: str):
    from qqresults.model import Verdict
    return Verdict(run_id=v.run_id, passed=v.passed, counts=v.counts, tests=v.tests,
                   reason="; ".join(x for x in (v.reason, note) if x), inputs=v.inputs)


def _check_new_tests(run: Run, results: list[Result], v, history: flakes.History, cmd: str,
                     root: Path, policy: Policy, keep_raw: bool):
    """V1-TST-03: run each new test new_test_runs more times; one failure refuses it."""
    new = flakes.new_tests(results, history)
    if not new:
        return v, [], ""
    note = ""
    if len(new) > policy.max_new_tests:
        note = (f"{len(new)} new tests, over max_new_tests ({policy.max_new_tests}): only the first "
                f"{policy.max_new_tests} were rerun")
        new = new[:policy.max_new_tests]
    extra, failed = [], {t: (0, policy.new_test_runs) for t in new}
    for k in range(1, policy.new_test_runs + 1):
        child = retry.child_run(run, "newtest", k)
        rs = retry.run_tests(cmd, root, new, child, side="change", keep_raw=keep_raw)
        child = Run.from_dict({**child.to_dict(), "results_found": bool(rs)})
        extra.append(bundle.Bundle(child, rs, verdict.compute(child, rs)))
        for t in new:
            if not retry._passed(t, rs):      # a failure, or no result at all: never a pass
                failed[t] = (failed[t][0] + 1, policy.new_test_runs)
    v = flakes.refuse_flaky_new(v, failed, note)
    from qqresults.model import Verdict
    v = Verdict(run_id=v.run_id, passed=v.passed, counts=v.counts, tests=v.tests, reason=v.reason,
                inputs=list(v.inputs) + [b.run.id for b in extra])
    return v, extra, ""
