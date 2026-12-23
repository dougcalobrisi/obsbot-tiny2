"""Tests of the lens calibration with drawn pictures of a board. The lens in these pictures is synthetic."""

import json
import socket
import urllib.error
import urllib.request

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from obsbot_tiny2.calibration import lens as lens_module  # noqa: E402
from obsbot_tiny2.calibration._page import LivePage  # noqa: E402
from obsbot_tiny2.calibration.board import BoardSpec  # noqa: E402
from obsbot_tiny2.calibration.lens import (  # noqa: E402
    BoardDetector,
    LiveView,
    ViewPicker,
    capture_views,
    corner_reach,
    describe_lens,
    find_focus,
    install_lens,
    load_lens,
    scale_lens,
    solve_lens,
    solve_session,
)
from obsbot_tiny2.calibration.state import CalibrationError, read_json, write_json  # noqa: E402
from obsbot_tiny2.capture import CaptureError  # noqa: E402
from obsbot_tiny2.testing import FakeCamera  # noqa: E402

pytestmark = pytest.mark.vision

SIZE = (1280, 720)
MATRIX = np.array([[900.0, 0, 636.0], [0, 899.0, 363.0], [0, 0, 1]])
DISTORTION = np.array([-0.07, 0.05, 0.0006, -0.0004, -0.01])
# Draw the board at two times the size, then make it smaller. This is similar to a real sensor. Without this
# step, aliasing moves the corners.
SUPERSAMPLE = 2


def draw_board(detector, rotation_vector, translation):
    """Return the picture that the synthetic lens makes of the board."""
    matrix = MATRIX.copy()
    matrix[:2, :2] *= SUPERSAMPLE
    matrix[:2, 2] = (MATRIX[:2, 2] + 0.5) * SUPERSAMPLE - 0.5
    width, height = SIZE[0] * SUPERSAMPLE, SIZE[1] * SUPERSAMPLE
    square, pixels_per_metre = detector.spec.square_mm / 1000, 4000
    margin = int(square * pixels_per_metre)
    flat = detector.board.generateImage(
        (int(detector.spec.squares_across * square * pixels_per_metre) + 2 * margin,
         int(detector.spec.squares_down * square * pixels_per_metre) + 2 * margin), marginSize=margin)
    xs, ys = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    pixels = np.stack([xs.ravel(), ys.ravel()], axis=1).reshape(-1, 1, 2)
    ideal = cv2.undistortPoints(pixels, matrix, DISTORTION).reshape(-1, 2)
    # Find the point where the ray of each pixel goes through the board.
    rotation = cv2.Rodrigues(rotation_vector)[0]
    to_board = np.linalg.inv(np.column_stack([rotation[:, 0], rotation[:, 1], translation.ravel()]))
    points = np.column_stack([ideal, np.ones(len(ideal))]) @ to_board.T
    map_x, map_y = ((points[:, i] / points[:, 2] * pixels_per_metre + margin).reshape(height, width).astype(np.float32)
                    for i in (0, 1))
    return cv2.resize(cv2.remap(flat, map_x, map_y, cv2.INTER_LINEAR, borderValue=255), SIZE,
                      interpolation=cv2.INTER_AREA)


@pytest.fixture(scope="module")
def detector():
    return BoardDetector()


@pytest.fixture(scope="module")
def pictures(detector):
    """24 pictures. The board is at many angles, and it goes to the corners of the picture."""
    random = np.random.default_rng(3)
    middle = np.array([4.5, 3.5, 0.0]) * 0.025
    result = []
    for i in range(24):
        rotation = np.radians([(-35, 35, 0, 0, 0)[i % 5], (0, 0, -35, 35, 0)[i % 5],
                               random.uniform(-17, 17)]).reshape(3, 1)
        depth = 0.55 + 0.1 * (i % 3)
        across, down = (i % 6) / 5 * 2 - 1, (i // 6) / 3 * 2 - 1
        position = np.array([across * 0.7 * depth, down * 0.367 * depth, depth])
        result.append(draw_board(detector, rotation, (position - cv2.Rodrigues(rotation)[0] @ middle).reshape(3, 1)))
    return result


@pytest.fixture(scope="module")
def views(detector, pictures):
    return [(f"view-{i:02d}.jpg", detector.detect(picture)) for i, picture in enumerate(pictures)]


@pytest.fixture(scope="module")
def solved(detector, views):
    return solve_lens(detector, views, SIZE)


class RepeatingVideo:
    """Shows each picture some times, then repeats the last one."""

    def __init__(self, pictures, times=3):
        self.pictures = [cv2.cvtColor(p, cv2.COLOR_GRAY2BGR) for p in pictures for _ in range(times)]
        self.position = 0

    def read(self):
        picture = self.pictures[min(self.position, len(self.pictures) - 1)]
        self.position += 1
        return picture


def pixel_errors_without_rotation(matrix, distortion):
    """Compare a lens with the synthetic lens, in pixels, after the best rotation.

    A flat board gives the optical centre with a large uncertainty: a small movement of the centre
    looks the same as a small rotation of all views. The floor calibration corrects a rotation. Thus
    only the remaining error is important.
    """
    xs, ys = np.meshgrid(np.linspace(5, SIZE[0] - 5, 25), np.linspace(5, SIZE[1] - 5, 15))
    pixels = np.stack([xs.ravel(), ys.ravel()], axis=1).reshape(-1, 1, 2)

    def rays(k, d):
        result = np.column_stack([cv2.undistortPoints(pixels, k, d).reshape(-1, 2), np.ones(len(pixels))])
        return result / np.linalg.norm(result, axis=1, keepdims=True)

    true, found = rays(MATRIX, DISTORTION), rays(matrix, distortion)
    u, _, vt = np.linalg.svd(found.T @ true)
    rotation = u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt
    back = cv2.projectPoints(found @ rotation, np.zeros(3), np.zeros(3), MATRIX, DISTORTION)[0].reshape(-1, 2)
    return pixels.reshape(-1, 2), np.linalg.norm(back - pixels.reshape(-1, 2), axis=1)


def test_recovers_the_synthetic_lens(views, solved):
    assert sum(len(found) >= 24 for _, found in views) >= 12
    matrix = np.array(solved["camera_matrix"])
    assert solved["rms_pixels"] < 0.3
    assert matrix[0, 0] == pytest.approx(MATRIX[0, 0], rel=0.005)
    assert matrix[1, 1] == pytest.approx(MATRIX[1, 1], rel=0.005)
    pixels, errors = pixel_errors_without_rotation(matrix, np.array(solved["distortion"]))
    middle = np.array([corner_reach(x, y, SIZE) < 0.5 for x, y in pixels])
    assert errors[middle].max() < 1.5
    assert errors.max() < 6.0
    assert f"focal length: {matrix[0, 0]:.1f}" in describe_lens(solved)
    assert "specification" not in describe_lens(solved)


def test_views_that_do_not_reach_the_corners_do_not_pass(detector, views):
    middle = [(name, found) for name, found in views
              if all(corner_reach(x, y, SIZE) < 0.75 for x, y in found.values())]
    lens = solve_lens(detector, middle, SIZE)
    assert not lens["passed"]
    assert any("reach into the" in problem for problem in lens["problems"])
    assert "NOT GOOD" in describe_lens(lens)
    with pytest.raises(ValueError, match="only 3 views"):
        solve_lens(detector, middle[:3], SIZE)


def test_removes_a_bad_view(detector, views):
    random = np.random.default_rng(5)
    good = [view for view in views if len(view[1]) == 48]
    bad = {i: (x + random.normal(0, 8), y + random.normal(0, 8)) for i, (x, y) in good[0][1].items()}
    lens = solve_lens(detector, [*good, ("bad", bad)], SIZE)
    assert lens["views_dropped"] == ["bad"]
    assert lens["views_used"] == len(good)
    assert lens["rms_pixels"] < 0.3


def test_the_chessboard_detector_uses_the_same_corner_numbers(detector, pictures, views):
    index = next(i for i, (_, found) in enumerate(views) if len(found) == 48)
    found, other = views[index][1], detector.detect_chessboard(pictures[index])
    same = max(np.hypot(*np.subtract(found[i], other[i])) for i in range(48))
    turned = max(np.hypot(*np.subtract(found[i], other[47 - i])) for i in range(48))
    assert min(same, turned) < 2.0


def test_finds_a_board_with_markers_that_are_too_small(detector, monkeypatch):
    page = np.full((720, 1280), 255, np.uint8)
    page[200:480, 400:760] = detector.board.generateImage((360, 280), marginSize=24)
    markers = detector._detector.detectBoard(page)[2:]
    assert len(markers[1]) >= 3

    class MarkersOnly:
        def detectBoard(self, gray):
            return None, None, *markers

    fresh = BoardDetector()
    monkeypatch.setattr(fresh, "_detector", MarkersOnly())
    assert len(fresh.detect(page)) == 48
    assert fresh.detect(np.full((720, 1280), 255, np.uint8)) == {}


def test_other_board_dimensions():
    spec = BoardSpec(squares_across=6, squares_down=8, square_mm=30, marker_mm=22, dictionary="DICT_5X5_100")
    detector = BoardDetector(spec)
    assert (spec.corner_count, spec.minimum_corners) == (35, 17)
    assert len(detector.detect(detector.board.generateImage((700, 900), marginSize=50))) == 35
    assert BoardSpec.from_dict(spec.to_dict()) == spec
    with pytest.raises(ValueError, match="dictionary"):
        BoardDetector(BoardSpec(dictionary="DICT_UNKNOWN"))
    with pytest.raises(ValueError, match="smaller"):
        BoardSpec(square_mm=20, marker_mm=20)
    with pytest.raises(CalibrationError):
        BoardSpec.from_dict({"other": 1})


def test_scales_to_a_smaller_picture(tmp_path):
    lens = {"format": 1, "image_size": [3840, 2160], "distortion": [0.1, 0, 0, 0, 0],
            "camera_matrix": [[2700.0, 0, 1919.5], [0, 2700.0, 1079.5], [0, 0, 1]]}
    path = install_lens(lens, tmp_path)
    small = load_lens(path, (1280, 720))
    (fx, _, cx), (_, _, cy), _ = small["camera_matrix"]
    assert (fx, cx, cy) == pytest.approx((900, 639.5, 359.5))
    assert small["distortion"] == lens["distortion"]
    assert load_lens(path) == lens
    with pytest.raises(ValueError, match="aspect ratio"):
        scale_lens(lens, (1280, 1024))


@pytest.mark.parametrize(("name", "value"), [
    ("image_size", None), ("image_size", [0, 720]), ("camera_matrix", None), ("camera_matrix", [[1, 0], [0, 1]]),
    ("camera_matrix", [[-900, 0, 1], [0, 900, 1], [0, 0, 1]]), ("distortion", None), ("distortion", [0, 0, 0]),
    ("distortion", ["x", 0, 0, 0, 0]), ("distortion", [None, 0, 0, 0, 0])])
def test_refuses_a_damaged_lens_file(tmp_path, name, value):
    lens = {"format": 1, "image_size": [1280, 720], "distortion": [0.0] * 5, "camera_matrix": MATRIX.tolist()}
    path = tmp_path / "lens.json"
    write_json(path, lens)
    assert load_lens(path) == lens
    lens[name] = value
    if value is None:
        del lens[name]
    write_json(path, lens)
    with pytest.raises(CalibrationError, match=f"{name}|focal length"):
        load_lens(path)


def test_picker_refuses_a_repeated_view_and_requests_other_angles(detector, views):
    picker = ViewPicker(detector, SIZE)
    assert picker.next_request() == "hold the board face on"
    found = views[4][1]
    view = picker.describe(found)
    assert view.angle == "face on"
    assert picker.is_new(view)
    picker.keep(view, found)
    assert not picker.is_new(picker.describe(found))
    assert "tilted" in picker.next_request()
    for _, found in views:
        if len(found) >= 8:
            picker.keep(picker.describe(found), found)
    assert picker.angles == set(lens_module.VIEW_ANGLES)


def test_focus_search_locks_the_sharpest_level(detector):
    camera, random = FakeCamera(), np.random.default_rng(1)
    scene = random.integers(0, 255, (180, 320, 3), np.uint8)

    class Scene:
        def read(self):
            blur = 1 + 2 * abs(camera.focus.level - 5)
            return cv2.GaussianBlur(scene, (blur, blur), 0)

    live, lines = LiveView(Scene(), detector), []
    try:
        assert find_focus(live, camera, settle_seconds=0, log=lines.append) == 5
    finally:
        live.close()
    assert camera.get_focus().level == 5
    assert not camera.get_focus().auto
    assert "focus level and sharpness" in lines[0]


def test_a_session_from_capture_to_installation(detector, pictures, tmp_path, monkeypatch):
    monkeypatch.setattr(lens_module, "_play_sound", lambda: None)
    camera = FakeCamera(model="Tiny 2")
    camera.set_zoom(30)
    options = dict(video=RepeatingVideo(pictures), size=SIZE, port=0, open_browser=False, settle_seconds=0,
                   log=lambda text: None)
    folder = capture_views(camera, state=tmp_path, focus=3, views=6, **options)
    session = read_json(folder / "session.json")
    assert (camera.zoom, camera.focus.level, session["focus"], session["model"]) == (0, 3, 3, "Tiny 2")
    assert len(session["views"]) == 6
    assert folder.parent == tmp_path / "lens"
    assert {(folder / name).stat().st_mode & 0o777 for name in session["views"]} == {0o600}
    for wrong in (dict(board=BoardSpec()), dict(focus_levels=[1, 2])):
        with pytest.raises(ValueError):
            capture_views(camera, add_to=folder, **wrong, **options)

    # Continue the same session. The focus must not change.
    with pytest.raises(ValueError, match="cannot change"):
        capture_views(camera, add_to=folder, focus=8, **options)
    camera.set_focus(None)
    assert capture_views(camera, add_to=folder, views=4, **options) == folder
    assert camera.focus.level == 3
    assert len(read_json(folder / "session.json")["views"]) == 10

    check = folder / "undistorted-check.jpg"
    check.write_bytes(b"old")
    check.chmod(0o644)                              # An earlier version of the file had this mode.
    lens = solve_session(folder)
    assert check.stat().st_mode & 0o777 == 0o600
    assert read_json(folder / "lens.json")["focus"] == 3
    assert str(tmp_path) not in (folder / "lens.json").read_text()
    assert lens["session"] == folder.name
    assert lens["camera_matrix"][0][0] == pytest.approx(MATRIX[0, 0], rel=0.02)
    assert not lens["passed"]                      # 10 views are not sufficient.
    assert (folder / "undistorted-check.jpg").exists()

    (folder / "view-01.jpg").unlink()
    with pytest.raises(CalibrationError, match="cannot read the picture"):
        solve_session(folder)
    write_json(folder / "session.json", {"views": []})
    with pytest.raises(CalibrationError, match="not from a lens calibration"):
        solve_session(folder)


def test_a_capture_sets_the_ai_features_to_off(pictures, tmp_path, monkeypatch):
    monkeypatch.setattr(lens_module, "_play_sound", lambda: None)
    camera, lines = FakeCamera(ai_on=("AI tracking", "auto zoom")), []
    options = dict(state=tmp_path, focus=3, views=1, size=SIZE, port=0, open_browser=False, settle_seconds=0,
                   log=lines.append)
    folder = capture_views(camera, video=RepeatingVideo(pictures), **options)
    assert not any(camera.ai.values())
    names = [call[0] for call in camera.calls]
    assert names.index("disable_ai") < names.index("set_zoom")
    assert lines[0] == "AI features set to off: AI tracking, auto zoom. The camera stores this setting."

    camera.ai["AI tracking"] = 1                    # Also for an earlier session.
    capture_views(camera, video=RepeatingVideo(pictures), add_to=folder, **{**options, "focus": None})
    assert not any(camera.ai.values())


def test_a_failure_of_the_video_makes_no_session_folder(tmp_path, monkeypatch):
    def fail(*arguments):
        raise CaptureError("no video")

    monkeypatch.setattr(lens_module, "open_capture", fail)
    with pytest.raises(CaptureError):
        capture_views(FakeCamera(), state=tmp_path, focus=3, port=0, open_browser=False)
    assert list(tmp_path.iterdir()) == []


def test_a_moving_board_is_not_kept(pictures, tmp_path):
    video = RepeatingVideo([np.roll(pictures[4], 9 * i, axis=1) for i in range(12)], times=1)
    video.read_all = video.read

    def read():
        if video.position >= len(video.pictures):
            raise KeyboardInterrupt
        return video.read_all()

    video.read = read
    folder = capture_views(FakeCamera(), state=tmp_path, focus=3, video=video, size=SIZE, port=0, open_browser=False,
                           settle_seconds=0, log=lambda text: None)
    assert read_json(folder / "session.json")["views"] == []


def request(url, body=None, **headers):
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers)) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def test_the_live_page_answers_only_its_own_page():
    actions = []

    def act(path, body):
        actions.append((path, body))
        return {"done": True}

    page = LivePage("<p>page</p>", 0, lambda: {"text": "ready"}, act)
    try:
        assert request(page.url) == (200, b"<p>page</p>")
        assert request(page.url + "frame.jpg?1")[0] == 503
        page.show(b"jpeg")
        assert request(page.url + "frame.jpg?2") == (200, b"jpeg")
        assert json.loads(request(page.url + "api/state")[1]) == {"text": "ready"}
        origin, token = page.url.rstrip("/").rsplit("/", 1)
        assert len(token) > 20
        for wrong in (origin, origin + "/", f"{origin}/{token}", f"{origin}/{token[:-1]}/",
                      f"{origin}/%C3%A9/frame.jpg"):
            assert request(wrong)[0] == 403
        assert request(origin + "/api/go", {"a": 1})[0] == 403
        host, port = origin.removeprefix("http://").rsplit(":", 1)
        for target in ("foo", "*"):
            with socket.create_connection((host, int(port)), timeout=5) as connection:
                connection.sendall(f"GET {target} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
                assert connection.recv(64).split()[1] == b"403"
        with socket.create_connection((host, int(port)), timeout=5) as connection:
            connection.sendall(f"GET /{token}/ HTTP/1.1\r\nHost: [\r\n\r\n".encode())
            assert connection.recv(64).split()[1] == b"403"
        assert json.loads(request(page.url + "api/go", {"a": 1}, Origin=origin)[1]) == {"done": True}
        assert request(page.url + "api/go", {"a": 1}, Origin="http://example.com")[0] == 403
        assert request(page.url + "frame.jpg", Host="example.com")[0] == 403
        assert request(page.url + "api/go", [1])[0] == 400
        assert request(page.url + "other")[0] == 404
        assert actions == [("/api/go", {"a": 1})]
        with pytest.raises(CalibrationError, match="Select a different port"):
            LivePage("", int(origin.rsplit(":", 1)[1]), dict)
    finally:
        page.close()
