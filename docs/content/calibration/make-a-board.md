---
title: "Make a calibration board"
weight: 20
description: "Print the ChArUco board on paper or with a 3D printer, then measure it."
---

## Purpose

A ChArUco board is a chessboard with a numbered marker in each white square. The
[lens calibration](lens-calibration.md) and the [offset calibration](offset-calibration.md) compare the board in
a picture with its true dimensions. Thus the board must be flat, and you must know the size of its squares.

The default board has 9 squares across and 7 down, thus it has 48 inner corners. Each square is 25 mm, and each
marker is 18.75 mm. The markers come from the OpenCV dictionary `DICT_4X4_50`. With its white margin of 5 mm, the
board is 235 mm x 185 mm.

> [!NOTE]
> **Technical preview.** The board files are a part of the calibration, which is a [technical preview](../concepts/supported-cameras.md#technical-preview). Software
> rendered the files and found all 48 corners. Examine your print before you use it.

## Before you start

Select one of these methods:

| Method | What you need |
|---|---|
| [Paper](#print-on-paper) | A printer for A4 or US Letter, matte paper, glue, and a flat, stiff plate |
| [3D printer](#print-with-a-3d-printer) | A printer that can use two filaments in one layer, and a bed of 235 mm x 185 mm or more |

For the two methods, you also need calipers or a steel rule.

We do not recommend a board on a screen. The pixel size of a screen is not known exactly, and its surface causes
glare.

## Get the files

Download the files of the default board:

<ul>
<li><a href="../../boards/charuco-9x7-25mm.pdf" download>charuco-9x7-25mm.pdf</a>: one page, for a paper printer</li>
<li><a href="../../boards/charuco-9x7-25mm.svg" download>charuco-9x7-25mm.svg</a>: vector picture, in millimetres</li>
<li><a href="../../boards/charuco-9x7-25mm.png" download>charuco-9x7-25mm.png</a>: picture of 254 dots per inch</li>
<li><a href="../../boards/charuco-9x7-25mm-black.stl" download>charuco-9x7-25mm-black.stl</a>: black part, for a 3D printer</li>
<li><a href="../../boards/charuco-9x7-25mm-white.stl" download>charuco-9x7-25mm-white.stl</a>: white part, for a 3D printer</li>
<li><a href="../../boards/charuco-9x7-25mm.json" download>charuco-9x7-25mm.json</a>: record of the dimensions</li>
</ul>

The repository also has these files, in `docs/static/boards/`.

As an alternative, make the files with the command. It needs the `vision` extra, and no camera:

```sh
obsbot-tiny2 calibrate board --out board
```

```text
saved board/charuco-9x7-25mm.pdf
saved board/charuco-9x7-25mm.svg
saved board/charuco-9x7-25mm.png
saved board/charuco-9x7-25mm.json
saved board/charuco-9x7-25mm-black.stl
saved board/charuco-9x7-25mm-white.stl
Print at 100 % ("actual size"). Do not use "fit to page".
Measure several squares of the print. Give the size of one square to the calibration commands with --square-mm.
```

## Print on paper

1. Open the PDF file.
2. Select paper in landscape orientation.
3. Set the scale to 100 %, or "actual size". Do not use "fit to page".
4. Print on matte paper.
5. Glue the full sheet to the plate, for example glass or aluminium. The sheet must have no bubbles.
6. [Measure the board](#measure-the-board).

Do not use glossy lamination or a glossy cover, because glare hides the markers.

## Print with a 3D printer

The two STL files are one plate, 235 mm x 185 mm x 4 mm. The unit of the files is the millimetre. A bed of
220 mm x 220 mm is too small. For a smaller bed, see [Other sizes](#other-sizes).

1. Load the two STL files together, as one object with two parts.
2. Give the black part a matte black filament.
3. Give the white part a matte white filament.
4. Do not move one part relative to the other. Do not turn over or mirror the parts.
5. Use a layer height that divides 0.6 mm, for example 0.2 mm.
6. Print the plate.
7. Put the plate on a flat surface, and make sure that it is flat.
8. [Measure the board](#measure-the-board).

The pattern is in the first 0.6 mm of the plate, thus the printer prints the face down, on the bed. For this
reason, the model is a mirror image when you look at it from above. The finished face reads correctly.

Use a textured bed, because it gives a matte face. A smooth bed can give a shiny face, which causes glare.

## Measure the board

A printer can change the size. Measure each board, from paper or from a 3D printer.

1. Measure across several squares, without the margin. For example, 8 squares of 25 mm are 200 mm.
2. Divide the value by the number of squares. For example, 200.8 mm / 8 = 25.1 mm.
3. Measure in the other direction also. The default board has 7 squares in this direction, thus measure 6 of them:
   for example 150.6 mm / 6 = 25.1 mm.
4. Compare the two results. If they are different by more than 0.25 %, print the board again. For example, 0.25 % is
   0.5 mm in 200 mm.
5. Write the size of one square on the back of the board.
6. Give this size to the calibration commands with `--square-mm`.

```sh
obsbot-tiny2 calibrate lens capture --square-mm 25.1
```

The markers change by the same factor as the squares. Without `--marker-mm`, the commands use 0.75 of the square
size. If your board has a different ratio, give `--marker-mm` also.

The square size has a different effect on each step:

| Step | Effect of a wrong square size |
|---|---|
| Lens calibration | None on the lens. Only the distances that the command prints are wrong. |
| Offset calibration | The offset has the same relative error. If the size is 1 % wrong, the offset is 1 % wrong. |
| Floor calibration | None. This step uses the distances that you measure on the floor. |

## Examine the board

Examine the flatness first:

1. Put a steel rule on its edge across the face, from one corner to the opposite corner.
2. Look for light between the rule and the board.
3. Do the same across the other diagonal.
4. If a gap is larger than approximately 0.5 mm, do not use the board. Glue the sheet again, or use a stiffer plate.

The limit of 0.5 mm is calculated, not tested. At 1 m and a tilt of 45 degrees, this gap moves a corner by approximately
1 pixel. The lens calibration permits an RMS error of 0.8 pixels.

Make sure that all these conditions are true:

- The board is flat. The rule touches it along the two diagonals.
- The surface has no glare when you turn it below a lamp.
- The black areas are black, and the white margin is on all sides.
- The two measured directions give square sizes that agree within 0.25 %.

Then hold the board in front of the camera and start the
[lens calibration](lens-calibration.md). The live page shows an orange point on each corner that the software finds.

## Other sizes

Give the dimensions to the command:

```sh
obsbot-tiny2 calibrate board --out board --squares 8x7 --square-mm 25
```

This board is 210 mm x 185 mm with its margin. Give the same `--squares`, `--marker-mm` and `--dictionary` values
to the calibration commands, and the measured `--square-mm`:

```sh
obsbot-tiny2 calibrate lens capture --squares 8x7 --square-mm 25.1
```

A board needs one marker for each white square. `DICT_4X4_50` has 50 markers. For a board with more white squares,
use a larger dictionary, for example `DICT_4X4_100`.

## If it fails

| Message | Cause | Remedy |
|---|---|---|
| `<file> exists and is different. To replace it, give --overwrite ...` | The folder has a file with the same name and different content. | Use a different `--out` folder, or add `--overwrite`. |
| `the board must have 4 squares or more in each direction` | `--squares` is too small. | Give 4 or more in each direction. |
| `'<text>' is not a number of squares; use for example 9x7` | The form of `--squares` is wrong. | Use the form `ACROSSxDOWN`. |
| `the square size must be more than 0` | `--square-mm` is wrong. | Give the size in millimetres. |
| `the markers must be smaller than the squares` | `--marker-mm` is too large, or 0 or less. | Give a smaller marker, or remove the option. |
| `the margin must be 0 or more` | `--margin-mm` is negative. | Give 0 or more. |
| `the board is too large: <size> mm with its margin (maximum 1500 mm)` | One side is more than 1500 mm. | Use fewer or smaller squares. |
| `OpenCV has no marker dictionary '<name>'` | The name of the dictionary is wrong. | Use an OpenCV name, for example `DICT_4X4_100`. |
| `a <size> board needs <number> markers, but <name> has <number>` | The dictionary has too few markers. | Use a larger dictionary. |
| `the inlay must be more than 0 and less than the thickness of the plate` | `--inlay-mm` and `--thickness-mm` do not agree. | Decrease the inlay or increase the thickness. |
| `the detector finds only <number> of <number> corners on this board. ...` | The software cannot read a board of these dimensions. | Remove `--marker-mm`. The default is 0.75 of a square. |
| `this OpenCV version has no ChArUco board. ...` | The OpenCV package is too old. | Run the command in the message. |

The command examines the values before it writes the first file.

## Accuracy

The files have the exact dimensions. Your printer sets the accuracy of the board. The offset calibration expects an
error of 0.25 % in the measured square size. For a square of 25 mm, that is 0.06 mm.

If you measure across 8 squares with an error of 0.2 mm, the error of one square is 0.025 mm.

## Limits

- The software cannot find a wrong square size or a board that is not flat.
- The library does not support a board on a screen.

## Files

The command writes six files to the `--out` folder. The default is the current folder. It does not use the state
folder. The names start with `charuco-9x7-25mm`: the squares and the square size. A marker size, a dictionary or a
margin that is not the default is also in the name.

| End of the name | Content |
|---|---|
| `.pdf` | One page with the size of the board, for a paper printer |
| `.svg` | A vector picture, in millimetres |
| `.png` | A picture of 254 dots per inch |
| `.json` | A record of the dimensions. The calibration commands do not read it. |
| `-black.stl`, `-white.stl` | The two parts for a 3D printer |

## Options

| Option | Function |
|---|---|
| `--out FOLDER` | The folder for the files (default: the current folder). |
| `--overwrite` | Replace files that have the same name and different content. |
| `--squares ACROSSxDOWN` | The number of squares, 4 or more in each direction (default 9x7). |
| `--square-mm MM` | The side of a square (default 25). |
| `--marker-mm MM` | The side of a marker (default 0.75 of a square). |
| `--dictionary NAME` | The marker dictionary (default `DICT_4X4_50`). |
| `--margin-mm MM` | The white border (default 5). |
| `--thickness-mm MM` | The thickness of the 3D-printed plate (default 4). |
| `--inlay-mm MM` | The depth of the black areas from the face (default 0.6). |

## Next

[Lens calibration](lens-calibration.md)
