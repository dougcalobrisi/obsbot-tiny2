"""Make the files of a ChArUco board that you can print on paper or with a 3D printer.

All files come from one layout, `board_layout`: a grid of black and white areas, in millimetres.

- The PNG, SVG and PDF files are for paper. Print them at 100 %.
- The two STL files are for a 3D print with two filaments. One part holds the black areas. The
  other part holds all the other material.

The same values give the same files, byte for byte.

This module needs the `vision` extra.
"""

from __future__ import annotations

import json
import math
import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.calibration.lens import BoardDetector
from obsbot_tiny2.capture import load_numpy, load_opencv
from obsbot_tiny2.errors import MissingDependencyError

np = load_numpy()
cv2 = load_opencv()

MARGIN_MM = 5.0             # The white border around the pattern.
THICKNESS_MM = 4.0          # The thickness of the 3D-printed plate.
INLAY_MM = 0.6              # The depth of the black areas from the face of the plate.
PIXELS_PER_MM = 10.0        # Exactly 254 dots per inch. A square of 25 mm is 250 pixels.
MAXIMUM_SIZE_MM = 1500.0    # The largest width or height of a board and its margin.
_CHECK_PIXELS_PER_SQUARE = 100

Rectangle = tuple[float, float, float, float]


@dataclass(frozen=True)
class BoardLayout:
    """The black and white areas of a board and its margin.

    `x_edges` and `y_edges` are the positions of the grid lines in millimetres, from the top left.
    `black[row, column]` is True if the area between two adjacent lines of each direction is black.
    """

    x_edges: tuple[float, ...]
    y_edges: tuple[float, ...]
    black: np.ndarray

    @property
    def width_mm(self) -> float:
        """The width of the board and its margin."""
        return self.x_edges[-1]

    @property
    def height_mm(self) -> float:
        """The height of the board and its margin."""
        return self.y_edges[-1]

    def rectangles(self, black: bool = True) -> list[Rectangle]:
        """Return rectangles `(x0, y0, x1, y1)` that cover all areas of one colour, without overlap."""
        return [(self.x_edges[column0], self.y_edges[row0], self.x_edges[column1], self.y_edges[row1])
                for column0, row0, column1, row1 in _merge_cells(self.black == black)]


def _merge_cells(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Cover the True cells with rectangles `(column0, row0, column1, row1)`."""
    remaining = mask.copy()
    rows, columns = remaining.shape
    rectangles = []
    for row in range(rows):
        column = 0
        while column < columns:
            if not remaining[row, column]:
                column += 1
                continue
            end = column
            while end < columns and remaining[row, end]:
                end += 1
            last = row + 1
            while last < rows and remaining[last, column:end].all():
                last += 1
            remaining[row:last, column:end] = False
            rectangles.append((column, row, end, last))
            column = end
    return rectangles


def _opencv_board(spec: BoardSpec) -> tuple[Any, Any]:
    """Return the OpenCV board and its marker dictionary."""
    if not hasattr(cv2, "aruco") or not hasattr(cv2.aruco, "CharucoBoard"):
        raise MissingDependencyError("this OpenCV version has no ChArUco board. "
                                     'Install a newer version with: pip install -U "obsbot-tiny2[vision]"')
    number = getattr(cv2.aruco, spec.dictionary, None)
    if not spec.dictionary.startswith("DICT_") or number is None:
        raise ValueError(f"OpenCV has no marker dictionary {spec.dictionary!r}")
    dictionary = cv2.aruco.getPredefinedDictionary(number)
    needed, available = spec.squares_across * spec.squares_down // 2, len(dictionary.bytesList)
    if needed > available:
        raise ValueError(f"a {spec.squares_across}x{spec.squares_down} board needs {needed} markers, "
                         f"but {spec.dictionary} has {available}")
    board = cv2.aruco.CharucoBoard((spec.squares_across, spec.squares_down), spec.square_mm, spec.marker_mm,
                                   dictionary)
    return board, dictionary


def board_layout(spec: BoardSpec | None = None, margin_mm: float = MARGIN_MM) -> BoardLayout:
    """Return the black and white areas of a board with a white margin.

    The pattern is the same as the pattern of `cv2.aruco.CharucoBoard`, which `BoardDetector` uses.
    Raises `ValueError` for a size or a dictionary that cannot make a board.
    """
    spec = spec or BoardSpec()
    if not (math.isfinite(margin_mm) and margin_mm >= 0):
        raise ValueError("the margin must be 0 or more")
    size = max(spec.squares_across, spec.squares_down) * spec.square_mm + 2 * margin_mm
    if size > MAXIMUM_SIZE_MM:
        raise ValueError(f"the board is too large: {size:g} mm with its margin (maximum {MAXIMUM_SIZE_MM:g} mm)")
    board, dictionary = _opencv_board(spec)
    square, marker = spec.square_mm, spec.marker_mm

    def line(position: float) -> float:
        return round(margin_mm + position, 6)

    # The squares with a marker are the white squares. All other squares are black.
    markers = {}
    for number, corners in zip(np.asarray(board.getIds()).ravel(), board.getObjPoints(), strict=True):
        x, y = np.asarray(corners, float).reshape(4, -1)[:, :2].mean(axis=0)
        markers[int(x // square), int(y // square)] = int(number)

    black = []
    cells = dictionary.markerSize + 2          # One black border cell on each side of the bits.
    cell = marker / cells
    for row in range(spec.squares_down):
        for column in range(spec.squares_across):
            left, top = column * square, row * square
            if (column, row) not in markers:
                black.append((line(left), line(top), line(left + square), line(top + square)))
                continue
            bits = dictionary.generateImageMarker(markers[column, row], cells, borderBits=1) < 128
            left, top = left + (square - marker) / 2, top + (square - marker) / 2
            black.extend((line(left + i * cell), line(top + j * cell),
                          line(left + (i + 1) * cell), line(top + (j + 1) * cell))
                         for j, i in np.argwhere(bits).tolist())

    width = line(spec.squares_across * square + margin_mm)
    height = line(spec.squares_down * square + margin_mm)
    x_edges = sorted({0.0, width, *(value for x0, _, x1, _ in black for value in (x0, x1))})
    y_edges = sorted({0.0, height, *(value for _, y0, _, y1 in black for value in (y0, y1))})
    column_of = {value: index for index, value in enumerate(x_edges)}
    row_of = {value: index for index, value in enumerate(y_edges)}
    mask = np.zeros((len(y_edges) - 1, len(x_edges) - 1), bool)
    for x0, y0, x1, y1 in black:
        mask[row_of[y0]:row_of[y1], column_of[x0]:column_of[x1]] = True
    return BoardLayout(tuple(x_edges), tuple(y_edges), mask)


# ---- Paper ----

def board_image(spec: BoardSpec | None = None, *, margin_mm: float = MARGIN_MM,
                pixels_per_mm: float = PIXELS_PER_MM) -> np.ndarray:
    """Return the board as a grey picture: 0 is black and 255 is white."""
    if not (math.isfinite(pixels_per_mm) and pixels_per_mm > 0):
        raise ValueError("the number of pixels per millimetre must be more than 0")
    layout = board_layout(spec, margin_mm)

    def pixel(millimetres: float) -> int:
        return int(millimetres * pixels_per_mm + 0.5)

    picture = np.full((pixel(layout.height_mm), pixel(layout.width_mm)), 255, np.uint8)
    for x0, y0, x1, y1 in layout.rectangles():
        picture[pixel(y0):pixel(y1), pixel(x0):pixel(x1)] = 0
    return picture


def _deflate(data: bytes, row_length: int) -> bytes:
    """Compress `data` to a zlib stream. The result does not change with the version of zlib.

    A board picture has many equal rows and long runs of equal bytes. The function looks for these
    two repeats only, and writes one block with the fixed Huffman codes of RFC 1951.
    """
    output = bytearray(b"\x78\x01")
    buffer, count = 0, 0

    def put(value: int, bits: int) -> None:
        nonlocal buffer, count
        buffer |= value << count
        count += bits
        while count >= 8:
            output.append(buffer & 0xFF)
            buffer >>= 8
            count -= 8

    def code(value: int, bits: int) -> None:      # Huffman codes go in with the highest bit first.
        put(int(f"{value:0{bits}b}"[::-1], 2), bits)

    def symbol(number: int) -> None:
        if number < 144:
            code(0x30 + number, 8)
        elif number < 256:
            code(0x190 + number - 144, 9)
        elif number < 280:
            code(number - 256, 7)
        else:
            code(0xC0 + number - 280, 8)

    length_bases = (3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115,
                    131, 163, 195, 227, 258)
    distance_bases = (1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537,
                      2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577)

    def repeat(length: int, distance: int) -> None:
        index = max(i for i, base in enumerate(length_bases) if base <= length)
        symbol(257 + index)
        put(length - length_bases[index], 0 if index < 8 or index == 28 else index // 4 - 1)
        index = max(i for i, base in enumerate(distance_bases) if base <= distance)
        code(index, 5)
        put(distance - distance_bases[index], max(0, index // 2 - 1))

    put(0b011, 3)                                 # The last block, with fixed codes.
    position = 0
    while position < len(data):
        best_length, best_distance = 0, 0
        for distance in (row_length, 1):
            if not 0 < distance <= min(position, 32768):
                continue
            length = 0
            while (length < 258 and position + length < len(data)
                   and data[position + length] == data[position + length - distance]):
                length += 1
            if length > best_length:
                best_length, best_distance = length, distance
        if best_length >= 3:
            repeat(best_length, best_distance)
            position += best_length
        else:
            symbol(data[position])
            position += 1
    symbol(256)
    put(0, 7)                                     # Write the last bits.
    return bytes(output) + struct.pack(">I", zlib.adler32(data))


def png_bytes(spec: BoardSpec | None = None, *, margin_mm: float = MARGIN_MM,
              pixels_per_mm: float = PIXELS_PER_MM) -> bytes:
    """Return the board as a black and white PNG file that records its resolution."""
    picture = board_image(spec, margin_mm=margin_mm, pixels_per_mm=pixels_per_mm)
    height, width = picture.shape
    # One bit for each pixel. Each row starts with the filter number 0.
    rows = np.packbits(picture > 127, axis=1)
    data = np.hstack([np.zeros((height, 1), np.uint8), rows]).tobytes()

    def chunk(name: bytes, content: bytes) -> bytes:
        return struct.pack(">I", len(content)) + name + content + struct.pack(">I", zlib.crc32(name + content))

    per_metre = round(pixels_per_mm * 1000)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0))
            + chunk(b"pHYs", struct.pack(">IIB", per_metre, per_metre, 1))       # The unit 1 is the metre.
            + chunk(b"IDAT", _deflate(data, rows.shape[1] + 1))
            + chunk(b"IEND", b""))


def _number(value: float) -> str:
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def svg_text(spec: BoardSpec | None = None, *, margin_mm: float = MARGIN_MM) -> str:
    """Return the board as an SVG file. One unit of the file is 1 mm."""
    layout = board_layout(spec, margin_mm)
    width, height = _number(layout.width_mm), _number(layout.height_mm)
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}mm" height="{height}mm" '
             f'viewBox="0 0 {width} {height}" shape-rendering="crispEdges">',
             f'<rect width="{width}" height="{height}" fill="#fff"/>',
             '<g fill="#000">']
    lines += [f'<rect x="{_number(x0)}" y="{_number(y0)}" width="{_number(x1 - x0)}" height="{_number(y1 - y0)}"/>'
              for x0, y0, x1, y1 in layout.rectangles()]
    return "\n".join([*lines, "</g>", "</svg>"]) + "\n"


def pdf_bytes(spec: BoardSpec | None = None, *, margin_mm: float = MARGIN_MM) -> bytes:
    """Return the board as a PDF file of one page. The page has the size of the board and its margin."""
    layout = board_layout(spec, margin_mm)
    points_per_mm = 72 / 25.4
    width, height = _number(layout.width_mm * points_per_mm), _number(layout.height_mm * points_per_mm)
    scale = f"{points_per_mm:.9f}"
    # The matrix changes the unit to 1 mm and puts the zero position at the top left.
    stream = "".join([f"q\n{scale} 0 0 -{scale} 0 {height} cm\n0 g\n",
                      *(f"{_number(x0)} {_number(y0)} {_number(x1 - x0)} {_number(y1 - y0)} re\n"
                        for x0, y0, x1, y1 in layout.rectangles()),
                      "f\nQ\n"])
    objects = [
        "<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None >> >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Resources << >> /Contents 4 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}endstream",
    ]
    text = "%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, 1):
        offsets.append(len(text))
        text += f"{number} 0 obj\n{content}\nendobj\n"
    table = len(text)
    text += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    text += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    text += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{table}\n%%EOF\n"
    return text.encode("ascii")


# ---- 3D print ----

# The corners of a box, and for each face its normal and its two triangles.
_FACES = (
    ((0, 0, -1), ((0, 2, 1), (0, 3, 2))), ((0, 0, 1), ((4, 5, 6), (4, 6, 7))),
    ((0, -1, 0), ((0, 1, 5), (0, 5, 4))), ((1, 0, 0), ((1, 2, 6), (1, 6, 5))),
    ((0, 1, 0), ((2, 3, 7), (2, 7, 6))), ((-1, 0, 0), ((3, 0, 4), (3, 4, 7))),
)


def _stl(boxes: list[tuple[float, float, float, float, float, float]]) -> bytes:
    """Return a binary STL file of boxes `(x0, y0, z0, x1, y1, z1)`."""
    parts = [b"ChArUco board".ljust(80, b" "), struct.pack("<I", 12 * len(boxes))]
    for x0, y0, z0, x1, y1, z1 in boxes:
        corners = ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                   (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1))
        for normal, triangles in _FACES:
            for triangle in triangles:
                parts.append(struct.pack("<12fH", *normal, *(v for i in triangle for v in corners[i]), 0))
    return b"".join(parts)


def stl_bytes(spec: BoardSpec | None = None, *, margin_mm: float = MARGIN_MM, thickness_mm: float = THICKNESS_MM,
              inlay_mm: float = INLAY_MM, mirrored: bool = True) -> tuple[bytes, bytes]:
    """Return the STL files `(black, white)` of a plate with the board as an inlay.

    With `mirrored`, the face of the board is the underside of the model, on the bed of the printer.
    The model is a mirror image when you look from above, and the finished face reads correctly.
    With `mirrored=False`, the face is the top of the model.
    """
    if not (math.isfinite(thickness_mm) and 0 < inlay_mm < thickness_mm):
        raise ValueError("the inlay must be more than 0 and less than the thickness of the plate")
    layout = board_layout(spec, margin_mm)
    width, height = layout.width_mm, layout.height_mm
    face = (0.0, inlay_mm) if mirrored else (thickness_mm - inlay_mm, thickness_mm)
    body = (inlay_mm, thickness_mm) if mirrored else (0.0, thickness_mm - inlay_mm)

    def box(rectangle: Rectangle) -> tuple[float, float, float, float, float, float]:
        x0, y0, x1, y1 = rectangle
        if mirrored:
            x0, x1 = width - x1, width - x0
        # The y axis of a picture points down, and the y axis of the model points up.
        return (x0, height - y1, face[0], x1, height - y0, face[1])

    black = [box(rectangle) for rectangle in layout.rectangles(True)]
    white = [box(rectangle) for rectangle in layout.rectangles(False)]
    white.append((0.0, 0.0, body[0], width, height, body[1]))
    return _stl(black), _stl(white)


# ---- All files ----

def board_stem(spec: BoardSpec, margin_mm: float = MARGIN_MM) -> str:
    """Return the start of the file names of a board, for example `charuco-9x7-25mm`.

    A marker size, a dictionary or a margin that is not the default is also in the name.
    """
    stem = f"charuco-{spec.squares_across}x{spec.squares_down}-{spec.square_mm:g}mm"
    if not math.isclose(spec.marker_mm, 0.75 * spec.square_mm):
        stem += f"-marker{spec.marker_mm:g}mm"
    if spec.dictionary != BoardSpec().dictionary:
        stem += f"-{spec.dictionary}"
    if margin_mm != MARGIN_MM:
        stem += f"-margin{margin_mm:g}mm"
    return stem


def _check_readable(spec: BoardSpec, margin_mm: float) -> None:
    """Raise `ValueError` if the detector cannot find all corners in a picture of the board."""
    picture = board_image(spec, margin_mm=min(margin_mm, spec.square_mm),
                          pixels_per_mm=_CHECK_PIXELS_PER_SQUARE / spec.square_mm)
    found = len(BoardDetector(spec).detect(picture))
    if found != spec.corner_count:
        raise ValueError(f"the detector finds only {found} of {spec.corner_count} corners on this board. "
                         "Change the marker size; the default is 0.75 of a square")


def write_board_files(folder: str | os.PathLike[str], spec: BoardSpec | None = None, *, margin_mm: float = MARGIN_MM,
                      thickness_mm: float = THICKNESS_MM, inlay_mm: float = INLAY_MM,
                      overwrite: bool = False) -> list[Path]:
    """Write the PDF, SVG, PNG, JSON and STL files of a board to a folder. Return their paths.

    The function examines all values before it writes the first file. It raises `ValueError` if the
    detector cannot read the board. It also raises it, without `overwrite`, if a file with the same
    name has different content.
    """
    spec = spec or BoardSpec()
    black, white = stl_bytes(spec, margin_mm=margin_mm, thickness_mm=thickness_mm, inlay_mm=inlay_mm)
    layout = board_layout(spec, margin_mm)
    _check_readable(spec, margin_mm)
    description = {
        "board": spec.to_dict(),
        "margin_mm": margin_mm,
        "page_mm": [layout.width_mm, layout.height_mm],
        "png_pixels_per_mm": PIXELS_PER_MM,
        "plate_mm": [layout.width_mm, layout.height_mm, thickness_mm],
        "inlay_mm": inlay_mm,
        "stl_mirrored": True,
    }
    contents = {
        ".pdf": pdf_bytes(spec, margin_mm=margin_mm),
        ".svg": svg_text(spec, margin_mm=margin_mm).encode("ascii"),
        ".png": png_bytes(spec, margin_mm=margin_mm),
        ".json": (json.dumps(description, indent=2) + "\n").encode("ascii"),
        "-black.stl": black,
        "-white.stl": white,
    }
    folder = Path(folder).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    files = {folder / (board_stem(spec, margin_mm) + suffix): content for suffix, content in contents.items()}
    if not overwrite:
        for path, content in files.items():
            if path.exists() and path.read_bytes() != content:
                raise ValueError(f"{path} exists and is different. To replace it, give --overwrite "
                                 "(in Python, overwrite=True)")
    for path, content in files.items():
        path.write_bytes(content)
    return list(files)
