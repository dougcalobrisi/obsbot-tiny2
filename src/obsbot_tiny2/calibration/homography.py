"""A map from pixels to floor points for one fixed pose of the camera.

A flat floor and a fixed camera give a homography. This is a 3x3 matrix H that maps a pixel (u, v)
to a floor point (x, y):

    [x']   [h11 h12 h13] [u]
    [y'] = [h21 h22 h23] [v]        x = x' / w', y = y' / w'
    [w']   [h31 h32  1 ] [1]

To find H, measure four floor points and find the pixel of each point in a picture. Four points give
eight equations for the eight unknown values.

A homography is correct only for the pan, tilt, zoom and picture size of that picture. If one of
them changes, measure again or use `obsbot_tiny2.calibration.model`, which follows the gimbal.

This module uses the standard library only.
"""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from typing import Any

from obsbot_tiny2.calibration.state import CalibrationError, homography_path, read_json, write_json

HOMOGRAPHY_FORMAT = 1

Point = tuple[float, float]
Matrix = list[list[float]]


def _solve_linear(rows: Sequence[Sequence[float]], values: Sequence[float]) -> list[float]:
    """Solve a square system of linear equations. Uses Gaussian elimination with partial pivoting."""
    size = len(values)
    matrix = [[*row, value] for row, value in zip(rows, values, strict=True)]
    for column in range(size):
        pivot_row = max(range(column, size), key=lambda r: abs(matrix[r][column]))
        if abs(matrix[pivot_row][column]) < 1e-12:
            raise ValueError("the points do not give one homography; three of them can be on one line")
        matrix[column], matrix[pivot_row] = matrix[pivot_row], matrix[column]
        for r in range(size):
            factor = matrix[r][column] / matrix[column][column]
            if r != column and factor:
                for c in range(column, size + 1):
                    matrix[r][c] -= factor * matrix[column][c]
    return [matrix[r][size] / matrix[r][r] for r in range(size)]


def compute_homography(pixels: Sequence[Point], floor_points: Sequence[Point]) -> Matrix:
    """Return the homography that maps four pixels to four floor points.

    The two sequences have the same order. The unit of the floor points is the metre. Raises
    `ValueError` if the points do not give one solution.
    """
    if len(pixels) != 4 or len(floor_points) != 4:
        raise ValueError("a homography needs exactly four pixels and four floor points")
    rows, values = [], []
    for (u, v), (x, y) in zip(pixels, floor_points, strict=True):
        rows.append([u, v, 1, 0, 0, 0, -u * x, -v * x])
        values.append(x)
        rows.append([0, 0, 0, u, v, 1, -u * y, -v * y])
        values.append(y)
    h = _solve_linear(rows, values)
    return [[h[0], h[1], h[2]], [h[3], h[4], h[5]], [h[6], h[7], 1.0]]


def apply_homography(matrix: Matrix, x: float, y: float) -> Point:
    """Map one point through a homography. Raises `ValueError` if the result is at infinity."""
    mapped_x, mapped_y, w = (row[0] * x + row[1] * y + row[2] for row in matrix)
    if abs(w) < 1e-12:
        raise ValueError("the homography maps this point to infinity")
    return (mapped_x / w, mapped_y / w)


def invert_homography(matrix: Matrix) -> Matrix:
    """Return the inverse map. The inverse of a pixel-to-floor map is a floor-to-pixel map."""
    (a, b, c), (d, e, f), (g, h, i) = matrix
    determinant = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(determinant) < 1e-12:
        raise ValueError("this homography has no inverse")
    adjugate = [
        [e * i - f * h, c * h - b * i, b * f - c * e],
        [f * g - d * i, a * i - c * g, c * d - a * f],
        [d * h - e * g, b * g - a * h, a * e - b * d],
    ]
    return [[value / determinant for value in row] for row in adjugate]


def save_homography(path: str | os.PathLike[str], matrix: Matrix, image_size: tuple[int, int],
                    pose: dict[str, float] | None = None, note: str = "") -> dict[str, Any]:
    """Write a homography to a JSON file, and return the content of the file.

    `image_size` is the width and the height of the picture that supplied the pixels. `pose` has the
    keys `pan`, `tilt` and `zoom`. It is None if the pose is unknown.
    """
    document = {
        "format": HOMOGRAPHY_FORMAT,
        "homography": matrix,
        "image_size": list(image_size),
        "pose": pose,
        "saved_at": time.time(),
        "note": note,
    }
    write_json(path, document)
    return document


def load_homography(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Read a file from `save_homography`. The key `homography` contains the matrix.

    The default is the file in the state folder.
    """
    path = path or homography_path()
    document = read_json(path, HOMOGRAPHY_FORMAT)
    if "homography" not in document:
        raise CalibrationError(f"{path} does not contain a homography")
    return document
