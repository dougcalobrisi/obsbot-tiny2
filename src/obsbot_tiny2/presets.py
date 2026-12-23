"""Pan, tilt and zoom with named presets. The last target stays stored across restarts.

    from obsbot_tiny2 import Camera
    from obsbot_tiny2.discovery import list_cameras
    from obsbot_tiny2.presets import PtzController, camera_preset_store

    with Camera.open() as camera:
        store = camera_preset_store(camera.info, list_cameras)
        controller = PtzController(camera, store)
        controller.aim(pan=20.0, zoom=40)
        controller.save_preset("desk")

- A call returns before the move ends. The snapshot shows `moving` while pan or tilt is more than
  `ARRIVED_TOLERANCE_DEGREES` from the target.
- `aim` can wait for about 5 s before a move, until the gimbal is still.
- The controller refuses a value that is out of range. It does not clamp the value.
- The presets and the last target are in one JSON file. Each write replaces the file atomically.
- With two or more cameras, each camera has its own file. See `camera_preset_path`.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import math
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from obsbot_tiny2.camera import PAN_LIMITS_DEGREES, TILT_LIMITS_DEGREES, ZOOM_LIMITS, Camera, Pose
from obsbot_tiny2.errors import ObsbotError
from obsbot_tiny2.state import state_folder as resolve_state_folder
from obsbot_tiny2.transports.base import SUPPORTED_MODELS, CameraInfo

logger = logging.getLogger(__name__)

ARRIVED_TOLERANCE_DEGREES = 0.5
"""The gimbal can stop some tenths of a degree before the target."""
MINIMUM_SECONDS_BETWEEN_MOVES = 0.1
"""The camera can lose commands that have no pause between them."""
MAX_PRESETS = 50
PRESET_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}")
PRESET_FILE_FORMAT = 1
PRESET_FILE_NAME = "presets.json"
# The reported pose stays at the old value until the gimbal starts. A move of 5 degrees takes about 1.5 s.
_RECENT_MOVE_SECONDS = 3.0
_MOVE_START_SECONDS = 0.5
# A request waits this time for a gimbal that moves before the request.
_STILL_TIMEOUT_SECONDS = 5.0
# Before a save, the zoom must give the same level two times, with this time between the readings.
_ZOOM_POLL_SECONDS = 0.3
_ZOOM_TIMEOUT_SECONDS = 4.0


def default_preset_path(state_folder: str | os.PathLike[str] | None = None) -> Path:
    """Get the path of the preset file in the state folder. See `obsbot_tiny2.state`."""
    return resolve_state_folder(state_folder) / PRESET_FILE_NAME


def camera_preset_path(camera: CameraInfo, cameras: Sequence[CameraInfo],
                       state_folder: str | os.PathLike[str] | None = None) -> Path:
    """Get the preset file of one camera. `cameras` are the connected cameras. This writes nothing.

    Each camera can have its own file, `presets-serial-<serial number>.json` or, without a serial
    number, `presets-port-<port>.json`. If two connected cameras have the same serial number, the name
    has the serial number and the port. The rule is:

    1. If the camera has its own file, the result is that file.
    2. If two or more supported cameras are connected, the result is the own file, also if it does
       not exist yet.
    3. Otherwise the result is `default_preset_path`.
    """
    default_path = default_preset_path(state_folder)

    def own_file(key: str) -> Path:
        # A serial number comes from the device, so it can contain a character that a file name cannot.
        return default_path.with_name(f"presets-{re.sub(r'[^A-Za-z0-9._-]', '_', key)}.json")

    port = camera.port or camera.device
    if camera.serial_number:
        own_path = own_file(f"serial-{camera.serial_number}-port-{port}")
        twins = sum(found.serial_number == camera.serial_number for found in cameras) > 1
        if not (twins or own_path.exists()):
            own_path = own_file(f"serial-{camera.serial_number}")
    else:
        own_path = own_file(f"port-{port}")
    if own_path.exists() or sum(found.model in SUPPORTED_MODELS for found in cameras) >= 2:
        return own_path
    return default_path


def camera_preset_store(camera: CameraInfo, list_cameras: Callable[[], Sequence[CameraInfo]],
                        state_folder: str | os.PathLike[str] | None = None) -> PresetStore:
    """Make the preset store of one camera.

    The store gets the file from `camera_preset_path` again for each operation. Thus a second camera
    that you connect later does not hide presets. While the file of the camera does not exist, the
    store reads the presets from the default file. The first change makes the file of the camera.
    """
    default_path = default_preset_path(state_folder)

    def select_path() -> Path:
        try:
            cameras = list_cameras()
        except ObsbotError as error:
            logger.warning("cannot list the cameras, so the preset rule uses one camera: %s", error)
            cameras = []
        return camera_preset_path(camera, cameras, state_folder)

    return PresetStore(default_path, fallback=default_path, select_path=select_path)


class PtzInvalidArgumentError(ObsbotError, ValueError):
    """The caller must change the request: a value is out of range, a name is bad, or no value is given."""


class PtzPresetNotFoundError(ObsbotError, KeyError):
    """No preset has the given name."""

    def __str__(self) -> str:
        # KeyError puts quotation marks around the message.
        return str(self.args[0])


class PtzUnavailableError(ObsbotError):
    """The camera did not do the move or did not answer, or a read or write of the preset file failed."""


@dataclass(frozen=True)
class PtzPose:
    """Pan and tilt in degrees, and the zoom level."""

    pan: float
    tilt: float
    zoom: int

    def to_json(self) -> dict[str, float]:
        return {"pan": self.pan, "tilt": self.tilt, "zoom": self.zoom}

    @staticmethod
    def from_json(value: dict[str, float]) -> PtzPose:
        return PtzPose(float(value["pan"]), float(value["tilt"]), int(value["zoom"]))


@dataclass(frozen=True)
class PtzPreset:
    """A pose with a name. `saved_at_seconds` is a Unix time."""

    name: str
    pose: PtzPose
    saved_at_seconds: float


@dataclass
class _StoredState:
    presets: dict[str, PtzPreset] = field(default_factory=dict)
    last_target: PtzPose | None = None


def _sorted_presets(presets: dict[str, PtzPreset]) -> list[PtzPreset]:
    return sorted(presets.values(), key=lambda preset: (preset.name.casefold(), preset.name))


class PresetStore:
    """The presets and the last target, in one JSON file. Without a path, they are only in memory.

    The store reads the file for each operation, so that it sees the changes of other programs.
    A change holds a lock on `<file>.lock`, so that two programs do not lose a change.

    If the content of the file is not valid, the store moves it to `<file>.unusable` and starts
    empty. If the operating system cannot read or write the file, the methods raise
    `PtzUnavailableError` and the file stays.

    While the file does not exist, the store reads the presets of `fallback`, but not its last target.
    The first change then makes the file with these presets. A read never changes `fallback`.
    `select_path` gives the path again at the start of each operation.
    """

    def __init__(self, path: str | os.PathLike[str] | None, *, fallback: str | os.PathLike[str] | None = None,
                 select_path: Callable[[], Path] | None = None) -> None:
        self._path = None if path is None else Path(path)
        self._fallback = None if fallback is None else Path(fallback)
        self._select_path = select_path
        self._memory = _StoredState()
        self._lock = threading.RLock()
        self._lock_depth = 0

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Keep other threads and other programs from a change. A thread can enter more than one time."""
        with self._lock:
            self._select()
            descriptor = None
            if self._path is not None and self._lock_depth == 0:
                try:
                    self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    descriptor = os.open(self._path.with_name(self._path.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
                    fcntl.flock(descriptor, fcntl.LOCK_EX)
                except OSError as error:
                    if descriptor is not None:
                        os.close(descriptor)
                    raise PtzUnavailableError(f"cannot write the preset file {self._path}: {error}") from error
            self._lock_depth += 1
            try:
                yield
            finally:
                self._lock_depth -= 1
                if descriptor is not None:
                    os.close(descriptor)

    def _select(self) -> None:
        """Get the path for a new operation. The caller holds `self._lock`."""
        # During a change, the path must stay the same.
        if self._select_path is not None and self._lock_depth == 0:
            self._path = self._select_path()

    @property
    def owns_file(self) -> bool:
        """True if `select_path` gives a file that is not `fallback`, and the file exists."""
        with self._lock:
            self._select()
            return self._select_path is not None and self._path != self._fallback and self._path.exists()

    def _current(self) -> _StoredState:
        with self._lock:
            self._select()
            return self._load()

    def _load(self) -> _StoredState:
        if self._path is None:
            return self._memory
        if self._fallback not in (None, self._path) and not os.path.lexists(self._path):
            try:
                return _StoredState(self._read(self._fallback).presets)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
                logger.warning("the preset file %s is not valid (%s)", self._fallback, error)
                return _StoredState()
        try:
            return self._read(self._path)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            # Read again with the lock: another program can replace the file at this moment.
            with self._locked():
                try:
                    return self._read(self._path)
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
                    self._move_aside(self._path, error)
                    return _StoredState()

    @staticmethod
    def _read(path: Path) -> _StoredState:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return _StoredState()
        except OSError as error:
            raise PtzUnavailableError(f"cannot read the preset file {path}: {error}") from error
        document = json.loads(text)
        if document.get("format") != PRESET_FILE_FORMAT:
            raise ValueError(f"the format is {document.get('format')!r}, not {PRESET_FILE_FORMAT}")
        presets = {}
        for entry in document.get("presets", []):
            preset = PtzPreset(str(entry["name"]), PtzPose.from_json(entry["pose"]), float(entry["saved_at_seconds"]))
            presets[preset.name] = preset
        last_target = document.get("last_target")
        return _StoredState(presets, PtzPose.from_json(last_target) if last_target else None)

    @staticmethod
    def _move_aside(path: Path, error: Exception) -> None:
        unusable_path = path.with_name(path.name + ".unusable")
        logger.warning("the preset file %s is not valid (%s); the store moves it to %s and starts empty",
                       path, error, unusable_path)
        try:
            os.replace(path, unusable_path)
        except OSError as move_error:
            raise PtzUnavailableError(f"cannot move the preset file {path}: {move_error}") from move_error

    @property
    def presets(self) -> list[PtzPreset]:
        """All presets, sorted by name."""
        return _sorted_presets(self._current().presets)

    @property
    def last_target(self) -> PtzPose | None:
        return self._current().last_target

    def find(self, name: str) -> PtzPreset | None:
        return self._current().presets.get(name)

    def save_preset(self, preset: PtzPreset) -> None:
        """Add a preset, or replace the preset with the same name."""
        with self._locked():
            state = self._current()
            self._write(_StoredState({**state.presets, preset.name: preset}, state.last_target))

    def delete_preset(self, name: str) -> None:
        """Delete a preset. Raises `PtzPresetNotFoundError`."""
        with self._locked():
            state = self._current()
            if name not in state.presets:
                raise PtzPresetNotFoundError(f"there is no preset {name!r}")
            presets = {key: value for key, value in state.presets.items() if key != name}
            self._write(_StoredState(presets, state.last_target))

    def set_last_target(self, target: PtzPose) -> None:
        with self._locked():
            self._write(_StoredState(self._current().presets, target))

    def _write(self, new_state: _StoredState) -> None:
        """Replace the file. A write that fails changes nothing."""
        if self._path is None:
            self._memory = new_state
            return
        document = {
            "format": PRESET_FILE_FORMAT,
            "presets": [{"name": preset.name, "pose": preset.pose.to_json(),
                         "saved_at_seconds": preset.saved_at_seconds}
                        for preset in _sorted_presets(new_state.presets)],
            "last_target": new_state.last_target.to_json() if new_state.last_target else None,
        }
        temporary_path = None
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent,
                                             prefix=self._path.name, suffix=".tmp", delete=False) as temporary_file:
                temporary_path = Path(temporary_file.name)
                json.dump(document, temporary_file, indent=2)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, self._path)
            directory_descriptor = os.open(self._path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_descriptor)
            finally:
                os.close(directory_descriptor)
        except OSError as error:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise PtzUnavailableError(f"cannot write the preset file {self._path}: {error}") from error


@dataclass(frozen=True)
class PtzRanges:
    """The minimum and the maximum of each value."""

    pan: tuple[float, float] = PAN_LIMITS_DEGREES
    tilt: tuple[float, float] = TILT_LIMITS_DEGREES
    zoom: tuple[int, int] = ZOOM_LIMITS


@dataclass(frozen=True)
class PtzSnapshot:
    """The state of the controller and the camera.

    If `pose_note` is not empty, the camera did not report a part of its pose. The note tells why,
    and `pose` shows the target for that part.

    `moving` is true while pan or tilt is not at the target. Before the first move of a controller,
    the target is the stored last target. Thus, `moving` can be true for a camera that is still.
    Without a stored target, the target is the pose that the camera reports.
    """

    pose: PtzPose
    target: PtzPose
    moving: bool
    ranges: PtzRanges
    presets: list[PtzPreset]
    pose_note: str = ""


def _check_in_range(value: float, limits: tuple[float, float], name: str) -> None:
    if not limits[0] <= value <= limits[1]:
        raise PtzInvalidArgumentError(f"{name} {value:g} is not in the range {limits[0]:g} to {limits[1]:g}")


def _is_near(pose: Pose, target: PtzPose) -> bool:
    return (abs(pose.pan_degrees - target.pan) <= ARRIVED_TOLERANCE_DEGREES
            and abs(pose.tilt_degrees - target.tilt) <= ARRIVED_TOLERANCE_DEGREES)


def _limit(value: float, limits: tuple[float, float]) -> float:
    """Keep a pose that the camera reports in the range. Do not use this for a value from a caller."""
    return min(max(value, limits[0]), limits[1])


class PtzController:
    """Controls pan, tilt, zoom and presets of one camera. All methods are thread-safe.

    The zoom comes from `Camera.get_zoom`. During a zoom move of 1 to 2 s, a camera can report a
    level between the start and the end. For 3 s after its own zoom command, the controller thus uses
    the target of that command as the zoom. A zoom command from a different program in that time is
    not seen.

    For 3 s after its own pan or tilt move, the controller starts the next move from the target.
    It does not read the pose, because the gimbal can be late to start.
    """

    def __init__(self, camera: Camera, store: PresetStore, *,
                 start_preset_name: str | None = None,
                 wall_clock: Callable[[], float] = time.time,
                 monotonic_clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._camera = camera
        self._store = store
        self._start_preset_name = start_preset_name
        self._wall_clock = wall_clock
        self._monotonic_clock = monotonic_clock
        self._sleep = sleep
        self._lock = threading.RLock()
        self._last_move_monotonic: float | None = None
        self._move_count = 0
        self._last_pan_tilt_monotonic: float | None = None
        self._last_zoom_monotonic: float | None = None
        # None until there is a stored target or a move.
        self._target: PtzPose | None = None
        try:
            self._target = store.last_target
            if start_preset_name is not None and store.find(start_preset_name) is None:
                logger.warning("the start preset %r does not exist; the controller uses the last target",
                               start_preset_name)
        except PtzUnavailableError as error:
            logger.warning("%s", error)

    @property
    def ranges(self) -> PtzRanges:
        return PtzRanges()

    @property
    def presets(self) -> list[PtzPreset]:
        """All presets, sorted by name. Raises `PtzUnavailableError` if the file cannot be read.

        `snapshot` hides that error, because it also shows the pose.
        """
        return self._store.presets

    def aim_at_start_pose(self) -> None:
        """Move to the start preset. If there is none, move to the last target.

        A failure goes to the log and raises no error.
        """
        try:
            preset = self._store.find(self._start_preset_name) if self._start_preset_name else None
            pose = preset.pose if preset else self._store.last_target
            if pose is None:
                logger.info("there is no start preset and no last target; the camera does not move")
                return
            reason = f"the start preset {preset.name!r}" if preset else "the last target"
            with self._lock:
                self._move_locked(pose, moves_pan_tilt=True, moves_zoom=True, source=f"start, {reason}")
        except (PtzUnavailableError, PtzInvalidArgumentError) as error:
            logger.warning("cannot move to the start pose: %s", error)

    def snapshot(self) -> PtzSnapshot:
        with self._lock:
            target = self._target
        return self._snapshot_with_target(target)

    def _snapshot_with_target(self, target: PtzPose | None) -> PtzSnapshot:
        """Read the state. A move gives its own target, because a different thread can replace the newest one."""
        with self._lock:
            try:
                presets = self._store.presets
            except PtzUnavailableError as error:
                logger.warning("%s", error)
                presets = []
        shown = target or PtzPose(0.0, 0.0, ZOOM_LIMITS[0])
        pan, tilt, zoom = shown.pan, shown.tilt, shown.zoom
        notes = []
        moving = False
        try:
            pose = self._camera.read_pose()
            pan, tilt = pose.pan_degrees, pose.tilt_degrees
            moving = target is not None and not _is_near(pose, target)
        except (RuntimeError, OSError) as error:
            notes.append(f"the camera did not report pan and tilt ({error}), so they show the target")
        try:
            zoom = self._camera.get_zoom()
        except (RuntimeError, OSError) as error:
            notes.append(f"the camera did not report zoom ({error}), so it shows the target")
        reported = PtzPose(pan, tilt, zoom)
        return PtzSnapshot(pose=reported, target=target or reported, moving=moving, ranges=self.ranges,
                           presets=presets, pose_note="; ".join(notes))

    def aim(self, pan: float | None = None, tilt: float | None = None, zoom: float | None = None, *,
            relative: bool = False, source: str = "a request") -> PtzSnapshot:
        """Move the camera. None keeps a value. If `relative` is true, the values are offsets.

        `source` is a text for the log. `target` in the result is the target of this move, also if a
        different thread already started a new move. Raises `PtzInvalidArgumentError` or
        `PtzUnavailableError`.
        """
        values = (pan, tilt, zoom)
        if all(value is None for value in values):
            raise PtzInvalidArgumentError("give a pan, a tilt or a zoom level")
        if not all(value is None or math.isfinite(value) for value in values):
            raise PtzInvalidArgumentError("each value must be a finite number")
        moves_pan_tilt = pan is not None or tilt is not None
        if not relative:
            # Refuse a bad value before a possible wait.
            ranges = self.ranges
            for name, value, digits, limits in (("pan", pan, 1, ranges.pan), ("tilt", tilt, 1, ranges.tilt),
                                                ("zoom", zoom, 0, ranges.zoom)):
                if value is not None:
                    _check_in_range(round(value, digits), limits, name)
        move_count = self._move_count
        # The wait for a still gimbal occurs before the lock, so that `snapshot` can run.
        still_pose = None
        if moves_pan_tilt and (relative or pan is None or tilt is None) and not self._moved_recently():
            still_pose = self._read_still_pose()
        with self._lock:
            if self._move_count != move_count:
                still_pose = None  # Another thread started a move. Its target is the correct base.
            base, pan_tilt_known = self._base_pose(still_pose, needs_zoom=relative and zoom is not None)

            def resolve(value: float | None, current: float) -> float:
                if value is None:
                    return current
                return current + value if relative else value

            # The sum with 0.0 changes -0.0 into 0.0.
            target = PtzPose(round(resolve(pan, base.pan), 1) + 0.0,
                             round(resolve(tilt, base.tilt), 1) + 0.0,
                             round(resolve(zoom, base.zoom)))
            self._move_locked(target, moves_pan_tilt=moves_pan_tilt, moves_zoom=zoom is not None, source=source,
                              pan_tilt_known=pan_tilt_known)
            own_target = self._target
        return self._snapshot_with_target(own_target)

    def _moved_recently(self) -> bool:
        last = self._last_pan_tilt_monotonic
        return last is not None and self._monotonic_clock() - last < _RECENT_MOVE_SECONDS

    def _zoomed_recently(self) -> bool:
        last = self._last_zoom_monotonic
        return last is not None and self._monotonic_clock() - last < _RECENT_MOVE_SECONDS

    def _read_still_pose(self) -> Pose:
        """Read the pose for an axis that the caller did not give, or for an offset.

        If the gimbal is not at the target, a move can be in progress. Then wait until it is still.
        `Camera.wait_until_still` must compare readings across 0.5 s or more. A new controller first
        waits 0.5 s, so that a move from a different program can start.
        """
        try:
            pose = self._camera.read_pose()
            target = self._target
            if target is None or not _is_near(pose, target):
                if self._last_pan_tilt_monotonic is None:
                    self._sleep(_MOVE_START_SECONDS)
                pose = self._camera.wait_until_still(_STILL_TIMEOUT_SECONDS)
        except (RuntimeError, OSError) as error:  # `TimeoutError` is an `OSError`.
            raise PtzUnavailableError(f"cannot get the pose of the camera, so it does not move: {error}") from error
        return pose

    def _base_pose(self, still_pose: Pose | None, *, needs_zoom: bool) -> tuple[PtzPose, bool]:
        """Get the pose that a new move starts from, and tell if its pan and tilt are known.

        The base is the target while the camera is near it. Thus, repeated small offsets give whole
        steps. If the camera is at a different pose, the base is that pose.
        """
        target = self._target
        base = target or PtzPose(0.0, 0.0, ZOOM_LIMITS[0])
        known = target is not None
        # During a zoom move, a camera can report a level between the old zoom and the new one. Then the
        # target of that move is the correct zoom.
        if target is None or not self._zoomed_recently():
            try:
                base = PtzPose(base.pan, base.tilt, self._camera.get_zoom())
            except (RuntimeError, OSError) as error:
                if needs_zoom:
                    raise PtzUnavailableError(f"cannot read the zoom, so the camera does not move: {error}") from error
                logger.warning("cannot read the zoom (%s); the move uses the target", error)
        if still_pose is None and target is None:
            # A zoom move has no target for pan and tilt. Record the reported pose.
            try:
                still_pose = self._camera.read_pose()
            except (RuntimeError, OSError) as error:
                logger.warning("cannot read the pose (%s); the controller records no target", error)
        if still_pose is not None:
            known = True
            if target is None or not _is_near(still_pose, target):
                base = PtzPose(_limit(still_pose.pan_degrees, PAN_LIMITS_DEGREES),
                               _limit(still_pose.tilt_degrees, TILT_LIMITS_DEGREES), base.zoom)
        return base, known

    def save_preset(self, name: str, *, source: str = "a request") -> PtzSnapshot:
        """Save the pose that the camera reports as the preset `name`.

        The method first waits until the gimbal and the zoom are still. Raises
        `PtzUnavailableError` if they are not still in time.
        """
        if not PRESET_NAME_PATTERN.fullmatch(name or ""):
            raise PtzInvalidArgumentError(
                f"the preset name {name!r} is not valid: use 1 to 40 ASCII letters, digits, spaces, '-', '_' or '.', "
                "and start with a letter or a digit")
        # The wait occurs before the lock, so that other threads can use the controller.
        self._wait_for_still_camera()
        snapshot = self.snapshot()
        if snapshot.pose_note:
            raise PtzUnavailableError(f"the preset is not saved because {snapshot.pose_note}")
        pose = PtzPose(round(_limit(snapshot.pose.pan, PAN_LIMITS_DEGREES), 1) + 0.0,
                       round(_limit(snapshot.pose.tilt, TILT_LIMITS_DEGREES), 1) + 0.0,
                       snapshot.pose.zoom)
        with self._lock, self._store._locked():
            if self._store.find(name) is None and len(self._store.presets) >= MAX_PRESETS:
                raise PtzInvalidArgumentError(f"there are already {MAX_PRESETS} presets; delete one first")
            self._store.save_preset(PtzPreset(name, pose, self._wall_clock()))
        logger.info("saved preset %r at pan %.1f tilt %.1f zoom %d (%s)", name, pose.pan, pose.tilt, pose.zoom, source)
        return self.snapshot()

    def _wait_for_still_camera(self) -> None:
        """Wait until the gimbal and the zoom are still, so that a preset gets their final values."""
        try:
            self._camera.wait_until_still(_STILL_TIMEOUT_SECONDS)
            deadline = self._monotonic_clock() + _ZOOM_TIMEOUT_SECONDS
            zoom = self._camera.get_zoom()
            while True:
                self._sleep(_ZOOM_POLL_SECONDS)
                previous, zoom = zoom, self._camera.get_zoom()
                if zoom == previous:
                    return
                if self._monotonic_clock() >= deadline:
                    raise TimeoutError(f"the zoom did not stop in {_ZOOM_TIMEOUT_SECONDS:g} s")
        except (RuntimeError, OSError) as error:  # `TimeoutError` is an `OSError`.
            raise PtzUnavailableError(f"the preset is not saved because the camera is not ready: {error}") from error

    def recall_preset(self, name: str, *, source: str = "a request") -> PtzSnapshot:
        """Move to the preset `name`. `target` in the result is the target of this move, as for `aim`."""
        with self._lock:
            preset = self._store.find(name)
            if preset is None:
                raise PtzPresetNotFoundError(f"there is no preset {name!r}")
            self._move_locked(preset.pose, moves_pan_tilt=True, moves_zoom=True, source=f"{source}, preset {name!r}")
            own_target = self._target
        return self._snapshot_with_target(own_target)

    def delete_preset(self, name: str, *, source: str = "a request") -> PtzSnapshot:
        """Delete the preset `name`."""
        with self._lock:
            self._store.delete_preset(name)
        logger.info("deleted preset %r (%s)", name, source)
        return self.snapshot()

    def forget_shared_target(self) -> None:
        """Forget the stored last target if it can be from a different camera.

        Call this after a change of the camera. The store keeps its own last target if the camera has
        its own preset file.
        """
        if not self._store.owns_file:
            with self._lock:
                self._target = None

    def check_target(self, target: PtzPose, *, moves_pan_tilt: bool) -> None:
        """Refuse a move. This method does nothing, and a subclass can replace it.

        The controller calls it before each move, with the exact target that it then sends to the
        camera. `moves_pan_tilt` is false for a move of the zoom only. To refuse the move, raise
        `PtzInvalidArgumentError`. The controller is locked during the call, so do not wait here.
        """

    def _move_locked(self, target: PtzPose, *, moves_pan_tilt: bool, moves_zoom: bool, source: str,
                     pan_tilt_known: bool = True) -> None:
        self.check_target(target, moves_pan_tilt=moves_pan_tilt)
        ranges = self.ranges
        _check_in_range(target.pan, ranges.pan, "pan")
        _check_in_range(target.tilt, ranges.tilt, "tilt")
        _check_in_range(target.zoom, ranges.zoom, "zoom")
        if self._last_move_monotonic is not None:
            wait_seconds = MINIMUM_SECONDS_BETWEEN_MOVES - (self._monotonic_clock() - self._last_move_monotonic)
            if wait_seconds > 0:
                self._sleep(wait_seconds)
        reached = None
        try:
            if moves_pan_tilt:
                # Read the zoom before the move, to record it if the zoom step fails.
                old_zoom = self._zoom_before_move() if moves_zoom else target.zoom
                self._camera.move_to(target.pan, target.tilt)
                self._move_count += 1
                self._last_pan_tilt_monotonic = self._monotonic_clock()
                reached = PtzPose(target.pan, target.tilt, old_zoom)
            if moves_zoom:
                self._camera.set_zoom(target.zoom)
                self._last_zoom_monotonic = self._monotonic_clock()
                if moves_pan_tilt or pan_tilt_known:
                    reached = target
            logger.info("moved to pan %.1f tilt %.1f zoom %d (%s)", target.pan, target.tilt, target.zoom, source)
        except (RuntimeError, OSError) as error:
            raise PtzUnavailableError(f"the camera did not do the move: {error}") from error
        finally:
            self._last_move_monotonic = self._monotonic_clock()
            # Record each part that the camera did, also if a subsequent part failed.
            if reached is not None:
                self._record_target(reached)

    def _zoom_before_move(self) -> int:
        """The zoom to record if the zoom step of a move fails."""
        if self._target is not None and self._zoomed_recently():
            return self._target.zoom    # The camera can report a level between two zoom levels.
        return self._current_zoom()

    def _current_zoom(self) -> int:
        try:
            return self._camera.get_zoom()
        except (RuntimeError, OSError) as error:
            logger.warning("cannot read the zoom (%s); the controller records the old zoom", error)
            return self._target.zoom if self._target else ZOOM_LIMITS[0]

    def _record_target(self, target: PtzPose) -> None:
        self._target = target
        try:
            self._store.set_last_target(target)
        except PtzUnavailableError as error:
            # The camera moved. Only the stored target for the next start is lost.
            logger.warning("%s", error)
