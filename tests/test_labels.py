"""Item 27: the public labels come from infra-config's postmortem.toml [labels]."""
from __future__ import annotations

from pathlib import Path

import pytest

from qqresults import failures
from qqresults.cli import main

QQCFG = '''
import tomllib
from pathlib import Path
class ConfigError(Exception):
    pass
def load(root):
    p = Path(root) / "config" / "postmortem.toml"
    try:
        return {"postmortem": tomllib.loads(p.read_text())}
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(str(e))
'''


def infra(tmp_path: Path, postmortem: str) -> Path:
    root = tmp_path / "infra-config"
    (root / "tools").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "tools" / "qqcfg.py").write_text(QQCFG)
    (root / "config" / "postmortem.toml").write_text(postmortem)
    return root


LABELS = '''[labels]
stage = ["probe", "smoke"]
signal = ["health"]
channel = ["canary"]
'''


@pytest.fixture(autouse=True)
def _reset():
    yield
    failures.use_labels(None)


def test_labels_are_read_from_infra_config(tmp_path):
    got = failures.labels_from_infra_config(infra(tmp_path, LABELS))
    assert got == {"stage": {"probe", "smoke"}, "signal": {"health"}, "channel": {"canary"}}
    failures.use_labels(got)
    assert failures.public_value("smoke", "quirq-ai/x", "stage") == "smoke"
    assert failures.public_value("deploy", "quirq-ai/x", "stage") == failures.WITHHELD
    failures.use_labels(None)
    assert failures.public_value("deploy", "quirq-ai/x", "stage") == "deploy"


def test_no_labels_table_keeps_the_built_in_list(tmp_path):
    assert failures.labels_from_infra_config(infra(tmp_path, "[recurrence]\n")) is None


@pytest.mark.parametrize("body, says", [
    ('[labels]\nstage = ["probe"]\nsignal = ["health"]\n', "missing: channel"),
    ('[labels]\nstage = ["probe"]\nsignal = ["health"]\nchannel = ["c"]\nkind = ["x"]\n',
     "unknown: kind"),
    ('[labels]\nstage = []\nsignal = ["health"]\nchannel = ["c"]\n', "non-empty list"),
    ('[labels]\nstage = ["Probe Stage"]\nsignal = ["health"]\nchannel = ["c"]\n', "lower-case"),
    ('[labels]\nstage = ["withheld"]\nsignal = ["health"]\nchannel = ["c"]\n', "cannot be public"),
    ('[labels]\nstage = ["probe"]\nsignal = ["xss"]\nchannel = ["c"]\n', "cannot be public"),
])
def test_a_bad_list_is_refused(tmp_path, body, says):
    with pytest.raises(failures.FailureError, match=says):
        failures.labels_from_infra_config(infra(tmp_path, body))


def test_not_a_checkout_is_refused(tmp_path):
    with pytest.raises(failures.FailureError, match="not an infra-config checkout"):
        failures.labels_from_infra_config(tmp_path)


def test_failure_open_uses_the_infra_config_list(tmp_path, capsys):
    root = infra(tmp_path, LABELS)
    pub = tmp_path / "pub"
    args = ["failure", "open", "--dir", str(tmp_path / "f"), "--kind", "canary-held",
            "--repo", "quirq-ai/xo-space", "--subject", "a" * 40, "--stage", "smoke",
            "--signal", "error-rate", "--public-copy", str(pub)]
    assert main(args + ["--infra-config", str(root)]) == 0
    text = "".join(p.read_text() for p in pub.rglob("failure.json"))
    assert '"stage":"smoke"' in text and '"signal":"withheld"' in text


def test_a_bad_list_fails_the_command(tmp_path, capsys):
    root = infra(tmp_path, '[labels]\nstage = ["probe"]\n')
    assert main(["failure", "list", "--dir", str(tmp_path), "--infra-config", str(root)]) == 1
    assert "missing" in capsys.readouterr().err


def test_collect_keeps_the_built_in_list_when_the_config_does_not_read(tmp_path, capsys, monkeypatch):
    from qqresults import cli
    root = infra(tmp_path, "[labels\n")
    called = {}
    monkeypatch.setattr(cli, "cmd_collect", lambda args: called.setdefault("ran", True) and 0)
    assert main(["collect", "--store", str(tmp_path / "s"), "--repo", "o/x",
                 "--infra-config", str(root)]) == 0
    out = capsys.readouterr()
    assert called and "using the built-in values" in out.err
    assert "::warning::postmortem.toml [labels]" in out.out
    assert failures.PUBLIC_LABELS == failures.DEFAULT_LABELS


def test_collect_holds_back_failure_records_while_the_labels_do_not_read(tmp_path, monkeypatch):
    # Audit R2: the store is write-once, so a record filtered with the wrong labels stays wrong.
    from qqresults import backends
    root = infra(tmp_path, "[labels\n")
    warnings = tmp_path / "warnings.txt"
    monkeypatch.setenv("QQ_CONFIG_WARNINGS", str(warnings))
    gh = backends.load("github")
    seen = []
    monkeypatch.setattr(gh, "collect", lambda repo, st, token, **kw: seen.append(kw.get("prefixes")) or (0, 0, []))
    assert main(["collect", "--store", str(tmp_path / "s"), "--repo", "o/x",
                 "--infra-config", str(root)]) == 0
    assert seen == [(gh.ARTIFACT_PREFIX,)]
    assert "failure records are not collected" in warnings.read_text()
    seen.clear()
    (root / "config" / "postmortem.toml").write_text(LABELS)
    assert main(["collect", "--store", str(tmp_path / "s"), "--repo", "o/x",
                 "--infra-config", str(root)]) == 0
    assert seen == [None]   # every prefix again
