"""The calibration files in the state folder. `obsbot_tiny2.state` tells which folder that is.

The files can show the room of the user. Thus only the user can open the folders and the files that this
module makes.
"""

from __future__ import annotations

import json
import math
import os
import shlex
import time
from pathlib import Path
from typing import Any

from obsbot_tiny2.errors import ObsbotError
from obsbot_tiny2.state import state_folder

LENS_FILE = "lens.json"
FLOOR_FILE = "floor.json"
OFFSET_FILE = "offset.json"
HOMOGRAPHY_FILE = "homography.json"
SESSION_FILE = "session.json"


class CalibrationError(ObsbotError):
    """A calibration file is missing or damaged, or a calibration cannot continue."""


def calibrate_command(folder: str | os.PathLike[str] | None = None) -> str:
    """Return the start of a `calibrate` command that uses the same state folder, for a message.

    The command contains `--state` only if `folder` is not the default folder.
    """
    if folder is None or state_folder(folder) == state_folder(None):
        return "obsbot-tiny2 calibrate"
    return f"obsbot-tiny2 calibrate --state {shlex.quote(os.fspath(folder))}"


def lens_path(folder: str | os.PathLike[str] | None = None) -> Path:
    """Return the path of the installed lens calibration."""
    return state_folder(folder) / LENS_FILE


def floor_path(folder: str | os.PathLike[str] | None = None) -> Path:
    """Return the path of the installed floor calibration."""
    return state_folder(folder) / FLOOR_FILE


def offset_path(folder: str | os.PathLike[str] | None = None) -> Path:
    """Return the path of the installed lens offset."""
    return state_folder(folder) / OFFSET_FILE


def homography_path(folder: str | os.PathLike[str] | None = None) -> Path:
    """Return the path of the installed homography."""
    return state_folder(folder) / HOMOGRAPHY_FILE


def git_work_tree(folder: str | os.PathLike[str]) -> Path | None:
    """Return the git work tree that contains a folder, or None if there is none.

    A calibration file in a work tree can go into a public repository by mistake.
    """
    path = Path(folder).expanduser().resolve()
    return next((parent for parent in (path, *path.parents) if (parent / ".git").exists()), None)


def _make_private_folder(path: Path) -> None:
    """Make a folder and its missing parents. Only the user can open the new folders."""
    missing = []
    while not path.exists():
        missing.append(path)
        path = path.parent
    for folder in reversed(missing):
        folder.mkdir(mode=0o700, exist_ok=True)


def make_session_folder(kind: str, folder: str | os.PathLike[str] | None = None) -> Path:
    """Make a new folder for the files of one calibration session. `kind` is `lens`, `floor` or `offset`."""
    base = state_folder(folder) / kind / time.strftime("%Y%m%d-%H%M%S")
    path, number = base, 2
    while path.exists():
        path, number = base.with_name(f"{base.name}-{number}"), number + 1
    _make_private_folder(path)
    return path


def _without_special_numbers(value: Any) -> Any:
    """Replace NaN and infinity with None. JSON has no such numbers."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _without_special_numbers(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_without_special_numbers(item) for item in value]
    return value


def write_json(path: str | os.PathLike[str], document: dict[str, Any]) -> None:
    """Write a JSON file that only the user can read. If the write fails, the old file does not change.

    NaN and infinity become `null`.
    """
    text = json.dumps(_without_special_numbers(document), indent=2, allow_nan=False) + "\n"
    write_private(path, text.encode())


def write_private(path: str | os.PathLike[str], data: bytes) -> None:
    """Write a file that only the user can read. If the write fails, the old file does not change."""
    path = Path(path)
    _make_private_folder(path.parent)
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)       # An old file keeps its mode, thus always make a new file.
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(data)
    os.replace(temporary, path)


def read_json(path: str | os.PathLike[str], file_format: int | None = None) -> dict[str, Any]:
    """Read a JSON file. If `file_format` is given, the `format` of the file must be equal to it."""
    try:
        document = json.loads(Path(path).read_text())
    except FileNotFoundError as error:
        raise CalibrationError(f"there is no file {path}") from error
    except (OSError, ValueError) as error:
        raise CalibrationError(f"cannot read {path}: {error}") from error
    if not isinstance(document, dict):
        raise CalibrationError(f"{path} does not contain a JSON object")
    if file_format is not None and document.get("format") != file_format:
        raise CalibrationError(f"{path} has the format {document.get('format')!r}; the correct format is {file_format}")
    return document
