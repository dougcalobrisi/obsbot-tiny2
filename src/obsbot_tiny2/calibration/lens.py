"""Lens calibration with a ChArUco board.

The calibration finds the focal length, the optical centre and the distortion of the lens. The other
calibration steps need these values to change a pixel into a direction. The result is correct for one
camera, one focus level and zoom level 0. It stays correct when you move the camera.

A calibration has these steps:

1. Focus. Aim the camera at the area that you want to measure, without the board. The software tries
   many focus levels, then locks the focus at the sharpest one.
2. Views. Hold the board still at many positions and angles, approximately 1 m from the camera. Do not hold
   the default board farther away than 1.3 m, because its markers can be too small for the detector. A
   smaller distance is correct if the page shows the corners. These distances are from a simulation.
   Turn the board 30 to 45 degrees to the left, to the right, up and down. Move it into each corner of
   the picture. The software keeps each still view that is new. The live page shows what is necessary next.
3. Solution. The software calculates the lens and gives a verdict.

The camera must be upright, and it must not turn its picture. `Mount` contains the settings of a camera that
turns the picture.

The functions use dictionaries for a lens, because a lens is also a JSON file. The most important
keys are `image_size`, `camera_matrix`, `distortion` (OpenCV order: k1 k2 p1 p2 k3), `focus`, `passed`
and `problems`.

This module needs the `vision` extra.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obsbot_tiny2.calibration._page import PICTURE_SCRIPT, PREVIEW_SIZE, LivePage, open_in_browser
from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.calibration.state import (
    LENS_FILE,
    SESSION_FILE,
    CalibrationError,
    lens_path,
    make_session_folder,
    read_json,
    write_json,
    write_private,
)
from obsbot_tiny2.camera import FOCUS_LIMITS, Camera
from obsbot_tiny2.capture import Capture, load_numpy, load_opencv, open_capture
from obsbot_tiny2.errors import MissingDependencyError

np = load_numpy()
cv2 = load_opencv()

LENS_FORMAT = 1
CAPTURE_SIZE = (3840, 2160)
# An approximate field of view. Only the first estimate of the board position uses it. The solution of a
# calibration does not use it.
APPROXIMATE_VIEW_DEGREES = 72.9
# In one test on a Tiny 2 Lite: with objects at 3 m or more, the sharpest level was in this range. Not tested
# on a Tiny 2.
FOCUS_LEVELS = tuple(range(0, 21, 2))

STILL_PIXELS_PER_SECOND = 12.0      # The board is still if its corners are slower than this, at 3840 pixels.
MINIMUM_SOLVE_CORNERS = 8           # The solution does not use a view with fewer corners.
TARGET_VIEWS, MINIMUM_VIEWS = 30, 15
GRID = (6, 4)                       # The corners must be in most cells of this grid.
TILT_DEGREES = 25.0                 # The angle at which a board is "tilted" and not "face on".
PASS_RMS_PIXELS = 0.8
PASS_COVERAGE = 0.70
# How near to the picture corners the board corners must be. Outside the last board corner, the
# distortion is only a guess, and the error increases quickly.
PASS_REACH = 0.90
PASS_FOCAL_SPREAD = 0.005           # One standard deviation of the focal length, as a fraction.

VIEW_ANGLES = ("face on", "tilted left", "tilted right", "tilted up", "tilted down")
PICTURE_CORNERS = ("top left", "top right", "bottom left", "bottom right")

Lens = dict[str, Any]
Corners = dict[int, tuple[float, float]]


def _print(text: str) -> None:
    """Print a line immediately, also when the output goes to a file or a pipe."""
    print(text, flush=True)



def disable_ai(camera: Camera, log: Callable[[str], None]) -> None:
    """Set all AI features to off before a calibration, and tell which features were on.

    AI tracking can move the camera during a calibration.
    """
    were_on = camera.disable_ai()
    result = f"AI features set to off: {', '.join(were_on)}" if were_on else "all AI features are off"
    log(f"{result}. The camera stores this setting.")


# ---- The board ----

class BoardDetector:
    """Finds the inner corners of a ChArUco board in a picture."""

    def __init__(self, spec: BoardSpec | None = None) -> None:
        self.spec = spec or BoardSpec()
        if not hasattr(cv2, "aruco") or not hasattr(cv2.aruco, "CharucoDetector"):
            raise MissingDependencyError("this OpenCV version has no ChArUco detector. "
                                         'Install a newer version with: pip install -U "obsbot-tiny2[vision]"')
        number = getattr(cv2.aruco, self.spec.dictionary, None)
        if not self.spec.dictionary.startswith("DICT_") or number is None:
            raise ValueError(f"OpenCV has no marker dictionary {self.spec.dictionary!r}")
        self.board = cv2.aruco.CharucoBoard(
            (self.spec.squares_across, self.spec.squares_down), self.spec.square_mm / 1000.0,
            self.spec.marker_mm / 1000.0, cv2.aruco.getPredefinedDictionary(number))
        self._detector = cv2.aruco.CharucoDetector(self.board)

    def detect(self, gray: np.ndarray) -> Corners:
        """Return the position of each inner corner that is in a grey picture. The key is the corner number.

        If the markers are too small or not sharp, the ChArUco detector finds only some corners. In
        that condition, the chessboard detector looks at the same area. It needs only the squares, thus
        it can find a smaller board. It can turn the numbers by 180 degrees. This has no effect on a
        calibration, because the corner grid is symmetrical.
        """
        corners, ids, marker_corners, marker_ids = self._detector.detectBoard(gray)
        count = 0 if ids is None else len(ids)
        if count < self.spec.minimum_corners and marker_ids is not None and len(marker_ids) >= 3:
            found = self._detect_near_markers(gray, marker_corners)
            if found:
                return found
        if not count:
            return {}
        # OpenCV 4 returns the shape (N, 1, 2) and OpenCV 5 returns (N, 2).
        points = np.asarray(corners, float).reshape(-1, 2)
        return {int(i): (float(x), float(y)) for i, (x, y) in zip(np.asarray(ids).ravel(), points, strict=True)}

    def detect_chessboard(self, gray: np.ndarray) -> Corners:
        """Find the inner corners with the chessboard detector only. All corners must be in the picture."""
        ok, corners = cv2.findChessboardCorners(gray, (self.spec.corners_across, self.spec.corners_down),
                                                cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE)
        if not ok:
            return {}
        corners = cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1),
                                   (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 50, 0.01)).reshape(-1, 2)
        return {i: (float(x), float(y)) for i, (x, y) in enumerate(corners)}

    def _detect_near_markers(self, gray: np.ndarray, marker_corners: Sequence[np.ndarray]) -> Corners:
        points = np.concatenate([np.asarray(c, float).reshape(-1, 2) for c in marker_corners])
        (x0, y0), (x1, y1) = points.min(axis=0), points.max(axis=0)
        margin = 0.5 * max(x1 - x0, y1 - y0)
        height, width = gray.shape
        left, top = int(max(0, x0 - margin)), int(max(0, y0 - margin))
        right, bottom = int(min(width, x1 + margin)), int(min(height, y1 + margin))
        found = self.detect_chessboard(gray[top:bottom, left:right])
        return {i: (x + left, y + top) for i, (x, y) in found.items()}

    def object_and_image_points(self, found: Corners) -> tuple[np.ndarray, np.ndarray]:
        """Return the corners on the board in metres, and the same corners in the picture in pixels."""
        ids = sorted(found)
        return (self.board.getChessboardCorners()[ids].astype(np.float32),
                np.array([found[i] for i in ids], np.float32))


# ---- The lens ----

def rough_camera_matrix(size: Sequence[int]) -> np.ndarray:
    """Return an approximate camera matrix without distortion, for the first estimate of a board position."""
    width, height = size
    focal = (math.hypot(width, height) / 2) / math.tan(math.radians(APPROXIMATE_VIEW_DEGREES / 2))
    return np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1]], float)


def scale_lens(lens: Lens, size: Sequence[int]) -> Lens:
    """Return the lens for a different picture size.

    This is possible because the camera makes a 1080p or 720p picture from the full 4K picture. The
    distortion does not change. Measured on a Tiny 2 Lite. Not tested on a Tiny 2.

    Raises `ValueError` if the aspect ratio is different.
    """
    scale = size[0] / lens["image_size"][0]
    if abs(size[1] / lens["image_size"][1] - scale) > 1e-6:
        raise ValueError(f"the size {tuple(size)} and the lens size {tuple(lens['image_size'])} "
                         "have different aspect ratios")
    (fx, _, cx), (_, fy, cy), _ = lens["camera_matrix"]
    # The centre of the first pixel is at 0, and its edge is at -0.5. The scale applies from the edge.
    matrix = [[fx * scale, 0.0, (cx + 0.5) * scale - 0.5], [0.0, fy * scale, (cy + 0.5) * scale - 0.5], [0.0, 0.0, 1.0]]
    return dict(lens, camera_matrix=matrix, image_size=list(size), scaled_from=lens["image_size"])


def _check_lens(lens: Lens, path: str | os.PathLike[str]) -> None:
    """Raise `CalibrationError` if a necessary value is missing or damaged."""
    shapes = {"image_size": (2,), "camera_matrix": (3, 3), "distortion": (5,)}
    for name, shape in shapes.items():
        try:
            values = np.array(lens[name], float)
        except KeyError as error:
            raise CalibrationError(f"{path} is not a lens file: {name} is missing") from error
        except (TypeError, ValueError) as error:
            raise CalibrationError(f"{path} is damaged: {name} is not correct") from error
        if values.shape != shape or not np.isfinite(values).all() or (name == "image_size" and values.min() <= 0):
            raise CalibrationError(f"{path} is damaged: {name} is not correct")
    if lens["camera_matrix"][0][0] <= 0 or lens["camera_matrix"][1][1] <= 0:
        raise CalibrationError(f"{path} is damaged: the focal length is not positive")


def load_lens(path: str | os.PathLike[str] | None = None, size: Sequence[int] | None = None) -> Lens:
    """Read a lens file. The default is the installed lens. `size` scales it to that picture size.

    Raises `CalibrationError` if the file is missing or damaged.
    """
    path = path or lens_path()
    lens = read_json(path, LENS_FORMAT)
    _check_lens(lens, path)
    if size is not None and list(size) != list(lens["image_size"]):
        return scale_lens(lens, size)
    return lens


def install_lens(lens: Lens, state: str | os.PathLike[str] | None = None) -> Path:
    """Write the lens to the state folder. The other calibration steps read it from there."""
    path = lens_path(state)
    write_json(path, lens)
    return path


def corner_reach(x: float, y: float, size: Sequence[int]) -> float:
    """Return the position of a pixel between the middle of the picture (0) and its nearest corner (1)."""
    width, height = size
    return min(1.0, math.hypot((x - width / 2) / (width / 2), (y - height / 2) / (height / 2)) / math.sqrt(2))


# ---- The selection of the views ----

@dataclass(frozen=True)
class View:
    """The approximate position of the board in one picture."""

    rotation: np.ndarray
    centre: tuple[float, float]
    distance_m: float
    angle: str
    tilt_degrees: float


def _angle_between(first: np.ndarray, second: np.ndarray) -> float:
    cosine = (np.trace(first.T @ second) - 1) / 2
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


class ViewPicker:
    """Selects the views to keep, and tells the user which view is necessary next."""

    def __init__(self, detector: BoardDetector, size: Sequence[int]) -> None:
        self.detector, self.size = detector, tuple(size)
        self.kept: list[View] = []
        self.angles: set[str] = set()
        self.cells: set[tuple[int, int]] = set()
        self.reach_by_corner = dict.fromkeys(PICTURE_CORNERS, 0.0)
        self._camera_matrix = rough_camera_matrix(size)

    def describe(self, found: Corners) -> View | None:
        """Calculate the approximate position of the board. Returns None if this is not possible."""
        object_points, image_points = self.detector.object_and_image_points(found)
        ok, rotation_vector, translation = cv2.solvePnP(object_points, image_points, self._camera_matrix, None)
        if not ok:
            return None
        rotation = cv2.Rodrigues(rotation_vector)[0]
        normal = rotation[:, 2]
        tilt = math.degrees(math.acos(min(1.0, abs(normal[2]))))
        if tilt < TILT_DEGREES:
            angle = "face on"
        elif abs(normal[0]) >= abs(normal[1]):
            angle = "tilted left" if normal[0] * np.sign(normal[2]) > 0 else "tilted right"
        else:
            angle = "tilted up" if normal[1] * np.sign(normal[2]) > 0 else "tilted down"
        x, y = image_points.mean(axis=0)
        return View(rotation, (float(x), float(y)), float(np.linalg.norm(translation)), angle, tilt)

    def is_new(self, view: View) -> bool:
        """Return False if a view that is almost the same is in the set."""
        return not any(_angle_between(view.rotation, old.rotation) < 8.0
                       and math.dist(view.centre, old.centre) < 0.1 * self.size[0]
                       and abs(math.log(view.distance_m / old.distance_m)) < 0.15 for old in self.kept)

    def keep(self, view: View, found: Corners) -> None:
        """Add a view to the set."""
        self.kept.append(view)
        self.angles.add(view.angle)
        self.add_corners(found.values())

    def add_corners(self, points: Iterable[tuple[float, float]]) -> None:
        """Record the areas of the picture where board corners were."""
        width, height = self.size
        for x, y in points:
            self.cells.add((min(GRID[0] - 1, int(x / width * GRID[0])), min(GRID[1] - 1, int(y / height * GRID[1]))))
            name = ("top" if y < height / 2 else "bottom") + " " + ("left" if x < width / 2 else "right")
            self.reach_by_corner[name] = max(self.reach_by_corner[name], corner_reach(x, y, self.size))

    def weakest_corner(self) -> str:
        """Return the name of the picture corner that the board corners are farthest from."""
        return min(self.reach_by_corner, key=self.reach_by_corner.__getitem__)

    def reach(self) -> float:
        """Return the reach into the weakest corner of the picture, 0 to 1."""
        return self.reach_by_corner[self.weakest_corner()]

    def coverage(self) -> float:
        """Return the fraction of the grid cells that had a board corner in them."""
        return len(self.cells) / (GRID[0] * GRID[1])

    def is_complete(self) -> bool:
        """Return True if the set has all angles and covers the picture."""
        return (len(self.angles) == len(VIEW_ANGLES) and self.coverage() >= PASS_COVERAGE
                and self.reach() >= PASS_REACH)

    def next_request(self) -> str:
        """Return an instruction for the user."""
        for angle in VIEW_ANGLES:
            if angle not in self.angles:
                return f"hold the board {angle}" + ("" if angle == "face on" else ", 30 to 45 degrees")
        if self.reach() < PASS_REACH:
            return f"move the board into the {self.weakest_corner()} corner of the picture"
        for column in range(GRID[0]):
            for row in range(GRID[1]):
                if (column, row) not in self.cells:
                    across = ("left" if column < GRID[0] / 3 else
                              "right" if column >= 2 * GRID[0] / 3 else "middle")
                    return f"move the board to the {'top' if row < GRID[1] / 2 else 'bottom'} {across} of the picture"
        return "continue with new angles and distances, near the edges of the picture"


# ---- The solution ----

def solve_lens(detector: BoardDetector, views: Sequence[tuple[str, Corners]], size: Sequence[int]) -> Lens:
    """Calculate the lens from the board corners of many views.

    `views` contains the name and the corners of each view. If some views are much worse than the
    others, the function removes them and calculates again. The keys `passed` and `problems` contain
    the verdict. Raises `ValueError` if fewer than 4 views have sufficient corners.
    """
    usable = [(name, *detector.object_and_image_points(found)) for name, found in views
              if len(found) >= MINIMUM_SOLVE_CORNERS]
    if len(usable) < 4:
        raise ValueError(f"only {len(usable)} views show sufficient corners; "
                         f"a good calibration needs {MINIMUM_VIEWS} or more")

    def calibrate(selected: list[tuple[str, np.ndarray, np.ndarray]]) -> tuple[Any, ...]:
        rms, matrix, distortion, _, _, deviations, _, view_errors = cv2.calibrateCameraExtended(
            [view[1] for view in selected], [view[2] for view in selected], tuple(size), None, None)
        return rms, matrix, distortion, np.asarray(deviations).ravel(), np.asarray(view_errors).ravel()

    rms, matrix, distortion, deviations, view_errors = calibrate(usable)
    limit = max(3 * float(np.median(view_errors)), 1.0)
    good = [view for view, error in zip(usable, view_errors, strict=True) if error <= limit]
    dropped: list[str] = []
    if 4 <= len(good) < len(usable):
        kept_names = {view[0] for view in good}
        dropped = [view[0] for view in usable if view[0] not in kept_names]
        usable = good
        rms, matrix, distortion, deviations, view_errors = calibrate(usable)

    picker = ViewPicker(detector, size)
    for _, _, image_points in usable:
        picker.add_corners((float(x), float(y)) for x, y in image_points)
    fx, fy = float(matrix[0, 0]), float(matrix[1, 1])
    focal_spread = float(deviations[0]) / fx
    problems = []
    if len(usable) < MINIMUM_VIEWS:
        problems.append(f"there are only {len(usable)} views (minimum {MINIMUM_VIEWS})")
    if rms > PASS_RMS_PIXELS:
        problems.append(f"the RMS error is {rms:.2f} px (maximum {PASS_RMS_PIXELS})")
    if picker.coverage() < PASS_COVERAGE:
        problems.append(f"the board covers {picker.coverage():.0%} of the picture (minimum {PASS_COVERAGE:.0%})")
    if picker.reach() < PASS_REACH:
        problems.append(f"the reach into the {picker.weakest_corner()} corner of the picture is "
                        f"{picker.reach():.0%} (minimum {PASS_REACH:.0%})")
    if focal_spread > PASS_FOCAL_SPREAD:
        problems.append(f"the uncertainty of the focal length is {focal_spread:.1%} (maximum {PASS_FOCAL_SPREAD:.1%})")
    return {
        "format": LENS_FORMAT,
        "image_size": list(size),
        "camera_matrix": matrix.tolist(),
        "distortion": distortion.ravel().tolist(),
        "rms_pixels": float(rms),
        "views_used": len(usable),
        "views_dropped": dropped,
        "per_view_rms_pixels": {view[0]: round(float(e), 3) for view, e in zip(usable, view_errors, strict=True)},
        "standard_deviations": {name: float(deviations[i]) for i, name in enumerate(("fx", "fy", "cx", "cy"))},
        "coverage": round(picker.coverage(), 3),
        "corner_reach": {name: round(value, 3) for name, value in picker.reach_by_corner.items()},
        "field_of_view_degrees": [2 * math.degrees(math.atan(size[0] / 2 / fx)),
                                  2 * math.degrees(math.atan(size[1] / 2 / fy))],
        "passed": not problems,
        "problems": problems,
        "solved_at": time.time(),
        "opencv_version": cv2.__version__,
    }


def describe_lens(lens: Lens) -> str:
    """Return a report about a lens from `solve_lens`, as text."""
    (fx, _, cx), (_, fy, cy), _ = lens["camera_matrix"]
    width, height = lens["image_size"]
    across, down = lens["field_of_view_degrees"]
    diagonal = 2 * math.degrees(math.atan(math.hypot(width / fx, height / fy) / 2))
    dropped = f", removed: {', '.join(lens['views_dropped'])}" if lens["views_dropped"] else ""
    return "\n".join([
        f"views: {lens['views_used']} used{dropped}",
        f"RMS error: {lens['rms_pixels']:.3f} px at {width}x{height}",
        f"focal length: {fx:.1f} x {fy:.1f} px (+/- {lens['standard_deviations']['fx']:.1f})",
        f"optical centre: {cx:.1f}, {cy:.1f}",
        f"field of view: {across:.1f} x {down:.1f} degrees, {diagonal:.1f} diagonal",
        "distortion k1 k2 p1 p2 k3: " + " ".join(f"{value:+.4f}" for value in lens["distortion"]),
        f"coverage: {lens['coverage']:.0%}",
        "reach: " + ", ".join(f"{name} {value:.0%}" for name, value in lens["corner_reach"].items()),
        "PASS" if lens["passed"] else "NOT GOOD: " + "; ".join(lens["problems"]),
    ])


def _read_gray(path: Path) -> np.ndarray:
    gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise CalibrationError(f"cannot read the picture {path}")
    return gray


def _write_picture(path: Path, picture: np.ndarray, options: Sequence[int] = ()) -> None:
    """Write a JPEG picture that only the user can read. A picture can show the room of the user."""
    ok, jpeg = cv2.imencode(".jpg", picture, list(options))
    try:
        if not ok:
            raise OSError("OpenCV cannot make a JPEG picture")
        write_private(path, jpeg.tobytes())
    except OSError as error:
        raise CalibrationError(f"cannot write the picture {path}: {error}") from error


def _read_session(folder: Path) -> dict[str, Any]:
    session = read_json(folder / SESSION_FILE)
    missing = [name for name in ("model", "image_size", "zoom", "focus", "views", "board") if name not in session]
    if missing:
        raise CalibrationError(f"{folder / SESSION_FILE} is not from a lens calibration: "
                               f"{', '.join(missing)} not found")
    return session


def solve_session(session_folder: str | os.PathLike[str]) -> Lens:
    """Calculate the lens from the pictures of a session, and write `lens.json` to its folder.

    The function also writes `undistorted-check.jpg`. Straight objects must look straight in it. It
    does not install the lens: see `install_lens`.
    """
    folder = Path(session_folder).expanduser().resolve()
    session = _read_session(folder)
    names, size = session["views"], session["image_size"]
    detector = BoardDetector(BoardSpec.from_dict(session["board"]))
    lens = solve_lens(detector, [(name, detector.detect(_read_gray(folder / name))) for name in names], size)
    lens.update({name: session[name] for name in ("model", "focus", "zoom", "board")}, session=folder.name)
    write_json(folder / LENS_FILE, lens)
    picture = cv2.imread(str(folder / names[-1]))
    straight = cv2.undistort(picture, np.array(lens["camera_matrix"]), np.array(lens["distortion"]))
    _write_picture(folder / "undistorted-check.jpg", cv2.resize(straight, (1920, 1080)))
    return lens


# ---- The live session ----

_PAGE = """<!doctype html><meta charset=utf-8><title>Lens calibration</title>
<style>body{margin:0;background:#111;color:#eee;font:16px system-ui}img{width:100%;display:block}
#s{position:fixed;top:0;left:0;right:0;padding:10px 14px;background:#000a;font-size:22px;white-space:pre-wrap}</style>
<img id=v alt="waiting for the camera"><div id=s>starting</div>
<script>""" + PICTURE_SCRIPT + """
setInterval(async()=>{try{const r=await fetch('api/state');
document.getElementById('s').textContent=(await r.json()).text}catch(e){}},400)
</script>"""


class LiveView:
    """Reads pictures, finds the board and shows the two on a live page."""

    def __init__(self, video: Capture, detector: BoardDetector, port: int = 0) -> None:
        self.video, self.detector = video, detector
        self._text = "starting"
        self._previous: tuple[float, Corners] | None = None
        self.page = LivePage(_PAGE, port, lambda: {"text": self._text})

    def step(self, text: str) -> tuple[np.ndarray, Corners, float | None]:
        """Read one picture. Returns the picture, the board corners and their speed in pixels per second.

        The speed is None if the last two pictures do not show the same corners.
        """
        picture = self.video.read()
        now = time.monotonic()
        found = self.detector.detect(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY))
        speed = None
        if self._previous is not None:
            before, old = self._previous
            common = [i for i in found if i in old]
            if len(common) >= MINIMUM_SOLVE_CORNERS:
                distance = float(np.median([math.dist(found[i], old[i]) for i in common]))
                speed = distance / max(now - before, 1e-3)
        self._previous = (now, found)
        self._show(picture, found, text)
        return picture, found, speed

    def _show(self, picture: np.ndarray, found: Corners, text: str) -> None:
        preview = cv2.resize(picture, PREVIEW_SIZE, interpolation=cv2.INTER_AREA)
        scale = PREVIEW_SIZE[0] / picture.shape[1]
        for x, y in found.values():
            cv2.circle(preview, (int(x * scale), int(y * scale)), 4, (0, 200, 255), -1)
        self._text = text
        self.page.show(cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes())

    def close(self) -> None:
        """Stop the live page. The video continues."""
        self.page.close()


def scene_sharpness(gray: np.ndarray) -> float:
    """Return the strength of the edges in the middle of a grey picture."""
    height, width = gray.shape
    middle = gray[height // 4:3 * height // 4, width // 6:5 * width // 6]
    return float(cv2.Laplacian(middle, cv2.CV_64F).var())


def find_focus(live: LiveView, camera: Camera, levels: Iterable[int] = FOCUS_LEVELS, *,
               settle_seconds: float = 1.5, log: Callable[[str], None] = _print) -> int:
    """Find the focus level that makes the scene sharpest, lock the focus there, and return the level.

    A lower level is for a larger distance. The default levels, 0 to 20, are from one test on a Tiny 2
    Lite: they were sufficient for objects at 3 m or more. They were not tested on a Tiny 2. For nearer
    objects, give higher levels. At the locked level, the board is not fully sharp during the
    calibration. This is not a problem for the corner detection.
    """
    instruction = "FOCUS: aim the camera at the area to measure, without the board.\n"

    def measure(level: int) -> float:
        text = f"{instruction}focus level {level}"
        camera.set_focus(level)
        end = time.monotonic() + settle_seconds
        while time.monotonic() < end:
            live.step(text)
        return float(np.median([scene_sharpness(cv2.cvtColor(live.step(text)[0], cv2.COLOR_BGR2GRAY))
                                for _ in range(5)]))

    scores = {level: measure(level) for level in levels}
    if not scores:
        raise ValueError("give one focus level or more")
    best = max(scores, key=scores.__getitem__)
    for level in (best - 1, best + 1):
        if FOCUS_LIMITS[0] <= level <= FOCUS_LIMITS[1] and level not in scores:
            scores[level] = measure(level)
    best = max(scores, key=scores.__getitem__)
    camera.set_focus(best)
    log("focus level and sharpness: " + ", ".join(f"{level}: {score:.0f}" for level, score in sorted(scores.items())))
    return best


def _play_sound() -> None:
    if sys.platform == "darwin":
        process = subprocess.Popen(["afplay", "/System/Library/Sounds/Tink.aiff"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        threading.Thread(target=process.wait, daemon=True).start()


def _load_views(folder: Path, session: dict[str, Any], picker: ViewPicker) -> None:
    """Give the views of an earlier session to `picker`, without the views that the solution removed."""
    dropped = read_json(folder / LENS_FILE).get("views_dropped", []) if (folder / LENS_FILE).exists() else []
    for name in session["views"]:
        if name in dropped:
            continue
        found = picker.detector.detect(_read_gray(folder / name))
        view = picker.describe(found) if len(found) >= MINIMUM_SOLVE_CORNERS else None
        if view is not None:
            picker.keep(view, found)


def capture_views(camera: Camera, *, board: BoardSpec | None = None, state: str | os.PathLike[str] | None = None,
                  add_to: str | os.PathLike[str] | None = None, focus: int | None = None,
                  focus_levels: Iterable[int] | None = None, views: int = TARGET_VIEWS, port: int = 8765,
                  open_browser: bool = True, seconds: float | None = None, video: Capture | None = None,
                  size: tuple[int, int] = CAPTURE_SIZE, settle_seconds: float = 1.5,
                  log: Callable[[str], None] = _print) -> Path:
    """Lock the focus, then capture views of the board. Returns the folder of the session.

    `focus` sets the focus level and prevents the search for the best level. `focus_levels` are the levels
    for the search, and the default is `FOCUS_LEVELS`. `add_to` is the folder of an earlier session. The
    function then keeps its board, its focus and its views, and adds a maximum of `views` new ones.

    `seconds` limits the time for the views. Ctrl-C also stops the capture, and the function returns the
    folder with the views that it has.

    The function sets all AI features to off, because an AI feature can move the camera. The camera stores
    this setting.

    `video` replaces the video from the camera. The caller must close it. The focus stays locked
    after the function returns, because the lens is correct only at that focus level.
    """
    folder: Path | None = None
    if add_to is not None:
        if board is not None:
            raise ValueError("an earlier session keeps its board; you cannot give a different board")
        folder = Path(add_to).expanduser().resolve()
        session = _read_session(folder)
        detector = BoardDetector(BoardSpec.from_dict(session["board"]))
        size = tuple(session["image_size"])
        if focus is not None and focus != session["focus"]:
            raise ValueError(f"the focus level of that session is {session['focus']}; you cannot change it")
        focus = session["focus"]
        picker = ViewPicker(detector, size)
        _load_views(folder, session, picker)
        last_count = len(session["views"]) + views
    else:
        detector = BoardDetector(board)
        session = {"model": camera.info.model, "image_size": list(size), "zoom": 0, "focus": None, "views": [],
                   "board": detector.spec.to_dict()}
        picker = ViewPicker(detector, size)
        last_count = views
    if focus is not None and focus_levels is not None:
        raise ValueError("the focus level is set, thus there is no search and `focus_levels` has no effect")

    disable_ai(camera, log)
    camera.set_zoom(0)
    own_video = video is None
    video = open_capture(camera, *size) if video is None else video
    live = None
    try:
        live = LiveView(video, detector, port)
        if folder is None:
            folder = make_session_folder("lens", state)
        log(f"live page: {live.page.url}")
        if open_browser:
            open_in_browser(live.page.url)
        if focus is None:
            focus = find_focus(live, camera, FOCUS_LEVELS if focus_levels is None else focus_levels,
                               settle_seconds=settle_seconds, log=log)
        else:
            camera.set_focus(focus)
            end = time.monotonic() + 2 * settle_seconds
            while time.monotonic() < end:
                live.step(f"focus level {focus}")
        session["focus"] = focus
        log(f"the focus is locked at level {focus}")
        _capture_new_views(live, picker, session, folder, last_count, stop_if_complete=add_to is not None,
                           seconds=seconds, log=log)
    except KeyboardInterrupt:
        log("stopped")
    finally:
        if live is not None:
            live.close()
        if own_video:
            video.close()
        if folder is not None:
            write_json(folder / SESSION_FILE, session)
    log(f"{len(session['views'])} views are in {folder}")
    return folder


def _capture_new_views(live: LiveView, picker: ViewPicker, session: dict[str, Any], folder: Path, last_count: int, *,
                       stop_if_complete: bool, seconds: float | None, log: Callable[[str], None]) -> None:
    end = None if seconds is None else time.monotonic() + seconds
    still_speed = STILL_PIXELS_PER_SECOND * picker.size[0] / CAPTURE_SIZE[0]
    added, message_end = 0, 0.0
    while len(session["views"]) < last_count and (end is None or time.monotonic() < end):
        if stop_if_complete and added >= 3 and picker.is_complete():
            log("the set of views is complete")
            return
        text = (f"VIEWS {len(session['views'])}/{last_count}   coverage {picker.coverage():.0%}   "
                f"reach {picker.reach():.0%}   angles: {', '.join(sorted(picker.angles)) or 'none'}\n"
                f"next: {picker.next_request()}")
        picture, found, speed = live.step("KEPT\n" + text if time.monotonic() < message_end else text)
        if len(found) < live.detector.spec.minimum_corners or speed is None or speed > still_speed:
            continue
        view = picker.describe(found)
        if view is None or not picker.is_new(view):
            continue
        number = len(session["views"]) + 1
        while (folder / f"view-{number:02d}.jpg").exists():
            number += 1
        name = f"view-{number:02d}.jpg"
        _write_picture(folder / name, picture, [cv2.IMWRITE_JPEG_QUALITY, 97])
        picker.keep(view, found)
        session["views"].append(name)
        write_json(folder / SESSION_FILE, session)
        added += 1
        message_end = time.monotonic() + 0.8
        _play_sound()
        log(f"kept {name}: {len(found)} corners, {view.angle} ({view.tilt_degrees:.0f} degrees), "
            f"{view.distance_m:.2f} m, coverage {picker.coverage():.0%}")
