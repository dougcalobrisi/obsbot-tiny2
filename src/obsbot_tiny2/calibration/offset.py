"""Lens offset calibration: the position and the direction of the lens on the head of the gimbal.

The lens is not on the axes of the gimbal. Thus it moves when the gimbal turns. For a near object, this
movement is visible. This module finds the position of the lens (the offset) and the small fixed
rotation between the gimbal angles and the lens (the correction).

A calibration has these steps:

1. Fix a ChArUco board 0.5 to 1 m from the camera. Aim the camera at it. The board and the base of the
   camera must not move during the calibration.
2. Capture. The software turns the gimbal to many poses that keep the board in the picture. At each
   pose it records the angles and the board corners.
3. Solution. The software calculates the offset and the correction, and gives a verdict.

This is a hand-eye calibration with the camera on the moving part ("eye in hand"). The closed-form methods
of OpenCV give a start. Then a least-squares solution decreases the pixel errors of all corners. Its
unknowns are the position of the board, the offset, the correction, and one small angle error for
each axis in each view. The angle errors are necessary: an error of 0.2 degrees moves the picture by
approximately 10 pixels, and the corners are accurate to less than 1 pixel. Without them, the angle
noise of the gimbal goes into the offset.

The solution needs rotation about two axes. If only one axis turns, the offset along that axis and the
rotation about it have no effect that a picture can show.

This calibration is a technical preview. The tests use a simulation.

The offset is correct for one camera and one lens calibration. It stays correct when you move the camera.

This module needs the `vision` extra.
"""

from __future__ import annotations

import contextlib
import math
import os
import time
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.calibration.lens import (
    PASS_FOCAL_SPREAD,
    BoardDetector,
    Corners,
    Lens,
    disable_ai,
    load_lens,
)
from obsbot_tiny2.calibration.model import CameraModel, Mount, gimbal_rotation
from obsbot_tiny2.calibration.state import (
    LENS_FILE,
    OFFSET_FILE,
    SESSION_FILE,
    CalibrationError,
    calibrate_command,
    lens_path,
    make_session_folder,
    offset_path,
    read_json,
    write_json,
)
from obsbot_tiny2.camera import PAN_LIMITS_DEGREES, TILT_LIMITS_DEGREES, Camera, Pose
from obsbot_tiny2.capture import Capture, load_numpy, load_opencv, open_capture
from obsbot_tiny2.errors import ObsbotError

np = load_numpy()
cv2 = load_opencv()

OFFSET_FORMAT = 1
_STILL_TIMEOUT_SECONDS = 5.0         # The moves of a sweep are short.
TARGET_VIEWS, MINIMUM_VIEWS = 25, 12
MINIMUM_VIEW_CORNERS = 8            # The solution does not use a view with fewer corners.

ANGLE_SIGMA_DEGREES = 0.2           # The expected error of a reported angle, as one standard deviation.
MINIMUM_PIXEL_SIGMA = 0.2           # The solution does not trust a corner more than this, at 3840 pixels.
SQUARE_SIGMA = 0.0025               # The expected error of the measured square size, as a fraction.
OUTLIER_ANGLE_DEGREES = 1.0         # The solution removes a view if its angle error is larger than this.

PASS_DISTANCE_M = 1.5
GOOD_DISTANCE = "0.5 to 1 m"          # A board at 1.5 m passes in fewer than one half of the simulations.
PASS_RANGE_DEGREES = 10.0           # The range of the angles, also across a diagonal sweep.
PASS_RMS_PIXELS = 1.5               # At 3840 pixels.
PASS_ANGLE_RMS_DEGREES = 0.5
PASS_DEVIATION_M = 0.005
PASS_DROPPED = 0.25                 # The maximum fraction of removed views.
PASS_CORRECTION_DEGREES = 10.0
PASS_LENGTH_M = 0.10
COMPARE_DISTANCE_M = 0.3            # The minimum difference between the board distances in a comparison.
COMPARE_DEVIATIONS = 2.5            # The permitted difference, as a number of standard deviations.

# The sweep examines these steps around the start pose, and uses the poses that keep the board in the picture.
SWEEP_PAN_DEGREES = tuple(range(-60, 61, 3))
SWEEP_TILT_DEGREES = tuple(range(-40, 41, 2))
SWEEP_VISIBLE = 0.75                # The fraction of the board corners that must be in the picture.
SWEEP_MARGIN = 0.04                 # The free border of the picture, as a fraction of its width.
POSE_READINGS = 5
ZOOM_SETTLE_SECONDS = 1.8           # The zoom moves for approximately 1.5 s. Measured on a Tiny 2 Lite.
PICTURE_POSE_TOLERANCE_DEGREES = 0.3

AXES = ("right", "down", "forward")
NOT_TESTED = "This calibration is a technical preview. Compare the offset with a ruler."

HAND_EYE_METHODS = {
    "Tsai": cv2.CALIB_HAND_EYE_TSAI,
    "Park": cv2.CALIB_HAND_EYE_PARK,
    "Horaud": cv2.CALIB_HAND_EYE_HORAUD,
    "Andreff": cv2.CALIB_HAND_EYE_ANDREFF,
    "Daniilidis": cv2.CALIB_HAND_EYE_DANIILIDIS,
}

OffsetView = dict[str, Any]


def _print(text: str) -> None:
    """Print a line immediately, also when the output goes to a file or a pipe."""
    print(text, flush=True)


# ---- The installed result ----

@dataclass(frozen=True)
class LensOffset:
    """The values for `CameraModel`: `Mount.lens_offset_m` and `correction`."""

    lens_offset_m: tuple[float, float, float] = (0.0, 0.0, 0.0)
    correction: np.ndarray | None = None

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> LensOffset:
        """Read the values from a result of `solve_offset`. Raises `CalibrationError` if a value is not correct."""
        try:
            offset, correction = np.array(values["lens_offset_m"], float), np.array(values["correction"], float)
        except (KeyError, TypeError, ValueError) as error:
            raise CalibrationError(f"the lens offset values are not correct: {error}") from error
        if offset.shape != (3,) or not np.isfinite(offset).all():
            raise CalibrationError("the lens offset values are not correct: lens_offset_m must be 3 finite numbers")
        if (correction.shape != (3, 3) or not np.allclose(correction @ correction.T, np.eye(3), atol=1e-6)
                or np.linalg.det(correction) < 0):
            raise CalibrationError("the lens offset values are not correct: correction is not a rotation matrix")
        return cls(tuple(offset.tolist()), correction)

    def is_equal(self, other: LensOffset) -> bool:
        """Return True if the two have the same values."""
        first, second = (np.eye(3) if item.correction is None else item.correction for item in (self, other))
        return bool(np.allclose(self.lens_offset_m, other.lens_offset_m, atol=1e-9)
                    and np.allclose(first, second, atol=1e-9))


def lens_values(lens: Lens) -> dict[str, Any]:
    """Return the values that identify a lens calibration."""
    return {name: lens[name] for name in ("image_size", "camera_matrix", "distortion")}


def is_same_lens(values: dict[str, Any], lens: Lens) -> bool:
    """Return True if the result of `lens_values` is from this lens."""
    return all(np.shape(values[name]) == np.shape(value) and np.allclose(values[name], value, rtol=1e-9, atol=1e-9)
               for name, value in lens_values(lens).items())


def load_offset(state: str | os.PathLike[str] | None = None, lens: Lens | None = None, *,
                advice: str | None = None) -> LensOffset | None:
    """Read the installed lens offset. Returns None if no offset is installed.

    `lens` is the lens that the caller uses. An offset is correct only together with its lens. If the offset
    is from a different lens calibration, the function gives a warning with `advice` and returns None.
    Raises `CalibrationError` if the file is damaged.
    """
    offset, notice = read_offset(state, lens, advice=advice)
    if notice:
        warnings.warn(notice, stacklevel=2)
    return offset


def read_offset(state: str | os.PathLike[str] | None = None, lens: Lens | None = None, *,
                advice: str | None = None) -> tuple[LensOffset | None, str]:
    """Do the same as `load_offset`, but return the warning as text. The text is empty if there is no problem.

    A server uses this function, because its clients do not see a Python warning. The text contains no path
    if `state` is None.
    """
    path = offset_path(state)
    if not path.exists():
        return None, ""
    document = read_json(path, OFFSET_FORMAT)
    offset = LensOffset.from_dict(document)
    if lens is not None:
        try:
            same = is_same_lens(document["lens"], lens)
        except (KeyError, TypeError, ValueError) as error:
            raise CalibrationError(f"{path} is damaged: the lens values are not correct") from error
        if not same:
            advice = advice or (f"Do the offset calibration again with: {calibrate_command(state)} offset capture, "
                                "or delete the file")
            return None, (f"The lens offset in {path.name} is from a different lens calibration and has no effect. "
                          f"{advice}.")
    return offset, ""


def select_offset(floor: dict[str, Any], lens: Lens, state: str | os.PathLike[str] | None = None) -> LensOffset:
    """Return the lens offset that is correct together with a floor calibration.

    `solve_floor` finds the roll and the pitch for one lens offset. Without the offset, the roll and the pitch
    contain a part of the correction. If a model then uses the correction also, the correction has its
    effect two times. Thus a floor calibration from marks keeps the offset that it was made with, and the
    function gives a warning if a different offset is installed. A floor file with values that you
    measured has no such dependency, and it gets the installed offset.
    """
    offset, notice = choose_offset(floor, lens, state)
    if notice:
        warnings.warn(notice, stacklevel=3)
    return offset


def choose_offset(floor: dict[str, Any], lens: Lens,
                  state: str | os.PathLike[str] | None = None) -> tuple[LensOffset, str]:
    """Do the same as `select_offset`, but return the warning as text. The text is empty if there is no problem."""
    installed, notice = read_offset(state, lens)
    if installed is None:
        return floor_offset(floor), notice
    if is_floor_out_of_date(floor, installed):
        return floor_offset(floor), ("The floor calibration does not use the installed lens offset, so the offset has "
                                     f"no effect. {floor_advice(floor, lens, state=state)}")
    return installed, ""


def floor_advice(floor: dict[str, Any], lens: Lens, folder: str | os.PathLike[str] = "<folder>", *,
                 state: str | os.PathLike[str] | None = None) -> str:
    """Tell how to make a floor calibration that uses the installed lens offset."""
    try:
        same = "lens" not in floor or is_same_lens(floor["lens"], lens)
    except (KeyError, TypeError, ValueError) as error:
        raise CalibrationError("the floor calibration is damaged: the lens values are not correct") from error
    if same:
        return f"Calculate it again with: {calibrate_command(state)} floor solve {folder}"
    # A floor session keeps its lens. Thus its marks cannot use the offset of a new lens.
    return ("Its marks are from an earlier lens calibration. "
            f"Mark the floor again with: {calibrate_command(state)} floor mark")


def floor_offset(floor: dict[str, Any]) -> LensOffset:
    """Return the lens offset that a floor calibration contains."""
    offset, correction = floor["mount"].get("lens_offset_m", (0.0, 0.0, 0.0)), floor.get("correction")
    own = LensOffset.from_dict({"lens_offset_m": offset, "correction": np.eye(3) if correction is None else correction})
    return LensOffset(own.lens_offset_m) if correction is None else own


def is_floor_out_of_date(floor: dict[str, Any], offset: LensOffset) -> bool:
    """Return True if a floor calibration is from marks and was made with a different lens offset."""
    return "distances" in floor and not offset.is_equal(floor_offset(floor))


def install_offset(result: dict[str, Any], state: str | os.PathLike[str] | None = None) -> Path:
    """Write the lens offset to the state folder. The floor calibration and `CameraModel.load` read it."""
    path = offset_path(state)
    write_json(path, result)
    return path


# ---- The solution ----

def _turn(vector: np.ndarray) -> np.ndarray:
    """Return the rotation matrix of a rotation vector in radians."""
    return cv2.Rodrigues(np.asarray(vector, float).reshape(3, 1))[0]


def _angle_degrees(rotation: np.ndarray) -> float:
    return math.degrees(float(np.linalg.norm(cv2.Rodrigues(rotation)[0])))


class _Problem:
    """The board corners of all views, and the pixel errors for a set of unknowns.

    The unknowns are the board (a rotation and a position in base axes), the correction, the offset,
    and the angle errors of the views in degrees.
    """

    def __init__(self, lens: Lens, poses: np.ndarray, points: list[np.ndarray], pixels: list[np.ndarray]) -> None:
        self.matrix, self.distortion = np.array(lens["camera_matrix"], float), np.array(lens["distortion"], float)
        self.poses, self.points, self.pixels = poses, points, pixels
        self.count = len(poses)
        self.view_of_corner = np.repeat(np.arange(self.count), [len(p) for p in points])
        self.all_points, self.all_pixels = np.concatenate(points), np.concatenate(pixels)
        self.scale = lens["image_size"][0] / 3840

    def select(self, keep: np.ndarray) -> _Problem:
        """Return the problem with only some of the views."""
        new = object.__new__(_Problem)
        new.__dict__.update(self.__dict__)
        indexes = np.flatnonzero(keep)
        new.poses = self.poses[indexes]
        new.points, new.pixels = [self.points[i] for i in indexes], [self.pixels[i] for i in indexes]
        new.count = len(indexes)
        new.view_of_corner = np.repeat(np.arange(new.count), [len(p) for p in new.points])
        new.all_points, new.all_pixels = np.concatenate(new.points), np.concatenate(new.pixels)
        return new

    def errors(self, unknowns: _Unknowns) -> np.ndarray:
        """Return the pixel error of each corner, as rows (u, v)."""
        pan, tilt = (self.poses + unknowns.angles).T
        gimbal = np.array([gimbal_rotation(p, t) for p, t in zip(pan, tilt, strict=True)])
        in_base = self.all_points @ unknowns.board_rotation.T + unknowns.board_position
        in_head = np.einsum("nji,nj->ni", gimbal[self.view_of_corner], in_base)
        in_camera = in_head @ unknowns.correction - unknowns.offset
        # A corner behind the lens has no pixel. Put it in front, thus its error is large but finite.
        in_camera[:, 2] = np.maximum(in_camera[:, 2], 0.02)
        zero = np.zeros(3)
        seen = cv2.projectPoints(in_camera, zero, zero, self.matrix, self.distortion)[0].reshape(-1, 2)
        return seen - self.all_pixels


@dataclass
class _Unknowns:
    board_rotation: np.ndarray
    board_position: np.ndarray
    correction: np.ndarray
    offset: np.ndarray
    angles: np.ndarray

    def changed(self, step: np.ndarray) -> _Unknowns:
        """Return the unknowns after a step: board (6), correction (3), offset (3), then the angles."""
        return _Unknowns(self.board_rotation @ _turn(step[:3]), self.board_position + step[3:6],
                         self.correction @ _turn(step[6:9]), self.offset + step[9:12],
                         self.angles + step[12:].reshape(-1, 2))


@dataclass
class _Fit:
    unknowns: _Unknowns
    cost: float
    errors: np.ndarray              # The pixel errors, one row for each corner.
    slope: np.ndarray               # The weighted derivative of the errors.
    weighted: np.ndarray            # The weighted errors.


OFFSET_COLUMNS = slice(9, 12)
_STEPS = np.array([1e-6] * 12 + [1e-4, 1e-4])


def _fit(problem: _Problem, start: _Unknowns, pixel_sigma: float, *, robust: bool, iterations: int = 60) -> _Fit:
    """Find the least-squares solution with the Levenberg-Marquardt method and a numerical derivative.

    With `robust`, large errors get a small weight.
    """
    corners, views = len(problem.all_points), problem.count
    rows = np.arange(2 * corners)
    view_of_row = np.repeat(problem.view_of_corner, 2)

    def weigh(errors: np.ndarray, angles: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
        corner = np.linalg.norm(errors, axis=1) / pixel_sigma
        angle = angles / ANGLE_SIGMA_DEGREES
        if not robust:
            return np.ones(corners), np.ones_like(angle), float(corner @ corner + np.sum(angle ** 2))
        # Huber weights for the corners. Cauchy weights for the angles, thus a wrong pose loses its effect.
        limit = 3.0
        huber = np.where(corner <= limit, corner ** 2, 2 * limit * corner - limit ** 2)
        cost = float(np.sum(huber) + np.sum(9 * np.log1p(angle ** 2 / 9)))
        return np.minimum(1, limit / np.maximum(corner, 1e-9)), 1 / (1 + angle ** 2 / 9), cost

    def linearize(unknowns: _Unknowns, errors: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        corner_weights, angle_weights, _ = weigh(errors, unknowns.angles)
        root = np.repeat(np.sqrt(corner_weights), 2) / pixel_sigma
        slope = np.zeros((2 * corners + 2 * views, 12 + 2 * views))
        for i, size in enumerate(_STEPS):
            step = np.zeros(12 + 2 * views)
            if i < 12:
                step[i] = size
            else:
                step[i::2] = size           # An angle error changes only its own view.
            change = (problem.errors(unknowns.changed(step)) - problem.errors(unknowns.changed(-step))) / (2 * size)
            slope[rows, i if i < 12 else i + 2 * view_of_row] = change.ravel() * root
        angle_root = np.sqrt(angle_weights).ravel() / ANGLE_SIGMA_DEGREES
        slope[2 * corners:, 12:] = np.diag(angle_root)
        return slope, np.concatenate([errors.ravel() * root, unknowns.angles.ravel() * angle_root])

    unknowns, errors = start, problem.errors(start)
    cost, damping = weigh(errors, unknowns.angles)[2], 1e-3
    slope, weighted = linearize(unknowns, errors)
    for _ in range(iterations):
        normal, gradient = slope.T @ slope, slope.T @ weighted
        diagonal = np.diag(np.diag(normal) + 1e-9)
        try:
            new = unknowns.changed(-np.linalg.solve(normal + damping * diagonal, gradient))
            new_errors = problem.errors(new)
            new_cost = weigh(new_errors, new.angles)[2]
        except np.linalg.LinAlgError:
            new_cost = math.inf
        if new_cost < cost:
            finished = cost - new_cost < 1e-6 * cost
            unknowns, errors, cost, damping = new, new_errors, new_cost, damping / 5
            slope, weighted = linearize(unknowns, errors)
            if finished:
                break
        else:
            damping *= 5
            if damping > 1e8:
                break
    return _Fit(unknowns, cost, errors, slope, weighted)


def _view_rms(problem: _Problem, errors: np.ndarray) -> np.ndarray:
    square = np.bincount(problem.view_of_corner, np.sum(errors ** 2, axis=1), problem.count)
    return np.sqrt(square / np.bincount(problem.view_of_corner, minlength=problem.count))


def _board_poses(problem: _Problem) -> list[list[tuple[np.ndarray, np.ndarray]]]:
    """Return the possible positions of the board in camera axes, for each view.

    A flat board has two possible positions. If the board is small in the picture, the two are almost equally
    good. Thus the caller must compare the views.
    """
    result = []
    for points, pixels in zip(problem.points, problem.pixels, strict=True):
        _, rotations, translations, _ = cv2.solvePnPGeneric(points, pixels.reshape(-1, 1, 2), problem.matrix,
                                                            problem.distortion, flags=cv2.SOLVEPNP_IPPE)
        result.append([(cv2.Rodrigues(r)[0], np.asarray(t, float).ravel())
                       for r, t in zip(rotations, translations, strict=True)
                       if np.isfinite(r).all() and np.isfinite(t).all()])
    return result


HALF_TURN = np.diag([-1.0, -1.0, 1.0])


def _select_board_poses(problem: _Problem) -> list[tuple[np.ndarray, np.ndarray]]:
    """Return one position of the board in camera axes for each view, and correct the corner numbers.

    The chessboard detector can turn the corner numbers by 180 degrees. The board does not move, thus its
    rotation in base axes must be almost the same in all views. The function selects the reference
    rotation that agrees with most views.
    """
    options = []
    for (pan, tilt), poses in zip(problem.poses, _board_poses(problem), strict=True):
        gimbal = gimbal_rotation(pan, tilt)
        options.append([(gimbal @ rotation @ turn, rotation @ turn, position, turned)
                        for rotation, position in poses for turned, turn in ((False, np.eye(3)), (True, HALF_TURN))])
    if not all(options):
        raise ValueError("the position of the board is not clear in a view")
    rotations = [np.array([option[0] for option in view]) for view in options]

    def disagreement(rotation: np.ndarray) -> np.ndarray:
        traces = [np.einsum("nij,ij->n", view, rotation).max() for view in rotations]
        return np.degrees(np.arccos(np.clip((np.array(traces) - 1) / 2, -1, 1)))

    # The mirrored positions of the views agree with each other also. Thus only the position with the smaller pixel
    # error, which is the first one of each view, can be the reference. It has two options: its two numberings.
    reference = min((option[0] for view in options for option in view[:2]),
                    key=lambda rotation: float(np.median(disagreement(rotation))))
    selected = []
    for i, view in enumerate(options):
        _, rotation, position, turned = max(view, key=lambda option: float(np.sum(option[0] * reference)))
        if turned:
            problem.points[i] = problem.points[i] @ HALF_TURN
        selected.append((rotation, position))
    problem.all_points = np.concatenate(problem.points)
    return selected


def hand_eye_starts(poses: Sequence[Sequence[float]], boards: Sequence[tuple[np.ndarray, np.ndarray]],
                    ) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Return the closed-form solutions: the correction and the offset for each method of OpenCV.

    `poses` contains the pan and the tilt of each view. `boards` contains the rotation and the position of the
    board in camera axes. The result does not contain a method that fails. The key `zero` is a lens with no
    offset and no correction.
    """
    gimbals = [gimbal_rotation(pan, tilt) for pan, tilt in poses]
    starts = {"zero": (np.eye(3), np.zeros(3))}
    for name, method in HAND_EYE_METHODS.items():
        try:
            correction, position = cv2.calibrateHandEye(
                gimbals, [np.zeros((3, 1))] * len(gimbals), [rotation for rotation, _ in boards],
                [translation.reshape(3, 1) for _, translation in boards], method=method)
        except cv2.error:
            continue
        # OpenCV gives the position of the lens in the axes of the gimbal head. The model uses true camera axes.
        if np.isfinite(correction).all() and np.isfinite(position).all() and np.linalg.norm(position) < 1:
            starts[name] = (correction, correction.T @ position.ravel())
    return starts


def _start(problem: _Problem) -> tuple[str, _Unknowns]:
    """Return the closed-form solution with the smallest error."""
    boards = _select_board_poses(problem)
    best: tuple[float, str, _Unknowns] | None = None
    for name, (correction, offset) in hand_eye_starts(problem.poses, boards).items():
        # Use the median view for the board, because a bad view can have any position.
        gimbals = [gimbal_rotation(pan, tilt) for pan, tilt in problem.poses]
        positions = np.array([g @ correction @ (t + offset) for g, (_, t) in zip(gimbals, boards, strict=True)])
        middle = np.median(positions, axis=0)
        i = int(np.argmin(np.linalg.norm(positions - middle, axis=1)))
        unknowns = _Unknowns(gimbals[i] @ correction @ boards[i][0], positions[i], correction, offset,
                             np.zeros((problem.count, 2)))
        cost = float(np.median(_view_rms(problem, problem.errors(unknowns))))
        if best is None or cost < best[0]:
            best = (cost, name, unknowns)
    return best[1], best[2]


def _deviations(problem: _Problem, fit: _Fit) -> np.ndarray:
    """Return the standard deviation of the 12 common unknowns, from the noise of the views.

    Two estimates are possible. The first uses the expected noise. The second uses the real difference between the
    views, thus it includes errors that all corners of a view share. The result is the larger one.
    """
    normal = fit.slope.T @ fit.slope
    scale = np.sqrt(np.diag(normal))
    scale[scale == 0] = 1.0
    values, vectors = np.linalg.eigh(normal / np.outer(scale, scale))
    # A direction with no effect on the pixels has the eigenvalue 0. Its unknowns have no finite uncertainty.
    hidden = values < 1e-11 * values[-1]
    unknown = np.sum(vectors[:12, hidden] ** 2, axis=1) > 1e-3
    values, vectors = values[~hidden], vectors[:, ~hidden]
    inverse = (vectors / values) @ vectors.T / np.outer(scale, scale)
    freedom = max(1, len(fit.weighted) - len(normal))
    expected = np.diag(inverse)[:12] * max(1.0, float(fit.weighted @ fit.weighted) / freedom)
    view_of_row = np.concatenate([np.repeat(problem.view_of_corner, 2), np.repeat(np.arange(problem.count), 2)])
    parts = np.zeros((problem.count, len(normal)))
    np.add.at(parts, view_of_row, fit.slope * fit.weighted[:, None])
    spread = parts @ inverse
    between = np.sum(spread ** 2, axis=0)[:12] * problem.count / max(1, problem.count - 2)
    return np.where(unknown, math.inf, np.sqrt(np.maximum(expected, between)))


def _systematic(problem: _Problem, lens: Lens, fit: _Fit, pixel_sigma: float) -> dict[str, np.ndarray]:
    """Return the change of the correction and the offset for the expected errors of the lens and the square size.

    Each value has six numbers: the rotation in radians, then the offset in metres.

    More views do not decrease these errors.
    """
    fx, fy = lens["camera_matrix"][0][0], lens["camera_matrix"][1][1]
    known = lens.get("standard_deviations") or {}
    focal = max(float(known.get("fx") or PASS_FOCAL_SPREAD * fx) / fx, 1e-4)
    changes = {"focal length": (0, 0, focal), "square size": (1, 1, SQUARE_SIGMA)}
    for name, row in (("cx", 0), ("cy", 1)):
        changes[f"optical centre {name}"] = (row, 2, float(known.get(name) or PASS_FOCAL_SPREAD * fx))
    result = {}
    for name, (row, column, size) in changes.items():
        changed = object.__new__(_Problem)
        changed.__dict__.update(problem.__dict__)
        if name == "square size":
            changed.all_points = problem.all_points * (1 + size)
        else:
            changed.matrix = problem.matrix.copy()
            if name == "focal length":
                changed.matrix[0, 0], changed.matrix[1, 1] = fx * (1 + size), fy * (1 + size)
            else:
                changed.matrix[row, column] += size
        moved, first = _fit(changed, fit.unknowns, pixel_sigma, robust=False, iterations=15).unknowns, fit.unknowns
        turn = cv2.Rodrigues(first.correction.T @ moved.correction)[0].ravel()
        result[name] = np.concatenate([turn, moved.offset - first.offset])
    return result


def angle_ranges(poses: Any) -> tuple[float, float, float]:
    """Return the range of the pan, the range of the tilt, and the range across the main direction of the sweep.

    The third value is small if the pan and the tilt change together. Then the gimbal turns about almost one
    axis, also if the first two values are large.
    """
    poses = np.asarray(poses, float).reshape(-1, 2)
    centred = poses - poses.mean(axis=0)
    across = centred @ np.linalg.svd(centred, full_matrices=False)[2][-1] if len(poses) > 1 else np.zeros(1)
    return float(np.ptp(poses[:, 0])), float(np.ptp(poses[:, 1])), float(np.ptp(across))


def solve_offset(lens: Lens, detector: BoardDetector, views: Sequence[OffsetView], *, size: Sequence[int] | None = None,
                 picture_rotated: bool = False, pan_sign: float = 1.0, tilt_sign: float = 1.0) -> dict[str, Any]:
    """Calculate the lens offset and the correction from views of one board that does not move.

    Each view is a dictionary with `pan` and `tilt` (the reported angles) and `corners` (the result of
    `BoardDetector.detect`). The zoom level must be 0. `size` is the picture size, and its default is the
    size of the lens. For `picture_rotated`, `pan_sign` and `tilt_sign`, see `Mount`.

    The result is a dictionary. `lens_offset_m` and `correction` are the values for `CameraModel`.
    `passed` and `problems` contain the verdict. `can_compare` is True if the only problems are the RMS error
    and the uncertainty: see `compare_offsets`. Raises `ValueError` if fewer than 4 views have
    sufficient corners.
    """
    def is_usable(view: OffsetView) -> bool:
        """The corners must not be on one line, because a line does not give the position of the board."""
        across = detector.spec.corners_across
        rows, columns = ({f(int(i), across) for i in view["corners"]} for f in (int.__floordiv__, int.__mod__))
        return len(view["corners"]) >= MINIMUM_VIEW_CORNERS and min(len(rows), len(columns)) >= 2

    usable = [(i, view) for i, view in enumerate(views) if is_usable(view)]
    if len(usable) < 4:
        raise ValueError(f"only {len(usable)} views show sufficient corners; "
                         f"a good calibration needs {MINIMUM_VIEWS} or more")
    size = tuple(size or lens["image_size"])
    mount = Mount(picture_rotated_180=picture_rotated, pan_sign=float(pan_sign), tilt_sign=float(tilt_sign))
    model = CameraModel(lens, mount)
    spec = detector.spec
    middle = np.array([spec.squares_across, spec.squares_down, 0]) * spec.square_mm / 2000
    points, pixels = [], []
    for _, view in usable:
        object_points, image_points = detector.object_and_image_points(
            {int(number): tuple(pixel) for number, pixel in view["corners"].items()})
        points.append(object_points.astype(float) - middle)
        pixels.append(model._to_lens_pixels(image_points, size, 0))
    poses = np.array([[pan_sign * view["pan"], tilt_sign * view["tilt"]] for _, view in usable], float)
    everything = _Problem(lens, poses, points, pixels)
    method, unknowns = _start(everything)

    # Find the bad views with robust weights. Then calculate again without them.
    lowest = MINIMUM_PIXEL_SIGMA * everything.scale
    keep = np.ones(everything.count, bool)
    fit = _fit(everything, unknowns, max(lowest, 0.5 * everything.scale), robust=True)
    problem = everything
    for _ in range(5):
        rms = _view_rms(problem, fit.errors)
        limit = max(3 * float(np.median(rms)), everything.scale)
        good = (rms <= limit) & (np.abs(fit.unknowns.angles).max(axis=1) <= OUTLIER_ANGLE_DEGREES)
        if good.all() or good.sum() < 4:
            break
        keep[np.flatnonzero(keep)[~good]] = False
        problem = everything.select(keep)
        start = _Unknowns(**{**fit.unknowns.__dict__, "angles": fit.unknowns.angles[good]})
        fit = _fit(problem, start, max(lowest, float(np.median(rms[good]))), robust=True)
    # `rms` includes the two directions. The noise of one direction is smaller by the square root of 2.
    rms_pixels = math.sqrt(float(np.mean(np.sum(fit.errors ** 2, axis=1))))
    pixel_sigma = max(lowest, rms_pixels / math.sqrt(2))
    fit = _fit(problem, fit.unknowns, pixel_sigma, robust=False)
    rms_pixels = math.sqrt(float(np.mean(np.sum(fit.errors ** 2, axis=1))))

    noise = _deviations(problem, fit)
    systematic = _systematic(problem, lens, fit, pixel_sigma)
    # The correction (3), then the offset (3).
    deviations = np.sqrt(noise[6:12] ** 2 + sum(change ** 2 for change in systematic.values()))
    unknowns = fit.unknowns
    distances = np.linalg.norm(unknowns.board_position @ np.array(
        [gimbal_rotation(*pose) for pose in problem.poses]) @ unknowns.correction - unknowns.offset, axis=1)
    angle_rms = math.sqrt(float(np.mean(unknowns.angles ** 2)))
    dropped = [usable[i][0] + 1 for i in np.flatnonzero(~keep)]
    result = {
        "format": OFFSET_FORMAT,
        "lens_offset_m": unknowns.offset.tolist(),
        "correction": unknowns.correction.tolist(),
        "correction_vector_degrees": np.degrees(cv2.Rodrigues(unknowns.correction)[0]).ravel().tolist(),
        "standard_deviations": {
            "lens_offset_m": deviations[3:].tolist(),
            "noise_m": noise[OFFSET_COLUMNS].tolist(),
            "systematic_m": {name: change[3:].tolist() for name, change in systematic.items()},
            "correction_degrees": np.degrees(deviations[:3]).tolist(),
            "correction_noise_degrees": np.degrees(noise[6:9]).tolist(),
        },
        "rms_pixels": rms_pixels,
        "angle_rms_degrees": angle_rms,
        "views_used": problem.count,
        "views_dropped": dropped,
        "ranges_degrees": list(angle_ranges(problem.poses)),
        "board_distance_m": float(np.median(distances)),
        "start_method": method,
        "lens": lens_values(lens),
        "focus": lens.get("focus"),
        "board": spec.to_dict(),
        "solved_at": time.time(),
        "opencv_version": cv2.__version__,
    }
    capture_problems = _find_capture_problems(result)
    result["can_compare"] = not capture_problems
    result["problems"] = capture_problems + _find_accuracy_problems(result, everything.scale)
    result["passed"] = not result["problems"]
    return result


def _find_capture_problems(result: dict[str, Any]) -> list[str]:
    """Return the reasons why the views or the settings are not good. The offset then has no meaning."""
    problems = []
    used, dropped = result["views_used"], len(result["views_dropped"])
    if used < MINIMUM_VIEWS:
        problems.append(f"there are only {used} good views (minimum {MINIMUM_VIEWS})")
    if dropped > PASS_DROPPED * (used + dropped):
        problems.append(f"{dropped} of {used + dropped} views do not agree with the others; "
                        "make sure that the board and the camera base do not move")
    pan, tilt, across = result["ranges_degrees"]
    for name, value in (("pan", pan), ("tilt", tilt)):
        if value < PASS_RANGE_DEGREES:
            problems.append(f"the range of the {name} is {value:.0f} degrees (minimum {PASS_RANGE_DEGREES:.0f}); "
                            "one part of the offset is not visible")
    if across < PASS_RANGE_DEGREES <= min(pan, tilt):
        problems.append("the pan and the tilt change together, thus the gimbal turns about almost one axis; "
                        "one part of the offset is not visible")
    if result["board_distance_m"] > PASS_DISTANCE_M:
        problems.append(f"the board is {result['board_distance_m']:.2f} m from the lens (maximum {PASS_DISTANCE_M} m); "
                        f"put it {GOOD_DISTANCE} from the camera")
    if result["angle_rms_degrees"] > PASS_ANGLE_RMS_DEGREES:
        problems.append(f"the gimbal angles have an RMS error of {result['angle_rms_degrees']:.2f} degrees "
                        f"(maximum {PASS_ANGLE_RMS_DEGREES})")
    angle = float(np.linalg.norm(result["correction_vector_degrees"]))
    length = float(np.linalg.norm(result["lens_offset_m"]))
    if angle > PASS_CORRECTION_DEGREES or length > PASS_LENGTH_M:
        problems.append(f"the result is not probable: an offset of {length * 1000:.0f} mm and a rotation of "
                        f"{angle:.1f} degrees; make sure that the signs and the picture rotation are correct")
    return problems


def _find_accuracy_problems(result: dict[str, Any], scale: float) -> list[str]:
    """Return the reasons why the accuracy is not sufficient. An error of the lens calibration can cause them."""
    problems = []
    if result["rms_pixels"] > PASS_RMS_PIXELS * scale:
        problems.append(f"the RMS error is {result['rms_pixels']:.2f} px (maximum {PASS_RMS_PIXELS * scale:.2f}); "
                        f"put the board {GOOD_DISTANCE} from the camera, and make sure that it is sharp at the "
                        "focus level of the lens calibration")
    wide = [f"{name} {value * 1000:.1f} mm" for name, value in
            zip(AXES, result["standard_deviations"]["lens_offset_m"], strict=True) if not value <= PASS_DEVIATION_M]
    if wide:
        problems.append(f"the uncertainty of the offset is too large: {', '.join(wide)} "
                        f"(maximum {PASS_DEVIATION_M * 1000:.0f} mm)")
    return problems


def describe_offset(result: dict[str, Any]) -> str:
    """Return a report about a result of `solve_offset`, or about an offset file, as text.

    Raises `CalibrationError` if a value is missing or damaged.
    """
    try:
        return _describe(result)
    except (KeyError, TypeError, ValueError) as error:
        raise CalibrationError(f"the lens offset values are not correct: {error}") from error


def _describe(result: dict[str, Any]) -> str:
    def number(value: float | None) -> float:
        return math.inf if value is None else value         # A JSON file contains null for infinity.

    deviations = result["standard_deviations"]
    noise = [number(value) * 1000 for value in deviations["noise_m"]]
    dropped = f", removed: {', '.join(map(str, result['views_dropped']))}" if result["views_dropped"] else ""
    pan, tilt, across = result["ranges_degrees"]
    rotation = result["correction_vector_degrees"]
    lines = [f"views: {result['views_used']} used{dropped}",
             f"range: pan {pan:.0f} degrees, tilt {tilt:.0f} degrees, {across:.0f} degrees across the sweep",
             f"board distance: {result['board_distance_m']:.2f} m"]
    lines += [f"lens offset {name}: {value * 1000:+.1f} mm "
              f"(+/- {number(deviation) * 1000:.1f}, from the noise {part:.1f})"
              for name, value, deviation, part in
              zip(AXES, result["lens_offset_m"], deviations["lens_offset_m"], noise, strict=True)]
    lines += [f"rotation about {name}: {value:+.2f} degrees "
              f"(+/- {number(deviation):.2f}, from the noise {number(part):.2f})"
              for name, value, deviation, part in zip(AXES, rotation, deviations["correction_degrees"],
                                                      deviations["correction_noise_degrees"], strict=True)]
    lines += [f"RMS error: {result['rms_pixels']:.2f} px, gimbal angles {result['angle_rms_degrees']:.2f} degrees",
              "PASS" if result["passed"] else "NOT GOOD: " + "; ".join(result["problems"])]
    if result["passed"]:
        lines.append("PASS means that the views agree. It does not prove the lens calibration. To look for a large "
                     "error of the lens, capture again at a different distance, then use: "
                     "obsbot-tiny2 calibrate offset compare FOLDER1 FOLDER2")
    lines.append(NOT_TESTED)
    return "\n".join(lines)


def compare_offsets(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """Compare two results of `solve_offset` for one camera, with the board at different distances.

    The offset does not depend on the distance of the board. An error of the lens calibration changes the
    offset by a value that increases with the distance. The limit is the difference that the noise and the
    uncertainty in the lens file can cause. A larger difference shows that the lens has a larger error than its
    file says. A small error can stay hidden, and a gap between the axes of the gimbal always stays hidden.

    The result has the keys `difference_m`, `limit_m`, `distances_m` and `agrees`. Raises
    `CalibrationError` if the results are not for the same lens, or if a value is damaged.
    """
    try:
        if not is_same_lens(first["lens"], second["lens"]):
            raise CalibrationError("the two results are not from the same lens calibration")
        distances = [float(result["board_distance_m"]) for result in (first, second)]
        parts = [np.array(result["standard_deviations"]["noise_m"], float) for result in (first, second)]
        # An error of the lens changes the two results together. Only the difference of the two changes counts.
        lens_changes = [result["standard_deviations"]["systematic_m"] for result in (first, second)]
        parts += [np.array(change, float) - np.array(lens_changes[0][name], float)
                  for name, change in lens_changes[1].items()]
        difference = np.array(second["lens_offset_m"], float) - np.array(first["lens_offset_m"], float)
    except (KeyError, TypeError, ValueError) as error:
        raise CalibrationError(f"the lens offset values are not correct: {error}") from error
    if abs(distances[1] - distances[0]) < COMPARE_DISTANCE_M:
        raise CalibrationError(f"the distances of the board are {distances[0]:.2f} m and {distances[1]:.2f} m; the "
                               f"comparison needs a difference of {COMPARE_DISTANCE_M} m or more")
    limit = COMPARE_DEVIATIONS * np.linalg.norm(parts, axis=0)
    return {"difference_m": difference.tolist(), "limit_m": limit.tolist(), "distances_m": distances,
            "agrees": bool((np.abs(difference) <= limit).all())}


def describe_comparison(comparison: dict[str, Any]) -> str:
    """Return a report about a result of `compare_offsets`, as text."""
    near, far = comparison["distances_m"]
    lines = [f"board distances: {near:.2f} m and {far:.2f} m"]
    lines += [f"difference {name}: {value * 1000:+.1f} mm (maximum {limit * 1000:.1f})" for name, value, limit in
              zip(AXES, comparison["difference_m"], comparison["limit_m"], strict=True)]
    lines.append("the two results agree" if comparison["agrees"] else
                 "NOT GOOD: the offset changes with the distance of the board; do the lens calibration again")
    lines.append(NOT_TESTED)
    return "\n".join(lines)


# ---- The session ----

def _read_session(folder: Path) -> dict[str, Any]:
    session = read_json(folder / SESSION_FILE)
    missing = [name for name in ("image_size", "views", "board", "settings") if name not in session]
    if missing:
        raise CalibrationError(f"{folder / SESSION_FILE} is not from an offset calibration: "
                               f"{', '.join(missing)} not found")
    return session


def solve_session(session_folder: str | os.PathLike[str]) -> dict[str, Any]:
    """Calculate the lens offset from a session, and write `offset.json` to its folder.

    The function uses the lens that the session used. It does not install the result: see `install_offset`.
    """
    folder = Path(session_folder).expanduser().resolve()
    session = _read_session(folder)
    try:
        result = solve_offset(load_lens(folder / LENS_FILE), BoardDetector(BoardSpec.from_dict(session["board"])),
                              session["views"], size=session["image_size"], **session["settings"])
    except (AttributeError, KeyError, TypeError) as error:
        raise CalibrationError(f"{folder / SESSION_FILE} is damaged: {error}") from error
    result.update(session=folder.name, focus=session.get("focus"))
    write_json(folder / OFFSET_FILE, result)
    return result


class _Sweep:
    """The poses that keep the board in the picture."""

    def __init__(self, model: CameraModel, detector: BoardDetector, size: tuple[int, int]) -> None:
        self.model, self.detector, self.size = model, detector, size
        # The distortion formula is correct only in the picture. A direction far out of the picture can get a
        # pixel in the picture. Thus examine the direction first.
        width, height = size
        rays = model.camera_rays([[0, 0], [width - 1, 0], [0, height - 1], [width - 1, height - 1]], size)
        self.smallest_z = float(rays[:, 2].min()) * 0.98

    def locate(self, found: Corners, pose: Pose) -> tuple[np.ndarray, float]:
        """Return the board corners in base axes, and the distance of the board from the lens.

        The lens offset is not known here, thus the result has an error of some centimetres.
        """
        points, pixels = self.detector.object_and_image_points(found)
        lens = self.model.lens
        ok, rotation, translation = cv2.solvePnP(
            points, self.model._to_lens_pixels(pixels, self.size, 0).reshape(-1, 1, 2),
            np.array(lens["camera_matrix"], float), np.array(lens["distortion"], float))
        if not ok:
            raise CalibrationError("the position of the board is not clear; turn the board to the camera")
        corners = np.asarray(self.detector.board.getChessboardCorners(), float)
        in_camera = corners @ _turn(rotation).T + translation.ravel()
        return in_camera @ self._rotation(pose).T, float(np.linalg.norm(in_camera.mean(axis=0)))

    def _rotation(self, pose: Pose) -> np.ndarray:
        mount = self.model.mount
        return gimbal_rotation(mount.pan_sign * pose.pan_degrees, mount.tilt_sign * pose.tilt_degrees)

    def visible_fraction(self, board: np.ndarray, pose: Pose) -> float:
        """Return the fraction of the board corners that are in the picture at a pose."""
        rays = board @ self._rotation(pose)
        ahead = rays[:, 2] > self.smallest_z * np.linalg.norm(rays, axis=1)
        pixels = self.model.project_camera_rays(rays, self.size)
        margin = SWEEP_MARGIN * self.size[0]
        inside = (pixels > margin).all(axis=1) & (pixels < np.array(self.size) - margin).all(axis=1)
        return float(np.mean(ahead & inside))

    def poses(self, board: np.ndarray, start: Pose, count: int) -> list[Pose]:
        """Return the poses of the sweep: as different as possible, in an order with short moves."""
        candidates = [pose for pan in SWEEP_PAN_DEGREES for tilt in SWEEP_TILT_DEGREES
                      for pose in [Pose(start.pan_degrees + pan, start.tilt_degrees + tilt)]
                      if PAN_LIMITS_DEGREES[0] <= pose.pan_degrees <= PAN_LIMITS_DEGREES[1]
                      and TILT_LIMITS_DEGREES[0] <= pose.tilt_degrees <= TILT_LIMITS_DEGREES[1]
                      and self.visible_fraction(board, pose) >= SWEEP_VISIBLE]
        if not candidates:
            raise CalibrationError("no pose keeps the board in the picture; aim the camera at the centre of the board")
        angles = np.array([[pose.pan_degrees, pose.tilt_degrees] for pose in candidates])
        here = np.array([start.pan_degrees, start.tilt_degrees])
        # Always add the pose that is farthest from the selected ones. This includes the limits of the range.
        selected = [int(np.argmin(np.linalg.norm(angles - here, axis=1)))]
        distances = np.linalg.norm(angles - angles[selected[0]], axis=1)
        while len(selected) < min(count, len(candidates)):
            selected.append(int(np.argmax(distances)))
            distances = np.minimum(distances, np.linalg.norm(angles - angles[selected[-1]], axis=1))
        ordered = []
        while selected:
            nearest = min(selected, key=lambda i: float(np.linalg.norm(angles[i] - here)))
            selected.remove(nearest)
            ordered.append(candidates[nearest])
            here = angles[nearest]
        return ordered


def _mean_pose(camera: Camera, sleep: Callable[[float], None]) -> Pose:
    """Return the mean of some readings. The readings of a still gimbal change by up to 0.2 degrees."""
    readings = []
    for number in range(POSE_READINGS):
        if number:
            sleep(0.05)
        readings.append(camera.read_pose())
    return Pose(sum(pose.pan_degrees for pose in readings) / len(readings),
                sum(pose.tilt_degrees for pose in readings) / len(readings))


def _take_view(camera: Camera, video: Capture, detector: BoardDetector, settle_seconds: float,
               sleep: Callable[[float], None]) -> tuple[Pose, Corners]:
    """Wait until the gimbal is still, then return its pose and the board corners of a new picture.

    Raises `CalibrationError` if the pose changes while the picture arrives.
    """
    sleep(settle_seconds)                   # Let the move start.
    camera.wait_until_still(_STILL_TIMEOUT_SECONDS)
    sleep(settle_seconds)                   # The last slow correction of the gimbal.
    before = _mean_pose(camera, sleep)
    video.read()                            # This picture can be from the time before the gimbal was still.
    picture = video.read()
    after = _mean_pose(camera, sleep)
    if max(abs(after.pan_degrees - before.pan_degrees),
           abs(after.tilt_degrees - before.tilt_degrees)) > PICTURE_POSE_TOLERANCE_DEGREES:
        raise CalibrationError("the gimbal moved while the software took the picture")
    pose = Pose((before.pan_degrees + after.pan_degrees) / 2, (before.tilt_degrees + after.tilt_degrees) / 2)
    return pose, detector.detect(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY))


def capture_views(camera: Camera, *, lens: str | os.PathLike[str] | None = None, board: BoardSpec | None = None,
                  state: str | os.PathLike[str] | None = None, views: int = TARGET_VIEWS,
                  picture_rotated: bool = False, pan_sign: float = 1.0, tilt_sign: float = 1.0,
                  video: Capture | None = None, settle_seconds: float = 0.6,
                  sleep: Callable[[float], None] = time.sleep, log: Callable[[str], None] = _print) -> Path:
    """Turn the gimbal to many poses and record the board at each one. Returns the folder of the session.

    Before the call, aim the camera at a board that does not move, 0.5 to 1 m away. THE FUNCTION MOVES THE
    CAMERA, up to 60 degrees of pan and 40 degrees of tilt from the start pose. At the end, the camera goes
    back to the start pose and the start zoom.

    The function sets all AI features to off, because AI tracking can move the camera. The camera stores this
    setting. The focus stays locked at the level of the lens calibration. If the lens file contains no
    level, lock the focus before the call. The function then keeps that level, and refuses automatic focus.

    `lens` is a lens file, and its default is the installed lens. `views` is the number of poses. For
    `picture_rotated`, `pan_sign` and `tilt_sign`, see `Mount`. `video` replaces the video from the
    camera. It must supply pictures with the size of the lens calibration, and the caller must close it.

    Ctrl-C stops the sweep, and the function returns the folder with the views that it has. The session
    contains the board corners and no pictures. Raises `CalibrationError` if the board is not in the picture.
    """
    if views < 4:
        raise ValueError("the calibration needs 4 views or more")
    lens_document = load_lens(lens or lens_path(state))
    detector = BoardDetector(board)
    size = tuple(lens_document["image_size"])
    settings = {"picture_rotated": bool(picture_rotated), "pan_sign": float(pan_sign), "tilt_sign": float(tilt_sign)}
    model = CameraModel(lens_document, Mount(picture_rotated_180=settings["picture_rotated"],
                                           pan_sign=settings["pan_sign"], tilt_sign=settings["tilt_sign"]))
    focus = lens_document.get("focus")
    if focus is None:
        current = camera.get_focus()
        if current.auto:
            raise CalibrationError("the lens file contains no focus level. Lock the focus at the level of the lens "
                                   "calibration: obsbot-tiny2 calibrate lens focus LEVEL")
        focus = current.level
    session = {"model": camera.info.model, "image_size": list(size), "focus": focus,
               "board": detector.spec.to_dict(), "settings": settings, "views": []}
    disable_ai(camera, log)
    camera.set_focus(focus)                 # The lens is correct only at this focus level.
    log(f"the focus is locked at level {focus}")
    start_zoom = camera.get_zoom()
    own_video = video is None
    video = open_capture(camera, *size) if video is None else video
    folder = start = None
    try:
        camera.set_zoom(0)
        sleep(ZOOM_SETTLE_SECONDS)
        start, found = _take_view(camera, video, detector, settle_seconds, sleep)
        if len(found) < detector.spec.minimum_corners:
            raise CalibrationError(f"the picture shows {len(found)} of {detector.spec.corner_count} board corners; "
                                   "aim the camera at the board and make sure that the board is sharp")
        sweep = _Sweep(model, detector, size)
        board_corners, distance = sweep.locate(found, start)
        log(f"the board is approximately {distance:.2f} m from the lens")
        poses = sweep.poses(board_corners, start, views)
        folder = make_session_folder("offset", state)
        write_json(folder / LENS_FILE, lens_document)
        write_json(folder / SESSION_FILE, session)
        for number, target in enumerate(poses, 1):
            label = f"{number}/{len(poses)} pan {target.pan_degrees:+.0f} tilt {target.tilt_degrees:+.0f}"
            camera.move_to(target.pan_degrees, target.tilt_degrees)
            try:
                pose, found = _take_view(camera, video, detector, settle_seconds, sleep)
            except (CalibrationError, TimeoutError) as error:
                log(f"{label}: not kept, {error}")
                continue
            if len(found) < MINIMUM_VIEW_CORNERS:
                log(f"{label}: not kept, the picture shows {len(found)} board corners")
                continue
            session["views"].append({"pan": pose.pan_degrees, "tilt": pose.tilt_degrees,
                                     "corners": {str(i): list(pixel) for i, pixel in found.items()}})
            write_json(folder / SESSION_FILE, session)
            log(f"{label}: {len(found)} corners")
    except KeyboardInterrupt:
        log("stopped")
        if folder is None:
            raise
    finally:
        if start is not None:
            with contextlib.suppress(ObsbotError, OSError):
                camera.move_to(start.pan_degrees, start.tilt_degrees)
        with contextlib.suppress(ObsbotError, OSError):
            camera.set_zoom(start_zoom)
        if own_video:
            video.close()
    log(f"{len(session['views'])} views are in {folder}")
    return folder
