"""The dimensions of the ChArUco board. This module uses the standard library only.

A ChArUco board is a chessboard with ArUco markers in the white squares. Each marker has a number,
thus the software can identify the corners when a part of the board is not in the picture.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from obsbot_tiny2.calibration.state import CalibrationError


@dataclass(frozen=True)
class BoardSpec:
    """The dimensions of a ChArUco board.

    The default board has 9 x 7 squares of 25 mm, with markers of 18.75 mm from `DICT_4X4_50`.
    Measure the squares after you print the board. A wrong size makes the distances wrong, but it
    does not change the focal length in pixels.
    """

    squares_across: int = 9
    squares_down: int = 7
    square_mm: float = 25.0
    marker_mm: float = 18.75
    dictionary: str = "DICT_4X4_50"

    def __post_init__(self) -> None:
        if self.squares_across < 4 or self.squares_down < 4:
            raise ValueError("the board must have 4 squares or more in each direction")
        if not (math.isfinite(self.square_mm) and self.square_mm > 0):
            raise ValueError("the square size must be more than 0")
        if not 0 < self.marker_mm < self.square_mm:
            raise ValueError("the markers must be smaller than the squares")

    @property
    def corners_across(self) -> int:
        """The number of inner corners in one row."""
        return self.squares_across - 1

    @property
    def corners_down(self) -> int:
        """The number of inner corners in one column."""
        return self.squares_down - 1

    @property
    def corner_count(self) -> int:
        """The number of inner corners."""
        return self.corners_across * self.corners_down

    @property
    def minimum_corners(self) -> int:
        """The number of corners that a good view must show: one half of all corners."""
        return self.corner_count // 2

    def to_dict(self) -> dict[str, Any]:
        """Return the dimensions for a JSON file."""
        return asdict(self)

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> BoardSpec:
        """Make a `BoardSpec` from the result of `to_dict`."""
        try:
            return cls(**values)
        except TypeError as error:
            raise CalibrationError(f"the board dimensions are not correct: {error}") from error
