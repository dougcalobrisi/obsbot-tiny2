"""Tests of the floor calibration with a synthetic lens and synthetic marks."""

import json
import math
import time
import urllib.request

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from obsbot_tiny2 import Pose  # noqa: E402
from obsbot_tiny2.calibration import floor as floor_module  # noqa: E402
from obsbot_tiny2.calibration.floor import (  # noqa: E402
    FloorSession,
    describe_floor,
    mark_floor,
    solve_floor,
    solve_session,
)
from obsbot_tiny2.calibration.lens import BoardDetector  # noqa: E402
from obsbot_tiny2.calibration.model import CameraModel, Mount  # noqa: E402
from obsbot_tiny2.calibration.state import CalibrationError, lens_path, read_json, write_json  # noqa: E402
from obsbot_tiny2.capture import CaptureError  # noqa: E402
from obsbot_tiny2.testing import FakeCamera  # noqa: E402

pytestmark = pytest.mark.vision

SIZE = (3840, 2160)
LENS = {
    "format": 1,
    "image_size": list(SIZE),
    "camera_matrix": [[3000.0, 0.0, 1935.0], [0.0, 2996.0, 1064.0], [0.0, 0.0, 1.0]],
    "distortion": [-0.05, 0.04, 0.0009, -0.0007, -0.02],
    "focus": 4,
}
FLOOR = {"A": (-1.0, 3.0), "B": (1.5, 3.5), "C": (-2.0, 7.0), "D": (2.5, 8.0), "E": (0.5, 11.0)}
UPRIGHT = Mount(height_m=2.6, roll_degrees=1.5, pitch_degrees=-2.0)
UPSIDE_DOWN = Mount(height_m=2.6, roll_degrees=180.0, pitch_degrees=-2.0, picture_rotated_180=True)


def make_marks(mount, floor=FLOOR, noise_pixels=0.0):
    """Aim at each floor point, zoom in, and record its pixel, as a user does."""
    random, model, marks = np.random.default_rng(1), CameraModel(LENS, mount), []
    side = -1 if mount.roll_degrees > 90 else 1
    for name, (x, y) in floor.items():
        # The body of an upside-down camera is turned. Thus its pan and tilt have the opposite effect.
        pan = -side * math.degrees(math.atan2(x, y)) + random.uniform(-2, 2)
        tilt = -side * math.degrees(math.atan2(mount.height_m, math.hypot(x, y))) + random.uniform(-2, 2)
        u, v = model.floor_to_pixel([(x, y)], Pose(pan, tilt), zoom=50)[0]
        assert 0 < u < SIZE[0] and 0 < v < SIZE[1]
        marks.append({"name": name, "u": u + random.normal(0, noise_pixels), "v": v + random.normal(0, noise_pixels),
                      "pan": pan, "tilt": tilt, "zoom": 50, "size": list(SIZE)})
    return marks


def make_distances(floor=FLOOR, noise_m=0.0):
    random, names = np.random.default_rng(2), sorted(floor)
    return [(a, b, math.dist(floor[a], floor[b]) + random.normal(0, noise_m))
            for i, a in enumerate(names) for b in names[i + 1:]]


@pytest.mark.parametrize("mount", [UPRIGHT, UPSIDE_DOWN], ids=["upright", "upside down"])
def test_recovers_the_mount(mount):
    inverted = mount is UPSIDE_DOWN
    result = solve_floor(LENS, make_marks(mount, noise_pixels=1.0), make_distances(noise_m=0.01), inverted=inverted)
    assert result["passed"], result["problems"]
    solved = Mount.from_dict(result["mount"])
    assert solved.height_m == pytest.approx(mount.height_m, abs=0.05)
    assert solved.roll_degrees == pytest.approx(mount.roll_degrees, abs=0.5)
    assert solved.pitch_degrees == pytest.approx(mount.pitch_degrees, abs=0.5)
    assert solved.picture_rotated_180 is inverted
    assert (solved.pan_sign, solved.tilt_sign) == (1.0, 1.0)
    assert result["rms_m"] < 0.02
    report = describe_floor(result)
    assert "PASS" in report
    assert ("camera upside down: yes" in report) is inverted


def test_the_angle_signs_are_settings():
    marks = [dict(mark, pan=-mark["pan"], tilt=-mark["tilt"]) for mark in make_marks(UPSIDE_DOWN)]
    result = solve_floor(LENS, marks, make_distances(), inverted=True, pan_sign=-1, tilt_sign=-1)
    assert result["passed"], result["problems"]
    assert result["mount"]["pan_sign"] == -1
    assert result["mount"]["height_m"] == pytest.approx(2.6, abs=1e-3)


def test_a_wrong_distance_does_not_pass():
    distances = make_distances()
    distances[2] = (*distances[2][:2], distances[2][2] + 0.25)
    result = solve_floor(LENS, make_marks(UPRIGHT), distances)
    assert not result["passed"]
    assert "distances do not agree" in describe_floor(result)


def test_a_wrong_inverted_setting_does_not_pass():
    marks, distances = make_marks(UPSIDE_DOWN), make_distances()
    assert not solve_floor(LENS, marks, distances)["passed"]
    result = solve_floor(LENS, marks, distances, inverted=True, start=[2.0, 0.0, 0.0])
    assert not result["passed"]
    assert any("roll" in problem for problem in result["problems"])


def test_the_number_of_distances():
    marks, distances = make_marks(UPRIGHT), make_distances()
    with pytest.raises(ValueError, match="needs 3 distances"):
        solve_floor(LENS, marks, distances[:2])
    with pytest.raises(ValueError, match="needs 3 distances"):
        solve_floor(LENS, marks, [*distances[:2], ("A", "Z", 1.0)])
    result = solve_floor(LENS, marks, distances[:2], height_m=2.6)
    assert any("only 2 distances" in problem for problem in result["problems"])
    assert result["mount"]["height_m"] == pytest.approx(2.6, abs=0.05)


class StillVideo:
    def __init__(self, picture=None):
        self.picture = np.zeros((SIZE[1], SIZE[0], 3), np.uint8) if picture is None else picture

    def read(self):
        time.sleep(0.01)
        return self.picture


def new_session(tmp_path, camera, video=None, **settings):
    write_json(tmp_path / "session" / "session.json", {
        "marks": [], "distances": [], "height_m": None,
        "settings": {"inverted": False, "picture_rotated": None, "pan_sign": 1.0, "tilt_sign": 1.0, **settings}})
    write_json(tmp_path / "session" / "lens.json", LENS)
    return FloorSession(camera, video or StillVideo(), tmp_path / "session", LENS, state=tmp_path,
                        sleep=lambda seconds: None, log=lambda text: None)


def test_a_session_from_marks_to_installation(tmp_path):
    camera = FakeCamera()
    session = new_session(tmp_path, camera)
    assert (camera.zoom, camera.focus.level) == (0, 4)
    truth = CameraModel(LENS, UPRIGHT)
    session.act("/api/zoom", {"level": 33})
    for x, y in FLOOR.values():
        pan = -math.degrees(math.atan2(x, y))
        tilt = -math.degrees(math.atan2(UPRIGHT.height_m, math.hypot(x, y)))
        camera.move_to(pan, tilt)
        u, v = truth.floor_to_pixel([(x, y)], camera.read_pose(), zoom=33)[0]
        state = session.act("/api/mark", {"x": (u + 0.5) / SIZE[0], "y": (v + 0.5) / SIZE[1]})
    assert [mark["name"] for mark in state["marks"]] == list(FLOOR)
    assert "needs 3 distances" in session.act("/api/solve", {})["status"]
    for a, b, length in make_distances():
        state = session.act("/api/add-distance", {"a": a.lower(), "b": f" {b} ", "metres": length})
    assert len(state["distances"]) == 10
    session.act("/api/height", {"metres": 2.6})
    state = session.act("/api/solve", {})
    assert "PASS" in state["report"]
    assert "installed:" in state["report"]
    installed = read_json(tmp_path / "floor.json")
    assert installed["mount"]["height_m"] == pytest.approx(2.6, abs=1e-3)
    assert installed["focus"] == 4
    assert installed["session"] == "session"
    assert str(tmp_path) not in (tmp_path / "floor.json").read_text()
    assert solve_session(tmp_path / "session")["mount"]["height_m"] == installed["mount"]["height_m"]

    # A mark that is newer than the solution must not stop the video.
    session.act("/api/mark", {"x": 0.5, "y": 0.5})
    session.act("/api/aim", {"pan": 3, "tilt": 0})
    assert session.next_preview().startswith(b"\xff\xd8")

    # The next mark can get the name of a removed mark. It must not get the old distances.
    state = session.act("/api/remove-mark", {"name": "A"})
    assert len(state["distances"]) == 6
    state = session.act("/api/remove-distance", {"index": 0})
    assert len(state["distances"]) == 5
    assert session.act("/api/mark", {"x": 0.5, "y": 0.5})["marks"][-1]["name"] == "A"


@pytest.mark.parametrize(("action", "body", "message"), [
    ("add-distance", {"a": "A", "b": "Q", "metres": 1.0}, "no mark 'Q'"),
    ("add-distance", {"a": "A", "b": "A", "metres": 1.0}, "two different marks"),
    ("add-distance", {"a": "A", "b": "B", "metres": None}, "length in metres"),
    ("remove-distance", {"index": -1}, "no such distance"),
    ("height", {"metres": -2}, "more than 0"),
    ("aim", {"pan": 31, "tilt": 0}, "30 degrees or less"),
    ("aim", {"pan": 0, "tilt": math.nan}, "30 degrees or less"),
    ("aim", {"pan": -math.inf, "tilt": 0}, "30 degrees or less"),
    ("mark", {"x": 1.5, "y": 0}, "not in the picture"),
    ("zoom", {"level": 500}, "zoom 500"),
    ("board", {}, "no picture"),
    ("other", {}, "no action"),
])
def test_the_page_shows_errors(tmp_path, action, body, message):
    session = new_session(tmp_path, FakeCamera())
    session.act("/api/mark", {"x": 0.4, "y": 0.5})
    before = session.act("/api/mark", {"x": 0.6, "y": 0.5})
    state = session.act(f"/api/{action}", body)
    assert "error:" in state["status"]
    assert message in state["status"]
    assert (state["marks"], state["distances"], state["height_m"]) == (before["marks"], [], None)


def test_the_height_can_be_text(tmp_path):
    state = new_session(tmp_path, FakeCamera()).act("/api/height", {"metres": "2.5"})
    assert (state["height_m"], state["status"].splitlines()[0]) == (2.5, "the camera height is 2.500 m")


@pytest.mark.parametrize(("action", "body"), [
    ("add-distance", {"a": "A", "b": "B"}), ("height", {})])
@pytest.mark.parametrize(("text", "message"), [
    ("1,825", "use a point: 1.825"), ("1.8m", "not a length in metres"), ("1 825", "not a length in metres"),
    ("1e3", "not a length in metres"), ("nan", "not a length in metres")])
def test_the_page_reads_only_a_plain_decimal_number(tmp_path, action, body, text, message):
    session = new_session(tmp_path, FakeCamera())
    session.act("/api/mark", {"x": 0.4, "y": 0.5})
    session.act("/api/mark", {"x": 0.6, "y": 0.5})
    state = session.act(f"/api/{action}", {**body, "metres": text})
    assert message in state["status"]
    assert (state["distances"], state["height_m"]) == ([], None)


def test_the_page_reads_a_distance_as_text(tmp_path):
    session = new_session(tmp_path, FakeCamera())
    session.act("/api/mark", {"x": 0.4, "y": 0.5})
    session.act("/api/mark", {"x": 0.6, "y": 0.5})
    assert session.act("/api/add-distance", {"a": "A", "b": "B", "metres": " 1.825 "})["distances"] == [
        ["A", "B", 1.825]]


@pytest.mark.parametrize("height", [0, "0", "0.0", -2, "-1.5"])
def test_a_height_of_zero_or_less_keeps_the_old_height(tmp_path, height):
    session = new_session(tmp_path, FakeCamera())
    session.act("/api/height", {"metres": "2.5"})
    state = session.act("/api/height", {"metres": height})
    assert "more than 0" in state["status"] and "empty field" in state["status"]
    assert state["height_m"] == 2.5


@pytest.mark.parametrize("empty", ["", "  ", None])
def test_an_empty_field_removes_the_height(tmp_path, empty):
    session = new_session(tmp_path, FakeCamera())
    session.act("/api/height", {"metres": "2.5"})
    state = session.act("/api/height", {"metres": empty})
    assert (state["height_m"], state["status"].splitlines()[0]) == (None, "the camera height is removed")


@pytest.mark.parametrize("height", [0, -1.0, math.nan, math.inf, 1825.0])
def test_mark_floor_refuses_a_height_that_is_not_possible(tmp_path, height):
    write_json(lens_path(tmp_path), LENS)
    camera = FakeCamera(ai_on=("AI tracking",))
    with pytest.raises(ValueError, match="more than"):
        mark_floor(camera, state=tmp_path, height_m=height, video=StillVideo(), port=0, open_browser=False, seconds=0)
    assert camera.ai["AI tracking"] and camera.calls == []
    assert not (tmp_path / "floor").exists()


@pytest.mark.parametrize(("action", "body"), [("add-distance", {"a": "A", "b": "B"}), ("height", {})])
@pytest.mark.parametrize(("value", "message"), [
    ("1825", "millimetres"), (1825, "millimetres"), ("100.5", "millimetres"),
    ("\u0661.\u0665", "not a length in metres"), ("1,825,3", "not a length in metres")])
def test_the_page_refuses_an_unlikely_length(tmp_path, action, body, value, message):
    session = new_session(tmp_path, FakeCamera())
    session.act("/api/mark", {"x": 0.4, "y": 0.5})
    session.act("/api/mark", {"x": 0.6, "y": 0.5})
    state = session.act(f"/api/{action}", {**body, "metres": value})
    assert message in state["status"]
    assert (state["distances"], state["height_m"]) == ([], None)


def test_a_mark_that_is_not_on_the_floor(tmp_path):
    marks = make_marks(UPRIGHT)
    marks[0]["tilt"] = 60.0
    result = solve_floor(LENS, marks, make_distances())
    assert "does not meet the floor" in describe_floor(result)
    write_json(tmp_path / "floor.json", result)
    stored = read_json(tmp_path / "floor.json")
    assert stored["rms_m"] is None
    assert stored["marks_floor_m"]["A"] == [None, None]
    assert describe_floor(stored) == describe_floor(result)


@pytest.mark.parametrize("mount", [UPRIGHT, UPSIDE_DOWN], ids=["upright", "picture rotated"])
def test_the_preview_shows_a_mark_after_a_move(tmp_path, mount):
    camera, truth = FakeCamera(), CameraModel(LENS, mount)
    session = new_session(tmp_path, camera, inverted=mount is UPSIDE_DOWN)
    session.document.update(marks=make_marks(mount), distances=make_distances())
    assert "PASS" in session.act("/api/solve", {})["report"]
    first = session.document["marks"][0]
    camera.move_to(first["pan"] + 8, first["tilt"] + 4)
    session._wait_until_still()
    preview = cv2.imdecode(np.frombuffer(session.next_preview(), np.uint8), cv2.IMREAD_COLOR)
    x, y = truth.floor_to_pixel([FLOOR["A"]], camera.read_pose())[0] / 3
    ys, xs = np.nonzero((preview[..., 1] > 180) & (preview[..., 2] > 180) & (preview[..., 0] < 90))
    near = np.hypot(xs - x, ys - y) < 6
    assert near.sum() > 10
    assert np.hypot(1280 - x - xs, 720 - y - ys).min() > 20           # No mark at the turned position.


def test_a_move_stops_at_the_limit(tmp_path):
    camera = FakeCamera()
    camera.move_to(148, 0)
    session = new_session(tmp_path, camera)
    session.act("/api/aim", {"pan": 5, "tilt": 0})
    assert camera.pan == 150


@pytest.mark.parametrize(("smallest_tolerance", "marks"), [(0.1, 1), (1.0, 0)])
def test_a_mark_needs_a_gimbal_that_is_still(tmp_path, monkeypatch, smallest_tolerance, marks):
    camera = FakeCamera()

    def wait(timeout_seconds, tolerance_degrees):
        if tolerance_degrees < smallest_tolerance:
            raise TimeoutError("the gimbal moves")
        return camera.read_pose()

    session = new_session(tmp_path, camera)
    monkeypatch.setattr(camera, "wait_until_still", wait)
    state = session.act("/api/mark", {"x": 0.5, "y": 0.5})
    assert len(state["marks"]) == marks
    assert ("the gimbal moves" in state["status"]) is not bool(marks)


def test_the_centre_of_a_board_is_a_mark(tmp_path):
    flat = cv2.cvtColor(BoardDetector().board.generateImage((900, 700)), cv2.COLOR_GRAY2BGR)
    corners = np.array([[1200, 600], [2300, 700], [2600, 1500], [900, 1400]], np.float32)
    matrix = cv2.getPerspectiveTransform(np.array([[0, 0], [900, 0], [900, 700], [0, 700]], np.float32), corners)
    video = StillVideo(cv2.warpPerspective(flat, matrix, SIZE, borderValue=(255, 255, 255)))
    session = new_session(tmp_path, FakeCamera(), video)
    session.next_preview()
    [mark] = session.act("/api/board", {})["marks"]
    centre = cv2.perspectiveTransform(np.array([[[450.0, 350.0]]]), matrix)[0, 0]
    assert (mark["u"], mark["v"]) == pytest.approx(tuple(centre), abs=1.5)


def test_mark_floor_serves_the_page_and_resumes(tmp_path, monkeypatch):
    with pytest.raises(CalibrationError, match="there is no file"):
        mark_floor(FakeCamera(), state=tmp_path, video=StillVideo())
    write_json(lens_path(tmp_path), LENS)
    answers = []

    def log(text):
        if text.startswith("live page: "):
            url = text.removeprefix("live page: ")
            assert b"Floor calibration" in urllib.request.urlopen(url).read()
            body = json.dumps({"metres": 2.5}).encode()
            answers.append(json.loads(urllib.request.urlopen(url + "api/height", body).read()))

    def fail(*arguments):
        raise CaptureError("no video")

    with monkeypatch.context() as patch:
        patch.setattr(floor_module, "open_capture", fail)
        with pytest.raises(CaptureError):
            mark_floor(FakeCamera(), state=tmp_path)
    assert not (tmp_path / "floor").exists()

    options = dict(state=tmp_path, video=StillVideo(), port=0, open_browser=False, seconds=0.1, log=log)
    folder = mark_floor(FakeCamera(), inverted=True, **options)
    assert answers[0]["height_m"] == 2.5
    assert folder.parent == tmp_path / "floor"
    lens_path(tmp_path).unlink()                    # The session has its own copy of the lens.
    assert mark_floor(FakeCamera(), resume=folder, **options) == folder
    with pytest.raises(ValueError, match="cannot change"):
        mark_floor(FakeCamera(), resume=folder, height_m=2.0, **options)
    assert read_json(folder / "session.json")["settings"]["inverted"] is True
    write_json(folder / "session.json", {"marks": []})
    with pytest.raises(CalibrationError, match="not from a floor calibration"):
        mark_floor(FakeCamera(), resume=folder, **options)


@pytest.mark.parametrize(("ai_on", "line"), [
    (("AI tracking",), "AI features set to off: AI tracking. The camera stores this setting."),
    ((), "all AI features are off. The camera stores this setting.")])
def test_mark_floor_sets_the_ai_features_to_off(tmp_path, ai_on, line):
    write_json(lens_path(tmp_path), LENS)
    camera, lines = FakeCamera(ai_on=ai_on), []
    options = dict(state=tmp_path, video=StillVideo(), port=0, open_browser=False, seconds=0, log=lines.append)
    folder = mark_floor(camera, **options)
    assert not any(camera.ai.values())
    names = [call[0] for call in camera.calls]
    assert names.index("disable_ai") < names.index("set_zoom")
    assert lines[0] == line

    camera.ai["AI tracking"] = 1                    # Also for an earlier session.
    mark_floor(camera, resume=folder, **options)
    assert not any(camera.ai.values())
