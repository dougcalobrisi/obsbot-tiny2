"""Commands of `obsbot-tiny2` that control the camera. See `obsbot_tiny2.cli`."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys

from obsbot_tiny2.camera import Camera, Exposure, Focus
from obsbot_tiny2.errors import ObsbotError
from obsbot_tiny2.presets import PresetStore, PtzController, camera_preset_store, default_preset_path
from obsbot_tiny2.transports.base import CameraInfo


def open_camera(device: str | None) -> Camera:
    """Open the camera for a command."""
    return Camera.open(device)


def _print_json(value: object) -> None:
    print(json.dumps(value, indent=2))


def _pose_text(pan_degrees: float, tilt_degrees: float) -> str:
    return f"pan {pan_degrees:.2f}, tilt {tilt_degrees:.2f}"


def _focus_text(focus: Focus) -> str:
    return "auto" if focus.auto else str(focus.level)


def _exposure_text(exposure: Exposure) -> str:
    mode = {None: "not reported", True: "auto", False: "manual"}[exposure.auto]
    time_text = "not reported" if exposure.exposure_ms is None else f"{exposure.exposure_ms:g} ms"
    gain = "not reported" if exposure.gain is None else str(exposure.gain)
    return f"{mode}, time {time_text}, gain {gain}"


def _list(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2.discovery import list_cameras

    cameras = list_cameras()
    if arguments.json:
        _print_json([dataclasses.asdict(camera) for camera in cameras])
    elif not cameras:
        print("no OBSBOT camera is connected")
    else:
        for camera in cameras:
            serial = f"  serial {camera.serial_number}" if camera.serial_number else ""
            port = f"  port {camera.port}" if camera.port not in (None, camera.device) else ""
            print(f"{camera.device}  {camera.name}{serial}{port}")
    return 0


def _status(arguments: argparse.Namespace) -> int:
    with open_camera(arguments.device) as camera:
        info = camera.info
        pose = camera.read_pose()
        zoom = camera.get_zoom()
        focus = camera.get_focus()
        exposure = camera.read_exposure()
        ai_on = [name for name, value in camera.read_ai().items() if value]
    if arguments.json:
        _print_json({"model": info.model, "device": info.device, "pose": dataclasses.asdict(pose), "zoom": zoom,
                     "focus": dataclasses.asdict(focus), "exposure": dataclasses.asdict(exposure), "ai_on": ai_on})
        return 0
    print(f"model:    {info.model} ({info.device})")
    print(f"pose:     {_pose_text(pose.pan_degrees, pose.tilt_degrees)}")
    print(f"zoom:     {zoom}")
    print(f"focus:    {_focus_text(focus)}")
    print(f"exposure: {_exposure_text(exposure)}")
    print(f"AI on:    {', '.join(ai_on) or 'none'}")
    return 0


def _pose(arguments: argparse.Namespace) -> int:
    with open_camera(arguments.device) as camera:
        pose = camera.read_pose()
    if arguments.json:
        _print_json(dataclasses.asdict(pose))
    else:
        print(_pose_text(pose.pan_degrees, pose.tilt_degrees))
    return 0


# A pose this far from the target after a wait means that the camera ignored the move command.
_LOST_MOVE_DEGREES = 2.0


def _move(arguments: argparse.Namespace) -> int:
    pan, tilt = arguments.pan, arguments.tilt
    if pan is None and tilt is None:
        raise ValueError("give --pan, --tilt or the two")
    with open_camera(arguments.device) as camera:
        try:
            if arguments.relative:
                # An offset starts from a pose at which the gimbal is still.
                start = camera.wait_until_still()
                pan = None if pan is None else start.pan_degrees + pan
                tilt = None if tilt is None else start.tilt_degrees + tilt
            camera.move_to(pan, tilt)
            if arguments.wait:
                pose = camera.wait_until_still()
                print(_pose_text(pose.pan_degrees, pose.tilt_degrees))
                # The camera gives no answer to a move command. Compare the pose with the target.
                if ((pan is not None and abs(pose.pan_degrees - pan) > _LOST_MOVE_DEGREES)
                        or (tilt is not None and abs(pose.tilt_degrees - tilt) > _LOST_MOVE_DEGREES)):
                    print("obsbot-tiny2: the camera did not go to the target. Send the command again.",
                          file=sys.stderr)
                    return 1
        except TimeoutError as error:
            print(f"obsbot-tiny2: {error}", file=sys.stderr)
            return 1
    return 0


def _zoom(arguments: argparse.Namespace) -> int:
    with open_camera(arguments.device) as camera:
        if arguments.level is not None:
            camera.set_zoom(arguments.level)
            return 0
        zoom = camera.get_zoom()
    if arguments.json:
        _print_json({"zoom": zoom})
    else:
        print(zoom)
    return 0


def _focus_level(text: str) -> int | str:
    if text == "auto":
        return text
    try:
        return int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not an integer or 'auto'") from None


def _focus(arguments: argparse.Namespace) -> int:
    with open_camera(arguments.device) as camera:
        if arguments.level is not None:
            camera.set_focus(None if arguments.level == "auto" else arguments.level)
            return 0
        focus = camera.get_focus()
    if arguments.json:
        _print_json(dataclasses.asdict(focus))
    else:
        print(_focus_text(focus))
    return 0


def _ai_status(arguments: argparse.Namespace) -> int:
    with open_camera(arguments.device) as camera:
        state = camera.read_ai()
    if arguments.json:
        _print_json(state)
    else:
        for name, value in state.items():
            print(f"{name}: {'on' if value else 'off'}")
    return 0


def _ai_off(arguments: argparse.Namespace) -> int:
    with open_camera(arguments.device) as camera:
        was_on = camera.disable_ai()
    print(f"set to off: {', '.join(was_on)}" if was_on else "all AI features were off")
    return 0


def _ai_on(arguments: argparse.Namespace) -> int:
    from obsbot_tiny2 import protocol

    if not arguments.features:
        print("give one or more of these features:")
        for name in protocol.FEATURES_WITH_ON_COMMAND:
            print(f"  {name}")
        return 0
    with open_camera(arguments.device) as camera:
        was_off = camera.enable_ai(*arguments.features)
    print(f"set to on: {', '.join(was_off)}" if was_off else "these AI features were on")
    return 0


def _preset_store(arguments: argparse.Namespace, camera: CameraInfo | None = None) -> PresetStore:
    """Get the store of the selected camera. `camera` is the open camera, if the command has one."""
    if arguments.presets_file:
        return PresetStore(arguments.presets_file)
    from obsbot_tiny2 import discovery

    if camera is None:
        try:
            cameras = discovery.list_cameras()
        except ObsbotError:
            cameras = []
        # Without a connected camera, the commands use the default file.
        if not cameras:
            return PresetStore(default_preset_path())
        camera = discovery.find_camera(cameras, arguments.device)
    return camera_preset_store(camera, discovery.list_cameras)


def _preset_list(arguments: argparse.Namespace) -> int:
    presets = _preset_store(arguments).presets
    if arguments.json:
        _print_json([{"name": preset.name, **preset.pose.to_json()} for preset in presets])
    elif not presets:
        print("there are no presets")
    else:
        for preset in presets:
            print(f"{preset.name}: {_pose_text(preset.pose.pan, preset.pose.tilt)}, zoom {preset.pose.zoom}")
    return 0


def _preset_save(arguments: argparse.Namespace) -> int:
    with open_camera(arguments.device) as camera:
        PtzController(camera, _preset_store(arguments, camera.info)).save_preset(arguments.name, source="command line")
    print(f"saved preset {arguments.name!r}")
    return 0


def _preset_go(arguments: argparse.Namespace) -> int:
    with open_camera(arguments.device) as camera:
        controller = PtzController(camera, _preset_store(arguments, camera.info))
        controller.recall_preset(arguments.name, source="command line")
    print(f"the camera moves to preset {arguments.name!r}")
    return 0


def _preset_delete(arguments: argparse.Namespace) -> int:
    # This command does not use the camera.
    _preset_store(arguments).delete_preset(arguments.name)
    print(f"deleted preset {arguments.name!r}")
    return 0


def _add_command(subparsers: argparse._SubParsersAction, name: str, help_text: str,
                 **options: object) -> argparse.ArgumentParser:
    return subparsers.add_parser(name, help=help_text, description=help_text, **options)


def _add_json_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="print the result as JSON")


def _add_group(subparsers: argparse._SubParsersAction, name: str, help_text: str) -> argparse._SubParsersAction:
    """Add a command that has subcommands. Without a subcommand, it prints its help."""
    parser = _add_command(subparsers, name, help_text)

    def print_help(arguments: argparse.Namespace) -> int:
        parser.print_help()
        return 2

    parser.set_defaults(handler=print_help)
    return parser.add_subparsers(metavar="ACTION")


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add the commands of this module."""
    parser = _add_command(subparsers, "list", "List the connected cameras.")
    _add_json_option(parser)
    parser.set_defaults(handler=_list)

    parser = _add_command(subparsers, "status", "Show the model, pose, zoom, focus, exposure and AI features.")
    _add_json_option(parser)
    parser.set_defaults(handler=_status)

    parser = _add_command(subparsers, "pose", "Show the pan and the tilt in degrees.")
    _add_json_option(parser)
    parser.set_defaults(handler=_pose)

    parser = _add_command(subparsers, "move", "Move the gimbal.")
    parser.add_argument("--pan", type=float, metavar="D", help="pan in degrees; positive is to the camera's left")
    parser.add_argument("--tilt", type=float, metavar="D", help="tilt in degrees; positive is up")
    parser.add_argument("--relative", action="store_true", help="add the values to the current pose")
    parser.add_argument("--wait", action="store_true", help="wait until the gimbal is still, then show the pose")
    parser.set_defaults(handler=_move)

    parser = _add_command(subparsers, "zoom", "Show or set the zoom level.")
    parser.add_argument("level", type=int, nargs="?", metavar="LEVEL", help="0 (widest) to 100")
    _add_json_option(parser)
    parser.set_defaults(handler=_zoom)

    parser = _add_command(subparsers, "focus", "Show or set the focus.")
    parser.add_argument("level", type=_focus_level, nargs="?", metavar="LEVEL",
                        help="0 to 100 to lock the focus, or `auto`")
    _add_json_option(parser)
    parser.set_defaults(handler=_focus)

    actions = _add_group(subparsers, "ai", "Show, stop or start the AI features of the camera.")
    parser = _add_command(actions, "status", "Show which AI features are on.")
    _add_json_option(parser)
    parser.set_defaults(handler=_ai_status)
    parser = _add_command(actions, "off", "Set all AI features to off. The camera stores these settings.")
    parser.set_defaults(handler=_ai_off)
    parser = _add_command(actions, "on", "Set AI features to on. The camera can then move without a command. "
                                         "The camera stores these settings.")
    parser.add_argument("features", metavar="FEATURE", nargs="*",
                        help="the name of a feature, in quotation marks; without a name, list the features")
    parser.set_defaults(handler=_ai_on)

    presets_file = argparse.ArgumentParser(add_help=False)
    presets_file.add_argument("--presets-file", metavar="FILE",
                              help="one file for all cameras (default: the preset file of the camera)")
    actions = _add_group(subparsers, "preset", "Save and use named poses.")
    parser = _add_command(actions, "list", "List the presets.", parents=[presets_file])
    _add_json_option(parser)
    parser.set_defaults(handler=_preset_list)
    for name, help_text, handler in (
            ("save", "Save the current pose and zoom as a preset.", _preset_save),
            ("go", "Move to a preset.", _preset_go),
            ("delete", "Delete a preset.", _preset_delete)):
        parser = _add_command(actions, name, help_text, parents=[presets_file])
        parser.add_argument("name", metavar="NAME", help="the name of the preset")
        parser.set_defaults(handler=handler)
