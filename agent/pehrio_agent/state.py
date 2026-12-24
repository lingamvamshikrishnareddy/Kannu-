"""What the connector remembers between runs, in a folder only its own user can read."""

import json
import os
import sys
from pathlib import Path


def state_dir() -> Path:
    custom = os.environ.get("PEHRIO_HOME")
    if custom:
        d = Path(custom)
    elif sys.platform == "win32":
        d = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Pehrio"
    else:
        d = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "pehrio"
    d.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        d.chmod(0o700)
    return d


def write_private(path: Path, data: dict):
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
