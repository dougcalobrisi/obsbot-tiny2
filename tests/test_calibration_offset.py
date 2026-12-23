"""Tests of the lens offset calibration with a synthetic lens, a synthetic board and synthetic angle noise."""

import json
import math

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from obsbot_tiny2 import Pose  # noqa: E402
from obsbot_tiny2.calibration import offset as offset_module  # noqa: E402
from obsbot_tiny2.calibration.board import BoardSpec  # noqa: E402
from obsbot_tiny2.calibration.floor import solve_floor  # noqa: E402
from obsbot_tiny2.calibration.lens import BoardDetector  # noqa: E402
from obsbot_tiny2.calibration.model import CameraModel, Mount  # noqa: E402
from obsbot_tiny2.calibration.offset import (  # noqa: E402
    LensOffset,
    angle_ranges,
    capture_views,
    compare_offsets,
    describe_comparison,
    describe_offset,
    install_offset,
    load_offset,
    solve_offset,
    solve_session,
)
from obsbot_tiny2.calibration.state import (  # noqa: E402
    CalibrationError,
    floor_path,
    lens_path,
    offset_path,
    read_json,
    write_json,
)
from obsbot_tiny2.cli import main  # noqa: E402
from obsbot_tiny2.testing import FakeCamera  # noqa: E402

pytestmark = pytest.mark.vision

LENS = {
    "format": 1,
    "image_size": [3840, 2160],
    "camera_matrix": [[3000.0, 0.0, 1935.0], [0.0, 2996.0, 1064.0], [0.0, 0.0, 1.0]],
    "distortion": [-0.05, 0.04, 0.0009, -0.0007, -0.02],
    "standard_deviations": {"fx": 6.0, "fy": 6.0, "cx": 5.0, "cy": 5.0},
    "focus": 4,
}
SMALL_LENS = dict(LENS, image_size=[1280, 720],
                  camera_matrix=[[1000.0, 0.0, 644.0], [0.0, 999.0, 354.0], [0.0, 0.0, 1.0]])
OFFSET = np.array([0.004, -0.012, 0.024])
TURN = np.radians([0.6, -0.4, 0.8])
GRID = [(pan, tilt) for pan in (-21, -10, 0, 10, 21) for tilt in (-10, -3, 4, 10)]


def rotation(vector):
    return cv2.Rodrigues(np.asarray(vector, float))[0]


BOARD_ROTATION = rotation(np.radians([20.0, 25.0, 5.0]))


def lens_frame(pan, tilt, offset=OFFSET, turn=TURN):
    """Return the axes of the lens (columns) and its position, in base axes.

    This function does not use the code of the model. A positive pan turns the camera left. A positive tilt
    turns it up. x is to the right, y is down and z is forward.
    """
    p, t = math.radians(pan), math.radians(tilt)
    forward = np.array([-math.sin(p) * math.cos(t), -math.sin(t), math.cos(p) * math.cos(t)])
    right = np.array([math.cos(p), 0.0, math.sin(p)])
    axes = np.column_stack([right, np.cross(forward, right), forward]) @ rotation(turn)
    return axes, axes @ offset


def see(points, pan, tilt, lens=LENS, **truth):
    """Return the pixels of points in base axes."""
    axes, position = lens_frame(pan, tilt, **truth)
    in_camera = (points - position) @ axes
    assert (in_camera[:, 2] > 0).all()
    return cv2.projectPoints(in_camera, np.zeros(3), np.zeros(3), np.array(lens["camera_matrix"]),
                             np.array(lens["distortion"]))[0].reshape(-1, 2)


def board_points(detector, distance, board_rotation=BOARD_ROTATION):
    corners = np.asarray(detector.board.getChessboardCorners(), float) - [0.1125, 0.0875, 0.0]
    return corners @ board_rotation.T + [0.0, 0.0, distance]


def make_views(detector, poses=GRID, distance=0.7, seed=1, angle_noise=0.2, pixel_noise=0.3,
               board_rotation=BOARD_ROTATION, **truth):
    """Return the views that a camera with a known offset gives."""
    random, points, views = np.random.default_rng(seed), board_points(detector, distance, board_rotation), []
    for pan, tilt in poses:
        pixels = see(points, pan, tilt, **truth)
        pixels = pixels + random.normal(0, pixel_noise, pixels.shape)
        inside = ((pixels > 0) & (pixels < LENS["image_size"])).all(axis=1)
        noise = random.normal(0, angle_noise, 2)
        views.append({"pan": pan + noise[0], "tilt": tilt + noise[1],
                      "corners": {i: tuple(pixel) for i, pixel in enumerate(pixels.tolist()) if inside[i]}})
    return views


@pytest.fixture(scope="module")
def detector():
    return BoardDetector()


@pytest.fixture(scope="module")
def solved(detector):
    return solve_offset(LENS, detector, make_views(detector))


def test_recovers_the_offset_and_the_rotation(solved):
    assert solved["passed"], solved["problems"]
    error = np.array(solved["lens_offset_m"]) - OFFSET
    assert (np.abs(error) < 3 * np.array(solved["standard_deviations"]["lens_offset_m"])).all()
    assert np.abs(error).max() < 0.001
    difference = rotation(TURN).T @ np.array(solved["correction"])
    assert np.degrees(np.linalg.norm(cv2.Rodrigues(difference)[0])) < 0.25
    assert solved["views_dropped"] == []
    # The solution separates the angle noise from the corner noise.
    assert solved["rms_pixels"] == pytest.approx(0.3 * math.sqrt(2), rel=0.1)
    assert solved["angle_rms_degrees"] == pytest.approx(0.2, rel=0.3)
    report = describe_offset(solved)
    assert "PASS" in report
    assert "does not prove the lens calibration" in report
    assert "technical preview" in report


def test_the_noise_uncertainty_is_correct(detector):
    ratios = []
    for seed in range(12):
        result = solve_offset(LENS, detector, make_views(detector, seed=100 + seed, distance=1.0))
        ratios.append((np.array(result["lens_offset_m"]) - OFFSET) / result["standard_deviations"]["noise_m"])
    # The ratio has a standard deviation of 1 if the uncertainty is correct.
    assert 0.6 < math.sqrt(np.mean(np.square(ratios))) < 1.4


def test_the_uncertainty_includes_the_errors_of_the_lens(detector):
    ratios, rotation_ratios = [], []
    for seed in range(8):
        random = np.random.default_rng(seed)
        (fx, _, cx), (_, fy, cy), last = LENS["camera_matrix"]
        scale = 1 + random.normal(0, 6.0 / 3000)
        true_lens = dict(LENS, camera_matrix=[[fx * scale, 0, cx + random.normal(0, 5)],
                                              [0, fy * scale, cy + random.normal(0, 5)], last])
        result = solve_offset(LENS, detector, make_views(detector, seed=seed, lens=true_lens))
        ratios.append((np.array(result["lens_offset_m"]) - OFFSET) / result["standard_deviations"]["lens_offset_m"])
        difference = np.degrees(cv2.Rodrigues(rotation(TURN).T @ np.array(result["correction"]))[0]).ravel()
        rotation_ratios.append(difference / result["standard_deviations"]["correction_degrees"])
    assert 0.5 < math.sqrt(np.mean(np.square(ratios))) < 1.6
    assert 0.5 < math.sqrt(np.mean(np.square(rotation_ratios))) < 1.6


@pytest.mark.parametrize("offset", [(0.0, 0.0, 0.0), (0.002, -0.003, 0.004)], ids=["no offset", "small offset"])
def test_does_not_use_the_mirrored_position_of_the_board(detector, offset):
    # A flat board has two possible positions. If the offset is small, the lens almost does not move. Then the
    # wrong positions agree with each other as well as the correct ones.
    for seed in (0, 4, 13, 15, 19, 22, 25, 37):
        turn = rotation(np.radians(np.random.default_rng(seed).uniform(-40, 40, 3)))
        result = solve_offset(LENS, detector, make_views(detector, distance=1.0, seed=seed, board_rotation=turn,
                                                         offset=np.array(offset)))
        assert result["rms_pixels"] < 0.6, seed


def test_compares_two_distances(detector):
    def solve_both(scale):
        (fx, _, cx), (_, fy, cy), last = LENS["camera_matrix"]
        true_lens = dict(LENS, camera_matrix=[[fx * scale, 0, cx], [0, fy * scale, cy], last])
        return [solve_offset(LENS, detector, make_views(detector, distance=distance, lens=true_lens))
                for distance in (0.5, 1.0)]

    good, bad = solve_both(1.0), solve_both(1.05)
    assert all(result["passed"] for result in good)
    comparison = compare_offsets(*good)
    assert comparison["agrees"]
    assert "agree" in describe_comparison(comparison)
    assert "technical preview" in describe_comparison(comparison)
    comparison = compare_offsets(*bad)
    assert not comparison["agrees"]
    assert "NOT GOOD" in describe_comparison(comparison)
    with pytest.raises(CalibrationError, match="difference of 0.3 m"):
        compare_offsets(good[0], good[0])
    with pytest.raises(CalibrationError, match="same lens"):
        compare_offsets(good[0], {**good[1], "lens": {**good[1]["lens"], "distortion": [0.0] * 5}})
    with pytest.raises(CalibrationError, match="not correct"):
        compare_offsets(good[0], {})


def test_removes_bad_views(detector):
    views = make_views(detector)
    random = np.random.default_rng(5)
    views[3]["pan"] += 4.0
    views[9]["tilt"] -= 2.5
    views[14]["corners"] = {i: (u + random.normal(0, 25), v + random.normal(0, 25))
                            for i, (u, v) in views[14]["corners"].items()}
    result = solve_offset(LENS, detector, views)
    assert result["views_dropped"] == [4, 10, 15]
    assert result["passed"], result["problems"]
    assert np.abs(np.array(result["lens_offset_m"]) - OFFSET).max() < 0.001


def test_accepts_corner_numbers_that_are_turned(detector):
    views, last = make_views(detector), detector.spec.corner_count - 1
    turned = [dict(view, corners={last - i: pixel for i, pixel in view["corners"].items()}) if number % 3 == 0 else view
              for number, view in enumerate(views)]
    expected, result = (solve_offset(LENS, detector, item)["lens_offset_m"] for item in (views, turned))
    assert result == pytest.approx(expected, abs=1e-5)


@pytest.mark.parametrize(("poses", "distance", "reason", "hidden"), [
    ([(pan, 0) for pan in range(-20, 21, 2)], 0.7, "range of the tilt", 1),
    ([(0, tilt) for tilt in range(-10, 11)], 0.7, "range of the pan", 0),
    ([(2 * tilt, tilt) for tilt in range(-10, 11)], 0.7, "change together", None),
    (GRID[::3], 0.7, "only 7 good views", None),
    (GRID, 2.5, "m from the lens (maximum 1.5 m)", None),
], ids=["pan only", "tilt only", "diagonal", "few views", "far board"])
def test_a_bad_sweep_does_not_pass(detector, poses, distance, reason, hidden):
    result = solve_offset(LENS, detector, make_views(detector, poses, distance, angle_noise=0.0))
    assert not result["passed"]
    assert reason in "; ".join(result["problems"])
    assert "NOT GOOD" in describe_offset(result)
    if hidden is not None:
        # One axis: only the offset along that axis has no finite uncertainty.
        infinite = np.isinf(result["standard_deviations"]["lens_offset_m"])
        assert infinite.tolist() == [i == hidden for i in range(3)]


def test_a_wrong_sign_does_not_pass(detector):
    assert not solve_offset(LENS, detector, make_views(detector), pan_sign=-1.0)["passed"]


def test_an_upside_down_camera_with_opposite_signs(detector):
    views = [{"pan": -view["pan"], "tilt": -view["tilt"],
              "corners": {i: (3839 - u, 2159 - v) for i, (u, v) in view["corners"].items()}}
             for view in make_views(detector)]
    result = solve_offset(LENS, detector, views, picture_rotated=True, pan_sign=-1.0, tilt_sign=-1.0)
    assert result["passed"], result["problems"]
    assert np.abs(np.array(result["lens_offset_m"]) - OFFSET).max() < 0.001


def test_refuses_views_without_sufficient_corners(detector):
    views = make_views(detector)
    one_row = [dict(view, corners={i: view["corners"][i] for i in range(8)}) for view in views]
    with pytest.raises(ValueError, match="only 0 views"):
        solve_offset(LENS, detector, one_row)


def test_angle_ranges():
    assert angle_ranges([[0, 0], [30, 0], [0, 12], [30, 12]])[:2] == (30.0, 12.0)
    assert angle_ranges([[0, 0], [20, 10], [40, 20]]) == pytest.approx((40.0, 20.0, 0.0), abs=1e-9)


# ---- The installed result ----

def test_the_model_uses_the_installed_offset(solved, tmp_path):
    write_json(lens_path(tmp_path), LENS)
    write_json(floor_path(tmp_path), {"format": 1, "mount": {"height_m": 1.0}})
    assert load_offset(tmp_path) is None
    before = CameraModel.load(tmp_path)
    assert (before.mount, before.correction) == (Mount(height_m=1.0), None)
    install_offset(solved, tmp_path)
    after = CameraModel.load(tmp_path)
    # The simulation uses base axes: x right, y down, z forward. The room has y forward and z up.
    floor = np.array([[0.1, 0.7], [-0.2, 0.9]])
    points = np.column_stack([floor[:, 0], np.full(2, 1.0), floor[:, 1]])
    for pan, tilt in ((0, -50), (20, -45), (-15, -55)):
        pixels = see(points, pan, tilt)
        good = np.abs(after.pixel_to_floor(pixels, Pose(pan, tilt)) - floor).max()
        assert good < 0.006
        assert np.abs(before.pixel_to_floor(pixels, Pose(pan, tilt)) - floor).max() > 3 * good


def test_an_offset_of_a_different_lens_has_no_effect(solved, tmp_path):
    write_json(lens_path(tmp_path), dict(LENS, distortion=[0.0] * 5))
    write_json(floor_path(tmp_path), {"format": 1, "mount": {"height_m": 1.0}})
    install_offset(solved, tmp_path)
    with pytest.warns(UserWarning, match="different lens calibration"):
        model = CameraModel.load(tmp_path)
    assert (model.mount, model.correction) == (Mount(height_m=1.0), None)


@pytest.mark.parametrize("wrong", [{"lens_offset_m": [1, 2]}, {"lens_offset_m": None}, {"correction": [[1, 0], [0, 1]]},
                                   {"correction": np.diag([1.0, 1.0, -1.0]).tolist()}, {"lens": None}, {"format": 9}])
def test_refuses_a_damaged_offset_file(solved, tmp_path, wrong):
    install_offset({**solved, **wrong}, tmp_path)
    with pytest.raises(CalibrationError):
        load_offset(tmp_path, LENS)


def make_floor_marks(model):
    marks, floor = [], {"A": (-1.0, 3.0), "B": (1.5, 3.5), "C": (-2.0, 7.0), "D": (2.5, 8.0)}
    for name, (x, y) in floor.items():
        pan, tilt = -math.degrees(math.atan2(x, y)), -math.degrees(math.atan2(2.6, math.hypot(x, y)))
        u, v = model.floor_to_pixel([(x, y)], Pose(pan, tilt))[0]
        marks.append({"name": name, "u": u, "v": v, "pan": pan, "tilt": tilt, "zoom": 0, "size": [3840, 2160]})
    return marks, [(a, b, math.dist(floor[a], floor[b])) for a in floor for b in floor if a < b]


def test_a_floor_calibration_and_the_offset_agree(solved, tmp_path):
    offset = LensOffset.from_dict(solved)
    truth = CameraModel(LENS, Mount(height_m=2.6, pitch_degrees=-2.0, lens_offset_m=offset.lens_offset_m),
                        correction=offset.correction)
    marks, distances = make_floor_marks(truth)
    write_json(lens_path(tmp_path), LENS)
    install_offset(solved, tmp_path)

    # A floor calibration without the offset contains a part of the correction. The model must not add it again.
    old = solve_floor(LENS, marks, distances)
    write_json(floor_path(tmp_path), old)
    with pytest.warns(UserWarning, match="does not use the installed lens offset"):
        model = CameraModel.load(tmp_path)
    assert model.correction is None
    assert model.mount == Mount.from_dict(old["mount"])

    new = solve_floor(LENS, marks, distances, offset=load_offset(tmp_path, LENS))
    write_json(floor_path(tmp_path), new)
    model = CameraModel.load(tmp_path)
    assert model.correction == pytest.approx(offset.correction)
    assert model.mount.pitch_degrees == pytest.approx(-2.0, abs=0.01)
    assert model.mount.height_m == pytest.approx(2.6, abs=0.002)
    pose, floor = Pose(10, -40), [[0.0, 3.0]]
    assert model.floor_to_pixel(floor, pose) == pytest.approx(truth.floor_to_pixel(floor, pose), abs=1.0)
    # The floor file contains its offset, thus it stays correct without the offset file.
    offset_path(tmp_path).unlink()
    assert CameraModel.load(tmp_path).correction == pytest.approx(offset.correction)


def test_the_floor_command_uses_the_installed_offset(solved, tmp_path, capsys):
    offset = LensOffset.from_dict(solved)
    marks, distances = make_floor_marks(CameraModel(LENS, Mount(height_m=2.6, lens_offset_m=offset.lens_offset_m),
                                                    correction=offset.correction))
    folder = tmp_path / "floor" / "one"
    write_json(folder / "lens.json", LENS)
    write_json(folder / "session.json", {"marks": marks, "distances": distances, "height_m": None, "settings": {}})
    command = ["calibrate", "--state", str(tmp_path), "floor", "solve", str(folder)]
    assert main(command) == 0
    assert read_json(floor_path(tmp_path))["correction"] is None
    install_offset(solved, tmp_path)
    assert main(command) == 0
    assert read_json(floor_path(tmp_path))["correction"] == pytest.approx(np.array(solved["correction"]))
    assert capsys.readouterr().err == ""
    install_offset({**solved, "lens": {**solved["lens"], "distortion": [0.0] * 5}}, tmp_path)
    assert main(command) == 0
    warning = capsys.readouterr().err
    assert warning.startswith("obsbot-tiny2: warning: ") and warning.count("\n") == 1
    assert f"mark the floor again with: obsbot-tiny2 calibrate --state {tmp_path} floor mark" in warning

    # A new lens and a new offset: the old marks cannot use them, thus the advice is not to solve again.
    new_lens = dict(LENS, distortion=[0.0] * 5)
    write_json(lens_path(tmp_path), new_lens)
    with pytest.warns(UserWarning, match="Mark the floor again"):
        CameraModel.load(tmp_path)


# ---- The capture ----

class ShakyCamera(FakeCamera):
    """A camera with a different angle error at each pose. This is a noise model, not a measurement."""

    def read_pose(self):
        pose = super().read_pose()
        random = np.random.default_rng(int(1000 * (pose.pan_degrees + 200) + pose.tilt_degrees + 90))
        pan, tilt = random.normal(0, 0.1, 2)
        return Pose(pose.pan_degrees + pan, pose.tilt_degrees + tilt)


class BoardVideo:
    """Draws the board as the lens of the camera sees it. It has no thread and opens no camera."""

    def __init__(self, camera, detector, distance=0.6):
        self.camera, self.closed = camera, False
        self.width, self.height = SMALL_LENS["image_size"]
        self.points = np.array([[0, 0], [0.225, 0], [0.225, 0.175], [0, 0.175]])
        self.distance, self.pose, self.picture = distance, None, None
        self.flat = detector.board.generateImage((1800, 1400))
        xs, ys = np.meshgrid(np.arange(2 * self.width), np.arange(2 * self.height))
        pixels = (np.stack([xs.ravel(), ys.ravel()], axis=1) + 0.5) / 2 - 0.5
        ideal = cv2.undistortPoints(pixels.reshape(-1, 1, 2), np.array(SMALL_LENS["camera_matrix"]),
                                    np.array(SMALL_LENS["distortion"])).reshape(-1, 2)
        self.rays = np.column_stack([ideal, np.ones(len(ideal))])

    def read(self):
        pose = (self.camera.pan, self.camera.tilt)
        if pose != self.pose:
            axes, position = lens_frame(*pose)
            corner = BOARD_ROTATION @ [-0.1125, -0.0875, 0.0] + [0.0, 0.0, self.distance] - position
            # The columns are the two sides of the board and its corner, in camera axes.
            to_board = np.linalg.inv(axes.T @ np.column_stack([BOARD_ROTATION[:, 0], BOARD_ROTATION[:, 1], corner]))
            points = self.rays @ to_board.T
            maps = [(points[:, i] / points[:, 2] * 8000 - 0.5).reshape(2 * self.height, 2 * self.width)
                    .astype(np.float32) for i in (0, 1)]
            large = cv2.remap(self.flat, *maps, cv2.INTER_LINEAR, borderValue=255)
            small = cv2.resize(large, (self.width, self.height), interpolation=cv2.INTER_AREA)
            self.pose, self.picture = pose, cv2.cvtColor(small, cv2.COLOR_GRAY2BGR)
        return self.picture

    def close(self):
        self.closed = True


@pytest.fixture(scope="module")
def session(detector, tmp_path_factory):
    state = tmp_path_factory.mktemp("state")
    write_json(lens_path(state), SMALL_LENS)
    camera, lines = ShakyCamera(ai_on=("AI tracking",)), []
    camera.zoom = 30
    video = BoardVideo(camera, detector)
    folder = capture_views(camera, state=state, views=16, video=video, sleep=lambda seconds: None, log=lines.append)
    return state, folder, camera, video, lines


def test_the_sweep_keeps_the_board_in_the_picture(session, detector):
    state, folder, camera, video, lines = session
    document = read_json(folder / "session.json")
    assert len(document["views"]) == 16
    assert min(len(view["corners"]) for view in document["views"]) >= detector.spec.minimum_corners
    pan, tilt, across = angle_ranges([[view["pan"], view["tilt"]] for view in document["views"]])
    assert pan > 30 and tilt > 15 and across > 15
    assert folder.parent == state / "offset"
    assert folder.stat().st_mode & 0o777 == 0o700
    assert sorted(path.name for path in folder.iterdir() if path.name != "offset.json") == ["lens.json", "session.json"]
    assert (camera.zoom, camera.focus.level) == (30, 4)                         # The start zoom again.
    assert not any(camera.ai.values())
    names = [call[0] for call in camera.calls]
    assert names.index("disable_ai") < names.index("move_to")
    assert "AI features set to off: AI tracking. The camera stores this setting." in lines
    assert "the focus is locked at level 4" in lines
    assert (camera.pan, camera.tilt) == pytest.approx((0.0, 0.0), abs=0.5)      # Back at the start pose.
    assert not video.closed                                                     # The caller closes it.
    assert "16 views" in lines[-1]


def test_solves_the_session(session):
    _, folder, *_ = session
    result = solve_session(folder)
    assert result["passed"], result["problems"]
    assert np.abs(np.array(result["lens_offset_m"]) - OFFSET).max() < 0.002
    assert read_json(folder / "offset.json")["lens_offset_m"] == result["lens_offset_m"]


def test_the_commands_solve_and_show(session, tmp_path, capsys):
    _, folder, *_ = session
    write_json(floor_path(tmp_path), {"format": 1, "mount": {}, "distances": [], "session": "one"})
    calibrate = ["calibrate", "--state", str(tmp_path), "offset"]
    assert main([*calibrate, "show"]) == 1
    assert "there is no file" in capsys.readouterr().err
    assert main([*calibrate, "solve", str(folder)]) == 0
    output = capsys.readouterr().out
    assert "PASS" in output
    assert f"calibrate --state {tmp_path} floor solve {tmp_path / 'floor' / 'one'}" in output
    assert main([*calibrate, "show"]) == 0
    assert "lens offset forward: +2" in capsys.readouterr().out
    offset_path(tmp_path).write_text(json.dumps({"format": 1}))
    assert main([*calibrate, "show"]) == 1
    assert "lens offset values are not correct" in capsys.readouterr().err


def test_the_compare_command(session, solved, monkeypatch, capsys):
    _, folder, *_ = session
    command = ["calibrate", "offset", "compare", str(folder), str(folder)]
    assert main(command) == 1
    assert "difference of 0.3 m or more" in capsys.readouterr().err
    results = iter([solved, {**solved, "board_distance_m": 1.2}])
    monkeypatch.setattr(offset_module, "solve_session", lambda folder: next(results))
    assert main(command) == 0
    assert "the two results agree" in capsys.readouterr().out
    monkeypatch.setattr(offset_module, "solve_session", lambda folder: {"passed": False, "can_compare": False,
                                                                          "problems": ["too few"]})
    assert main(command) == 1
    assert "does not pass: too few" in capsys.readouterr().err


def test_a_focal_length_error_of_3_percent_leads_to_the_lens(detector, tmp_path, capsys):
    (fx, _, cx), (_, fy, cy), last = LENS["camera_matrix"]
    true_lens = dict(LENS, camera_matrix=[[fx * 1.03, 0, cx], [0, fy * 1.03, cy], last])
    # The true lens is worse than its file says. A larger uncertainty in the file makes the far result not pass.
    lens = dict(LENS, standard_deviations={"fx": 6.0, "fy": 6.0, "cx": 14.0, "cy": 14.0})
    folders = []
    for name, distance in (("near", 0.5), ("far", 1.0)):
        views = make_views(detector, distance=distance, lens=true_lens)
        folders.append(str(tmp_path / name))
        write_json(tmp_path / name / "lens.json", lens)
        write_json(tmp_path / name / "session.json", {"image_size": [3840, 2160], "board": detector.spec.to_dict(),
                                                      "settings": {}, "views": views})
    far = solve_session(folders[1])
    assert not far["passed"] and far["can_compare"], far["problems"]
    assert main(["calibrate", "offset", "compare", *folders]) == 1
    output = capsys.readouterr().out
    assert "the uncertainty of the offset is too large" in output
    assert "This can be an error of the lens calibration" in output
    assert "difference forward" in output


def test_the_capture_command_installs_a_good_result(tmp_path, monkeypatch, capsys, detector):
    from obsbot_tiny2.camera import Camera

    write_json(lens_path(tmp_path), SMALL_LENS)
    camera = ShakyCamera()
    video = BoardVideo(camera, detector)
    monkeypatch.setattr(Camera, "open", lambda device=None: camera)
    monkeypatch.setattr(offset_module, "open_capture", lambda *arguments: video)
    monkeypatch.setattr(offset_module.time, "sleep", lambda seconds: None)
    # The default of `sleep` is bound when Python reads the function.
    monkeypatch.setitem(capture_views.__kwdefaults__, "sleep", lambda seconds: None)
    assert main(["calibrate", "--state", str(tmp_path), "offset", "capture", "--views", "14"]) == 0
    output = capsys.readouterr().out
    assert "The camera moves now" in output and "The focus stays locked at level 4" in output
    assert offset_path(tmp_path).exists()
    assert video.closed and camera.closed


def test_a_failed_view_does_not_stop_the_sweep(detector, tmp_path):
    write_json(lens_path(tmp_path), SMALL_LENS)

    class Slow(ShakyCamera):
        waits = 0

        def wait_until_still(self, *arguments):
            self.waits += 1
            if self.waits == 3:
                raise TimeoutError("the gimbal did not become still in 5 s")
            if self.waits == 5:
                raise KeyboardInterrupt
            return self.read_pose()

    camera, lines = Slow(), []
    folder = capture_views(camera, state=tmp_path, views=6, video=BoardVideo(camera, detector),
                           sleep=lambda seconds: None, log=lines.append)
    assert len(read_json(folder / "session.json")["views"]) == 2
    assert any("not kept, the gimbal did not become still" in line for line in lines)
    assert "stopped" in lines


def test_a_lens_without_a_focus_level_needs_a_locked_focus(detector, tmp_path):
    write_json(lens_path(tmp_path), {key: value for key, value in SMALL_LENS.items() if key != "focus"})
    camera, lines = ShakyCamera(), []
    options = {"state": tmp_path, "views": 4, "sleep": lambda seconds: None, "log": lines.append}
    with pytest.raises(CalibrationError, match="no focus level"):
        capture_views(camera, video=EmptyVideo(), **options)
    assert camera.calls == []
    camera.set_focus(9)
    folder = capture_views(camera, video=BoardVideo(camera, detector), **options)
    assert read_json(folder / "session.json")["focus"] == 9
    assert solve_session(folder)["focus"] == 9


def test_refuses_to_start_without_a_board(detector, tmp_path):
    write_json(lens_path(tmp_path), SMALL_LENS)
    camera = FakeCamera()
    camera.move_to(90, 0)
    camera.calls.clear()
    with pytest.raises(CalibrationError, match="0 of 48 board corners"):
        capture_views(camera, state=tmp_path, video=EmptyVideo(), sleep=lambda seconds: None)
    assert not (tmp_path / "offset").exists()
    with pytest.raises(ValueError, match="4 views"):
        capture_views(camera, state=tmp_path, views=3)
    with pytest.raises(CalibrationError, match="there is no file"):
        capture_views(camera, state=tmp_path / "other", board=BoardSpec())


class EmptyVideo:
    def read(self):
        return np.full((720, 1280, 3), 200, np.uint8)
