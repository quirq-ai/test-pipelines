import json

import pytest

from qqresults import cli


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0
    assert "qqresults" in capsys.readouterr().out


def test_compat_plan_creates_the_out_folder(tmp_path, monkeypatch, capsys):
    # compat.yml writes the plan to "$RUNNER_TEMP/plan/plan.json", a folder nothing else creates:
    # every scheduled run failed there until the plan made its own folder.
    plan = {"repos": [{"repo": "x", "branch": "main", "sha": "a" * 40}], "skipped": [],
            "qq": "b" * 40, "infra_config": "c" * 40}
    monkeypatch.setattr(cli.compat, "make_plan", lambda *a, **k: plan)
    out = tmp_path / "plan" / "plan.json"
    assert cli.main(["compat", "plan", "--org", "quirq-ai", "--skip", str(tmp_path / "skip.toml"),
                     "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == plan
    assert "check x at main" in capsys.readouterr().out
