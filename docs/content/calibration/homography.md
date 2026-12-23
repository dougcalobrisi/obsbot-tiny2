---
title: "Homography"
weight: 60
description: "Make a map from pixels to floor points for a camera that does not move, from four measured points."
---

## Purpose

A homography is a map from the pixels of a picture to points on a flat floor. You make it from four floor points
that you measure. It needs no board and no lens calibration. The calculation does not need the `vision` extra, but the
command `capture` in step 7 does.

Use it if the camera does not turn, zoom or move. If the camera turns or zooms, do the
[lens calibration](lens-calibration.md) and the [floor calibration](floor-calibration.md).

> [!NOTE]
> **Technical preview.** The homography is a [technical preview](../concepts/supported-cameras.md#technical-preview).

## Before you start

- Install the `vision` extra, and on macOS ffmpeg. See [Pictures](../guides/capture.md).
- Fix the camera in its position.
- Set all AI features to off, because they can move the camera: `obsbot-tiny2 ai off`.
- Get a tape measure and five small marks. Four marks make the map, and the fifth examines it.
- Use a flat floor and sufficient light to see the marks in a picture.

## Steps

1. Turn the camera to its final pose.

   ```sh
   obsbot-tiny2 move --pan 0 --tilt -30 --wait
   ```

2. Set the final zoom level.

   ```sh
   obsbot-tiny2 zoom 0
   ```

3. Put four marks on the floor, near the corners of the area that you measure. Three of them must not be on one
   line.
4. Put the fifth mark near the middle of the area.
5. Select a zero position and two directions at 90 degrees on the floor. You can select them freely.
6. Measure the position of each mark in metres.
7. Take a picture.

   ```sh
   obsbot-tiny2 capture floor.png --width 1280 --height 720
   ```

   You must see all five marks in the picture. If not, change the pose, then take the picture again.

8. Open the picture in an image editor, and read the pixel of each mark. The top left pixel is `[0, 0]`.
9. Write the four marks to `points.json`, in the same order in the two lists.

   ```json
   {
     "pixels": [[200, 650], [1080, 640], [860, 340], [420, 345]],
     "floor": [[-0.8, 1.2], [0.8, 1.2], [0.8, 3.0], [-0.8, 3.0]],
     "image_size": [1280, 720],
     "pose": {"pan": 0, "tilt": -30, "zoom": 0}
   }
   ```

10. Make the homography.

    ```sh
    obsbot-tiny2 calibrate homography --points points.json
    ```

11. [Examine the result](#examine-the-result) with the fifth mark.

`image_size` and `pose` are optional records. If the file does not contain `image_size`, the command uses
`--image-size`.

## The result

```text
saved ~/.local/state/obsbot-tiny2/homography.json for 1280x720 pictures
```

There is no PASS and no report. Four points give one exact solution, thus the software cannot find an error in
them. A wrong pixel or a wrong distance gives a wrong map with no message.

### Examine the result

Calculate the floor point of the fifth mark, and compare it with your measurement:

```python
from obsbot_tiny2.calibration.homography import apply_homography, load_homography

matrix = load_homography()["homography"]     # or give the path of the file
x, y = apply_homography(matrix, 640, 500)    # the pixel of the fifth mark
print(f"x {x:.2f} m, y {y:.2f} m")
```

With the example values, the program prints:

```text
x -0.00 m, y 1.77 m
```

`invert_homography` gives the reverse map, from a floor point to a pixel:

```python
from obsbot_tiny2.calibration.homography import invert_homography

u, v = apply_homography(invert_homography(matrix), 0.0, 2.0)
```

The result must agree with your measurement. If it does not, examine the pixels and the distances of the four marks.

## If it fails

| Message | Cause | Remedy |
|---|---|---|
| `the points do not give one homography; three of them can be on one line` | Three marks are on one line, or two marks are the same. | Move a mark, then measure again. |
| `a homography needs exactly four pixels and four floor points` | A list has more or fewer than four points. | Correct `points.json`. |
| `the points in <file> are not correct: ...` | A list is missing, or a point is not two numbers. | Correct `points.json`. The end of the message tells the problem. |
| `there is no file <file>` | The path of `--points` is wrong. | Give the correct path. |
| `'<text>' is not a size; use for example 1280,720` | The value of `--image-size` is wrong. | Give the width and the height with a comma between them. |
| `the homography maps this point to infinity` | In Python: the pixel is on the horizon of the floor. | Use a pixel that shows the floor. |
| `this homography has no inverse` | In Python: the matrix is not from four good points. | Make the homography again. |
| `<file> does not contain a homography` | In Python: the file is not from this command. | Give the correct file. |

## Accuracy

We have no accuracy value for the homography. The error is smallest near the four marks. It can increase quickly
far out of the area between them.

## Limits

- **One pose only.** The map is correct only for the pan, tilt, zoom and picture size of its picture. The library
  records them, but it does not examine them.
- **No distortion.** The homography assumes that the lens has no distortion. Thus the error is larger near the
  edges of the picture.
- **The horizon.** For a pixel above the horizon, the map gives a point that has no meaning, and no error.
- **Python only.** `CameraModel` and the servers do not use `homography.json`. The file does not tell which side
  of the horizon a pixel is on, thus a server cannot refuse a bad pixel.
- **An object hides the floor.** The map gives the floor point behind the object. See
  [Limits](../guides/pixel-to-floor.md#limits).

If the camera moves, or if its pan, tilt or zoom changes, make the homography again.

## Files

The command writes `homography.json` in the state folder. `--out` selects a different file. The file contains the
matrix, the picture size, the pose, the time and a note. Only your user can read it. See
[Calibration files](files.md) to copy or delete it.

## Options

| Option | Function |
|---|---|
| `--points FILE` | The JSON file with the points. Necessary. |
| `--image-size WIDTH,HEIGHT` | The picture size, if the file does not contain it (default 1280,720). |
| `--out FILE` | The file for the result (default `homography.json` in the state folder). |

`calibrate --state FOLDER homography` uses a different state folder.

## Next

- [Python API](../reference/python-api.md#calibrationhomography)
- [Calibration problems](troubleshooting.md)
