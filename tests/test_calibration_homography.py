import pytest

from obsbot_tiny2.calibration.homography import (
    apply_homography,
    compute_homography,
    invert_homography,
    load_homography,
    save_homography,
)
from obsbot_tiny2.calibration.state import CalibrationError, write_json

# A camera that looks at an angle at the floor: the far edge is shorter in the picture.
PIXELS = [(400.0, 200.0), (880.0, 210.0), (1200.0, 700.0), (90.0, 690.0)]
FLOOR = [(-1.0, 6.0), (1.0, 6.0), (1.0, 2.0), (-1.0, 2.0)]


def test_maps_the_four_points_and_back():
    matrix = compute_homography(PIXELS, FLOOR)
    inverse = invert_homography(matrix)
    for pixel, floor in zip(PIXELS, FLOOR, strict=True):
        assert apply_homography(matrix, *pixel) == pytest.approx(floor)
        assert apply_homography(inverse, *floor) == pytest.approx(pixel)


def test_recovers_a_known_homography():
    known = [[0.002, 0.0001, -1.5], [0.0002, -0.004, 5.0], [0.00001, 0.0009, 1.0]]
    matrix = compute_homography(PIXELS, [apply_homography(known, *pixel) for pixel in PIXELS])
    for row, known_row in zip(matrix, known, strict=True):
        assert row == pytest.approx(known_row, abs=1e-9)


def test_refuses_points_without_one_solution():
    with pytest.raises(ValueError, match="exactly four"):
        compute_homography(PIXELS[:3], FLOOR[:3])
    with pytest.raises(ValueError, match="one line"):
        compute_homography([(0, 0), (1, 1), (2, 2), (3, 3)], FLOOR)
    with pytest.raises(ValueError, match="no inverse"):
        invert_homography([[1, 0, 0], [2, 0, 0], [0, 0, 1]])
    with pytest.raises(ValueError, match="infinity"):
        apply_homography([[1, 0, 0], [0, 1, 0], [1, 0, 0]], 0, 5)


def test_saves_and_loads(tmp_path, monkeypatch):
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path))
    path = tmp_path / "homography.json"
    matrix = compute_homography(PIXELS, FLOOR)
    saved = save_homography(path, matrix, (1280, 720), pose={"pan": 10.0, "tilt": -20.0, "zoom": 0}, note="test")
    assert load_homography(path) == load_homography() == saved
    assert saved["homography"] == matrix
    write_json(path, {"format": 1})
    with pytest.raises(CalibrationError, match="does not contain a homography"):
        load_homography(path)
