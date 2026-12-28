"""Quarantine with expiry (V1-TST-01, flakes.toml [quarantine]).

A repo lists the tests it quarantines in a TOML file (flakes.toml `file`, by default
`infra/quarantine.toml`), next to its manifest, so the repo's owners review every change to it:

    [[test]]
    id = "tests.test_x::test_y"       # the test id as the sink stores it
    issue = "https://github.com/quirq-ai/xo-space/issues/12"
    added = "2026-12-28"              # UTC dates
    expires = "2027-01-10"            # at most max_days after added
    reason = "timing-dependent assertion"

A quarantined test that fails is QUARANTINED: it does not fail the change, and the verdict counts
it. It still runs and is still stored, so its flake rate keeps being measured. Nothing here makes
a missing signal green: an entry without an issue (when needs_issue), with a bad date, held
longer than max_days, or listed twice fails the run, and so does every entry once its expiry date
has passed, whether or not the test failed, until someone fixes the test (and removes the entry)
or renews it with a new date. A list that cannot be read fails the run too. No list is no
quarantine.
"""
from __future__ import annotations

import datetime as dt
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from qqresults.errors import Error
from qqresults.model import CaseVerdict, Verdict, VerdictStatus

ISSUE = re.compile(r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}/issues/[1-9][0-9]{0,9}")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
KEYS = {"id", "issue", "added", "expires", "reason"}


class QuarantineError(Error):
    pass


@dataclass(frozen=True)
class Entry:
    id: str
    issue: str
    added: dt.date
    expires: dt.date
    reason: str = ""


@dataclass
class Quarantine:
    entries: dict[str, Entry] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)   # each fails the run

    def active(self, today: dt.date) -> dict[str, Entry]:
        return {t: e for t, e in self.entries.items() if today <= e.expires}


def _date(value, what: str) -> dt.date:
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return value
    if isinstance(value, str) and DATE.fullmatch(value):
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            pass
    raise QuarantineError(f"{what} must be a date like 2026-12-28, not {str(value)[:40]!r}")


def parse(text: str, today: dt.date, max_days: int = 14, needs_issue: bool = True,
          source: str = "quarantine") -> Quarantine:
    """The list, with every problem that fails the run (an expired entry is one)."""
    q = Quarantine()
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        q.problems.append(f"{source}: not TOML: {e}")
        return q
    extra = set(data) - {"test"}
    if extra:
        q.problems.append(f"{source}: unknown table(s) {', '.join(sorted(extra))}; only [[test]]")
    tests = data.get("test", [])
    if not isinstance(tests, list):
        q.problems.append(f"{source}: `test` must be an array of tables ([[test]])")
        return q
    for n, t in enumerate(tests, 1):
        where = f"{source} entry {n}"
        try:
            if not isinstance(t, dict):
                raise QuarantineError("must be a table")
            if set(t) - KEYS:
                raise QuarantineError(f"unknown key(s) {', '.join(sorted(set(t) - KEYS))}")
            tid = t.get("id")
            if not (isinstance(tid, str) and tid.strip() and "\n" not in tid):
                raise QuarantineError("needs the test `id`")
            where = f"{source}: {tid}"
            issue = t.get("issue", "")
            if not isinstance(issue, str) or (issue and not ISSUE.fullmatch(issue)):
                raise QuarantineError(f"issue must be a GitHub issue URL, not {str(issue)[:80]!r}")
            if needs_issue and not issue:
                raise QuarantineError("needs an `issue` (flakes.toml [quarantine] needs_issue)")
            added = _date(t.get("added"), "added")
            expires = _date(t.get("expires"), "expires")
            if expires < added:
                raise QuarantineError(f"expires ({expires}) is before added ({added})")
            if (expires - added).days > max_days:
                raise QuarantineError(f"held {(expires - added).days} days, more than max_days "
                                      f"({max_days}); fix the test or renew it with a new date")
            if added > today:
                raise QuarantineError(f"added ({added}) is after today ({today})")
            reason = t.get("reason", "")
            if not isinstance(reason, str):
                raise QuarantineError("reason must be text")
            if tid in q.entries:
                raise QuarantineError("listed twice")
        except QuarantineError as e:
            q.problems.append(f"{where}: {e}")
            continue
        q.entries[tid] = Entry(tid, issue, added, expires, reason)
        if today > expires:
            q.problems.append(f"{source}: {tid}: quarantine expired on {expires} ({issue or 'no issue'});"
                              " fix the test and remove the entry, or renew it with a new date")
    return q


def load(path: Path, today: dt.date, max_days: int = 14, needs_issue: bool = True,
         source: str = "") -> Quarantine:
    """The repo's list; no file is an empty list. source names it in problems (default: path)."""
    source = source or str(path)
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return Quarantine()
    except (OSError, UnicodeDecodeError) as e:
        return Quarantine(problems=[f"{source}: cannot be read: {type(e).__name__}"])
    return parse(text, today, max_days, needs_issue, source=source)


def apply(v: Verdict, q: Quarantine, today: dt.date) -> Verdict:
    """The verdict with every failing quarantined test QUARANTINED, and failed when the list
    has a problem (an expired entry is one)."""
    active = q.active(today)
    tests, moved = [], 0
    for c in v.tests:
        e = active.get(c.test_id)
        if c.status == VerdictStatus.UNEXPECTED.value and e is not None:
            why = f"quarantined until {e.expires}: {e.issue or 'no issue'}" + (
                f" ({c.reason})" if c.reason else "")
            tests.append(CaseVerdict(c.test_id, VerdictStatus.QUARANTINED.value, why))
            moved += 1
        else:
            tests.append(c)
    counts = dict(v.counts)
    if moved:
        counts[VerdictStatus.UNEXPECTED.value] -= moved
        if not counts[VerdictStatus.UNEXPECTED.value]:
            del counts[VerdictStatus.UNEXPECTED.value]
        counts[VerdictStatus.QUARANTINED.value] = counts.get(VerdictStatus.QUARANTINED.value, 0) + moved
    unexpected = counts.get(VerdictStatus.UNEXPECTED.value, 0)
    no_results = v.reason.startswith("no test results")
    reasons = [r for r in v.reason.split("; ") if r and not r.endswith("unexpected test(s)")]
    if unexpected:
        reasons.insert(0, f"{unexpected} unexpected test(s)")
    if q.problems:
        reasons.append("quarantine: " + "; ".join(q.problems[:5])
                       + (f" (+{len(q.problems) - 5} more)" if len(q.problems) > 5 else ""))
    passed = not no_results and unexpected == 0 and not q.problems
    if no_results:
        reasons = [v.reason] + [r for r in reasons if r != v.reason]
    return Verdict(run_id=v.run_id, passed=passed, counts=dict(sorted(counts.items())), tests=tests,
                   reason="; ".join(dict.fromkeys(reasons)), inputs=v.inputs)


def only_landed(change: Quarantine, base: Quarantine) -> Quarantine:
    """The change's list with only the entries its base already has (the base's own entry: its
    issue and expiry), so a change cannot quarantine the test it breaks. An entry the change adds
    or renews applies once it lands. The change's own problems still fail the run."""
    return Quarantine(entries={t: e for t, e in base.entries.items() if t in change.entries},
                      problems=change.problems)


def add(path: Path, test_id: str, issue: str, today: dt.date, days: int, max_days: int = 14,
        reason: str = "") -> Entry:
    """Append an entry to the list (an agent's quarantine): added today, expiring in `days`."""
    if not 1 <= days <= max_days:
        raise QuarantineError(f"--days must be 1 to max_days ({max_days}), not {days}")
    if not ISSUE.fullmatch(issue):
        raise QuarantineError(f"issue must be a GitHub issue URL, not {issue[:80]!r}")
    if not test_id.strip() or "\n" in test_id or '"' in test_id or "\\" in test_id:
        raise QuarantineError(f"test id {test_id[:80]!r} cannot be listed")
    if '"' in reason or "\\" in reason or "\n" in reason:
        raise QuarantineError("reason must be one line without quotes or backslashes")
    path = Path(path)
    old = path.read_text(encoding="utf-8") if path.exists() else (
        "# Tests quarantined from blocking (test-pipelines V1-TST-01). Each needs an issue and an\n"
        "# expiry date; CI fails once the date passes.\n")
    current = parse(old, today, max_days, needs_issue=True, source=str(path))
    if test_id in current.entries:
        raise QuarantineError(f"{test_id} is already quarantined (until {current.entries[test_id].expires})")
    e = Entry(test_id, issue, today, today + dt.timedelta(days=days), reason)
    block = (f'\n[[test]]\nid = "{e.id}"\nissue = "{e.issue}"\nadded = "{e.added}"\n'
             f'expires = "{e.expires}"\n' + (f'reason = "{reason}"\n' if reason else ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(old + ("" if old.endswith("\n") else "\n") + block, encoding="utf-8")
    return e
