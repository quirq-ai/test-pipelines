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
        if not history.note and not history.known_tests:
            notes.append("the flake history knows no test (no post-submit run in its window): "
                         "the new-test check is off")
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
        # A change (a pull request or merge-queue run, or an explicit --base): only entries its
        # base already has apply. A post-submit run on main tests landed code: its list stands.
        qbase = base_commit or (run.change.base_sha if run.change else "")
        if qbase:
            unread = ""
            try:
                base_q = _base_quarantine(root, qbase, quarantine_file, today, policy)
            except SinkError as e:   # fail the verdict, never lose the run's results
                base_q, unread = quarantine.Quarantine(), str(e)
            q = quarantine.only_landed(q, base_q)
            if unread and (root / quarantine_file).is_file() and not v.passed:
                q.problems = q.problems + [unread]   # a failing test the base's list might cover
            elif unread:
                v = _with_note(v, f"quarantine: {unread}; no entry applies")
        elif run.kind != "postsubmit":
            # Not a post-submit run on main and no base known: nothing tells which entries landed.
            q = quarantine.Quarantine(problems=q.problems)
            if (root / quarantine_file).is_file():
                v = _with_note(v, "quarantine: no base commit known for this run, so no entry applies")
        v = quarantine.apply(v, q, today)
    b = bundle.Bundle(run, results, v)
    return bundle.write(b, out), b


def _base_quarantine(root: Path, base: str, rel: str, today: dt.date, policy: Policy):
    """The quarantine list as the base commit has it (none when it has no such file). A base that
    cannot be read raises: the caller applies no entry, and fails the verdict only when the change
    has a list and a failing test."""
    import subprocess
    def have() -> bool:
        return subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{base}^{{commit}}"],
                              capture_output=True, text=True).returncode == 0
    if not have():
        subprocess.run(["git", "-C", str(root), "fetch", "--quiet", "--depth", "1", "origin", base],
                       capture_output=True, text=True)
    if not have():
        raise SinkError(f"base commit {base[:12]} is not in the checkout: cannot read its quarantine list")
    p = subprocess.run(["git", "-C", str(root), "show", f"{base}:{rel}"], capture_output=True, text=True)
    if p.returncode != 0:
        return quarantine.Quarantine()
    return quarantine.parse(p.stdout, today, policy.quarantine_max_days, policy.quarantine_needs_issue,
                            source=f"{rel} at base")


def _with_note(v, note: str):
    from qqresults.model import Verdict
    return Verdict(run_id=v.run_id, passed=v.passed, counts=v.counts, tests=v.tests,
                   reason="; ".join(x for x in (v.reason, note) if x), inputs=v.inputs)


def _check_new_tests(run: Run, results: list[Result], v, history: flakes.History, cmd: str,
                     root: Path, policy: Policy, keep_raw: bool):
    """V1-TST-03: a new test that did not pass every run so far (FLAKY included) is refused; each
    one that did is run new_test_runs more times, and one failure or missing result refuses it."""
    new = flakes.new_tests(results, history)
    if not new:
        return v, [], ""
    status = {c.test_id: c.status for c in v.tests}
    failed_here = {t: status[t] for t in new if t in status}
    passing = [t for t in new if t not in failed_here]
    note = ""
    if len(passing) > policy.max_new_tests:
        note = (f"{len(passing)} new tests, over max_new_tests ({policy.max_new_tests}): only the "
                f"first {policy.max_new_tests} were rerun")
        passing = passing[:policy.max_new_tests]
    extra, failed = [], {t: (0, 0, policy.new_test_runs) for t in passing}
    for k in range(1, policy.new_test_runs + 1) if passing else ():
        child = retry.child_run(run, "newtest", k)
        rs = retry.run_tests(cmd, root, passing, child, side="change", keep_raw=keep_raw)
        child = Run.from_dict({**child.to_dict(), "results_found": bool(rs)})
        extra.append(bundle.Bundle(child, rs, verdict.compute(child, rs)))
        ran = {r.test_id for r in rs}
        for t in passing:
            if not retry._passed(t, rs):      # a failure, or no result at all: never a pass
                f, missing, n = failed[t]
                failed[t] = (f, missing + 1, n) if t not in ran else (f + 1, missing, n)
    v = flakes.refuse_flaky_new(v, failed, note, failed_here)
    from qqresults.model import Verdict
    v = Verdict(run_id=v.run_id, passed=v.passed, counts=v.counts, tests=v.tests, reason=v.reason,
                inputs=list(v.inputs) + [b.run.id for b in extra])
    return v, extra, ""
