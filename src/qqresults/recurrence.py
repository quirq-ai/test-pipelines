"""Failure classes and recurrence (V1-TST-04, plan §5.10; infra-config postmortem.toml).

Every failure record has a class: the `failure_class` link when one is linked and readable (the
public store withholds free-text link values, so there it never is), else
`<kind>/<stage>/<signal>` from the record's public labels, `-` for an empty one (a security
record's withheld labels read `withheld`). So two held canaries that fired the same
probe signal share a class, and a canary held at deploy does not share one with a held probe.

A class seen `same_class_count` times (2) within `window_days` (14) opens one "close the class"
work item (`[recurrence]`), a GitHub issue labelled `qq-close-the-class` in this repo, found again
by the marker its body starts with. It lists the records and says what closes it: one of
`closed_by` (a new test, fuzz target or corpus entry, gate or health signal) landing and running.
A later occurrence updates the issue, and reopens it when it was closed before that record opened:
the fix did not close the class. Only the record kinds a postmortem trigger covers count (the
`records` lists of the triggers whose postmortem is not just "track", when infra-config has them;
else held canaries, rollbacks, auto-reverts and fuzz findings), and never the planted demo record
or a security record, which is never mirrored to a public issue. The issue carries only public
values: record ids, kinds and the class.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from qqresults.errors import Error
from qqresults.model import FailureKind

LABEL = "qq-close-the-class"
DEFAULT_KINDS = (FailureKind.CANARY_HELD.value, FailureKind.CANARY_ROLLBACK.value,
                 FailureKind.AUTO_REVERT.value, FailureKind.FUZZ.value)


class RecurrenceError(Error):
    pass


@dataclass(frozen=True)
class Rule:
    same_class_count: int = 2
    window_days: int = 14
    closed_by: tuple[str, ...] = ("test", "fuzz-target", "fuzz-corpus-entry", "gate", "health-signal")
    kinds: tuple[str, ...] = DEFAULT_KINDS


def rule_from_infra_config(root: Path) -> Rule:
    """[recurrence] and the triggers of an infra-config checkout's postmortem.toml (infra.py)."""
    from qqresults import infra
    try:
        pm = infra.read(Path(root), "postmortem")
    except infra.InfraConfigError as e:
        raise RecurrenceError(str(e)) from None
    try:
        rec = pm["recurrence"]
        # A trigger that only tracks its record (post-submit-red) writes no postmortem, so its
        # kinds are not a class to close: two red runs of unrelated tests share one class.
        listed = [k for t in pm.get("trigger", []) if t.get("postmortem") != "track"
                  for k in t.get("records", [])]
        return Rule(same_class_count=int(rec["same_class_count"]), window_days=int(rec["window_days"]),
                    closed_by=tuple(rec["closed_by"]),
                    kinds=tuple(dict.fromkeys(listed)) if listed else DEFAULT_KINDS)
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise RecurrenceError(f"{root}: config/postmortem.toml has no usable [recurrence]: {e}") from None


def failure_class(state) -> str:
    from qqresults import failures
    linked = state.current.failure_class
    if linked and linked != failures.WITHHELD:
        return linked
    r = state.record
    return "/".join(x or "-" for x in (r.kind, r.stage, r.signal))


def marker(cls: str) -> str:
    return f"<!-- {LABEL}:{hashlib.sha256(cls.encode()).hexdigest()[:16]} -->"


@dataclass
class Recurring:
    cls: str
    records: list = field(default_factory=list)     # failures.State, oldest first

    @property
    def last_opened(self) -> str:
        return self.records[-1].record.opened_at


def find(states, now: dt.datetime, rule: Rule = Rule()) -> list[Recurring]:
    """The classes with at least same_class_count records opened in the window."""
    from qqresults.scorecard import DEMO_RECORDS

    since = (now.astimezone(dt.UTC) - dt.timedelta(days=rule.window_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    by_class: dict[str, list] = defaultdict(list)
    for st in states:
        r = st.record
        # A security record is never mirrored to a public issue (failures.py), and a
        # close-the-class issue would list it: it stays out (its owners handle it privately).
        if r.kind not in rule.kinds or r.id in DEMO_RECORDS or r.opened_at < since or st.security:
            continue
        by_class[failure_class(st)].append(st)
    out = []
    for cls, sts in sorted(by_class.items()):
        sts.sort(key=lambda s: (s.record.opened_at, s.record.id))
        if len(sts) >= rule.same_class_count:
            out.append(Recurring(cls, sts))
    return out


def issue_title(rc: Recurring) -> str:
    return f"Close the class: {rc.cls} ({len(rc.records)} failures in the window)"


def issue_body(rc: Recurring, rule: Rule) -> str:
    rows = "\n".join(f"- `{s.record.id}` ({s.record.kind}, {s.record.repo}, opened {s.record.opened_at})"
                     for s in rc.records)
    return (f"{marker(rc.cls)}\n"
            f"Failure class `{rc.cls}` recurred: {len(rc.records)} failure records within "
            f"{rule.window_days} days (infra-config postmortem.toml [recurrence], "
            f"{rule.same_class_count} or more opens this item).\n\n{rows}\n\n"
            "This item is done only when one of these lands and runs, so the class cannot recur "
            f"unseen: {', '.join(rule.closed_by)}. Link it here, then close the issue. A later "
            "failure of this class reopens it.\n\n"
            "Opened by the test-pipelines scorecard workflow (V1-TST-04, plan §5.10).")


def file_items(recurring: list[Recurring], repo: str, token: str, rule: Rule, call) -> list[str]:
    """Create or update one issue per recurring class; returns what was done, one line each."""
    from qqresults.backends.github import API, GitHubAPIError

    done = []
    status, issues = 0, None
    found: list[dict] = []
    for page in range(1, 21):
        status, issues = call("GET", f"{API}/repos/{repo}/issues?labels={LABEL}&state=all"
                              f"&per_page=100&page={page}", token)
        if status != 200:
            raise GitHubAPIError(f"{repo}: listing {LABEL} issues: HTTP {status}")
        found += [i for i in issues if "pull_request" not in i]
        if len(issues) < 100:
            break
    for rc in recurring:
        title, body = issue_title(rc), issue_body(rc, rule)
        mine = sorted((i for i in found if (i.get("body") or "").startswith(marker(rc.cls))),
                      key=lambda i: i["number"])
        if not mine:
            status, _ = call("POST", f"{API}/repos/{repo}/labels", token,
                             {"name": LABEL, "color": "d93f0b",
                              "description": "a failure class recurred (test-pipelines V1-TST-04)"})
            if status not in (201, 422):
                raise GitHubAPIError(f"{repo}: creating label {LABEL}: HTTP {status}")
            status, created = call("POST", f"{API}/repos/{repo}/issues", token,
                                   {"title": title, "body": body, "labels": [LABEL]})
            if status != 201:
                raise GitHubAPIError(f"{repo}: opening the close-the-class issue: HTTP {status} "
                                     "(the token needs issues: write)")
            found.append(created)
            done.append(f"opened {created.get('html_url')} for {rc.cls}")
            continue
        issue = mine[0]
        want = {"title": title, "body": body}
        closed_at = issue.get("closed_at") or ""
        if issue.get("state") == "closed" and closed_at and rc.last_opened > closed_at:
            want["state"] = "open"     # it recurred after the fix: the class is not closed
        if any(issue.get(k) != v for k, v in want.items()):
            status, _ = call("PATCH", f"{API}/repos/{repo}/issues/{issue['number']}", token, want)
            if status != 200:
                raise GitHubAPIError(f"{repo}#{issue['number']}: updating: HTTP {status}")
            done.append(f"{'reopened' if want.get('state') else 'updated'} {issue.get('html_url')} "
                        f"for {rc.cls}")
        else:
            done.append(f"unchanged {issue.get('html_url')} for {rc.cls}")
    return done
