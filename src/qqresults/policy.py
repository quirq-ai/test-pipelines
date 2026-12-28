"""Verdict policy, from infra-config's `flakes.toml` [verdict] (read with qqcfg.load).

    retry_failed           how many times failed tests are rerun with the change (0 to 3)
    max_failures_to_retry  more failures than this: the change is broken, so nothing is retried
    compare_with_base      then run the still-failing tests without the change

and [quarantine] (V1-TST-01): max_days, needs_issue and the file a repo lists them in;
[exoneration] (V1-TST-02) and [detection] new_test_runs, max_new_tests (V1-TST-03).
"""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path

from qqresults import flakes as _flakes
from qqresults.errors import Error


class PolicyError(Error):
    pass


MAX_RETRIES = 3   # each retry reruns every failing test; more only hides a broken change


@dataclass(frozen=True)
class Policy:
    retry_failed: int = 1
    compare_with_base: bool = True
    max_failures_to_retry: int = 20
    quarantine_max_days: int = 14
    quarantine_needs_issue: bool = True
    quarantine_file: str = "infra/quarantine.toml"
    exonerate_known_flakes: bool = True
    new_test_runs: int = 5
    max_new_tests: int = 50
    exoneration: _flakes.Thresholds | None = None    # None: flakes.Thresholds() defaults

    @property
    def thresholds(self) -> _flakes.Thresholds:
        return self.exoneration or _flakes.Thresholds()

    def __post_init__(self):
        if not 0 <= self.retry_failed <= MAX_RETRIES:
            raise PolicyError(f"retry_failed must be 0 to {MAX_RETRIES}, not {self.retry_failed}")
        if self.max_failures_to_retry < 0:
            raise PolicyError(f"max_failures_to_retry must not be negative, "
                              f"not {self.max_failures_to_retry}")
        if not 0 <= self.new_test_runs <= 20:
            raise PolicyError(f"new_test_runs must be 0 to 20, not {self.new_test_runs}")
        if self.max_new_tests < 0:
            raise PolicyError(f"max_new_tests must not be negative, not {self.max_new_tests}")
        if self.quarantine_max_days < 1:
            raise PolicyError(f"quarantine max_days must be at least 1, not {self.quarantine_max_days}")


def from_infra_config(root: Path) -> Policy:
    """Read the policy from an infra-config checkout through its own loader, qqcfg.load."""
    path = Path(root) / "tools" / "qqcfg.py"
    spec = importlib.util.spec_from_file_location("qqcfg", path)
    if spec is None or not path.is_file():
        raise PolicyError(f"{path}: not an infra-config checkout (no tools/qqcfg.py)")
    qqcfg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qqcfg)
    try:
        flakes = qqcfg.load(Path(root))["flakes"]
        v = flakes["verdict"]
    except getattr(qqcfg, "ConfigError", ValueError) as e:
        raise PolicyError(f"{root}: {e}") from None
    q = flakes.get("quarantine", {})
    d = flakes.get("detection", {})
    ex = flakes.get("exoneration")
    try:
        return Policy(retry_failed=int(v["retry_failed"]),
                      compare_with_base=bool(v["compare_with_base"]),
                      max_failures_to_retry=int(v.get("max_failures_to_retry", 20)),
                      quarantine_max_days=int(q.get("max_days", 14)),
                      quarantine_needs_issue=bool(q.get("needs_issue", True)),
                      quarantine_file=str(q.get("file", "infra/quarantine.toml")),
                      exonerate_known_flakes=bool(v.get("exonerate_known_flakes", True)),
                      new_test_runs=int(d.get("new_test_runs", 5)),
                      max_new_tests=int(d.get("max_new_tests", 50)),
                      exoneration=None if ex is None else _thresholds(ex))
    except (KeyError, TypeError, ValueError) as e:
        raise PolicyError(f"{root}: config/flakes.toml has no usable [verdict] or [quarantine]: "
                          f"{e}") from None


def _thresholds(ex: dict) -> _flakes.Thresholds:
    return _flakes.Thresholds(window_days=int(ex["window_days"]), min_runs=int(ex["min_runs"]),
                              min_flaky_runs=int(ex["min_flaky_runs"]),
                              min_flake_rate_pct=float(ex["min_flake_rate_pct"]))
