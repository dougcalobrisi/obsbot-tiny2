"""Tests of the commands `capture`, `burst` and `calibrate`. Most tests do not need the vision extra."""

import inspect
import json
import subprocess
import sys
import time

import pytest

from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.camera import Camera
from obsbot_tiny2.cli import build_parser, main, vision
from obsbot_tiny2.testing import FakeCamera

POINTS = {"pixels": [[400, 200], [880, 210], [1200, 700], [90, 690]], "floor": [[-1, 6], [1, 6], [1, 2], [-1, 2]]}


@pytest.fixture
def camera(monkeypatch):
    fake = FakeCamera()
    devices = []

    def open_fake(device=None):
        devices.append(device)
        return fake

    monkeypatch.setattr(Camera, "open", open_fake)
    fake.devices = devices
    return fake


def test_the_commands_do_not_import_the_vision_packages():
    program = """
import sys
sys.modules["numpy"] = sys.modules["cv2"] = None
from obsbot_tiny2.cli import build_parser, main
from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.camera import Camera
from obsbot_tiny2.testing import FakeCamera
Camera.open = lambda device=None: FakeCamera()
build_parser().format_help()
for command in (["capture", "x.jpg"], ["burst", "x", "--count", "2"], ["calibrate", "lens", "capture"],
                ["calibrate", "lens", "solve", "x"],
                ["calibrate", "floor", "mark"], ["calibrate", "floor", "solve", "x"],
                ["calibrate", "offset", "capture"], ["calibrate", "offset", "solve", "x"],
                ["calibrate", "check-gimbal", "x"], ["calibrate", "board"]):
    assert main(command) == 1, command
assert main(["calibrate", "lens", "focus", "auto"]) == 0
"""
    result = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stderr.count('Install it with: pip install "obsbot-tiny2[vision]"') == 10


@pytest.mark.parametrize("command", [["capture"], ["burst"], ["record"],
                                     ["calibrate"], ["calibrate", "lens", "capture"],
                                     ["calibrate", "floor", "mark"], ["calibrate", "offset", "capture"],
                                     ["calibrate", "offset", "show"], ["calibrate", "homography"],
                                     ["calibrate", "check-gimbal"], ["calibrate", "board"]])
def test_help(command, capsys):
    with pytest.raises(SystemExit) as stop:
        main([*command, "--help"])
    assert stop.value.code == 0
    assert "usage: obsbot-tiny2" in capsys.readouterr().out


@pytest.mark.parametrize("command", [["calibrate"], ["calibrate", "lens"], ["calibrate", "homography"],
                                     ["calibrate", "lens", "focus", "far"],
                                     ["calibrate", "lens", "capture", "--focus-levels", "1,x"],
                                     ["calibrate", "lens", "capture", "--focus", "1", "--focus-levels", "2"],
                                     ["calibrate", "lens", "capture", "--squares", "9"],
                                     ["calibrate", "homography", "--points", "x", "--image-size", "0,1"]])
def test_refuses_incorrect_arguments(command):
    with pytest.raises(SystemExit) as stop:
        main(command)
    assert stop.value.code == 2


def test_homography(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "points.json").write_text(json.dumps(POINTS))
    assert main(["calibrate", "--state", "state", "homography", "--points", "points.json",
                 "--image-size", "1920,1080"]) == 0
    assert main(["calibrate", "homography", "--points", "points.json", "--out", "other.json"]) == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == ["other.json", "points.json", "state"]
    assert capsys.readouterr().err == ""
    result = json.loads((tmp_path / "state" / "homography.json").read_text())
    assert result["image_size"] == [1920, 1080]
    assert result["homography"][2][2] == 1.0
    (tmp_path / "points.json").write_text(json.dumps({**POINTS, "floor": [1]}))
    assert main(["calibrate", "homography", "--points", "points.json"]) == 1
    assert main(["calibrate", "homography", "--points", "missing.json"]) == 1
    assert "there is no file missing.json" in capsys.readouterr().err


def test_warns_about_a_state_folder_in_a_work_tree(tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    (tmp_path / "points.json").write_text(json.dumps(POINTS))
    assert main(["calibrate", "--state", str(tmp_path / "state"), "homography", "--points",
                 str(tmp_path / "points.json")]) == 0
    output = capsys.readouterr()
    assert "warning: the state folder" in output.err
    assert "warning" not in output.out


@pytest.mark.parametrize("error", [TimeoutError("the gimbal still moves"), PermissionError(13, "not permitted"),
                                   TimeoutError()])
def test_system_errors_give_one_line(camera, capsys, error):
    camera.failure = error
    assert main(["calibrate", "lens", "focus", "7"]) == 1
    assert capsys.readouterr().err == f"obsbot-tiny2: {str(error) or 'TimeoutError'}\n"


@pytest.mark.vision
def test_a_failed_lens_capture_gives_one_line_and_the_focus_level(camera, tmp_path, monkeypatch, capsys):
    pytest.importorskip("cv2")
    from obsbot_tiny2.calibration import lens

    def fail(camera, **options):
        camera.set_focus(7)
        raise PermissionError(13, "not permitted")

    monkeypatch.setattr(lens, "capture_views", fail)
    assert main(["calibrate", "--state", str(tmp_path), "lens", "capture", "--no-open"]) == 1
    output = capsys.readouterr()
    assert output.err == "obsbot-tiny2: [Errno 13] not permitted\n"
    assert "The focus stays locked at level 7." in output.out


@pytest.mark.vision
@pytest.mark.parametrize("options", [["floor", "mark", "--resume", "x", "--inverted"],
                                     ["floor", "mark", "--resume", "x", "--pan-sign", "1"],
                                     ["floor", "mark", "--resume", "x", "--height", "2"],
                                     ["lens", "capture", "--add", "x", "--squares", "9x7"],
                                     ["lens", "capture", "--add", "x", "--focus-levels", "1,2"]])
def test_refuses_options_that_an_earlier_session_ignores(camera, capsys, options):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    assert main(["calibrate", *options]) == 1
    assert f"you cannot use {options[4]} with {options[2]}" in capsys.readouterr().err
    assert camera.devices == []


def test_lens_focus(camera, capsys):
    assert main(["--device", "fake", "calibrate", "lens", "focus", "7"]) == 0
    assert (camera.focus.level, camera.closed, camera.devices) == (7, True, ["fake"])
    assert "level 7" in capsys.readouterr().out


@pytest.mark.vision
def test_capture_saves_a_picture(camera, tmp_path, monkeypatch, capsys):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    from obsbot_tiny2 import capture as capture_module

    calls = []

    class Video(capture_module.Capture):
        def read(self):
            return np.full((self.height, self.width, 3), 90, np.uint8)

        def close(self):
            calls.append("closed")

    def open_fake(selected, width, height):
        calls.append(selected)
        return Video(width, height, 1.0)

    monkeypatch.setattr(capture_module, "open_capture", open_fake)
    file = tmp_path / "picture.png"
    assert main(["capture", str(file), "--width", "640", "--height", "360", "--wait", "0"]) == 0
    assert cv2.imread(str(file)).shape == (360, 640, 3)
    assert calls == [camera, "closed"]
    assert camera.closed
    for wrong in (tmp_path / "picture.unknown", tmp_path / "missing" / "picture.png"):
        assert main(["capture", str(wrong), "--wait", "0"]) == 1
        assert "cannot write" in capsys.readouterr().err


@pytest.mark.vision
def test_burst_saves_pictures_and_warns_about_a_work_tree(camera, tmp_path, monkeypatch, capsys):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from obsbot_tiny2 import capture as capture_module

    class Video(capture_module.Capture):
        def _wait(self):
            time.sleep(0.01)
            self._deliver(np.zeros((self.height, self.width, 3), np.uint8), time.monotonic())

        def close(self):
            pass

    monkeypatch.setattr(capture_module, "_BURST_TOLERANCE_SECONDS", 5.0)      # The test computer can be slow.
    monkeypatch.setattr(capture_module, "open_capture", lambda selected, width, height: Video(width, height, 1.0))
    (tmp_path / ".git").mkdir()
    command = ["burst", str(tmp_path / "burst"), "--count", "3", "--interval", "0.02", "--wait", "0"]
    assert main([*command, "--width", "64", "--height", "36"]) == 0
    output = capsys.readouterr()
    assert "saved 3 pictures" in output.out and "git work tree" in output.err
    document = json.loads((tmp_path / "burst" / "burst.json").read_text())
    assert (document["width"], document["interval_seconds"], len(document["pictures"])) == (64, 0.02, 3)
    assert main(command) == 1                       # The folder is not empty now.
    assert "not an empty folder" in capsys.readouterr().err


@pytest.mark.vision
def test_check_gimbal(tmp_path, capsys):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from obsbot_tiny2.calibration.model import CameraModel, Mount
    from obsbot_tiny2.camera import Pose

    def make_lens(focal):
        return {"format": 1, "image_size": [3840, 2160], "distortion": [0.0] * 5,
                "camera_matrix": [[focal, 0.0, 1920.0], [0.0, focal, 1080.0], [0.0, 0.0, 1.0]]}

    model, views = CameraModel(make_lens(3000.0), Mount(height_m=2.5)), []
    for pan, tilt in ((0, -25), (20, -25), (-20, -20), (10, -33)):
        views.append({"pan": pan, "tilt": tilt, "corners": model.floor_to_pixel([[0, 5]], Pose(pan, tilt)).tolist()})
    sweep, lens = tmp_path / "sweep.json", tmp_path / "lens.json"
    sweep.write_text(json.dumps({"views": views}))
    command = ["calibrate", "--state", str(tmp_path), "check-gimbal", str(sweep)]
    lens.write_text(json.dumps(make_lens(3000.0)))
    assert main(command) == 0
    assert "PASS" in capsys.readouterr().out
    lens.write_text(json.dumps(make_lens(3000.0 / 1.05)))
    assert main([*command, str(lens)]) == 1
    assert "different by +5.0 %" in capsys.readouterr().out


@pytest.mark.vision
@pytest.mark.parametrize(("passed", "force", "code", "installed"), [
    (True, False, 0, True), (False, False, 1, False), (False, True, 1, True)])
def test_solve_installs_only_a_good_result(tmp_path, monkeypatch, capsys, passed, force, code, installed):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from obsbot_tiny2.calibration import floor, lens, offset

    values = {"format": 1, "passed": passed, "lens_offset_m": [0, 0, 0],
              "correction": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}
    for kind, module in (("lens", lens), ("offset", offset), ("floor", floor)):
        monkeypatch.setattr(module, "solve_session", lambda folder, **options: values)
        monkeypatch.setattr(module, f"describe_{kind}", lambda result: "report")
        options = ["--force"] if force else []
        assert main(["calibrate", "--state", str(tmp_path), kind, "solve", "folder", *options]) == code
        assert (tmp_path / f"{kind}.json").exists() is installed
        assert ("not installed" in capsys.readouterr().out) is not installed


@pytest.mark.vision
def test_the_options_agree_with_the_functions(camera, tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from obsbot_tiny2.calibration import floor, lens, offset

    calls = {}
    signatures = {}
    for module, function in ((lens, "capture_views"), (floor, "mark_floor"), (offset, "capture_views")):
        name = "capture_offset" if module is offset else function
        signatures[name] = inspect.signature(getattr(module, function))

        def record(*arguments, _name=name, **options):
            calls[_name] = signatures[_name].bind(*arguments, **options).arguments
            return tmp_path

        monkeypatch.setattr(module, function, record)
    monkeypatch.setattr(lens, "solve_session", lambda folder: {"passed": False})
    monkeypatch.setattr(lens, "describe_lens", lambda result: "report")
    monkeypatch.setattr(offset, "solve_session", lambda folder: {"passed": False})
    monkeypatch.setattr(offset, "describe_offset", lambda result: "report")

    assert main(["calibrate", "offset", "capture"]) == 1
    assert main(["calibrate", "lens", "capture"]) == 1
    assert main(["calibrate", "floor", "mark"]) == 0
    for name, options in calls.items():
        for option, value in options.items():
            if option != "camera":
                assert value == signatures[name].parameters[option].default, (name, option)
    assert vision.DEFAULT_FOCUS_LEVELS == lens.FOCUS_LEVELS

    assert main(["calibrate", "lens", "capture", "--focus-levels", "20,30", "--squares", "6x5"]) == 1
    assert calls["capture_views"]["focus_levels"] == (20, 30)
    assert calls["capture_views"]["board"] == BoardSpec(6, 5)

    assert main(["calibrate", "floor", "mark", "--inverted", "--picture-rotated", "no", "--pan-sign", "-1",
                 "--height", "2.5", "--squares", "8x6", "--square-mm", "30", "--no-open"]) == 0
    options = calls["mark_floor"]
    assert (options["inverted"], options["picture_rotated"], options["pan_sign"]) == (True, False, -1.0)
    assert (options["height_m"], options["open_browser"]) == (2.5, False)
    assert options["board"] == BoardSpec(8, 6, 30.0, 22.5)


def test_capture_default_size():
    arguments = build_parser().parse_args(["capture", "x.jpg"])
    assert (arguments.width, arguments.height) == (1280, 720)


@pytest.mark.vision
def test_board_writes_the_files_of_the_default_board(tmp_path, monkeypatch, capsys):
    pytest.importorskip("cv2")
    monkeypatch.chdir(tmp_path)
    assert main(["calibrate", "board"]) == 0
    names = ["charuco-9x7-25mm" + suffix for suffix in (".pdf", ".svg", ".png", ".json", "-black.stl", "-white.stl")]
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(names)
    output = capsys.readouterr().out
    assert all(name in output for name in names)
    assert "100 %" in output and "--square-mm" in output


@pytest.mark.vision
def test_board_uses_the_board_options(tmp_path):
    pytest.importorskip("cv2")
    out = tmp_path / "board"
    assert main(["calibrate", "board", "--out", str(out), "--squares", "7x5", "--square-mm", "30",
                 "--dictionary", "DICT_5X5_50", "--margin-mm", "10", "--thickness-mm", "3", "--inlay-mm", "0.4"]) == 0
    description = json.loads((out / "charuco-7x5-30mm-DICT_5X5_50-margin10mm.json").read_text())
    # The same values as the calibration commands use for these options.
    assert BoardSpec.from_dict(description["board"]) == BoardSpec(7, 5, 30.0, 22.5, "DICT_5X5_50")
    assert (description["plate_mm"], description["inlay_mm"]) == ([230.0, 170.0, 3.0], 0.4)


@pytest.mark.vision
def test_board_that_cannot_be_made_gives_one_line(tmp_path, capsys):
    pytest.importorskip("cv2")
    assert main(["calibrate", "board", "--out", str(tmp_path / "board"), "--squares", "13x9"]) == 1
    assert capsys.readouterr().err.startswith("obsbot-tiny2: a 13x9 board needs 58 markers")
    assert not (tmp_path / "board").exists()


@pytest.mark.vision
def test_board_does_not_replace_a_different_file(tmp_path, capsys):
    pytest.importorskip("cv2")
    command = ["calibrate", "board", "--out", str(tmp_path)]
    assert main(command) == 0
    assert main([*command, "--inlay-mm", "0.4"]) == 1
    assert "--overwrite" in capsys.readouterr().err
    assert main([*command, "--inlay-mm", "0.4", "--overwrite"]) == 0


@pytest.mark.vision
@pytest.mark.parametrize("size", ["0", "-3", "nan", "inf"])
def test_board_refuses_an_incorrect_square_size(tmp_path, capsys, size):
    pytest.importorskip("cv2")
    assert main(["calibrate", "board", "--out", str(tmp_path), "--square-mm", size]) == 1
    assert capsys.readouterr().err == "obsbot-tiny2: the square size must be more than 0\n"


@pytest.mark.vision
def test_check_gimbal_uses_the_installed_lens_offset(tmp_path, capsys):
    """A lens 24 mm in front of the gimbal axes and a board at 1.5 m. The lens calibration is correct."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from obsbot_tiny2.calibration.model import CameraModel, Mount
    from obsbot_tiny2.camera import Pose

    lens = {"format": 1, "image_size": [3840, 2160], "distortion": [-0.05, 0.04, 0.0009, -0.0007, -0.02],
            "camera_matrix": [[3000.0, 0.0, 1935.0], [0.0, 2996.0, 1064.0], [0.0, 0.0, 1.0]]}
    spec, offset = BoardSpec(), (0.0, 0.0, 0.024)
    model = CameraModel(lens, Mount(height_m=1.0, lens_offset_m=offset))
    number = np.arange(spec.corner_count)
    column, row = number % spec.corners_across, number // spec.corners_across
    board = np.column_stack([(column - column.mean()) * 0.025, np.full(len(number), 1.5),
                             1.0 - (row - row.mean()) * 0.025])
    views = [{"pan": pan, "tilt": tilt, "corners": model.point_to_pixel(board, Pose(pan, tilt)).tolist()}
             for pan, tilt in ((0, 0), (20, 0), (-20, 0), (0, 10), (0, -10))]
    sweep = tmp_path / "sweep.json"
    command = ["calibrate", "--state", str(tmp_path), "check-gimbal", str(sweep)]
    (tmp_path / "lens.json").write_text(json.dumps(lens))
    sweep.write_text(json.dumps({"views": views, "board": spec.to_dict()}))

    assert main(command) == 1
    out = capsys.readouterr().out
    assert "uses no lens offset" in out and "6 % at 0.5 m" in out and "different by +1." in out
    assert f"calibrate --state {tmp_path} offset capture" in out

    (tmp_path / "offset.json").write_text(json.dumps({
        "format": 1, "lens_offset_m": offset, "correction": np.eye(3).tolist(),
        "lens": {name: lens[name] for name in ("image_size", "camera_matrix", "distortion")}}))
    assert main(command) == 0
    out = capsys.readouterr().out
    assert "uses the installed lens offset" in out and "PASS" in out and "2 %" not in out
    assert "distance of the board is 1.48 m." in out and "can hide a lens error" in out

    sweep.write_text(json.dumps({"views": views}))                     # The board is not known.
    assert main(command) == 1
    assert "the board is not known" in capsys.readouterr().out
    assert main([*command, "--square-mm", "25"]) == 0
    capsys.readouterr()
    assert main([*command, "--squares", "7x9"]) == 1                    # The wrong board.
    assert "do not agree with the board" in capsys.readouterr().out
