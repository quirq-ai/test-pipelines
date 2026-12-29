import dataclasses
import datetime as dt

from qqresults import cli, failures, recurrence
from qqresults.store import FileStore

from test_failures import FakeGitHub

NOW = dt.datetime(2026, 12, 28, 12, tzinfo=dt.UTC)


def record(store_root, subject, opened, kind="canary-held", stage="probe", signal="health"):
    f = failures.new(kind, "quirq-ai/xo-space", subject, stage=stage, signal=signal)
    f = dataclasses.replace(f, opened_at=opened)
    st, _ = failures.open_record(f, store_root / "failures")
    return st


def test_a_record_gets_its_class_from_kind_stage_and_signal_or_its_link(tmp_path):
    st = record(tmp_path, "sha256:1", "2026-12-20T00:00:00Z")
    assert recurrence.failure_class(st) == "canary-held/probe/health"
    failures.add_link(st.path, "failure_class", "flaky-probe-timeout")
    assert recurrence.failure_class(failures.read(st.path)) == "flaky-probe-timeout"
    bare = record(tmp_path, "sha256:2", "2026-12-20T00:00:00Z", stage="", signal="")
    assert recurrence.failure_class(bare) == "canary-held/-/-"


def test_a_planted_second_occurrence_files_the_work_item(tmp_path):
    # V1-TST-04 done-when: the second held canary of one class within 14 days files the item.
    store = FileStore(tmp_path)
    record(tmp_path, "sha256:first", "2026-12-20T09:00:00Z")
    assert recurrence.find(store.failures(), NOW) == []                       # once is not a class
    record(tmp_path, "sha256:second", "2026-12-27T09:00:00Z")
    found = recurrence.find(store.failures(), NOW)
    assert [(rc.cls, len(rc.records)) for rc in found] == [("canary-held/probe/health", 2)]
    gh = FakeGitHub()
    assert recurrence.file_items(found, "o/x", "tok", recurrence.Rule(), gh)[0].startswith("opened")
    [issue] = gh.issues
    assert issue["labels"] == ["qq-close-the-class"]
    assert issue["body"].startswith(recurrence.marker("canary-held/probe/health"))
    assert "test, fuzz-target, fuzz-corpus-entry, gate, health-signal" in issue["body"]
    # Filing again updates nothing and opens no second item.
    assert recurrence.file_items(found, "o/x", "tok", recurrence.Rule(), gh)[0].startswith("unchanged")
    assert len(gh.issues) == 1


def test_a_closed_item_reopens_when_the_class_recurs_after_the_fix(tmp_path):
    store = FileStore(tmp_path)
    record(tmp_path, "sha256:a", "2026-12-20T09:00:00Z")
    record(tmp_path, "sha256:b", "2026-12-21T09:00:00Z")
    gh = FakeGitHub()
    recurrence.file_items(recurrence.find(store.failures(), NOW), "o/x", "tok", recurrence.Rule(), gh)
    gh.issues[0].update(state="closed", closed_at="2026-12-22T00:00:00Z")
    record(tmp_path, "sha256:c", "2026-12-27T09:00:00Z")
    done = recurrence.file_items(recurrence.find(store.failures(), NOW), "o/x", "tok", recurrence.Rule(), gh)
    assert done[0].startswith("reopened") and gh.issues[0]["state"] == "open"
    assert "3 failure records" in gh.issues[0]["body"]


def test_old_red_run_and_demo_records_never_count(tmp_path):
    store = FileStore(tmp_path)
    record(tmp_path, "sha256:old", "2026-11-01T00:00:00Z")
    record(tmp_path, "sha256:new", "2026-12-27T00:00:00Z")
    record(tmp_path, "r1", "2026-12-27T00:00:00Z", kind="red-run")
    record(tmp_path, "r2", "2026-12-27T01:00:00Z", kind="red-run")
    f = dataclasses.replace(failures.new("canary-held", "quirq-ai/test-pipelines", "planted-canary-demo-v0",
                                         stage="probe", signal="health"), opened_at="2026-12-27T02:00:00Z")
    failures.open_record(f, tmp_path / "failures")
    assert recurrence.find(store.failures(), NOW) == []
    assert recurrence.find(store.failures(), NOW, recurrence.Rule(kinds=("red-run",)))[0].cls == "red-run/probe/health"


def test_cli_prints_the_classes(tmp_path, capsys):
    record(tmp_path, "sha256:a", "2026-12-27T09:00:00Z")
    assert cli.main(["recurrence", "--store", str(tmp_path)]) == 0
    assert "no failure class recurred" in capsys.readouterr().out


def test_tracked_triggers_do_not_count(tmp_path):
    root = tmp_path / "ic"
    (root / "tools").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "tools" / "qqcfg.py").write_text(
        "import tomllib\nfrom pathlib import Path\n"
        "def load(root):\n"
        "    return {'postmortem': tomllib.loads((Path(root) / 'config' / 'postmortem.toml').read_text())}\n")
    (root / "config" / "postmortem.toml").write_text(
        '[recurrence]\nsame_class_count = 2\nwindow_days = 14\nclosed_by = ["test"]\n'
        '[[trigger]]\nevent = "canary-deploy-failed"\npostmortem = "required"\nrecords = ["canary-held"]\n'
        '[[trigger]]\nevent = "post-submit-red"\npostmortem = "track"\nrecords = ["red-run"]\n')
    from qqresults import recurrence
    assert recurrence.rule_from_infra_config(root).kinds == ("canary-held",)


def test_a_closed_item_stays_closed_while_nothing_recurs_after_it(tmp_path):
    store = FileStore(tmp_path)
    record(tmp_path, "sha256:a", "2026-12-20T09:00:00Z")
    record(tmp_path, "sha256:b", "2026-12-21T09:00:00Z")
    gh = FakeGitHub()
    found = recurrence.find(store.failures(), NOW)
    recurrence.file_items(found, "o/x", "tok", recurrence.Rule(), gh)
    gh.issues[0].update(state="closed", closed_at="2026-12-22T00:00:00Z")
    done = recurrence.file_items(found, "o/x", "tok", recurrence.Rule(), gh)
    assert done[0].startswith("unchanged") and gh.issues[0]["state"] == "closed"


def test_a_pull_request_with_the_marker_is_not_the_item(tmp_path):
    store = FileStore(tmp_path)
    record(tmp_path, "sha256:a", "2026-12-20T09:00:00Z")
    record(tmp_path, "sha256:b", "2026-12-21T09:00:00Z")
    found = recurrence.find(store.failures(), NOW)
    gh = FakeGitHub()
    gh.issues.append({"number": 1, "labels": [recurrence.LABEL], "state": "open", "pull_request": {},
                      "body": recurrence.marker(found[0].cls), "html_url": "https://github.com/o/x/pull/1"})
    gh.issues += [{"number": n, "labels": [recurrence.LABEL], "state": "closed", "body": "other",
                   "html_url": f"https://github.com/o/x/issues/{n}"} for n in range(2, 151)]
    done = recurrence.file_items(found, "o/x", "tok", recurrence.Rule(), gh)
    assert done[0].startswith("opened") and len([c for c in gh.calls if c[0] == "GET"]) == 2


def test_security_records_never_reach_a_close_the_class_issue(tmp_path):
    for subject, opened in (("sha256:a", "2026-12-20T09:00:00Z"), ("sha256:b", "2026-12-21T09:00:00Z")):
        f = failures.new("fuzz", "quirq-ai/xo-space", subject, security=True)
        failures.open_record(dataclasses.replace(f, opened_at=opened), tmp_path / "failures")
    assert recurrence.find(FileStore(tmp_path).failures(), NOW) == []


def test_infra_config_code_is_never_run(tmp_path):
    root = tmp_path / "ic"
    (root / "tools").mkdir(parents=True)
    (root / "config").mkdir()
    marker_file = tmp_path / "ran"
    (root / "tools" / "qqcfg.py").write_text(f"open({str(marker_file)!r}, 'w').write('ran')\n")
    (root / "config" / "postmortem.toml").write_text(
        '[recurrence]\nsame_class_count = 2\nwindow_days = 14\nclosed_by = ["test"]\n'
        '[labels]\nstage = ["probe"]\nsignal = ["health"]\nchannel = ["canary"]\n')
    (root / "config" / "flakes.toml").write_text('[verdict]\nretry_failed = 2\ncompare_with_base = true\n')
    from qqresults import policy
    recurrence.rule_from_infra_config(root)
    failures.labels_from_infra_config(root)
    policy.from_infra_config(root)
    assert not marker_file.exists()


def test_a_bad_config_leaves_the_built_in_rule_for_the_scorecard_job(tmp_path, capsys):
    root = tmp_path / "ic"
    (root / "config").mkdir(parents=True)
    (root / "config" / "postmortem.toml").write_text("[recurrence\n")
    (tmp_path / "store").mkdir()
    assert cli.main(["recurrence", "--store", str(tmp_path / "store"), "--infra-config", str(root)]) == 0
    assert "using the built-in values" in capsys.readouterr().err
    assert cli.main(["scorecard", "--store", str(tmp_path / "store"), "--infra-config", str(root)]) == 0


def test_a_bad_config_leaves_the_json_card_parsing(tmp_path, capsys, monkeypatch):
    # Audit T1: the workflow writes stdout into scorecard.json, so a warning must not go there.
    import json
    root = tmp_path / "ic"
    (root / "config").mkdir(parents=True)
    (root / "config" / "postmortem.toml").write_text("[recurrence\n")
    (root / "config" / "flakes.toml").write_text("[exoneration\n")
    (tmp_path / "store").mkdir()
    monkeypatch.setenv("QQ_CONFIG_WARNINGS", str(tmp_path / "w.txt"))
    capsys.readouterr()
    assert cli.main(["scorecard", "--store", str(tmp_path / "store"), "--infra-config", str(root),
                     "--json", "--config-warnings", str(tmp_path / "w.txt")]) == 0
    out = capsys.readouterr()
    card = json.loads(out.out)
    assert "::warning::" in out.err and "::warning::" not in out.out
    assert any("using the built-in values" in w for w in card["config_warnings"])
