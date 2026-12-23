"""The commands `capture`, `burst`, `record` and `calibrate` of `obsbot-tiny2`. See `obsbot_tiny2.cli`.

This module does not import numpy or OpenCV. The handlers import the vision code when they need it,
thus the other commands operate without the `vision` extra.
"""

from __future__ import annotations

import argparse
import functools
import signal
import statistics
import sys
import threading
import time
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.calibration.state import (
    HOMOGRAPHY_FILE,
    CalibrationError,
    calibrate_command,
    floor_path,
    git_work_tree,
    homography_path,
    offset_path,
    read_json,
)
from obsbot_tiny2.camera import Camera
from obsbot_tiny2.errors import ObsbotError
from obsbot_tiny2.state import DEFAULT_STATE_FOLDER, STATE_ENVIRONMENT_VARIABLE, state_folder

DEFAULT_FOCUS_LEVELS = tuple(range(0, 21, 2))
Handler = Callable[[argparse.Namespace], int]


def _add_command(subparsers: argparse._SubParsersAction, name: str, summary: str) -> argparse.ArgumentParser:
    """Add a command. The summary is in the command list and in the help of the command."""
    return subparsers.add_parser(name, help=summary, description=summary)


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add the commands of this module."""
    capture = _add_command(subparsers, "capture", "Save one picture from the camera to a file.")
    capture.add_argument("file", type=Path, metavar="FILE",
                         help="the picture file, for example picture.jpg or picture.png")
    capture.add_argument("--width", type=int, default=1280, help="the width in pixels (default: %(default)s)")
    capture.add_argument("--height", type=int, default=720, help="the height in pixels (default: %(default)s)")
    capture.add_argument("--wait", type=float, default=1.0, metavar="SECONDS",
                         help="the time for the automatic exposure to become stable (default: %(default)s)")
    capture.set_defaults(handler=_capture)

    burst = _add_command(subparsers, "burst", "Save a number of different pictures, and their times, to a folder.")
    burst.add_argument("folder", type=Path, metavar="FOLDER", help="a new or empty folder for the pictures")
    burst.add_argument("--count", type=int, required=True, metavar="N", help="the number of pictures")
    burst.add_argument("--interval", type=float, default=0.0, metavar="SECONDS",
                       help="the time between two pictures; 0 takes each new picture (default: %(default)s)")
    burst.add_argument("--width", type=int, default=1280, help="the width in pixels (default: %(default)s)")
    burst.add_argument("--height", type=int, default=720, help="the height in pixels (default: %(default)s)")
    burst.add_argument("--wait", type=float, default=1.0, metavar="SECONDS",
                       help="the time for the automatic exposure to become stable (default: %(default)s)")
    burst.set_defaults(handler=_burst)

    record = _add_command(subparsers, "record", "Record the video of the camera to a file. Ctrl-C stops it.")
    record.add_argument("file", type=Path, metavar="FILE",
                        help="the video file; the name ends in .mp4, .mov, .mkv or .avi (.avi: Linux only)")
    record.add_argument("--seconds", type=float, metavar="SECONDS", help="stop after this time (default: no limit)")
    record.add_argument("--width", type=int, default=1280, help="the width in pixels (default: %(default)s)")
    record.add_argument("--height", type=int, default=720, help="the height in pixels (default: %(default)s)")
    record.add_argument("--fps", type=int, default=30, help="the pictures each second (default: %(default)s)")
    record.add_argument("--codec", choices=("auto", "h264", "mjpeg"), default="auto",
                        help="mjpeg copies the pictures of the camera and is for Linux only (default: %(default)s)")
    record.add_argument("--poses", action="store_true",
                        help="also write the pose and the zoom to a file: video.mp4 gives video.poses.jsonl")
    record.add_argument("--poses-per-second", type=float, default=5.0, metavar="N",
                        help="the number of pose readings each second (default: %(default)s)")
    record.add_argument("--overwrite", action="store_true",
                        help="replace the files if they exist, when the new recording is complete")
    record.set_defaults(handler=_record)

    calibrate = _add_command(subparsers, "calibrate", "Calibrate the lens and the position of the camera. "
                              "The order is: lens, offset (optional), floor.")
    calibrate.add_argument("--state", metavar="FOLDER",
                           help=f"the folder for the calibration files (default: ${STATE_ENVIRONMENT_VARIABLE}, "
                                f"or {DEFAULT_STATE_FOLDER})")
    steps = calibrate.add_subparsers(dest="calibrate_command", metavar="STEP", required=True)
    _register_board(steps)
    _register_lens(steps)
    _register_offset(steps)
    _register_floor(steps)

    homography = _add_command(steps, "homography", "Make a map from pixels to floor points for one fixed pose.")
    homography.add_argument("--points", type=Path, required=True, metavar="FILE",
                            help='a JSON file: {"pixels": [[u, v], ...], "floor": [[x, y], ...]} with four points '
                                 'each, and optionally "image_size": [width, height] and '
                                 '"pose": {"pan": 0, "tilt": 0, "zoom": 0}')
    homography.add_argument("--image-size", type=_image_size, default=(1280, 720), metavar="WIDTH,HEIGHT",
                            help="the size of the picture, if the file does not contain it (default: 1280,720)")
    homography.add_argument("--out", type=Path, metavar="FILE",
                            help=f"the file for the result (default: {HOMOGRAPHY_FILE} in the state folder)")
    homography.set_defaults(handler=_homography)

    check = _add_command(steps, "check-gimbal", "Compare the lens calibration with the angles of the gimbal. "
                         "The check uses the installed lens offset if it knows the board. For this, give one "
                         'board option or more, or put the key "board" in SWEEP.')
    check.add_argument("sweep", type=Path, metavar="SWEEP",
                       help='a JSON file: {"size": [width, height], "views": [{"pan": 0, "tilt": 0, "corners": '
                            '[[u, v], ...]}, ...]}, from a board that does not move, at zoom level 0. For the lens '
                            'offset, each view must have all inner corners in the order of their numbers, and the '
                            'optional key is "board": {"squares_across": 9, "squares_down": 7, "square_mm": 25, '
                            '"marker_mm": 18.75, "dictionary": "DICT_4X4_50"}')
    check.add_argument("lens", type=Path, nargs="?", metavar="LENS", help="a lens file (default: the installed lens)")
    _add_board_options(check)
    check.set_defaults(handler=_check_gimbal)


def _register_board(steps: argparse._SubParsersAction) -> None:
    board = _add_command(steps, "board", "Make the files of a ChArUco board that you can print.")
    board.add_argument("--out", type=Path, default=Path("."), metavar="FOLDER",
                       help="the folder for the files (default: the current folder)")
    board.add_argument("--overwrite", action="store_true",
                       help="replace files that have the same name and different content")
    _add_board_options(board, square="the side of a square", marker="the side of a marker")
    board.add_argument("--margin-mm", type=float, default=5.0, metavar="MM",
                       help="the white border around the pattern (default: %(default)g)")
    plate = board.add_argument_group("3D-printed plate")
    plate.add_argument("--thickness-mm", type=float, default=4.0, metavar="MM",
                       help="the thickness of the plate (default: %(default)g)")
    plate.add_argument("--inlay-mm", type=float, default=0.6, metavar="MM",
                       help="the depth of the black areas from the face (default: %(default)g)")
    board.set_defaults(handler=_board_files)


def _register_lens(steps: argparse._SubParsersAction) -> None:
    lens = _add_command(steps, "lens", "Calibrate the lens with a ChArUco board.")
    actions = lens.add_subparsers(dest="lens_command", metavar="ACTION", required=True)

    capture = _add_command(actions, "capture", "Capture views on a live page, then calculate the lens. "
                           "The command sets all AI features to off, and the camera stores this setting.")
    focus = capture.add_mutually_exclusive_group()
    focus.add_argument("--focus", type=int, metavar="LEVEL",
                       help="lock the focus at this level, 0 to 100, and do not search for the best level")
    focus.add_argument("--focus-levels", type=_focus_levels, metavar="LEVEL,LEVEL,...",
                       help="the levels for the focus search (default: "
                            f"{','.join(map(str, DEFAULT_FOCUS_LEVELS))}; in one test on a Tiny 2 Lite, these were "
                            "sufficient for objects at 3 m or more)")
    capture.add_argument("--views", type=int, default=30, metavar="N",
                         help="the number of views (default: %(default)s); with --add, the maximum number of new views")
    capture.add_argument("--add", metavar="FOLDER",
                         help="continue an earlier session with the same focus and board; add only the missing views")
    _add_board_options(capture)
    _add_page_options(capture, port=8765)
    capture.set_defaults(handler=_lens_capture)

    solve = _add_command(actions, "solve", "Calculate the lens again from the views of a session.")
    solve.add_argument("folder", type=Path, metavar="FOLDER", help="the folder of the session")
    solve.add_argument("--force", action="store_true", help="install the result if it does not pass")
    solve.set_defaults(handler=_lens_solve)

    set_focus = _add_command(actions, "focus", "Lock the focus, or set automatic focus.")
    set_focus.add_argument("level", type=_focus_level, metavar="LEVEL", help="`auto`, or a level from 0 to 100")
    set_focus.set_defaults(handler=_lens_focus)


def _register_floor(steps: argparse._SubParsersAction) -> None:
    floor = _add_command(steps, "floor", "Find the height, roll and pitch of the camera from floor marks.")
    actions = floor.add_subparsers(dest="floor_command", metavar="ACTION", required=True)

    mark = _add_command(actions, "mark", "Open a live page to mark the floor and calculate the position. "
                        "The command sets all AI features to off, and the camera stores this setting.")
    mark.add_argument("--lens", type=Path, metavar="FILE", help="a lens file (default: the installed lens)")
    mark.add_argument("--height", type=float, metavar="METRES",
                      help="the measured height of the camera above the floor (optional)")
    mark.add_argument("--resume", metavar="FOLDER",
                      help="continue an earlier session with its lens, height and settings")
    mark.add_argument("--inverted", action="store_true", default=None, help="the camera hangs upside down")
    mark.add_argument("--picture-rotated", choices=("yes", "no"),
                      help="give yes or no: tells if the camera turns the picture by 180 degrees "
                           "(default: yes with --inverted)")
    mark.add_argument("--pan-sign", type=float, choices=(1.0, -1.0), metavar="{1,-1}",
                      help="-1 if the reported pan is opposite to the pan of the camera body (default: 1)")
    mark.add_argument("--tilt-sign", type=float, choices=(1.0, -1.0), metavar="{1,-1}",
                      help="-1 if the reported tilt is opposite to the tilt of the camera body (default: 1)")
    _add_board_options(mark)
    _add_page_options(mark, port=8770)
    mark.set_defaults(handler=_floor_mark)

    solve = _add_command(actions, "solve", "Calculate the position again from the marks of a session.")
    solve.add_argument("folder", type=Path, metavar="FOLDER", help="the folder of the session")
    solve.add_argument("--force", action="store_true", help="install the result if it does not pass")
    solve.set_defaults(handler=_floor_solve)


def _register_offset(steps: argparse._SubParsersAction) -> None:
    offset = _add_command(steps, "offset", "Find the position of the lens on the gimbal with a ChArUco board. "
                          "This calibration is a technical preview.")
    actions = offset.add_subparsers(dest="offset_command", metavar="ACTION", required=True)

    capture = _add_command(actions, "capture", "Move the camera around a fixed board, then calculate the lens offset. "
                           "The command sets all AI features to off, and the camera stores this setting. "
                           "This calibration is a technical preview.")
    capture.add_argument("--lens", type=Path, metavar="FILE", help="a lens file (default: the installed lens)")
    capture.add_argument("--views", type=int, default=25, metavar="N",
                         help="the number of poses (default: %(default)s)")
    capture.add_argument("--picture-rotated", action="store_true",
                         help="the camera hangs upside down and turns the picture by 180 degrees; "
                              "this option has no value")
    capture.add_argument("--pan-sign", type=float, choices=(1.0, -1.0), default=1.0, metavar="{1,-1}",
                         help="-1 if the reported pan is opposite to the pan of the camera body (default: 1)")
    capture.add_argument("--tilt-sign", type=float, choices=(1.0, -1.0), default=1.0, metavar="{1,-1}",
                         help="-1 if the reported tilt is opposite to the tilt of the camera body (default: 1)")
    _add_board_options(capture)
    capture.set_defaults(handler=_offset_capture)

    solve = _add_command(actions, "solve", "Calculate the lens offset again from the views of a session.")
    solve.add_argument("folder", type=Path, metavar="FOLDER", help="the folder of the session")
    solve.add_argument("--force", action="store_true", help="install the result if it does not pass")
    solve.set_defaults(handler=_offset_solve)

    compare = _add_command(actions, "compare", "Compare two sessions with the board at different distances. "
                                               "A difference shows an error of the lens calibration.")
    compare.add_argument("first", type=Path, metavar="FOLDER1", help="the folder of a session")
    compare.add_argument("second", type=Path, metavar="FOLDER2",
                         help="the folder of a session with the board 0.3 m or more nearer or farther")
    compare.set_defaults(handler=_offset_compare)

    show = _add_command(actions, "show", "Show the installed lens offset.")
    show.set_defaults(handler=_offset_show)


def _add_board_options(parser: argparse.ArgumentParser, square: str = "the measured side of a square",
                       marker: str = "the measured side of a marker") -> None:
    default = BoardSpec()
    board = parser.add_argument_group("ChArUco board")
    board.add_argument("--squares", type=_squares, metavar="ACROSSxDOWN",
                       help=f"the number of squares (default: {default.squares_across}x{default.squares_down})")
    board.add_argument("--square-mm", type=float, metavar="MM",
                       help=f"{square} (default: {default.square_mm:g})")
    board.add_argument("--marker-mm", type=float, metavar="MM",
                       help=f"{marker} (default: 0.75 of a square)")
    board.add_argument("--dictionary", metavar="NAME",
                       help=f"the OpenCV name of the marker dictionary (default: {default.dictionary})")


def _add_page_options(parser: argparse.ArgumentParser, port: int) -> None:
    page = parser.add_argument_group("live page")
    page.add_argument("--port", type=int, default=port, help="the port of the live page (default: %(default)s)")
    page.add_argument("--no-open", action="store_true", help="do not open the page in the browser")
    page.add_argument("--seconds", type=float, help="stop after this time (default: no limit)")


def _pair(text: str, separator: str) -> tuple[int, int]:
    first, second = (int(value) for value in text.split(separator))
    if first <= 0 or second <= 0:
        raise ValueError("a value is not positive")
    return first, second


def _image_size(text: str) -> tuple[int, int]:
    try:
        return _pair(text, ",")
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not a size; use for example 1280,720") from error


def _squares(text: str) -> tuple[int, int]:
    try:
        return _pair(text.lower(), "x")
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of squares; use for example 9x7") from error


def _focus_level(text: str) -> int | None:
    if text == "auto":
        return None
    try:
        return int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not a focus level; use `auto` or 0 to 100") from error


def _focus_levels(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(level) for level in text.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not a list of focus levels; use for example 20,30,40") from error


def _board(arguments: argparse.Namespace) -> BoardSpec | None:
    """Return the board from the options, or None if the user gave no board option."""
    if (arguments.squares, arguments.square_mm, arguments.marker_mm, arguments.dictionary) == (None,) * 4:
        return None
    default = BoardSpec()
    across, down = arguments.squares or (default.squares_across, default.squares_down)
    square_mm = default.square_mm if arguments.square_mm is None else arguments.square_mm
    marker_mm = 0.75 * square_mm if arguments.marker_mm is None else arguments.marker_mm
    return BoardSpec(across, down, square_mm, marker_mm, arguments.dictionary or default.dictionary)


def _refuse_options(arguments: argparse.Namespace, session_option: str, *names: str) -> None:
    """Refuse options that have no effect when the command continues an earlier session."""
    given = [f"--{name.replace('_', '-')}" for name in names if getattr(arguments, name) is not None]
    if given:
        raise ValueError(f"you cannot use {', '.join(given)} with {session_option}: "
                         "an earlier session keeps its own values")


def _warn_about_work_tree(state: str | None) -> None:
    """Print a warning if a calibration file can go into a git repository."""
    _warn_about_folder(state_folder(state), "the state folder ")


def _warn_about_folder(folder: Path, name: str = "") -> None:
    tree = git_work_tree(folder)
    if tree is not None:
        print(f"obsbot-tiny2: warning: {name}{folder} is in the git work tree {tree}. "
              "The files can show your room. Do not commit them.", file=sys.stderr)


def _report_system_errors(handler: Handler) -> Handler:
    """Make a handler print one line for a warning, and for an error of the operating system. An error returns 1."""
    def show_warning(message: Warning | str, *_: object, **__: object) -> None:
        print(f"obsbot-tiny2: warning: {message}", file=sys.stderr)

    @functools.wraps(handler)
    def run(arguments: argparse.Namespace) -> int:
        try:
            with warnings.catch_warnings():
                warnings.showwarning = show_warning
                return handler(arguments)
        except OSError as error:                    # `TimeoutError` is an `OSError`.
            print(f"obsbot-tiny2: {str(error) or type(error).__name__}", file=sys.stderr)
            return 1
    return run


@_report_system_errors
def _capture(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.capture import CaptureError, load_opencv, open_capture

    cv2 = load_opencv()
    with (Camera.open(arguments.device) as camera,
          open_capture(camera, arguments.width, arguments.height) as video):
        end = time.monotonic() + arguments.wait
        picture = video.read()
        while time.monotonic() < end:
            picture = video.read()
    try:
        written = cv2.imwrite(str(arguments.file), picture)
    except cv2.error as error:
        raise CaptureError(f"cannot write {arguments.file}: OpenCV does not know this file type") from error
    if not written:
        raise CaptureError(f"cannot write {arguments.file}")
    print(f"saved {arguments.file} ({arguments.width}x{arguments.height})")
    return 0


@_report_system_errors
def _burst(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.capture import _check_burst_folder, _checked_burst, load_opencv, open_capture, save_burst

    load_opencv()
    _checked_burst(arguments.count, arguments.interval)
    folder = arguments.folder.expanduser()
    _check_burst_folder(folder)
    _warn_about_folder(folder)
    with (Camera.open(arguments.device) as camera,
          open_capture(camera, arguments.width, arguments.height) as video):
        end = time.monotonic() + arguments.wait
        while time.monotonic() < end:
            video.read()
        paths = save_burst(video, folder, arguments.count, arguments.interval)
    print(f"saved {len(paths)} pictures in {folder} ({arguments.width}x{arguments.height})")
    return 0


@_report_system_errors
def _record(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.recording import open_recording

    _warn_about_folder(arguments.file.expanduser().parent)
    with Camera.open(arguments.device) as camera:
        if not arguments.poses:
            camera.close()          # A different program can then control the camera. The video does not use it.
        with open_recording(arguments.file, camera.info, arguments.width, arguments.height, arguments.fps,
                            seconds=arguments.seconds, codec=arguments.codec, overwrite=arguments.overwrite,
                            pose_camera=camera if arguments.poses else None,
                            poses_per_second=arguments.poses_per_second) as recording:
            # Ctrl-C is the usual end of a recording, not an error. This handler only keeps the request.
            # Thus a second Ctrl-C cannot interrupt the end of the file.
            stop_requested = threading.Event()
            previous = signal.signal(signal.SIGINT, lambda number, frame: stop_requested.set())
            try:
                print(f"recording {arguments.file}. Push Ctrl-C to stop.", flush=True)
                while not stop_requested.is_set() and not recording.wait(0.1):
                    pass
                result = recording.stop()
                print(f"saved {arguments.file} ({result.width}x{result.height}, {result.seconds:.1f} s, "
                      f"{result.pictures} pictures)")
                if result.poses_path is not None:
                    print(f"saved {result.poses_path}")
            finally:
                signal.signal(signal.SIGINT, previous)
    return 0


def _report_focus(camera: Camera) -> None:
    """Tell the user which focus the camera keeps after a lens session."""
    try:
        focus = camera.get_focus()
    except ObsbotError:
        return
    if not focus.auto:
        print(f"The focus stays locked at level {focus.level}. "
              "To set automatic focus: obsbot-tiny2 calibrate lens focus auto", flush=True)


@_report_system_errors
def _board_files(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration.board_print import write_board_files

    spec = _board(arguments) or BoardSpec()
    for path in write_board_files(arguments.out, spec, margin_mm=arguments.margin_mm,
                                  thickness_mm=arguments.thickness_mm, inlay_mm=arguments.inlay_mm,
                                  overwrite=arguments.overwrite):
        print(f"saved {path}")
    print('Print at 100 % ("actual size"). Do not use "fit to page".')
    print("Measure several squares of the print. Give the size of one square to the calibration commands "
          "with --square-mm.")
    return 0


@_report_system_errors
def _lens_capture(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration import lens

    if arguments.add is not None:
        _refuse_options(arguments, "--add", "focus_levels", "squares", "square_mm", "marker_mm", "dictionary")
    board = _board(arguments)
    _warn_about_work_tree(arguments.state)
    with Camera.open(arguments.device) as camera:
        try:
            folder = lens.capture_views(camera, board=board, state=arguments.state, add_to=arguments.add,
                                        focus=arguments.focus, focus_levels=arguments.focus_levels,
                                        views=arguments.views, port=arguments.port,
                                        open_browser=not arguments.no_open, seconds=arguments.seconds)
        finally:
            # A stop during the focus search leaves the focus at the level of that moment.
            _report_focus(camera)
    return _solve_lens(folder, arguments.state, force=False)


@_report_system_errors
def _lens_solve(arguments: argparse.Namespace) -> int:
    _warn_about_work_tree(arguments.state)
    return _solve_lens(arguments.folder, arguments.state, arguments.force)


def _solve_lens(folder: Path, state: str | None, force: bool) -> int:
    from obsbot_tiny2.calibration import lens

    result = lens.solve_session(folder)
    print(lens.describe_lens(result))
    if result["passed"] or force:
        print(f"installed: {lens.install_lens(result, state)}")
    else:
        print(f"not installed. To add views: {calibrate_command(state)} lens capture --add {folder}")
    return 0 if result["passed"] else 1


@_report_system_errors
def _lens_focus(arguments: argparse.Namespace) -> int:
    with Camera.open(arguments.device) as camera:
        camera.set_focus(arguments.level)
    print("focus: automatic" if arguments.level is None else f"focus: locked at level {arguments.level}")
    return 0


@_report_system_errors
def _floor_mark(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration import floor

    if arguments.resume is not None:
        _refuse_options(arguments, "--resume", "lens", "height", "inverted", "picture_rotated", "pan_sign", "tilt_sign")
    board = _board(arguments)
    _warn_about_work_tree(arguments.state)
    rotated = None if arguments.picture_rotated is None else arguments.picture_rotated == "yes"
    with Camera.open(arguments.device) as camera:
        floor.mark_floor(camera, lens=arguments.lens, state=arguments.state, resume=arguments.resume,
                         height_m=arguments.height, inverted=bool(arguments.inverted), picture_rotated=rotated,
                         pan_sign=arguments.pan_sign or 1.0, tilt_sign=arguments.tilt_sign or 1.0, board=board,
                         port=arguments.port, open_browser=not arguments.no_open, seconds=arguments.seconds)
    return 0


@_report_system_errors
def _floor_solve(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration import floor

    _warn_about_work_tree(arguments.state)
    result = floor.solve_session(arguments.folder, offset_state=state_folder(arguments.state))
    print(floor.describe_floor(result))
    if result["passed"] or arguments.force:
        print(f"installed: {floor.install_floor(result, arguments.state)}")
    else:
        print(f"not installed. To correct the marks: {calibrate_command(arguments.state)} floor mark "
              f"--resume {arguments.folder}")
    return 0 if result["passed"] else 1


@_report_system_errors
def _offset_capture(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration import offset

    board = _board(arguments)
    _warn_about_work_tree(arguments.state)
    with Camera.open(arguments.device) as camera:
        print("The camera moves now. Do not touch the board or the camera base.", flush=True)
        try:
            folder = offset.capture_views(camera, lens=arguments.lens, board=board, state=arguments.state,
                                          views=arguments.views, picture_rotated=arguments.picture_rotated,
                                          pan_sign=arguments.pan_sign, tilt_sign=arguments.tilt_sign)
        finally:
            _report_focus(camera)
    return _solve_offset(folder, arguments.state, force=False)


@_report_system_errors
def _offset_solve(arguments: argparse.Namespace) -> int:
    _warn_about_work_tree(arguments.state)
    return _solve_offset(arguments.folder, arguments.state, arguments.force)


def _solve_offset(folder: Path, state: str | None, force: bool) -> int:
    from obsbot_tiny2.calibration import offset

    result = offset.solve_session(folder)
    print(offset.describe_offset(result))
    if not (result["passed"] or force):
        print("not installed. Correct the conditions, then capture again")
        return 1
    print(f"installed: {offset.install_offset(result, state)} (this calibration is a technical preview)")
    floor = read_json(floor_path(state)) if floor_path(state).exists() else {}
    if isinstance(floor.get("mount"), dict) and offset.is_floor_out_of_date(floor, offset.LensOffset.from_dict(result)):
        source = state_folder(state) / "floor" / str(floor.get("session", "<folder>"))
        advice = offset.floor_advice(floor, result["lens"], source, state=state)
        print(f"The installed floor calibration does not use this offset. {advice}")
    return 0 if result["passed"] else 1


@_report_system_errors
def _offset_compare(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration import offset

    results = [offset.solve_session(folder) for folder in (arguments.first, arguments.second)]
    for folder, result in zip((arguments.first, arguments.second), results, strict=True):
        if result["passed"]:
            continue
        message = f"the result of {folder} does not pass: {'; '.join(result['problems'])}"
        if not result["can_compare"]:
            raise CalibrationError(message)
        print(f"{message}. This can be an error of the lens calibration")
    comparison = offset.compare_offsets(*results)
    print(offset.describe_comparison(comparison))
    return 0 if comparison["agrees"] and all(result["passed"] for result in results) else 1


@_report_system_errors
def _offset_show(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration import offset

    path = offset_path(arguments.state)
    print(offset.describe_offset(read_json(path, offset.OFFSET_FORMAT)))
    print(f"file: {path}")
    return 0


@_report_system_errors
def _homography(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration.homography import compute_homography, save_homography

    points = read_json(arguments.points)
    try:
        pixels, floor_points = ([(float(x), float(y)) for x, y in points[name]] for name in ("pixels", "floor"))
        width, height = points.get("image_size", arguments.image_size)
    except (KeyError, TypeError, ValueError) as error:
        raise CalibrationError(f"the points in {arguments.points} are not correct: {error}") from error
    out = arguments.out
    if out is None:
        _warn_about_work_tree(arguments.state)
        out = homography_path(arguments.state)
    save_homography(out, compute_homography(pixels, floor_points), (width, height), pose=points.get("pose"))
    print(f"saved {out} for {width}x{height} pictures")
    return 0


@_report_system_errors
def _check_gimbal(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.calibration.lens import load_lens
    from obsbot_tiny2.calibration.model import board_distances, gimbal_check
    from obsbot_tiny2.calibration.offset import load_offset
    from obsbot_tiny2.calibration.state import lens_path

    lens = load_lens(arguments.lens or lens_path(arguments.state))
    sweep = read_json(arguments.sweep)
    offset = load_offset(arguments.state, lens)
    near_board = "A lens offset of some centimetres can cause a difference of about 2 % at 1.5 m, and 6 % at 0.5 m."
    values: dict[str, Any] = {}
    if offset is None:
        print(f"The check uses no lens offset. {near_board} Use a board 3 m away or more, or do the offset "
              f"calibration: {calibrate_command(arguments.state)} offset capture")
    else:
        try:
            board = _board(arguments) or (BoardSpec.from_dict(sweep["board"]) if "board" in sweep else None)
            if board is None:
                raise ValueError('the board is not known; give --square-mm, or add the key "board" to the sweep file')
            values = {"distances": board_distances(lens, sweep, board), "lens_offset_m": offset.lens_offset_m,
                      "correction": offset.correction}
            print("The check uses the installed lens offset. The distance of the board is "
                  f"{statistics.median(values['distances']):.2f} m.")
            print("The offset is from the same lens, so it can hide a lens error. For a better check, use a board "
                  "3 m away or more.")
        except (KeyError, TypeError, ValueError) as error:
            print(f"The check does not use the installed lens offset: {error}. {near_board} Without the offset, "
                  "use a board 3 m away or more.")

    result = gimbal_check(lens, sweep, **values)
    print(f"difference between the board directions with this lens: {result.spread_degrees:.3f} degrees")
    print(f"best focal length scale: {result.best_scale:.3f} (difference {result.best_spread_degrees:.3f} degrees)")
    if result.agrees:
        print("PASS")
        return 0
    print(f"NOT GOOD: the best focal length is different by {(result.best_scale - 1) * 100:+.1f} %")
    return 1
