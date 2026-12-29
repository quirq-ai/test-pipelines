"""infra-config's TOML files, read as data.

The readers here (policy, recurrence, failure labels) take an infra-config checkout and read
`config/<name>.toml` with tomllib. They never import or run infra-config's own code (its
`tools/qqcfg.py`), because they run in jobs that hold a write token: a file of that repo is data
to them, never a program. infra-config's own CI validates the files against their schemas.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

from qqresults.errors import Error


class InfraConfigError(Error):
    pass


def read(root: Path, name: str) -> dict:
    """config/<name>.toml of the infra-config checkout at root, parsed."""
    path = Path(root) / "config" / f"{name}.toml"
    if not (Path(root) / "config").is_dir():
        raise InfraConfigError(f"{root}: not an infra-config checkout (no config/)")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise InfraConfigError(f"{root}: no config/{name}.toml") from None
    except (OSError, UnicodeDecodeError) as e:
        raise InfraConfigError(f"{root}: config/{name}.toml cannot be read: {type(e).__name__}") from None
    except tomllib.TOMLDecodeError as e:
        raise InfraConfigError(f"{root}: config/{name}.toml: {e}") from None
