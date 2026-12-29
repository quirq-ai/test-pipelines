"""The scorecard's org rows: revert precision (gardener), rollback time (release), recurring classes."""
from __future__ import annotations

import datetime as dt
import json

from qqresults import scorecard


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return path


def test_precision_missing_is_not_measured(tmp_path):
    m = scorecard.revert_precision(tmp_path / "nope.json")
    assert not m.measured and "ledger" in m.detail
    assert not scorecard.revert_precision(None).measured


def test_precision_from_the_summary(tmp_path):
    p = write(tmp_path / "p.json", {"schema": "qq-gardener-precision/1", "by_kind": {
        "all": {"confirmed": 9, "wrong": 1, "closed": 3, "expired": 0, "pending": 2,
                "precision": 0.9}}})
    m = scorecard.revert_precision(p)
    assert m.value == 90.0 and m.unit == "%" and "2 pending, 3 closed" in m.detail
    assert "expired" not in m.detail


def test_precision_with_nothing_judged_is_not_measured(tmp_path):
    p = write(tmp_path / "p.json", {"schema": "qq-gardener-precision/1", "by_kind": {
        "all": {"confirmed": 0, "wrong": 0, "pending": 3, "precision": None}}})
    assert not scorecard.revert_precision(p).measured


def test_precision_bad_files(tmp_path):
    assert "schema" in scorecard.revert_precision(
        write(tmp_path / "a.json", {"schema": "qq-gardener-precision/2"})).detail
    assert "does not read" in scorecard.revert_precision(write(tmp_path / "b.json", "{")).detail
    assert "malformed" in scorecard.revert_precision(write(tmp_path / "c.json", {
        "schema": "qq-gardener-precision/1", "by_kind": {"all": {"confirmed": "x"}}})).detail


def rb(seconds, trigger, at):
    return {"schema": "qq-rollback-time/1", "repo": "quirq-ai/xo-space", "channel": "stable",
            "trigger": trigger, "finished_at": at, "seconds": seconds}


def test_rollback_time_newest_drill_and_median(tmp_path):
    d = tmp_path / "rollbacks"
    write(d / "a.json", rb(300, "drill", "2026-12-01T00:00:00Z"))
    write(d / "b.json", rb(120, "drill", "2026-12-20T00:00:00Z"))
    write(d / "c.json", rb(900, "manual", "2026-12-21T00:00:00Z"))
    write(d / "d.json", "{")
    m = scorecard.rollback_time(d)
    assert m.value == 120 and "median 300 s over 3" in m.detail and "1 record(s) did not read" in m.detail


def test_rollback_time_without_a_drill_is_not_measured(tmp_path):
    d = tmp_path / "rollbacks"
    write(d / "a.json", rb(200, "soak", "2026-12-01T00:00:00Z"))
    m = scorecard.rollback_time(d)
    assert not m.measured and "no drill yet" in m.detail
    assert "no rollback recorded" in scorecard.rollback_time(tmp_path / "none").detail


def test_the_card_shows_the_org_rows(tmp_path):
    from qqresults.store import FileStore
    st = FileStore(tmp_path / "store")
    card = scorecard.Scorecard("t", "s", "u")
    card.org = scorecard.org_metrics(st, dt.datetime.now(dt.UTC), None, None)
    text = scorecard.to_markdown(card)
    assert "## Across the org" in text
    assert "| Recurring failure classes | 0 | 0 |" in text
    assert "| Revert precision | not measured |" in text
    assert "| Rollback time | not measured |" in text


def test_rollback_records_with_nan_or_a_bad_time_do_not_read(tmp_path):
    d = tmp_path / "rollbacks"
    write(d / "a.json", '{"schema": "qq-rollback-time/1", "trigger": "drill", '
                        '"finished_at": "2026-12-01T00:00:00Z", "seconds": NaN}')
    write(d / "b.json", rb(10, "drill", "2026-12-01 | injected"))
    m = scorecard.rollback_time(d)
    assert not m.measured and "2 record(s) did not read" in m.detail
