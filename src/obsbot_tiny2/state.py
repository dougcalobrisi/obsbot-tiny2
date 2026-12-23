"""The state folder: where the library keeps the presets and the calibration files of this computer.

The first of these values that is set gives the folder:

1. The argument of the function.
2. The environment variable `OBSBOT_TINY2_STATE`.
3. The default, `~/.local/state/obsbot-tiny2`.

This module uses the standard library only.
"""

from __future__ import annotations

import os
from pathlib import Path

STATE_ENVIRONMENT_VARIABLE = "OBSBOT_TINY2_STATE"
DEFAULT_STATE_FOLDER = "~/.local/state/obsbot-tiny2"


def state_folder(folder: str | os.PathLike[str] | None = None) -> Path:
    """Return the path of the state folder. This function does not make the folder."""
    return Path(folder or os.environ.get(STATE_ENVIRONMENT_VARIABLE) or DEFAULT_STATE_FOLDER).expanduser()
