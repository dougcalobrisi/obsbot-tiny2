"""Floor calibration: the height, the roll and the pitch of the camera, from distances between floor marks.

With a calibrated lens, a pixel and a gimbal pose give a direction. To find the floor point in that
direction, the model also needs the height of the camera, and the roll and the pitch of its base. This
module calculates the three values from distances that you measure with a tape.

A calibration has these steps:

1. Put 4 to 6 small marks on the floor. Put some near the camera and some far from it. The marks that
   are farthest apart are the most important.
2. On the live page, aim the camera at each mark and zoom in. Click the centre of the mark. The marks
   get the names A, B, C and so on. A ChArUco board that lies flat on the floor can also be a mark.
3. Measure the distances between the marks. The solution needs 3 distances or more, and a good
   verdict needs 4 or more. You can also measure the height of the camera above the floor.
4. Calculate the solution. The report compares each distance with the distance from the model.

If you move the camera, do this calibration again. The lens calibration stays correct.

This module needs the `vision` extra.
"""

from __future__ import annotations

import math
import os
import re
import string
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from obsbot_tiny2.calibration._page import PICTURE_SCRIPT, PREVIEW_SIZE, LivePage, open_in_browser
from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.calibration.lens import CAPTURE_SIZE, BoardDetector, Lens, disable_ai, load_lens
from obsbot_tiny2.calibration.model import FLOOR_FORMAT, CameraModel, Mount
from obsbot_tiny2.calibration.offset import LensOffset, lens_values, load_offset
from obsbot_tiny2.calibration.state import (
    FLOOR_FILE,
    LENS_FILE,
    SESSION_FILE,
    CalibrationError,
    calibrate_command,
    floor_path,
    lens_path,
    make_session_folder,
    read_json,
    write_json,
)
from obsbot_tiny2.camera import PAN_LIMITS_DEGREES, TILT_LIMITS_DEGREES, Camera, Pose
from obsbot_tiny2.capture import Capture, load_numpy, load_opencv, open_capture

np = load_numpy()
cv2 = load_opencv()

DISTANCE_SIGMA_M = 0.01             # The standard deviation of a measured distance.
HEIGHT_SIGMA_M = 0.03               # The standard deviation of a measured camera height.
PASS_RMS_M = 0.03
PASS_WORST_M = 0.06
PASS_HEIGHT_DEVIATION_M = 0.05
PASS_ROLL_DEGREES = 45.0            # The maximum difference between the roll and the expected roll.
START_HEIGHT_M = 2.0                # The first estimate, if there is no measured height.
MAXIMUM_LENGTH_M = 100.0            # A larger length is usually a value in millimetres.

# The zoom moves for approximately 1.5 s. Measured on a Tiny 2 Lite. Not tested on a Tiny 2.
ZOOM_SETTLE_SECONDS = 1.8
MAXIMUM_AIM_STEP_DEGREES = 30.0     # The page uses steps of 1 and 5 degrees.
POSE_TOLERANCE_DEGREES = 0.02
COARSE_POSE_TOLERANCE_DEGREES = 0.2

Mark = dict[str, Any]
Distance = tuple[str, str, float]


def _print(text: str) -> None:
    """Print a line immediately, also when the output goes to a file or a pipe."""
    print(text, flush=True)



# ---- The solution ----

def mark_positions(model: CameraModel, marks: Sequence[Mark]) -> dict[str, tuple[float, float]]:
    """Return the floor point of each mark, in metres."""
    positions = {}
    for mark in marks:
        x, y = model.pixel_to_floor([[mark["u"], mark["v"]]], Pose(mark["pan"], mark["tilt"]), mark["size"],
                                    mark["zoom"])[0]
        positions[mark["name"]] = (float(x), float(y))
    return positions


def _distance(first: tuple[float, float], second: tuple[float, float]) -> float:
    """Return the distance, or NaN if a point is not on the floor."""
    return math.dist(first, second) if all(map(math.isfinite, first + second)) else math.nan


def solve_floor(lens: Lens, marks: Sequence[Mark], distances: Sequence[Distance], *, height_m: float | None = None,
                inverted: bool = False, picture_rotated: bool | None = None, pan_sign: float = 1.0,
                tilt_sign: float = 1.0, start: Sequence[float] | None = None,
                offset: LensOffset | None = None) -> dict[str, Any]:
    """Calculate the height, the roll and the pitch of the camera from the measured distances.

    Each mark is a dictionary with the keys `name`, `u`, `v` (the pixel), `pan`, `tilt`, `zoom` and `size`
    (the picture size). A distance is two mark names and a length in metres. `height_m` is a measured
    camera height. It is optional, and the solution can be slightly different from it.

    `inverted` is True for a camera that hangs upside down. The search then starts at a roll of 180
    degrees. `picture_rotated`, `pan_sign` and `tilt_sign` are the settings in `Mount`. If
    `picture_rotated` is None, it is equal to `inverted`. `start` replaces the first estimate of the
    height, the roll and the pitch. `offset` is the lens offset, from `load_offset`. The height is then the
    height of the gimbal axes and not of the lens.

    The result is a dictionary. `mount` contains the values for `Mount.from_dict`. `distances` compares
    each measured distance with the model. `passed` and `problems` contain the verdict. Raises
    `ValueError` if there are fewer than 3 measurements.
    """
    names = {mark["name"] for mark in marks}
    distances = [(a, b, float(length)) for a, b, length in distances if a in names and b in names and a != b]
    if len(distances) < 2 or len(distances) + (height_m is not None) < 3:
        raise ValueError("the solution needs 3 distances, or 2 distances and the camera height")
    settings = {"picture_rotated_180": bool(inverted if picture_rotated is None else picture_rotated),
                "pan_sign": float(pan_sign), "tilt_sign": float(tilt_sign)}
    expected_roll = 180.0 if inverted else 0.0
    offset = offset or LensOffset()

    def make_model(values: np.ndarray) -> CameraModel:
        height, roll, pitch = (float(value) for value in values)
        return CameraModel(lens, Mount(height_m=height, roll_degrees=roll, pitch_degrees=pitch,
                                       lens_offset_m=offset.lens_offset_m, **settings), correction=offset.correction)

    def residuals(values: np.ndarray) -> np.ndarray:
        positions = mark_positions(make_model(values), marks)
        result = []
        for a, b, length in distances:
            seen = _distance(positions[a], positions[b])
            result.append(10.0 if math.isnan(seen) else (seen - length) / DISTANCE_SIGMA_M)
        if height_m is not None:
            result.append((values[0] - height_m) / HEIGHT_SIGMA_M)
        return np.array(result)

    steps = np.diag([1e-4, 1e-3, 1e-3])

    def jacobian(values: np.ndarray, error: np.ndarray) -> np.ndarray:
        return np.column_stack([(residuals(values + step) - error) / step[i] for i, step in enumerate(steps)])

    # The Levenberg-Marquardt method with a numerical derivative.
    if start is None:
        start = (START_HEIGHT_M if height_m is None else height_m, expected_roll, 0.0)
    values = np.array(start, float)
    error, damping = residuals(values), 1e-3
    for _ in range(100):
        slope = jacobian(values, error)
        normal = slope.T @ slope
        change = -np.linalg.solve(normal + damping * np.diag(np.diag(normal) + 1e-9), slope.T @ error)
        new_error = residuals(values + change)
        if new_error @ new_error < error @ error:
            values, error, damping = values + change, new_error, damping / 3
            if np.abs(change).max() < 1e-7:
                break
        else:
            damping *= 5
    slope = jacobian(values, error)
    variance = float(error @ error) / max(1, len(error) - 3)
    try:
        deviations = np.sqrt(np.diag(np.linalg.inv(slope.T @ slope) * max(variance, 1.0)))
    except np.linalg.LinAlgError:
        deviations = np.full(3, math.inf)

    values[1] = (values[1] - expected_roll + 180.0) % 360.0 - 180.0 + expected_roll
    model = make_model(values)
    positions = mark_positions(model, marks)
    rows = []
    for a, b, length in distances:
        seen = _distance(positions[a], positions[b])
        rows.append({"a": a, "b": b, "measured_m": length, "model_m": seen, "error_m": seen - length})
    errors = [abs(row["error_m"]) for row in rows]
    rms = math.sqrt(sum(e * e for e in errors) / len(errors))

    problems = []
    if not all(map(math.isfinite, errors)):
        problems.append("the direction of a mark does not meet the floor")
    elif rms > PASS_RMS_M or max(errors) > PASS_WORST_M:
        problems.append(f"the distances do not agree: RMS error {rms * 100:.1f} cm, "
                        f"largest error {max(errors) * 100:.1f} cm "
                        f"(maximum {PASS_RMS_M * 100:.0f} cm and {PASS_WORST_M * 100:.0f} cm)")
    if abs(values[1] - expected_roll) > PASS_ROLL_DEGREES:
        problems.append(f"the roll is {values[1]:+.0f} degrees, but the roll of "
                        f"{'an upside-down' if inverted else 'an upright'} camera is near {expected_roll:.0f} degrees; "
                        "make sure that the inverted setting is correct")
    if len(distances) <= 3:
        problems.append(f"there are only {len(distances)} distances, and the check needs 4 or more")
    if deviations[0] > PASS_HEIGHT_DEVIATION_M:
        problems.append(f"the uncertainty of the height is {deviations[0] * 100:.0f} cm; "
                        "put some marks nearer and some farther away")
    return {
        "format": FLOOR_FORMAT,
        "mount": model.mount.to_dict(),
        "correction": None if offset.correction is None else offset.correction.tolist(),
        "inverted": bool(inverted),
        "standard_deviations": {"height_m": float(deviations[0]), "roll_degrees": float(deviations[1]),
                                "pitch_degrees": float(deviations[2])},
        "height_measured_m": height_m,
        "distances": rows,
        "rms_m": rms,
        "marks_floor_m": {name: [round(x, 4), round(y, 4)] for name, (x, y) in positions.items()},
        "passed": not problems,
        "problems": problems,
        "solved_at": time.time(),
    }


def _number(value: float | None) -> float:
    """Return a number for a report. A JSON file contains null for a number that is not finite."""
    return math.nan if value is None else value


def describe_floor(floor: dict[str, Any]) -> str:
    """Return a report about a result of `solve_floor`, or about a floor file, as text."""
    mount = floor["mount"]
    deviations = {name: _number(value) for name, value in floor["standard_deviations"].items()}
    measured = "" if floor["height_measured_m"] is None else f", measured {floor['height_measured_m']:.3f} m"
    lines = [
        f"camera height: {mount['height_m']:.3f} m (+/- {deviations['height_m'] * 100:.1f} cm){measured}",
        f"roll: {mount['roll_degrees']:+.2f} degrees (+/- {deviations['roll_degrees']:.2f})",
        f"pitch: {mount['pitch_degrees']:+.2f} degrees (+/- {deviations['pitch_degrees']:.2f})",
    ]
    if floor["inverted"] or mount["picture_rotated_180"] or mount["pan_sign"] != 1 or mount["tilt_sign"] != 1:
        lines.append(f"camera upside down: {'yes' if floor['inverted'] else 'no'}, "
                     f"picture rotated: {'yes' if mount['picture_rotated_180'] else 'no'}, "
                     f"pan sign {mount['pan_sign']:+.0f}, tilt sign {mount['tilt_sign']:+.0f}")
    lines += [f"{row['a']}-{row['b']}: measured {row['measured_m']:.3f} m, model {_number(row['model_m']):.3f} m, "
              f"error {_number(row['error_m']) * 100:+.1f} cm" for row in floor["distances"]]
    lines.append(f"RMS error: {_number(floor['rms_m']) * 100:.1f} cm")
    lines += [f"mark {name}: x {_number(x):+.2f} m, y {_number(y):+.2f} m"
              for name, (x, y) in sorted(floor["marks_floor_m"].items())]
    lines.append("PASS" if floor["passed"] else "NOT GOOD: " + "; ".join(floor["problems"]))
    return "\n".join(lines)


def install_floor(floor: dict[str, Any], state: str | os.PathLike[str] | None = None) -> Path:
    """Write the floor calibration to the state folder. `CameraModel.load` reads it from there."""
    path = floor_path(state)
    write_json(path, floor)
    return path


def _read_session(folder: Path) -> dict[str, Any]:
    session = read_json(folder / SESSION_FILE)
    missing = [name for name in ("marks", "distances", "height_m", "settings") if name not in session]
    if missing:
        raise CalibrationError(f"{folder / SESSION_FILE} is not from a floor calibration: "
                               f"{', '.join(missing)} not found")
    return session


def _solve(folder: Path, session: dict[str, Any], lens: Lens, offset: LensOffset | None) -> dict[str, Any]:
    floor = solve_floor(lens, session["marks"], session["distances"], height_m=session["height_m"],
                        offset=offset, **session["settings"])
    floor.update(focus=lens.get("focus"), lens=lens_values(lens), marks=session["marks"], session=folder.name)
    write_json(folder / FLOOR_FILE, floor)
    return floor


def solve_session(session_folder: str | os.PathLike[str], *,
                  offset_state: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Calculate the floor calibration from a session, and write `floor.json` to its folder.

    The function uses the lens that the session used. `offset_state` is the state folder that contains the
    lens offset. If it is None, the function uses no lens offset. It does not install the result: see `install_floor`.
    """
    folder = Path(session_folder).expanduser().resolve()
    session, lens = _read_session(folder), load_lens(folder / LENS_FILE)
    offset = None if offset_state is None else load_offset(
        offset_state, lens, advice="This floor session keeps its earlier lens. To use the offset, mark the floor again "
                                   f"with: {calibrate_command(offset_state)} floor mark")
    return _solve(folder, session, lens, offset)


# ---- The live page ----

_PAGE = r"""<!doctype html><meta charset=utf-8><title>Floor calibration</title>
<style>
body{margin:0;background:#111;color:#eee;font:15px system-ui;display:flex;height:100vh}
#left{flex:1;overflow:hidden}#v{width:100%;display:block;cursor:crosshair}
#side{width:360px;padding:10px;overflow:auto;background:#1b1b1b}
button{font:inherit;margin:2px;padding:4px 9px}input{font:inherit;width:70px}input.name{width:34px}
.row{margin:8px 0}pre{white-space:pre-wrap;font-size:13px}td{padding:1px 6px}
</style>
<div id=left><img id=v alt="waiting for the camera"></div>
<div id=side>
<div class=row><b>Aim</b><br>
<button onclick="aim(0,5)">up 5</button><button onclick="aim(0,1)">up 1</button>
<button onclick="aim(0,-1)">down 1</button><button onclick="aim(0,-5)">down 5</button><br>
<button onclick="aim(5,0)">left 5</button><button onclick="aim(1,0)">left 1</button>
<button onclick="aim(-1,0)">right 1</button><button onclick="aim(-5,0)">right 5</button></div>
<div class=row><b>Zoom</b> <button onclick="zoom(0)">1x</button><button onclick="zoom(33)">2x</button>
<button onclick="zoom(67)">3x</button><button onclick="zoom(100)">4x</button></div>
<div class=row>Click the centre of a mark in the picture. For a ChArUco board that lies flat on the floor, push
<button onclick="post('board',{})">board</button></div>
<div class=row><b>Marks</b><table id=marks></table></div>
<div class=row><b>Distances</b> (metres, with a decimal point: 1.825)<br>
<input class=name id=first placeholder=A> <input class=name id=second placeholder=B>
<input id=metres placeholder=1.500> <button onclick="addDistance()">add</button><table id=distances></table></div>
<div class=row><b>Camera height</b> (optional; to remove it, set an empty field)<br><input id=height> m
<button onclick="post('height',{metres:document.getElementById('height').value})">set</button></div>
<div class=row><button onclick="post('solve',{})"><b>Solve</b></button></div>
<pre id=status></pre><pre id=report></pre>
</div>
<script>""" + PICTURE_SCRIPT + r"""
const el=id=>document.getElementById(id);
async function post(action,body){
 const r=await fetch('api/'+action,{method:'POST',body:JSON.stringify(body)});if(r.ok)show(await r.json())}
function aim(pan,tilt){post('aim',{pan,tilt})}
function zoom(level){post('zoom',{level})}
v.onclick=e=>{const r=v.getBoundingClientRect();
 post('mark',{x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height})}
async function addDistance(){const count=()=>JSON.parse(last||'[[],[]]')[1].length,before=count();
 await post('add-distance',{a:el('first').value,b:el('second').value,metres:el('metres').value});
 if(count()>before)el('metres').value=''}
function rows(table,items){
 table.replaceChildren(...items.map(([cells,remove])=>{const tr=document.createElement('tr');
 for(const text of cells){const td=document.createElement('td');td.textContent=text;tr.append(td)}
 const b=document.createElement('button');b.textContent='remove';b.onclick=remove;
 const td=document.createElement('td');td.append(b);tr.append(td);return tr}))}
let last='';
function show(s){
 const lists=JSON.stringify([s.marks,s.distances]);
 if(lists!==last){last=lists;
  rows(el('marks'),s.marks.map(m=>[[m.name,`pan ${m.pan.toFixed(1)} tilt ${m.tilt.toFixed(1)} zoom ${m.zoom}`],
   ()=>post('remove-mark',{name:m.name})]));
  rows(el('distances'),s.distances.map((d,i)=>[[`${d[0]}-${d[1]}`,`${d[2].toFixed(3)} m`],
   ()=>post('remove-distance',{index:i})]))}
 el('height').placeholder=s.height_m??'';el('status').textContent=s.status;el('report').textContent=s.report}
setInterval(async()=>{try{show(await (await fetch('api/state')).json())}catch(e){}},700);
</script>"""


def _check_length(length: float) -> float:
    """Return a length in metres. Raises `ValueError` if it is too large."""
    if length > MAXIMUM_LENGTH_M:
        raise ValueError(f"{length:g} m is more than {MAXIMUM_LENGTH_M:g} m; the unit is the metre. Is the value "
                         "in millimetres?")
    return length


def _check_height(height: float) -> float:
    """Return a camera height in metres. Raises `ValueError` if it is not possible."""
    if not 0 < height < math.inf:                   # Refuses NaN also.
        raise ValueError("the camera height must be more than 0 m")
    return _check_length(height)


def _parse_metres(value: Any) -> float:
    """Return a length in metres from a number, or from the text that the user typed on the page.

    The text is a plain decimal number with a point. The page must not read a part of a text: "1,825" is
    not 1 m. Raises `ValueError`.
    """
    if isinstance(value, int | float) and not isinstance(value, bool):
        return _check_length(float(value))
    text = str(value).strip()
    number = r"-?(\d+(\.\d*)?|\.\d+)"
    if "," in text and re.fullmatch(number, text.replace(",", "."), re.ASCII):
        raise ValueError(f"{text!r} has a comma; use a point: {text.replace(',', '.')}")
    if not re.fullmatch(number, text, re.ASCII):
        raise ValueError(f"{text!r} is not a length in metres; use for example 1.825")
    return _check_length(float(text))


class FloorSession:
    """The marks and the distances of one floor calibration, and the camera that the user aims.

    `act` does the actions of the live page. The class writes each change to `session.json`, thus the
    user can continue the session later.
    """

    def __init__(self, camera: Camera, video: Capture, folder: Path, lens: Lens, *,
                 detector: BoardDetector | None = None, state: str | os.PathLike[str] | None = None,
                 sleep: Callable[[float], None] = time.sleep, log: Callable[[str], None] = _print) -> None:
        self.folder, self.document = folder, _read_session(folder)
        self._camera, self._video, self._lens = camera, video, lens
        self._detector = detector or BoardDetector()
        self._state_folder, self._sleep, self._log = state, sleep, log
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._picture: np.ndarray | None = None
        self._report, self._status = "", "ready"
        self._solved_model: CameraModel | None = None
        self._solved_positions: dict[str, list[float]] = {}
        if lens.get("focus") is not None:
            camera.set_focus(lens["focus"])         # The lens is correct only at this focus level.
        camera.set_zoom(0)
        self._zoom = 0
        self._pose = camera.read_pose()
        self._actions: dict[str, Callable[[dict[str, Any]], None]] = {
            "/api/aim": self._aim,
            "/api/zoom": self._set_zoom,
            "/api/mark": self._mark,
            "/api/board": self._mark_board,
            "/api/remove-mark": self._remove_mark,
            "/api/add-distance": self._add_distance,
            "/api/remove-distance": self._remove_distance,
            "/api/height": self._set_height,
            "/api/solve": self._solve,
        }

    def state(self) -> dict[str, Any]:
        """Return the data that the page shows."""
        return {
            "marks": self.document["marks"],
            "distances": self.document["distances"],
            "height_m": self.document["height_m"],
            "report": self._report,
            "status": f"{self._status}\npan {self._pose.pan_degrees:+.2f}, tilt {self._pose.tilt_degrees:+.2f}, "
                      f"zoom {self._zoom}",
        }

    def act(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """Do one action of the page. If it fails, the status contains the error."""
        with self._lock:
            try:
                if path not in self._actions:
                    raise ValueError(f"there is no action {path}")
                self._actions[path](body)
            except Exception as error:              # Show each problem on the page, and continue.
                self._status = f"error: {str(error) or type(error).__name__}"
            return self.state()

    def show_pictures(self, page: LivePage) -> None:
        """Send the video to the page until the video stops, or until `close`."""
        while not self._closed.is_set():
            try:
                page.show(self.next_preview())
            except Exception as error:
                self._status = f"the video stopped: {error}"
                return

    def close(self) -> None:
        """Stop `show_pictures`."""
        self._closed.set()

    def next_preview(self) -> bytes:
        """Read one picture, draw the marks on a small copy of it, and return the copy as a JPEG."""
        self._picture = self._video.read()
        preview = cv2.resize(self._picture, PREVIEW_SIZE, interpolation=cv2.INTER_AREA)
        cv2.drawMarker(preview, (PREVIEW_SIZE[0] // 2, PREVIEW_SIZE[1] // 2), (90, 90, 90), cv2.MARKER_CROSS, 18, 1)
        for mark in list(self.document["marks"]):
            pixel = self._mark_pixel(mark)
            if pixel is not None:
                centre = tuple(int(value * PREVIEW_SIZE[0] / CAPTURE_SIZE[0]) for value in pixel)
                cv2.drawMarker(preview, centre, (0, 255, 255), cv2.MARKER_TILTED_CROSS, 16, 2)
                cv2.putText(preview, mark["name"], (centre[0] + 8, centre[1] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                            (0, 255, 255), 2)
        return cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()

    def _mark_pixel(self, mark: Mark) -> tuple[float, float] | None:
        """Return where a mark is now: at its click if the view is the same, or where the solution puts it."""
        pose, model = self._pose, self._solved_model
        if (abs(mark["pan"] - pose.pan_degrees) < 0.05 and abs(mark["tilt"] - pose.tilt_degrees) < 0.05
                and mark["zoom"] == self._zoom):
            return mark["u"], mark["v"]
        position = self._solved_positions.get(mark["name"])
        if model is None or position is None:
            return None
        u, v = model.floor_to_pixel([position], pose, CAPTURE_SIZE, self._zoom)[0]
        inside = 0 <= u < CAPTURE_SIZE[0] and 0 <= v < CAPTURE_SIZE[1]      # False for NaN.
        return (float(u), float(v)) if inside else None

    def _save(self) -> None:
        write_json(self.folder / SESSION_FILE, self.document)

    def _wait_until_still(self) -> None:
        try:
            self._pose = self._camera.wait_until_still(3.0, POSE_TOLERANCE_DEGREES)
        except TimeoutError:
            # The reported angles can change a small quantity while the gimbal is still. Refuse only a real move.
            self._pose = self._camera.wait_until_still(3.0, COARSE_POSE_TOLERANCE_DEGREES)

    def _aim(self, body: dict[str, Any]) -> None:
        pan_step, tilt_step = float(body["pan"]), float(body["tilt"])
        if not all(abs(step) <= MAXIMUM_AIM_STEP_DEGREES for step in (pan_step, tilt_step)):     # Refuses NaN also.
            raise ValueError(f"an aim step must be {MAXIMUM_AIM_STEP_DEGREES:.0f} degrees or less")
        pan = max(PAN_LIMITS_DEGREES[0], min(PAN_LIMITS_DEGREES[1], self._pose.pan_degrees + pan_step))
        tilt = max(TILT_LIMITS_DEGREES[0], min(TILT_LIMITS_DEGREES[1], self._pose.tilt_degrees + tilt_step))
        self._camera.move_to(pan, tilt)
        self._sleep(max(0.4, 0.06 * max(abs(pan_step), abs(tilt_step))))    # Let the move start.
        self._wait_until_still()
        self._status = "ready"

    def _set_zoom(self, body: dict[str, Any]) -> None:
        level = int(body["level"])
        self._camera.set_zoom(level)
        self._zoom = level
        self._sleep(ZOOM_SETTLE_SECONDS)
        self._status = f"zoom level {level}"

    def _mark(self, body: dict[str, Any]) -> None:
        x, y = float(body["x"]), float(body["y"])
        if not (0 <= x <= 1 and 0 <= y <= 1):
            raise ValueError("the click is not in the picture")
        self._wait_until_still()
        self._add_mark(x * CAPTURE_SIZE[0] - 0.5, y * CAPTURE_SIZE[1] - 0.5)

    def _mark_board(self, body: dict[str, Any]) -> None:
        self._wait_until_still()
        if self._picture is None:
            raise ValueError("there is no picture from the camera")
        found = self._detector.detect_chessboard(cv2.cvtColor(self._picture, cv2.COLOR_BGR2GRAY))
        if not found:
            raise ValueError("there is no board in the picture; aim at the board and zoom in")
        spec = self._detector.spec
        grid = np.array([[i % spec.corners_across, i // spec.corners_across] for i in found], float)
        # Perspective moves the mean of the corners away from the centre. A homography gives the true centre.
        matrix, _ = cv2.findHomography(grid, np.array(list(found.values())))
        centre = np.array([[[(spec.corners_across - 1) / 2, (spec.corners_down - 1) / 2]]])
        self._add_mark(*cv2.perspectiveTransform(centre, matrix)[0, 0])

    def _add_mark(self, u: float, v: float) -> None:
        used = {mark["name"] for mark in self.document["marks"]}
        name = next((letter for letter in string.ascii_uppercase if letter not in used), None)
        if name is None:
            raise ValueError("there are too many marks")
        self.document["marks"].append({"name": name, "u": float(u), "v": float(v), "pan": self._pose.pan_degrees,
                                       "tilt": self._pose.tilt_degrees, "zoom": self._zoom,
                                       "size": list(CAPTURE_SIZE)})
        self._solved_positions.pop(name, None)
        self._save()
        self._status = f"mark {name} is at pixel {u:.0f}, {v:.0f}"

    def _remove_mark(self, body: dict[str, Any]) -> None:
        """Remove a mark and its distances. The next mark can get the same name."""
        name = body["name"]
        self.document["marks"] = [mark for mark in self.document["marks"] if mark["name"] != name]
        self.document["distances"] = [d for d in self.document["distances"] if name not in d[:2]]
        self._save()
        self._status = f"mark {name} is removed"

    def _add_distance(self, body: dict[str, Any]) -> None:
        first, second = (str(body[key]).strip().upper() for key in ("a", "b"))
        for name in (first, second):
            if name not in {mark["name"] for mark in self.document["marks"]}:
                raise ValueError(f"there is no mark {name!r}")
        length = _parse_metres(body["metres"])
        if first == second or not 0 < length < math.inf:
            raise ValueError("a distance needs two different marks and a length in metres")
        self.document["distances"].append([first, second, length])
        self._save()
        self._status = f"distance {first}-{second} is {length:.3f} m"

    def _remove_distance(self, body: dict[str, Any]) -> None:
        index = int(body["index"])
        if not 0 <= index < len(self.document["distances"]):
            raise ValueError("there is no such distance")
        del self.document["distances"][index]
        self._save()
        self._status = "the distance is removed"

    def _set_height(self, body: dict[str, Any]) -> None:
        value = body["metres"]
        height = None
        if value is not None and str(value).strip():
            try:
                height = _check_height(_parse_metres(value))
            except ValueError as error:
                raise ValueError(f"{error}; to remove the height, set an empty field") from error
        self.document["height_m"] = height
        self._save()
        self._status = "the camera height is removed" if height is None else f"the camera height is {height:.3f} m"

    def _solve(self, body: dict[str, Any]) -> None:
        offset = load_offset(self._state_folder, self._lens)
        floor = _solve(self.folder, self.document, self._lens, offset)
        self._report = describe_floor(floor)
        if floor["passed"]:
            self._report += f"\ninstalled: {install_floor(floor, self._state_folder)}"
        else:
            self._report += "\nnot installed"
        self._solved_positions = floor["marks_floor_m"]
        self._solved_model = CameraModel(self._lens, Mount.from_dict(floor["mount"]),
                                         correction=None if offset is None else offset.correction)
        self._status = "the solution is ready"
        self._log(self._report)


def mark_floor(camera: Camera, *, lens: str | os.PathLike[str] | None = None,
               state: str | os.PathLike[str] | None = None, resume: str | os.PathLike[str] | None = None,
               height_m: float | None = None, inverted: bool = False, picture_rotated: bool | None = None,
               pan_sign: float = 1.0, tilt_sign: float = 1.0, board: BoardSpec | None = None, port: int = 8770,
               open_browser: bool = True, seconds: float | None = None, video: Capture | None = None,
               log: Callable[[str], None] = _print) -> Path:
    """Open the live page to mark the floor. Returns the folder of the session.

    The function continues until Ctrl-C, or until `seconds` are over. `lens` is a lens file, and its default
    is the installed lens. `resume` is the folder of an earlier session. The function then uses the lens, the
    marks and the settings of that session. Thus you cannot give `resume` together with `lens`, `height_m`,
    `inverted`, `picture_rotated`, `pan_sign` or `tilt_sign`. For these arguments, see `solve_floor`.

    The function sets all AI features to off, because an AI feature can move the camera. The camera stores
    this setting.

    `video` replaces the video from the camera. It must supply 3840x2160 pictures, and the caller must
    close it. If the solution on the page passes, the page also installs it.
    """
    if height_m is not None:
        _check_height(height_m)
    detector = BoardDetector(board)
    if resume is not None:
        if (lens, height_m, inverted, picture_rotated, pan_sign, tilt_sign) != (None, None, False, None, 1.0, 1.0):
            raise ValueError("an earlier session keeps its lens, height and settings; you cannot change them")
        folder = Path(resume).expanduser().resolve()
        _read_session(folder)
        lens_values = load_lens(folder / LENS_FILE)
    else:
        folder, lens_values = None, load_lens(lens or lens_path(state))
    disable_ai(camera, log)
    own_video = video is None
    video = open_capture(camera, *CAPTURE_SIZE) if video is None else video
    session = page = None
    try:
        if folder is None:
            folder = make_session_folder("floor", state)
            write_json(folder / LENS_FILE, lens_values)
            write_json(folder / SESSION_FILE, {
                "marks": [], "distances": [], "height_m": height_m,
                "settings": {"inverted": inverted, "picture_rotated": picture_rotated, "pan_sign": pan_sign,
                             "tilt_sign": tilt_sign}})
        session = FloorSession(camera, video, folder, lens_values, detector=detector, state=state, log=log)
        page = LivePage(_PAGE, port, session.state, session.act)
        log(f"live page: {page.url}")
        threading.Thread(target=session.show_pictures, args=(page,), daemon=True).start()
        if open_browser:
            open_in_browser(page.url)
        end = None if seconds is None else time.monotonic() + seconds
        while end is None or time.monotonic() < end:
            time.sleep(0.1)
    except KeyboardInterrupt:
        log("stopped")
    finally:
        if session is not None:
            session.close()
        if page is not None:
            page.close()
        if own_video:
            video.close()
    log(f"the session is in {folder}")
    return folder
