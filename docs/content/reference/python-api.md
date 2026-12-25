---
title: "Python API"
weight: 20
description: "The public classes and functions of the obsbot-tiny2 library."
---

This page lists the public Python interface. The library needs Python 3.11 or later.
The core has no dependencies. [Capture](#capture) and parts of [calibration](#calibration) need the
`vision` extra: `pip install "obsbot-tiny2[vision]"`.

## Top-level names

`obsbot_tiny2` exports these names:

`Camera`, `CameraInfo`, `CameraNotFoundError`, `Control`, `Exposure`, `Focus`,
`MissingDependencyError`, `ObsbotError`, `Pose`, `Transport`, `TransportError`,
`UnsupportedModelError`, `__version__`.

## `Camera`

`Camera` controls one camera through a [`Transport`](#transport). All methods are thread-safe.
A method raises `TransportError` if the camera does not answer or refuses a request. It raises
`ValueError` if an argument is out of range. The class does not clamp values.

```python
from obsbot_tiny2 import Camera

with Camera.open() as camera:
    camera.move_to(pan=10.0, tilt=-5.0)
    print(camera.wait_until_still())
    camera.set_zoom(40)
```

### Open and close

| Signature | Meaning |
|---|---|
| `Camera(transport: Transport, *, sleep: Callable[[float], None] = time.sleep)` | Use a transport that you supply. |
| `Camera.open(device: str \| None = None) -> Camera` | Open a connected camera. |
| `camera.info -> CameraInfo` | The model and the address. It stays readable after `close`. |
| `camera.close() -> None` | Release the camera. A second call does nothing. |

`device` is the `CameraInfo.device` value or the `CameraInfo.port` value. With `None`, exactly one supported camera must be
connected. `open` raises `CameraNotFoundError`, `UnsupportedModelError` or `TransportError`.
A `with` block closes the camera. A method call on a closed camera raises `TransportError`.

### Pose

| Signature | Meaning |
|---|---|
| `move_to(pan: float \| None = None, tilt: float \| None = None) -> None` | Start a move, in degrees. `None` keeps an axis. |
| `read_pose() -> Pose` | Read the pose from the camera. |
| `wait_until_still(timeout_seconds: float = 20.0, tolerance_degrees: float = 0.4) -> Pose` | Wait until the gimbal is still. |

`move_to` returns before the move ends. It raises `ValueError` if the two values are `None`, or if
a value is not a number or is out of range. The pan range is -150 to 150. The tilt range is -70 to 90.
On a Tiny 2 Lite, the gimbal stopped at a pan of approximately 148 degrees and at a tilt of approximately 89 degrees.
See [Coordinates](../concepts/coordinates.md).

`wait_until_still` returns when all readings of 0.5 s or more agree within the tolerance. It raises
`TimeoutError` if the gimbal continues to move. It raises `ValueError` for a negative tolerance, or
for a timeout or a tolerance that is not a number. It can return during the last slow correction of
the gimbal. The pose was then within approximately 0.5 degrees of the final pose. The readings of a still gimbal change by up to
0.2 degrees, so a smaller tolerance can cause a timeout.

### Zoom, focus and exposure

| Signature | Meaning |
|---|---|
| `get_zoom() -> int` | The zoom level, 0 (widest) to 100. |
| `set_zoom(level: int) -> None` | Set the zoom level. The zoom changes over 1 to 2 seconds. |
| `get_focus() -> Focus` | The focus setting. |
| `set_focus(level: int \| None) -> None` | Lock the focus at 0 to 100, or set automatic focus with `None`. |
| `read_exposure() -> Exposure` | Read the exposure and the gain. It changes nothing. |

After `set_zoom`, `get_zoom` gives the target level at once on Linux. On macOS, it follows the zoom
while it changes. A change from 0 to 50 takes approximately 1.5 seconds (measured on macOS).

`set_zoom` and `set_focus` raise `ValueError` for a value that is not an integer from 0 to 100.

```python
camera.set_focus(10)          # lock
print(camera.get_focus())     # Focus(auto=False, level=10)
camera.set_focus(None)        # automatic
```

### AI features

| Signature | Meaning |
|---|---|
| `read_ai() -> dict[str, int]` | The state of each AI feature. 0 means off. |
| `disable_ai() -> list[str]` | Set all AI features to off. Return the names of the features that were on. |
| `enable_ai(*features: str) -> list[str]` | Set the given features to on. Return the names of the features that were off. |

The camera stores these settings. `disable_ai` raises `TransportError` if a feature stays on.
The names are `AI tracking`, `tracking at power-on`, `auto zoom`, `gesture: target lock`,
`gesture: zoom`, `gesture: dynamic zoom`, `gesture: direction change` and `zone tracking`.

`enable_ai` raises `TransportError` if a feature stays off. It raises `ValueError` for `AI tracking`,
`tracking at power-on` and an unknown name.

```python
print(camera.disable_ai())    # for example ['auto zoom']
```

### Framed messages

| Signature | Meaning |
|---|---|
| `query(receiver: int, command: int) -> bytes` | Send a query to the extension unit. Return the data of the answer. |
| `command(receiver: int, command: int, data: bytes) -> None` | Send a command. The camera gives no answer. |

Use these methods only if you know the [protocol](../concepts/protocol.md). `query` raises
`TransportError` if the camera refuses the query or gives no answer. `command` raises `ValueError`
if `data` is longer than 44 bytes.

## Data classes

All three classes are frozen data classes.

| Class | Fields |
|---|---|
| `Pose` | `pan_degrees: float`, `tilt_degrees: float` |
| `Focus` | `auto: bool`, `level: int`. `level` has no meaning while `auto` is true. |
| `Exposure` | `auto: bool \| None`, `exposure_ms: float \| None`, `gain: int \| None` |

A field of `Exposure` is `None` if the camera does not report it.

## Errors

```mermaid
graph TD
  R[RuntimeError] --> O[ObsbotError]
  O --> T[TransportError]
  O --> N[CameraNotFoundError]
  O --> U[UnsupportedModelError]
  O --> M[MissingDependencyError]
```

| Error | When |
|---|---|
| `ObsbotError` | The base class of all errors of this library. |
| `TransportError` | The camera or the operating system refused a request, or the camera did not answer. |
| `CameraNotFoundError` | No supported camera is connected, or the selected camera is not connected. |
| `UnsupportedModelError` | The OBSBOT camera is not a Tiny 2 or a Tiny 2 Lite. |
| `MissingDependencyError` | An optional dependency is missing. The message gives the install command. |

```python
from obsbot_tiny2 import Camera, ObsbotError

try:
    with Camera.open() as camera:
        camera.move_to(pan=0, tilt=0)
except ObsbotError as error:
    print(error)
```

A bad argument to `Camera` raises `ValueError`, not an `ObsbotError`.

## `CameraInfo`

A frozen data class that describes one connected camera.

| Field | Type | Meaning |
|---|---|---|
| `model` | `str` | `Tiny 2 Lite`, `Tiny 2`, or the product name of a different model. |
| `name` | `str` | The USB product name. |
| `device` | `str` | Linux: the video node, for example `/dev/video0`. macOS: the USB location ID, for example `0x01100000`. |
| `vendor_id` | `int` | The USB vendor ID, `0x3564`. |
| `product_id` | `int` | The USB product ID. |
| `serial_number` | `str \| None` | The serial number, if the camera reports one. |
| `port` | `str \| None` | The USB port. It stays the same after a restart. Linux: for example `0000:00:14.0-usb2-1.3`. macOS: the same as `device`. |

## `Control`

An `Enum` of the standard UVC controls. The value of each member is the V4L2 name.

| Member | Value |
|---|---|
| `ZOOM_ABSOLUTE` | `zoom_absolute` |
| `FOCUS_ABSOLUTE` | `focus_absolute` |
| `FOCUS_AUTO` | `focus_automatic_continuous` |
| `EXPOSURE_AUTO_MODE` | `auto_exposure` |
| `EXPOSURE_ABSOLUTE` | `exposure_time_absolute` |
| `GAIN` | `gain` |

## `Transport`

A runtime-checkable `Protocol`. It sends UVC control requests to one camera. All methods raise
`TransportError` on failure.

| Member | Meaning |
|---|---|
| `info: CameraInfo` | The camera. |
| `xu_write(selector: int, data: bytes) -> None` | Write to a selector of the extension unit. The transport adds zero bytes. |
| `xu_read(selector: int, length: int) -> bytes` | Read from a selector of the extension unit. |
| `get_control(control: Control) -> int` | Read a standard control. |
| `set_control(control: Control, value: int) -> None` | Write a standard control. |
| `close() -> None` | Release the camera. A second call does nothing. |

[Transports](../concepts/transports.md) shows how to write one.

The module `obsbot_tiny2.transports.base` also has `OBSBOT_VENDOR_ID` (`0x3564`),
`SUPPORTED_MODELS` (`("Tiny 2 Lite", "Tiny 2")`) and `EXTENSION_UNIT_ID` (`2`).

## Discovery

Module `obsbot_tiny2.discovery`.

| Signature | Meaning |
|---|---|
| `list_cameras() -> list[CameraInfo]` | All connected OBSBOT cameras, also the models that are not supported. |
| `find_camera(cameras: list[CameraInfo], device: str \| None = None) -> CameraInfo` | Select one camera from a list, as `open_transport` does. |
| `open_transport(device: str \| None = None) -> Transport` | Open the transport of a camera. |

`list_cameras` raises `TransportError` if the operating system does not give the list.
`open_transport` raises `CameraNotFoundError` if there is no such camera, or if two or more cameras
are connected and `device` is `None`. Only supported cameras count for this.
It raises `UnsupportedModelError` or `TransportError`.
`list_cameras` and `open_transport` raise `ObsbotError` on a system that is not Linux or macOS.

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.discovery import list_cameras, open_transport

for info in list_cameras():
    print(info.device, info.name)

camera = Camera(open_transport())
camera.close()
```

## Presets

Module `obsbot_tiny2.presets`: pan, tilt and zoom with named presets. The last target stays stored.

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.discovery import list_cameras
from obsbot_tiny2.presets import PtzController, camera_preset_store

with Camera.open() as camera:
    store = camera_preset_store(camera.info, list_cameras)     # the preset file of this camera
    controller = PtzController(camera, store)
    controller.aim(pan=20.0, zoom=40)
    controller.save_preset("desk")
    controller.recall_preset("desk")
```

### `PtzController`

```python
PtzController(camera: Camera, store: PresetStore, *, start_preset_name: str | None = None,
              wall_clock=time.time, monotonic_clock=time.monotonic, sleep=time.sleep)
```

All methods are thread-safe. The last three arguments are for tests.

| Signature | Meaning |
|---|---|
| `aim(pan: float \| None = None, tilt: float \| None = None, zoom: float \| None = None, *, relative: bool = False, source: str = "a request") -> PtzSnapshot` | Move the camera. `None` keeps a value. |
| `snapshot() -> PtzSnapshot` | The state of the controller and the camera. |
| `save_preset(name: str, *, source: str = "a request") -> PtzSnapshot` | Save the reported pose as a preset. |
| `recall_preset(name: str, *, source: str = "a request") -> PtzSnapshot` | Move to a preset. |
| `delete_preset(name: str, *, source: str = "a request") -> PtzSnapshot` | Delete a preset. |
| `check_target(target, *, moves_pan_tilt: bool) -> None` | Does nothing. A subclass can replace it to refuse a move. The controller calls it before each move with the exact target. |
| `aim_at_start_pose() -> None` | Move to the start preset, or else to the last target. A failure goes to the log. |
| `forget_shared_target() -> None` | Forget the stored last target if it can be from a different camera. Call this after a change of the camera. |
| `ranges -> PtzRanges` | The minimum and maximum of each value. |
| `presets -> list[PtzPreset]` | All presets, sorted by name. Raises `PtzUnavailableError` if the file cannot be read. |

- With `relative=True`, the values are offsets.
- `aim` rounds pan and tilt to 0.1 degrees, and zoom to an integer.
- `aim` can wait for approximately 5 s before a move, until the gimbal is still.
- `save_preset` first waits until the gimbal and the zoom are still. It raises `PtzUnavailableError`
  if the gimbal is not still in 5 s, or if the zoom continues to change.
- `source` is a text for the log.

The methods raise these errors:

| Error | Base classes | When |
|---|---|---|
| `PtzInvalidArgumentError` | `ObsbotError`, `ValueError` | A value is out of range, a name is bad, no value is given, or there are too many presets. |
| `PtzPresetNotFoundError` | `ObsbotError`, `KeyError` | No preset has the name. |
| `PtzUnavailableError` | `ObsbotError` | The camera did not do the move or was not still for a save, or the preset file failed. |

A preset name has 1 to 40 ASCII letters, digits, spaces, `-`, `_` or `.`. It starts with a letter or a
digit. A save with an existing name replaces the preset.

### `PresetStore`

```python
PresetStore(path: str | os.PathLike[str] | None, *, fallback=None,
            select_path: Callable[[], Path] | None = None)
```

The store keeps the presets and the last target in one JSON file. With `None`, it keeps them in
memory only. It reads the file for each operation, so it sees the changes of other programs.
A new folder for the file has mode 0700. A change holds a lock on `<file>.lock`.
If the content of the file is not valid, the store moves the
file to `<file>.unusable` and starts empty.

While the file does not exist, the store reads the presets of `fallback`, but not its last target. The
first change then makes the file with these presets. `select_path` gives the path again at the start of
each operation.

| Member | Meaning |
|---|---|
| `presets -> list[PtzPreset]` | All presets, sorted by name. |
| `last_target -> PtzPose \| None` | The last target. |
| `find(name: str) -> PtzPreset \| None` | One preset. |
| `save_preset(preset: PtzPreset) -> None` | Add or replace a preset. It does not examine the name. |
| `delete_preset(name: str) -> None` | Delete a preset. Raises `PtzPresetNotFoundError`. |
| `set_last_target(target: PtzPose) -> None` | Store the last target. |
| `owns_file -> bool` | True if `select_path` gives a file that is not `fallback`, and the file exists. |

The members raise `PtzUnavailableError` if the system cannot read or write the file.

```python
default_preset_path(state_folder: str | os.PathLike[str] | None = None) -> Path
```

The folder is `state_folder`, else `OBSBOT_TINY2_STATE`, else `~/.local/state/obsbot-tiny2`.
The file is `presets.json`.

```python
camera_preset_path(camera: CameraInfo, cameras: Sequence[CameraInfo],
                   state_folder: str | os.PathLike[str] | None = None) -> Path
```

The preset file of one camera. `cameras` are the connected cameras. It writes nothing.

```python
camera_preset_store(camera: CameraInfo, list_cameras: Callable[[], Sequence[CameraInfo]],
                    state_folder: str | os.PathLike[str] | None = None) -> PresetStore
```

The store of one camera. It gets the path again for each operation. While the file of the camera does
not exist, it reads the presets of `presets.json`. `PtzController.forget_shared_target()` forgets a
stored target that can be from a different camera. See
[Presets of each camera](../guides/several-cameras.md#presets-of-each-camera).

### Data classes

| Class | Fields |
|---|---|
| `PtzPose` | `pan: float`, `tilt: float`, `zoom: int`. It has `to_json()` and `from_json(value)`. |
| `PtzPreset` | `name: str`, `pose: PtzPose`, `saved_at_seconds: float` (Unix time) |
| `PtzRanges` | `pan=(-150.0, 150.0)`, `tilt=(-70.0, 90.0)`, `zoom=(0, 100)` |
| `PtzSnapshot` | `pose: PtzPose`, `target: PtzPose`, `moving: bool`, `ranges: PtzRanges`, `presets: list[PtzPreset]`, `pose_note: str = ""` |

`moving` is true while pan or tilt is not at the target. Before the first move of a controller, the
target is the stored last target. Thus `moving` can be true for a camera that is still.
`pose_note` is not empty if the camera did not report a part of its pose.

### Constants

| Name | Value |
|---|---|
| `ARRIVED_TOLERANCE_DEGREES` | `0.5` |
| `MINIMUM_SECONDS_BETWEEN_MOVES` | `0.1` |
| `MAX_PRESETS` | `50` |
| `PRESET_FILE_FORMAT` | `1` |
| `PRESET_FILE_NAME` | `"presets.json"` |

## State folder

Module `obsbot_tiny2.state`. The presets and the calibration files are in the state folder.

| Name | Meaning |
|---|---|
| `state_folder(folder=None) -> Path` | The argument, else `OBSBOT_TINY2_STATE`, else `~/.local/state/obsbot-tiny2`. |
| `STATE_ENVIRONMENT_VARIABLE` | `"OBSBOT_TINY2_STATE"` |
| `DEFAULT_STATE_FOLDER` | `"~/.local/state/obsbot-tiny2"` |

## Capture

Module `obsbot_tiny2.capture`. It needs the `vision` extra. On macOS it also needs ffmpeg 5.1 or
later. See [Pictures](../guides/capture.md).

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.capture import open_capture

with Camera.open() as camera, open_capture(camera, width=1920, height=1080) as video:
    picture = video.read()        # height x width x 3, uint8, BGR
```

```python
open_capture(camera_or_device: Camera | CameraInfo | str | int | None = None, width: int = 1280,
             height: int = 720, fps: int = 30, backend: str = "auto") -> Capture
```

`camera_or_device` is a `Camera`, a `CameraInfo`, a string, an OpenCV camera number or `None`.
A string is a device path on Linux, or the first part of a camera name on macOS. `backend` is
`"auto"`, `"ffmpeg"` (macOS) or `"opencv"`.

On macOS, the ffmpeg backend uses the model name to select the camera:

- Pictures cannot tell two cameras of the same model apart. Connect one camera of each model for
  pictures.
- The name `OBSBOT Tiny 2` is also the first part of the name of a Tiny 2 Lite. If the two models are
  connected, a request for the Tiny 2 can open the Tiny 2 Lite.
- The `opencv` backend accepts only the OpenCV number of a camera.

It raises these errors:

- `CaptureError` if the camera sends no video.
- `MissingDependencyError` if a program or package is missing.
- `ValueError` for an unknown backend, or for a USB location with `ffmpeg`.
- `ValueError` on macOS if you give a `Camera` or a `CameraInfo` to the `opencv` backend.

`Capture` gives these members:

| Member | Meaning |
|---|---|
| `read() -> numpy.ndarray` | The newest picture. It waits if there is no new picture. Raises `CaptureError` if the video stops. |
| `burst(count: int, interval_seconds: float = 0.0) -> list[BurstPicture]` | Take `count` different pictures. Raises `CaptureError` if the camera is too slow. |
| `close() -> None` | Stop the video. |
| `width: int`, `height: int` | The picture size. |
| `arrivals` | The times of the latest pictures, as `(first bytes, last bytes)` from `time.monotonic()`. |
| `skipped: int` | The number of pictures that a newer picture replaced before `read`. |

The other public names are:

| Signature | Meaning |
|---|---|
| `FfmpegCapture(name: str, width=1280, height=720, fps=30, *, timeout_seconds=10.0, source=None)` | The macOS backend. |
| `OpenCvCapture(device: str \| int, width=1280, height=720, fps=30, *, timeout_seconds=10.0)` | The OpenCV backend. |
| `save_burst(video, folder, count, interval_seconds=0.0, *, quality=95) -> list[Path]` | Save a burst to a new or empty folder: numbered JPEG files and `burst.json`. |
| `BurstPicture` | A frozen data class: `picture`, `monotonic_seconds`, `unix_seconds`, `video_index`. |
| `read_picture_after(capture, seconds: float) -> numpy.ndarray` | A picture that arrived after a time of `time.monotonic()`. |
| `CaptureError` | An `ObsbotError`: the video did not start, or it stopped. |
| `load_numpy()`, `load_opencv()` | Import the package, or raise `MissingDependencyError`. |
| `BACKENDS` | `("auto", "ffmpeg", "opencv")` |
| `WARM_UP_PICTURES` | `10`: the number of pictures that a backend discards after the start of the video. |
| `BURST_FILE`, `BURST_FILE_FORMAT` | `"burst.json"`, `1` |
| `VISION_INSTALL_COMMAND` | `'pip install "obsbot-tiny2[vision]"'` |

## Recording

Module `obsbot_tiny2.recording`. It needs ffmpeg 5.1 or later. On Linux it can use the `vision` extra as an
alternative. See [Video and bursts](../guides/recording.md).

```python
open_recording(path, camera_or_device=None, width: int = 1280, height: int = 720, fps: int = 30, *,
               seconds: float | None = None, codec: str = "auto", backend: str = "auto",
               overwrite: bool = False, pose_camera: Camera | None = None,
               poses_per_second: float = 5.0) -> Recording
record_video(path, seconds: float | None = None, camera_or_device=None, width: int = 1280,
             height: int = 720, fps: int = 30, **options) -> RecordingResult
```

`camera_or_device` and `backend` have the same meaning as in `open_capture`. `codec` is `"auto"`,
`"h264"` or `"mjpeg"`. `record_video` accepts the other options of `open_recording`. If `seconds` is
`None`, it records until Ctrl-C. Then it closes the file and raises `KeyboardInterrupt` again.

The functions raise these errors:

- `CaptureError` if a file exists and `overwrite` is false. A symbolic link to nothing also gives this error.
- `CaptureError` if the camera sends no video, or if this program already uses the video of the camera.
- `MissingDependencyError` if a program or package is missing.
- `ValueError` for a bad value, or for a file name that does not agree with the codec.

`Recording` gives these members:

| Member | Meaning |
|---|---|
| `wait(timeout_seconds: float \| None = None) -> bool` | Wait for the end. False if the recording continues. |
| `stop() -> RecordingResult` | Close the file. Raises `CaptureError` if the recording failed. |
| `path`, `poses_path` | The files. `poses_path` is `None` without `pose_camera`. |
| `width`, `height`, `fps`, `codec` | The settings of the recording. |

A `with` block stops the recording at its end. After Ctrl-C during `stop`, a second call gives the result
or the error. With `overwrite`, a complete recording replaces the old files. After a failure, they stay.

`RecordingResult` is a frozen data class. Its fields are `path`, `width`, `height`, `codec`, `seconds`,
`pictures`, `start_monotonic_seconds`, `start_unix_seconds`, `start_source` and `poses_path`. `seconds` is
the time of the last picture in the video. `start_source` is `"camera"`, `"arrival"` or `"estimate"`.
[Record the poses](../guides/recording.md#record-the-poses) tells the error of each one.

`poses_path_for(path) -> Path` gives the name of the pose file. The constants are `CODECS`,
`MAX_POSES_PER_SECOND` (`20.0`) and `POSE_FILE_FORMAT` (`1`).

## Calibration

`obsbot_tiny2.calibration` changes a pixel into a point on the floor.
`state`, `board` and `homography` use the standard library only. `board_print`, `lens`, `model`,
`pointing`, `floor` and `offset` need the `vision` extra. It exports `CalibrationError`.
See the [calibration overview](../calibration/overview.md) for the steps and their order, and
[Floor points from pixels](../guides/pixel-to-floor.md) for the use of the model.
[Calibration problems](../calibration/troubleshooting.md) explains the error messages.

> [!NOTE]
> These modules are a [technical preview](../concepts/supported-cameras.md#technical-preview).

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.calibration.model import CameraModel

model = CameraModel.load()    # the installed lens and floor calibrations
with Camera.open() as camera:
    [[x, y]] = model.pixel_to_floor([[960, 700]], camera.read_pose(), size=(1920, 1080),
                                    zoom=camera.get_zoom())
```

The default `log` function of `capture_views`, `find_focus` and `mark_floor` prints each line and
flushes the output.

### `calibration.state`

| Signature | Meaning |
|---|---|
| `state_folder(folder=None) -> Path` | The argument, else `OBSBOT_TINY2_STATE`, else `~/.local/state/obsbot-tiny2`. |
| `lens_path(folder=None) -> Path` | `lens.json` in the state folder. |
| `floor_path(folder=None) -> Path` | `floor.json` in the state folder. |
| `offset_path(folder=None) -> Path` | `offset.json` in the state folder. |
| `make_session_folder(kind: str, folder=None) -> Path` | A new folder for one `lens`, `floor` or `offset` session. |
| `homography_path(folder=None) -> Path` | `homography.json` in the state folder. |
| `write_json(path, document: dict) -> None` | Write a JSON file that only the user can read. A failed write keeps the old file. NaN and infinity become `null`. |
| `git_work_tree(folder) -> Path \| None` | The git work tree that contains a folder. |
| `write_private(path, data: bytes) -> None` | Write a file that only the user can read. A failed write keeps the old file. |
| `calibrate_command(folder=None) -> str` | The start of a `calibrate` command for a message. It contains `--state` if the folder is not the default. |
| `read_json(path, file_format: int \| None = None) -> dict` | Read a JSON file and examine its `format`. |
| `CalibrationError` | An `ObsbotError`: a file is missing or damaged, or a calibration cannot continue. |

Constants: `LENS_FILE` (`lens.json`), `FLOOR_FILE`
(`floor.json`), `OFFSET_FILE` (`offset.json`), `HOMOGRAPHY_FILE` (`homography.json`), `SESSION_FILE` (`session.json`).

Only the user can open the new folders and read the files that a calibration makes, also the pictures. See [Calibration files](../calibration/files.md#privacy).

### `calibration.board`

```python
BoardSpec(squares_across: int = 9, squares_down: int = 7, square_mm: float = 25.0,
          marker_mm: float = 18.75, dictionary: str = "DICT_4X4_50")
```

A frozen data class for a ChArUco board. It raises `ValueError` if a direction has fewer than 4
squares. It also raises it if the marker is not smaller than the square. It has the properties
`corners_across`, `corners_down`, `corner_count` and `minimum_corners`, and the methods `to_dict()`
and `from_dict(values)`.

### `calibration.board_print`

Make the files of a board to print. See [Make a calibration board](../calibration/make-a-board.md). In
this table, `spec` is a `BoardSpec`, and `None` is the default board.

| Signature | Meaning |
|---|---|
| `write_board_files(folder, spec=None, *, margin_mm=5.0, thickness_mm=4.0, inlay_mm=0.6, overwrite=False) -> list[Path]` | Write the PDF, SVG, PNG, JSON and STL files. |
| `board_layout(spec=None, margin_mm=5.0) -> BoardLayout` | The black and white areas, in millimetres. |
| `board_image(spec=None, *, margin_mm=5.0, pixels_per_mm=10.0) -> ndarray` | The board as a grey picture. |
| `png_bytes(spec=None, *, margin_mm=5.0, pixels_per_mm=10.0) -> bytes` | A PNG file that records its resolution. |
| `svg_text(spec=None, *, margin_mm=5.0) -> str` | An SVG file in millimetres. |
| `pdf_bytes(spec=None, *, margin_mm=5.0) -> bytes` | A PDF file of one page, with the size of the board and its margin. |
| `stl_bytes(spec=None, *, margin_mm=5.0, thickness_mm=4.0, inlay_mm=0.6, mirrored=True) -> tuple[bytes, bytes]` | The black and the white STL file. |
| `board_stem(spec, margin_mm=5.0) -> str` | The start of the file names. |

With `mirrored=True`, the face of the board is the underside of the STL model. With `False`, it is the
top. The functions raise `ValueError` for values that cannot make a board. `write_board_files` also
raises it if the detector cannot read the board. It does the same if a different file has the same
name and `overwrite` is False.

The constants `MARGIN_MM`, `THICKNESS_MM`, `INLAY_MM` and `PIXELS_PER_MM` hold the default values. `MAXIMUM_SIZE_MM` is
1500.

A `BoardLayout` has `x_edges`, `y_edges`, `black`, `width_mm`, `height_mm` and
`rectangles(black=True)`.

### `calibration.homography`

A map for one fixed pose, zoom level and picture size. See [Homography](../calibration/homography.md).

| Signature | Meaning |
|---|---|
| `compute_homography(pixels, floor_points) -> Matrix` | From four pixels and four floor points, in metres. Raises `ValueError`. |
| `apply_homography(matrix, x: float, y: float) -> tuple[float, float]` | Map one point. |
| `invert_homography(matrix) -> Matrix` | The inverse map. |
| `save_homography(path, matrix, image_size, pose=None, note="") -> dict` | Write the JSON file. |
| `load_homography(path=None) -> dict` | Read the file. The default is in the state folder. The key `homography` holds the matrix. |

```python
from obsbot_tiny2.calibration.homography import apply_homography, compute_homography

pixels = [(100, 100), (1180, 100), (1180, 620), (100, 620)]
floor = [(-1.0, 2.0), (1.0, 2.0), (0.6, 1.0), (-0.6, 1.0)]
matrix = compute_homography(pixels, floor)
x, y = apply_homography(matrix, 640, 360)
```

### `calibration.lens`

A lens is a dictionary, because it is also a JSON file. See [Lens calibration](../calibration/lens-calibration.md).

| Signature | Meaning |
|---|---|
| `capture_views(camera, *, board=None, state=None, add_to=None, focus=None, focus_levels=None, views=30, port=8765, open_browser=True, seconds=None, video=None, size=(3840, 2160), settle_seconds=1.5, log=...) -> Path` | Lock the focus and capture board views on a live page. Return the session folder. |
| `solve_session(session_folder) -> Lens` | Calculate the lens of a session. It does not install it. |
| `solve_lens(detector, views, size) -> Lens` | Calculate the lens from `(name, corners)` pairs. Raises `ValueError` for fewer than 4 usable views. |
| `describe_lens(lens) -> str` | A report as text. |
| `install_lens(lens, state=None) -> Path` | Write the lens to the state folder. |
| `load_lens(path=None, size=None) -> Lens` | Read a lens file, and scale it to `size`. Raises `CalibrationError` if the file is missing or damaged. |
| `scale_lens(lens, size) -> Lens` | The lens for a different picture size with the same aspect ratio. |
| `find_focus(live, camera, levels=FOCUS_LEVELS, *, settle_seconds=1.5, log=...) -> int` | Lock the sharpest focus level. |
| `BoardDetector(spec: BoardSpec \| None = None)` | Find the board corners: `detect(gray)`, `detect_chessboard(gray)`. |

`FOCUS_LEVELS` is `(0, 2, 4, ... 20)`. Do not give `focus` together with `focus_levels`, and do not
give `board` together with `add_to`.

The result of `solve_lens` has these keys, and `solve_session` adds `model`, `focus`, `zoom`, `board` and `session`:

- For the calculations: `format`, `image_size`, `camera_matrix` and `distortion` (k1 k2 p1 p2 k3).
- For the verdict: `passed`, `problems`, `rms_pixels`, `coverage`, `corner_reach`, `standard_deviations`, `views_used`,
  `views_dropped`, `per_view_rms_pixels` and `field_of_view_degrees`.
- For information: `solved_at` and `opencv_version`.

The limits of the verdict are the constants `MINIMUM_VIEWS`, `PASS_RMS_PIXELS`, `PASS_COVERAGE`, `PASS_REACH` and
`PASS_FOCAL_SPREAD`.

The module also has the helper classes and functions `View`, `ViewPicker`, `LiveView`,
`corner_reach`, `disable_ai`, `rough_camera_matrix` and `scene_sharpness`, which the capture session uses.

`capture_views` sets all AI features to off, and the camera stores this setting.

### `calibration.model`


```python
Mount(height_m: float | None = None, roll_degrees: float = 0.0, pitch_degrees: float = 0.0,
      yaw_degrees: float = 0.0, picture_rotated_180: bool = False, pan_sign: float = 1.0,
      tilt_sign: float = 1.0, lens_offset_m: tuple[float, float, float] = (0.0, 0.0, 0.0))
CameraModel(lens, mount: Mount | None = None, *, correction=None)
CameraModel.load(state=None) -> CameraModel
```

`CameraModel.load` and `Mount.from_dict` raise `CalibrationError` for a missing or damaged value.

`load` also uses the lens offset, if it is installed. A floor calibration from marks keeps the offset that
it was made with. If a different offset is installed, `load` gives a `UserWarning`.

`notices` is a tuple of texts: the problems of the calibration files that do not stop the use of the model.

`correction` is an optional 3x3 rotation matrix. It changes a vector from the true camera axes to the camera
axes that the gimbal reports. `lens_offset_m` is in the true camera axes. `size` is the picture that contains the pixels,
with the same aspect ratio as the lens.

| Method of `CameraModel` | Meaning |
|---|---|
| `pixel_to_floor(pixels, pose, size=None, zoom=0)` | Floor points `(x, y)` in metres, where each line of sight meets the floor plane. NaN only for a line at or above the horizon, or a point farther than 40 m. |
| `floor_to_pixel(points, pose, size=None, zoom=0, height_m=0.0)` | The pixel of each floor point. NaN behind the camera or far out of the view. |
| `pixel_to_plane(pixels, pose, size=None, zoom=0, height_m=0.0)` | Points `(x, y, z)` on a horizontal plane at a height. NaN if there is no point within 40 m. |
| `pixel_to_surface(pixels, pose, point, normal, size=None, zoom=0)` | Points `(x, y, z)` on a flat surface, for example a wall. NaN as above. |
| `pixel_to_ray(pixels, pose, size=None, zoom=0)` | The lens position, and a unit direction for each pixel, in room axes. |
| `point_to_pixel(points, pose, size=None, zoom=0)` | The pixel of each room point `(x, y, z)`. NaN behind the camera or far out of the view. |
| `aim_for_pixel(pixel, pose, size=None, zoom=0, *, anchor=None, anchor_zoom=None, pan_limits=(-150.0, 150.0), tilt_limits=(-70.0, 90.0)) -> Pose` | The pose that centres the direction of a pixel. It needs only the lens. |
| `aim_for_point(point, size=None, zoom=0, *, anchor=None, near=None, pan_limits=(-150.0, 150.0), tilt_limits=(-70.0, 90.0)) -> Pose` | The pose that centres a room point `(x, y, z)`. |
| `camera_rays(pixels, size=None, zoom=0)` | Unit directions in camera axes. |
| `project_camera_rays(rays, size=None, zoom=0)` | The pixel of each direction. |
| `room_rays(pixels, pose, size=None, zoom=0)` | Unit directions in room axes. |
| `lens_position(pose)` | The lens position. Raises `ValueError` if the height is unknown. |
| `reported_rotation(pose)`, `camera_rotation(pose)` | Camera-to-room rotation, without and with the correction. |

The two aim methods raise `AimError`, a `ValueError`, if the pose is out of the limits. Its `pose` is the
pose that is necessary. They also raise it for a target almost directly below or above the camera. Then
`pose` is the nearest pose, and all pan values are correct. A value that is not possible raises `ValueError`. The methods do not clamp a value. `anchor` is a pixel to use in place of the
centre. If two poses are correct, the result is the one nearest to `pose` or `near`.

If the floor calibration is from a different lens calibration, `load` uses all its values with the new lens, also the lens
offset in it. It gives a `UserWarning`, and `notices` contains the text. Mark the floor again.

`MAXIMUM_FLOOR_DISTANCE_M` is 40. `check_pixel(pixel, size, name="pixel")` returns a pixel as an array, or raises
`ValueError` if it is not in the picture.

Other names: `zoom_factor(level)`, `gimbal_rotation(pan_degrees, tilt_degrees)`,
`base_rotation(roll_degrees=0.0, pitch_degrees=0.0, yaw_degrees=0.0)`, `rotate_lens_180(lens)`,
`board_distances(lens, sweep, board) -> list[float]`,
`gimbal_check(lens, sweep, scales=None, *, distances=None, lens_offset_m=(0.0, 0.0, 0.0), correction=None)
-> GimbalCheck` and `GimbalCheck` (`spread_degrees`, `best_scale`, `best_spread_degrees`, `agrees`).

`board_distances` gives the distance from the lens to the board for each view of a sweep. Each view must have
all inner corners of the board in the order of their numbers. A lens offset in `gimbal_check` needs these
distances. The offset is from the same lens, so it can hide a lens error.

### `calibration.pointing`

This module is a [technical preview](../concepts/supported-cameras.md#technical-preview).

A picture with its pose, and a class that finds things and turns the camera to them. See
[Points and aiming](../guides/points-and-aiming.md).

| Signature | Meaning |
|---|---|
| `take_still_picture(camera, capture, *, timeout_seconds=10.0, settle_seconds=0.0, tolerance_degrees=0.4, maximum_motion_degrees=0.4, clock=time.monotonic) -> StillPicture` | Wait until the camera is still, take a new picture, and read the pose again. If the camera moved, try again until the timeout. Raises `TimeoutError`. |
| `read_still_position(camera, timeout_seconds=10.0, tolerance_degrees=0.4, *, clock=time.monotonic) -> tuple[Pose, int]` | Wait until the gimbal and the zoom are still. Return the pose and the zoom level. |
| `locate_pixel(model, pixel, pose, size=None, zoom=0, *, height_m=0.0) -> Location \| None` | The room point at a pixel. |
| `metres_per_degree(model, pixel, pose, size=None, zoom=0, *, point=(0, 0, 0), normal=(0, 0, 1)) -> float \| None` | How far that point moves for an error of 1 degree in the pose. |
| `aim_error_sources(model, *, from_pixel)`, `locate_error_sources(model)` | The possible errors, as text. |
| `pose_difference(first, second) -> float` | The larger of the pan difference and the tilt difference. |
| `Pointer(camera, capture, model, *, sleep=time.sleep)` | Connects the three objects. |
| `STILL_TOLERANCE_DEGREES` | `0.4`: the largest motion for a pose that a calculation uses. |

| Method of `Pointer` | Meaning |
|---|---|
| `take_picture(*, timeout_seconds=10.0, settle_seconds=0.0) -> StillPicture` | Take a still picture and keep it in `last_picture`. |
| `locate(pixel, picture=None, *, height_m=0.0) -> Location \| None` | The room point at a pixel. None if there is no point within 40 m. |
| `look_at_pixel(pixel, picture=None, *, anchor=None) -> Look` | Turn the camera to a pixel, and wait until it is still. |
| `look_at_point(point) -> Look` | Turn the camera to a room point, and wait until it is still. |

| Class | Fields |
|---|---|
| `StillPicture` | `picture`, `zoom`, `pose_before`, `pose_after`, and the properties `pose` (the mean of the two), `size` and `moved_degrees` |
| `Location` | `point`, `distance_m`, `metres_per_degree`, `pose`, `zoom`, `error_sources` |
| `Look` | `target`, `pose`, `error_sources`, and the property `miss_degrees` |

### `calibration.floor`

See [Floor calibration](../calibration/floor-calibration.md).

| Signature | Meaning |
|---|---|
| `mark_floor(camera, *, lens=None, state=None, resume=None, height_m=None, inverted=False, picture_rotated=None, pan_sign=1.0, tilt_sign=1.0, board=None, port=8770, open_browser=True, seconds=None, video=None, log=...) -> Path` | Open the live page to mark the floor. Return the session folder. |
| `solve_floor(lens, marks, distances, *, height_m=None, inverted=False, picture_rotated=None, pan_sign=1.0, tilt_sign=1.0, start=None, offset: LensOffset \| None = None) -> dict` | Calculate the height, roll and pitch, with an optional lens offset. |
| `solve_session(session_folder, *, offset_state=None) -> dict` | Solve a session again, with the lens offset from the state folder `offset_state`. It does not install the result. |
| `install_floor(floor, state=None) -> Path` | Write `floor.json` to the state folder. |
| `describe_floor(floor) -> str` | A report as text. |
| `mark_positions(model, marks) -> dict` | The floor point of each mark. |
| `FloorSession` | The marks and distances of the live page. `mark_floor` uses it. |

`solve_floor` raises `ValueError` if there are fewer than 3 measurements. Its result has the keys `format`, `mount`,
`correction`, `inverted`, `standard_deviations`, `height_measured_m`, `distances`, `rms_m`, `marks_floor_m`, `passed`,
`problems` and `solved_at`. `solve_session` adds `focus`, `lens`, `marks` and `session`. The limits of the verdict are the
constants `PASS_RMS_M`, `PASS_WORST_M`, `PASS_HEIGHT_DEVIATION_M` and `PASS_ROLL_DEGREES`.

Do not give `resume` to `mark_floor` together with `lens`, `height_m`, `inverted`, `picture_rotated`,
`pan_sign` or `tilt_sign`. The function then raises `ValueError`.

`mark_floor` sets all AI features to off, and the camera stores this setting. It raises `ValueError` if `height_m` is 0 or
less, or more than 100.

The live pages accept requests from this computer only. Their URL contains a random token.

### `calibration.offset`

See [Offset calibration](../calibration/offset-calibration.md).

| Signature | Meaning |
|---|---|
| `capture_views(camera, *, lens=None, board=None, state=None, views=25, picture_rotated=False, pan_sign=1.0, tilt_sign=1.0, video=None, settle_seconds=0.6, sleep=..., log=...) -> Path` | Move the camera around a fixed board and record the views. Return the session folder. |
| `solve_session(session_folder) -> dict` | Calculate the offset of a session. It does not install it. |
| `solve_offset(lens, detector, views, *, size=None, picture_rotated=False, pan_sign=1.0, tilt_sign=1.0) -> dict` | Calculate the offset from views with `pan`, `tilt` and `corners`. Raises `ValueError` for fewer than 4 usable views. |
| `describe_offset(result) -> str` | A report as text. |
| `install_offset(result, state=None) -> Path` | Write `offset.json` to the state folder. |
| `compare_offsets(first, second) -> dict` | Compare two results with the board at different distances. The key `agrees` is False if the lens has a large error. |
| `describe_comparison(comparison) -> str` | A report as text. |
| `load_offset(state=None, lens=None, *, advice=...) -> LensOffset \| None` | The installed offset. None if there is none, or if it is from a different lens. |
| `LensOffset(lens_offset_m=(0.0, 0.0, 0.0), correction=None)` | The values for `Mount.lens_offset_m` and `CameraModel.correction`. |

> [!CAUTION]
> `capture_views` moves the camera, up to 60 degrees of pan and 40 degrees of tilt from the start pose. It also
> sets all AI features to off, and the camera stores this setting.

The result of `solve_offset` has the keys `format`, `lens_offset_m`, `correction`, `correction_vector_degrees`,
`standard_deviations`, `rms_pixels`, `angle_rms_degrees`, `views_used`, `views_dropped`, `ranges_degrees`,
`board_distance_m`, `start_method`, `lens`, `focus`, `board`, `solved_at`, `opencv_version`, `passed`, `problems` and
`can_compare`. The limits of the verdict are the constants with names that start with `PASS_`, and `MINIMUM_VIEWS`.

The module also has the helper functions `hand_eye_starts`, `angle_ranges`, `read_offset`,
`select_offset`, `choose_offset`, `floor_offset`, `floor_advice`, `is_floor_out_of_date`, `lens_values` and `is_same_lens`.

## Servers

The two servers are made from one table of actions. [REST API](rest-api.md) and
[MCP tools](mcp-tools.md) describe the actions.

```python
from obsbot_tiny2.service import open_service

with open_service() as service:
    service.aim(pan=20.0)
    print(service.status())
```

### `service`

Module `obsbot_tiny2.service`.

| Signature | Meaning |
|---|---|
| `open_service(device=None, presets_file=None, *, source="the service", video_timeout_seconds=60.0, limits=ServiceLimits()) -> CameraService` | Open the camera and make its service. The camera does not move. |
| `CameraService(camera, controller, *, source="the service", video_timeout_seconds=60.0, monotonic_clock=time.monotonic, sleep=time.sleep)` | Do the actions on one camera. It owns the camera. |
| `SharedService(open_camera_service: Callable[[], CameraService], limits=ServiceLimits(), *, open_device: Callable[[str], CameraService] \| None = None, device: str \| None = None)` | Keep one `CameraService` for a server. It opens the camera again after a failure. The limits must be the limits of the `CameraService`, or the first call raises `ValueError`. `open_device` lets `select_camera` operate. `device` is the camera that the user gave: the calibration is for it. |
| `ServiceLimits(read_only=False, no_pictures=False, presets_only=False, pan_range=(-150.0, 150.0), tilt_range=(-70.0, 90.0))` | What a server refuses. |
| `LimitedController(camera, store, limits, **options)` | A `PtzController` that obeys the ranges. `CameraService` gets its limits from it. |

`CameraService` has one method for each action: `status()`,
`aim(pan=None, tilt=None, zoom=None, relative=False, wait=False)`, `zoom()`, `set_zoom(level)`, `focus()`,
`set_focus(level)`, `ai_status()`, `ai_off()`, `ai_on(feature)`, `presets()`, `save_preset(name)`,
`recall_preset(name, wait=False)`, `delete_preset(name)`, `take_picture(width=1280, still=False)`,
`locate_pixel(u, v, width=1280, pan=None, tilt=None, zoom=None, height_m=0.0)`,
`aim_at_pixel(u, v, width=1280, pan=None, tilt=None, zoom=None, picture_rotated_180=None, wait=False)`,
`aim_at_point(x, y, z=0.0, wait=False)`,
`list_cameras()` and `select_camera(device)`, which raises `UnsupportedError`. It also has
`call(method, arguments)`, which examines the arguments first, and `close()`. The methods return data
for JSON, but `take_picture` returns a `Picture`: the bytes of a JPEG file, with the dictionary `details` (`pose`,
`zoom`, `width`, `height`, `still` and `moved_degrees`). The maximum `width` is 3840.

`SharedService` has `open()`, `call(method, arguments)`, `list_cameras()`, `select_camera(device)`
and `close(wait_seconds=0.0)`.

The ranges apply to the moves of all methods. Only `call` obeys `read_only`, `no_pictures` and
`presets_only`. The servers use `call` for all requests.

The methods raise `ServiceError`, an `ObsbotError`. Its `code` tells a program why:

| Class | `code` |
|---|---|
| `InvalidArgumentError` (also a `ValueError`) | `invalid_argument` |
| `NotFoundError` | `not_found`: the preset or the camera does not exist |
| `UnavailableError` | `unavailable` |
| `UnsupportedError` | `unsupported` |
| `ForbiddenError` | `forbidden` |

The table of actions is `ACTIONS`, a tuple of `Action`. `ERROR_CODES` gives the meaning of each code.

```python
Action(method, title, description, http_method, http_path, result, tool=None, parameters=(),
       moves_camera=False, replaces_data=False, read_only=False, takes_picture=False,
       permitted_with_read_only=False, permitted_with_presets_only=False, picture_details=None,
       errors=("invalid_argument", "unavailable", "unsupported"))
Parameter(name, type, description, required=False, nullable=False, minimum=None, maximum=None,
          pattern=None, default=None)
```

### `rest` and the MCP server

| Signature | Meaning |
|---|---|
| `rest.RestServer(service, host="127.0.0.1", port=8520, *, token=None, allowed_hosts=(), allowed_origins=())` | The HTTP server. Call `serve_forever()`. It does not close the service. |
| `rest.openapi_document(*, needs_token: bool) -> dict` | The OpenAPI description. |
| `obsbot_tiny2_mcp.server.main(argv=None) -> int` | The entry function of the `obsbot-tiny2-mcp` program. |
| `obsbot_tiny2_mcp.server.make_server(service: SharedService, *, ask_before_pictures: bool = True)` | Make the MCP server object. With `ask_before_pictures=False`, the prompts do not tell the assistant to ask before a picture. |
| `obsbot_tiny2_mcp.server.environment_arguments(environment) -> list[str]` | Change the settings in the `OBSBOT_TINY2_MCP_` variables of `environment` into command-line options. Raises `ValueError` for a value that is not valid. |
| `obsbot_tiny2_mcp.server.make_tools()` | The list of MCP tools. |

[REST server](../servers/rest.md#use-the-server-from-python) shows how to use `RestServer`.

## `testing.FakeCamera`

A `Camera` in memory, for tests of your code. It uses no transport.

```python
from obsbot_tiny2.testing import FakeCamera

camera = FakeCamera(ai_on=("auto zoom",))
camera.move_to(pan=20.0)
assert camera.read_pose().pan_degrees == 20.0
assert camera.disable_ai() == ["auto zoom"]
assert camera.calls == [("move_to", 20.0, None), ("disable_ai",)]
```

```python
FakeCamera(*, model: str = "Tiny 2 Lite", ai_on: tuple[str, ...] = ())
```

- A move is complete immediately.
- `calls` records each method call that changes the camera.
- Set `failure` to an exception to make each subsequent call fail.
- The state is in `pan`, `tilt`, `zoom`, `focus`, `exposure`, `ai` and `closed`.
- `query` returns `b""`. `AI_FEATURES` in the module holds the feature names.
- `FakeCamera` refuses the same values as `Camera`, with `ValueError`. The text of the message can be
  different.

> [!CAUTION]
> Do not give a `FakeCamera` to `open_capture`. On macOS, the capture then opens a real camera of the
> same model, if one is connected. Replace the capture in your test.

See [Test your code](../guides/testing-your-code.md).
