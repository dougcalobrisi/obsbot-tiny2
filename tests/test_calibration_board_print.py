"""Tests of the files of a ChArUco board to print."""

import json
import re
import struct
import xml.etree.ElementTree as ElementTree
import zlib
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from obsbot_tiny2.calibration.board import BoardSpec  # noqa: E402
from obsbot_tiny2.calibration.board_print import (  # noqa: E402
    board_image,
    board_layout,
    board_stem,
    pdf_bytes,
    png_bytes,
    stl_bytes,
    svg_text,
    write_board_files,
)
from obsbot_tiny2.calibration.lens import BoardDetector  # noqa: E402

pytestmark = pytest.mark.vision

SPECS = [BoardSpec(), BoardSpec(7, 5, 30.0, 22.5), BoardSpec(6, 4, 40.0, 25.0, "DICT_5X5_100")]


def assert_reads_correctly(picture, spec, pixels_per_mm, margin_mm):
    """The detector finds each corner at its position, and each marker. A mirror image has no markers."""
    detector = BoardDetector(spec)
    found = detector.detect(picture)
    assert len(found) == spec.corner_count
    for number, (x, y) in found.items():
        row, column = divmod(number, spec.corners_across)
        # The edge between two areas is half a pixel before the first pixel of the second area.
        assert x == pytest.approx((margin_mm + (column + 1) * spec.square_mm) * pixels_per_mm - 0.5, abs=0.6)
        assert y == pytest.approx((margin_mm + (row + 1) * spec.square_mm) * pixels_per_mm - 0.5, abs=0.6)
    _, _, _, marker_ids = cv2.aruco.CharucoDetector(detector.board).detectBoard(picture)
    assert sorted(np.asarray(marker_ids).ravel().tolist()) == list(range(spec.squares_across * spec.squares_down // 2))


def draw(rectangles, width_mm, height_mm, pixels_per_mm=8):
    """Draw black rectangles `(x0, y0, x1, y1)`, with y down, on a white picture."""
    picture = np.full((round(height_mm * pixels_per_mm), round(width_mm * pixels_per_mm)), 255, np.uint8)
    for x0, y0, x1, y1 in rectangles:
        picture[round(y0 * pixels_per_mm):round(y1 * pixels_per_mm), round(x0 * pixels_per_mm):
                round(x1 * pixels_per_mm)] = 0
    return picture


def read_stl(data):
    """Return the boxes `(low, high)` of a binary STL file of boxes."""
    count = struct.unpack_from("<I", data, 80)[0]
    assert len(data) == 84 + 50 * count and count % 12 == 0 and count > 0
    triangles = np.array([struct.unpack_from("<12f", data, 84 + 50 * i) for i in range(count)])
    vertices = triangles[:, 3:].reshape(-1, 3, 3)
    normals = np.cross(vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0])
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    assert normals == pytest.approx(triangles[:, :3], abs=1e-6)
    boxes = vertices.reshape(-1, 36, 3)
    result = []
    for box in boxes:
        low, high = box.min(axis=0), box.max(axis=0)
        # The volume of a closed surface with normals that point out is positive.
        triples = box.reshape(12, 3, 3) - low
        volume = sum(np.dot(a, np.cross(b, c)) for a, b, c in triples) / 6
        assert volume == pytest.approx(np.prod(high - low), rel=1e-4)
        result.append((low, high))
    return result


@pytest.mark.parametrize("spec", SPECS, ids=board_stem)
def test_the_detector_reads_the_picture(spec):
    assert_reads_correctly(board_image(spec), spec, 10, 5.0)


@pytest.mark.parametrize("spec", SPECS, ids=board_stem)
def test_the_layout_is_the_pattern_of_opencv(spec):
    pixels_per_mm = 16
    size = (round(spec.squares_across * spec.square_mm * pixels_per_mm),
            round(spec.squares_down * spec.square_mm * pixels_per_mm))
    expected = BoardDetector(spec).board.generateImage(size, marginSize=0, borderBits=1)
    actual = board_image(spec, margin_mm=0, pixels_per_mm=pixels_per_mm)
    assert actual.shape == expected.shape
    # OpenCV can put an edge one pixel to the side.
    assert np.mean((actual < 128) != (expected < 128)) < 0.005


def test_the_default_layout():
    layout = board_layout()
    assert (layout.width_mm, layout.height_mm) == (235.0, 185.0)
    covered = sum((x1 - x0) * (y1 - y0) for black in (True, False) for x0, y0, x1, y1 in layout.rectangles(black))
    assert covered == pytest.approx(235 * 185)


def test_the_png_records_its_resolution():
    data = png_bytes()
    position = data.index(b"pHYs") + 4
    assert struct.unpack_from(">IIB", data, position) == (10000, 10000, 1)
    picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert picture.shape == (185 * 10, 235 * 10)
    assert np.array_equal(picture, board_image())
    assert len(data) < 100_000


@pytest.mark.parametrize("pixels_per_mm", [1.7, 7.68, 24.0])
def test_the_png_data_is_a_correct_zlib_stream(pixels_per_mm):
    data = png_bytes(pixels_per_mm=pixels_per_mm)
    position = data.index(b"IDAT")
    length = struct.unpack_from(">I", data, position - 4)[0]
    rows = zlib.decompress(data[position + 4:position + 4 + length])
    picture = board_image(pixels_per_mm=pixels_per_mm)
    assert len(rows) == picture.shape[0] * (1 + (picture.shape[1] + 7) // 8)
    decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert np.array_equal(decoded, picture)


def test_the_svg_has_the_layout_in_millimetres():
    root = ElementTree.fromstring(svg_text())
    assert (root.get("width"), root.get("height"), root.get("viewBox")) == ("235mm", "185mm", "0 0 235 185")
    rectangles = []
    for element in root.find("{http://www.w3.org/2000/svg}g"):
        x, y, width, height = (float(element.get(name)) for name in ("x", "y", "width", "height"))
        rectangles.append((x, y, x + width, y + height))
    assert len(rectangles) == len(board_layout().rectangles())
    assert min(r[0] for r in rectangles) == 5 and max(r[2] for r in rectangles) == 230
    assert min(r[1] for r in rectangles) == 5 and max(r[3] for r in rectangles) == 180
    assert_reads_correctly(draw(rectangles, 235, 185), BoardSpec(), 8, 5.0)


def test_the_pdf_page_has_the_size_of_the_board():
    data = pdf_bytes()
    width, height = (float(v) for v in re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", data).groups())
    assert width * 25.4 / 72 == pytest.approx(235, abs=1e-4)
    assert height * 25.4 / 72 == pytest.approx(185, abs=1e-4)
    # Each entry of the cross-reference table points to its object.
    table = int(re.search(rb"startxref\n(\d+)", data).group(1))
    assert data[table:].startswith(b"xref\n0 5\n")
    offsets = [int(v) for v in re.findall(rb"(\d{10}) 00000 n", data)]
    for number, offset in enumerate(offsets, 1):
        assert data[offset:].startswith(f"{number} 0 obj\n".encode())
    stream = re.search(rb"stream\n(.*)endstream", data, re.DOTALL).group(1)
    assert len(stream) == int(re.search(rb"/Length (\d+)", data).group(1))
    # Apply the matrix of the page: PDF has the zero position at the bottom left.
    a, _, _, d, e, f = (float(v) for v in re.search(rb"(.+) cm\n", stream).group(1).split())
    rectangles = []
    for match in re.finditer(rb"^([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re$", stream, re.MULTILINE):
        x, y, w, h = (float(v) for v in match.groups())
        left, right = sorted(((a * x + e) * 25.4 / 72, (a * (x + w) + e) * 25.4 / 72))
        low, high = sorted(((d * y + f) * 25.4 / 72, (d * (y + h) + f) * 25.4 / 72))
        rectangles.append((left, 185 - high, right, 185 - low))
    assert len(rectangles) == len(board_layout().rectangles())
    assert_reads_correctly(draw(rectangles, 235, 185), BoardSpec(), 8, 5.0)


@pytest.mark.parametrize("mirrored", [True, False])
def test_the_stl_parts_fill_the_plate_and_read_correctly(mirrored):
    black, white = (read_stl(data) for data in stl_bytes(mirrored=mirrored))
    boxes = black + white
    low = np.min([box[0] for box in boxes], axis=0)
    high = np.max([box[1] for box in boxes], axis=0)
    assert low == pytest.approx([0, 0, 0]) and high == pytest.approx([235, 185, 4])
    # No two boxes overlap, and their volumes add up to the plate.
    lows, highs = np.array([b[0] for b in boxes]), np.array([b[1] for b in boxes])
    overlap = np.prod(np.clip(np.minimum(highs[:, None], highs) - np.maximum(lows[:, None], lows), 0, None), axis=2)
    np.fill_diagonal(overlap, 0)
    assert overlap.max() < 1e-3
    assert np.prod(highs - lows, axis=1).sum() == pytest.approx(235 * 185 * 4, rel=1e-6)
    face = (0.0, 0.6) if mirrored else (3.4, 4.0)
    for box_low, box_high in black:
        assert (box_low[2], box_high[2]) == pytest.approx(face)
    # Look at the face. From below (mirrored), x points to the left. From above, it points to the right.
    seen = [((235 - hi[0], 185 - hi[1], 235 - lo[0], 185 - lo[1]) if mirrored else
             (lo[0], 185 - hi[1], hi[0], 185 - lo[1])) for lo, hi in black]
    assert_reads_correctly(draw(seen, 235, 185), BoardSpec(), 8, 5.0)


def test_a_margin_of_zero(tmp_path):
    layout = board_layout(margin_mm=0)
    assert (layout.width_mm, layout.height_mm) == (225.0, 175.0)
    black, white = stl_bytes(margin_mm=0)
    assert read_stl(black) and read_stl(white)


def test_the_same_values_give_the_same_files(tmp_path):
    spec = BoardSpec(7, 5, 30.0, 22.5)
    first = write_board_files(tmp_path / "a", spec, margin_mm=10)
    second = write_board_files(tmp_path / "b", spec, margin_mm=10)
    assert [path.name for path in first] == [
        "charuco-7x5-30mm-margin10mm" + suffix
        for suffix in (".pdf", ".svg", ".png", ".json", "-black.stl", "-white.stl")]
    assert [path.read_bytes() for path in first] == [path.read_bytes() for path in second]
    description = json.loads(first[3].read_text())
    assert BoardSpec.from_dict(description["board"]) == spec
    assert description["plate_mm"] == [230.0, 170.0, 4.0]


@pytest.mark.parametrize(("spec", "options", "message"), [
    (BoardSpec(13, 9), {}, "needs 58 markers, but DICT_4X4_50 has 50"),
    (BoardSpec(dictionary="DICT_NONE"), {}, "no marker dictionary"),
    (BoardSpec(), {"margin_mm": -1.0}, "margin"),
    (BoardSpec(), {"inlay_mm": 5.0}, "inlay"),
    (BoardSpec(), {"inlay_mm": 0.0}, "inlay"),
    (BoardSpec(), {"thickness_mm": float("inf")}, "inlay"),
    (BoardSpec(5, 4, 30.0, 29.9), {}, "finds only 0 of 12 corners"),
    (BoardSpec(marker_mm=1.0), {}, "finds only 0 of 48 corners"),
    (BoardSpec(square_mm=1e7, marker_mm=1.0), {}, "too large"),
    (BoardSpec(), {"margin_mm": 1e7}, "too large"),
])
def test_refuses_a_board_that_cannot_be_made(tmp_path, spec, options, message):
    with pytest.raises(ValueError, match=message):
        write_board_files(tmp_path / "board", spec, **options)
    assert not (tmp_path / "board").exists()


def test_the_file_names_show_the_values_that_are_not_the_default():
    assert board_stem(BoardSpec()) == "charuco-9x7-25mm"
    assert board_stem(BoardSpec(square_mm=30.0, marker_mm=22.5)) == "charuco-9x7-30mm"
    assert board_stem(BoardSpec(marker_mm=15.0, dictionary="DICT_5X5_50"), 10.0) == (
        "charuco-9x7-25mm-marker15mm-DICT_5X5_50-margin10mm")


def test_replaces_a_different_file_only_with_overwrite(tmp_path):
    paths = write_board_files(tmp_path)
    assert write_board_files(tmp_path) == paths          # The same content is not a problem.
    before = [path.read_bytes() for path in paths]
    with pytest.raises(ValueError, match="exists and is different"):
        write_board_files(tmp_path, thickness_mm=3.0)     # Only the STL and JSON files change.
    assert [path.read_bytes() for path in paths] == before
    write_board_files(tmp_path, thickness_mm=3.0, overwrite=True)
    assert [path.read_bytes() for path in paths] != before


def test_the_committed_files_of_the_default_board_are_current(tmp_path):
    committed = Path(__file__).resolve().parent.parent / "docs" / "static" / "boards"
    made = write_board_files(tmp_path)
    command = "obsbot-tiny2 calibrate board --out docs/static/boards"
    assert sorted(p.name for p in committed.iterdir()) == sorted(p.name for p in made), f"run: {command}"
    for path in made:
        assert (committed / path.name).read_bytes() == path.read_bytes(), f"{path.name} is stale; run: {command}"
