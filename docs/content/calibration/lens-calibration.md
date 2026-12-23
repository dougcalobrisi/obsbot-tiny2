---
title: "Lens calibration"
weight: 30
description: "Capture views of a ChArUco board on a live page, and install the lens calibration."
---

## Purpose

The lens calibration finds the focal length, the optical centre and the distortion of the lens. All other steps
except the [homography](homography.md) need it. The [aim at a pixel](../guides/points-and-aiming.md#look-at-that)
needs no floor calibration. But then you must give the picture rotation, and the signs if they are -1.

The result is correct for one camera, one focus level and zoom level 0. The camera model calculates the effect of
the other zoom levels. The result stays correct when you move the camera.

> [!NOTE]
> **Technical preview.** This step is a [technical preview](../concepts/supported-cameras.md#technical-preview). The
> [calibration overview](overview.md#what-is-tested) shows what ran with a camera.

## Before you start

What must be done:

- Install the `vision` extra, and on macOS ffmpeg. See [Pictures](../guides/capture.md).
- [Make a board and measure it](make-a-board.md).
- Close all programs that use the video of the camera.

> [!CAUTION]
> The command sets all AI features to off, because they can move the camera. The camera stores this setting, and the
> command does not set the features to on again.

The room:

- Hold the default board approximately 1 m from the camera. Do not hold it farther away than 1.3 m, because the detector
  can lose a tilted board. A smaller distance is correct if the orange points show. These values are from a simulation
  with an approximate focal length and an assumed blur. Your lens can be different. See [Limits](#limits).
- Use bright, even light. A moving board must not be blurred, and its surface must have no glare.
- A second person or a stand helps, because you must hold the board still and look at the page.

Do the lens calibration with the camera upright, before you attach it upside down. The lens file must be from a picture
that the camera does not turn. If the camera is upright, its position is not important. The software does not turn the
gimbal.

## Steps

### Start and find the focus

1. Aim the camera at the area that you want to measure later. The focus search uses the middle of this picture.
2. Keep the board out of the picture.
3. Start the capture. Give the measured size of a square.

   ```sh
   obsbot-tiny2 calibrate lens capture --square-mm 25.1
   ```

   The command sets the AI features to off, and tells which features were on. It sets the zoom to 0. It prints the
   address of the live page and opens the page in your browser. You must see lines of this form:

   ```text
   all AI features are off. The camera stores this setting.
   live page: http://127.0.0.1:8765/<token>/
   ```

4. If the page does not open, copy the full address into a browser. The address has the form
   `http://127.0.0.1:8765/<token>/`.
5. Wait while the software tries the focus levels. This takes approximately 25 s, calculated from the waits in the code. Do
   not move the camera or walk through the picture. The page shows:

   ```text
   FOCUS: aim the camera at the area to measure, without the board.
   focus level 6
   ```

The software locks the focus at the sharpest level. In the terminal, you must see lines of this form. The sharpness has the
largest value at the selected level:

```text
focus level and sharpness: 0: 4, 2: 9, 4: 42, 5: 214, 6: 1013, 7: 48182, 8: 1013, 10: 42, 12: 9, 14: 4, 16: 3, 18: 3, 20: 3
the focus is locked at level 7
```

This example is from synthetic pictures. Then the page shows `VIEWS 0/30`. If the selected level is 20 or 21, the best level can
be higher: see [The focus](#the-focus).

### Capture the views

The live page has no buttons. It shows the picture, and a text at the top. An orange point is on each board corner
that the software finds. The text has this form:

```text
VIEWS 7/30   coverage 29%   reach 0%   angles: face on, tilted down, tilted left, tilted right, tilted up
next: move the board into the bottom left corner of the picture
```

| Text | Meaning |
|---|---|
| `VIEWS 7/30` | The software has 7 views of the 30 that it wants. |
| `coverage` | The part of the picture where board corners were. The picture has 6 x 4 cells. |
| `reach` | How far the board corners go into the weakest corner of the picture: 0 % is the middle, 100 % is the corner. |
| `angles` | The board angles that the software has. It wants all five. |
| `next` | What to do now. |
| `KEPT` | The software kept a view. This text shows for approximately 1 second. |

1. Hold the board in front of the camera. You must see an orange point on each inner corner. If there are no points, bring
   the board nearer.
2. Do the instruction after `next`.
3. Hold the board still until the page shows `KEPT`. On macOS, the computer also plays a sound. The number after `VIEWS`
   must increase by 1.
4. Do steps 2 and 3 again until the command has 30 views. Before the last view, `coverage` must be 70 % or more, `reach`
   must be 90 % or more, and `angles` must show five names.

The page asks for these views, one after the other:

1. `hold the board face on`: the board is parallel to the picture.
2. `hold the board tilted left, 30 to 45 degrees`, then `right`, `up` and `down`. `tilted left`: the face
   of the board points to the left side of the picture. The picture is not a mirror. If you look at the camera, this is
   your right side. `tilted up`: the face points up.
3. `move the board into the top left corner of the picture`, or into a different corner.
4. `move the board to the top left of the picture`, or to a different area that has no board corners.
5. `continue with new angles and distances, near the edges of the picture`: the page has no more requests.

The software keeps a view only if all these conditions are true:

| Condition | Limit |
|---|---|
| Visible corners | One half of all corners, 24 of the 48 of the default board |
| The board is still | The corners move less than 12 pixels each second, at 3840x2160 |
| The view is new | The angle, the position or the distance is clearly different from each earlier view |

> [!TIP]
> A part of the board can be out of the picture. To get a high `reach`, move the board until approximately one half of
> its corners are visible in the corner of the picture. This is possible because each marker has a number.

To stop before 30 views, press Ctrl-C in the terminal. The command then uses the views that it has.

## The result

After the capture, the command calculates the lens and prints a report. This example is from synthetic pictures, after one
`--add`. It does not show the values of a real camera:

```text
38 views are in ~/.local/state/obsbot-tiny2/lens/20260131-140500
The focus stays locked at level 10. To set automatic focus: obsbot-tiny2 calibrate lens focus auto
views: 38 used
RMS error: 0.215 px at 3840x2160
focal length: 2694.8 x 2694.3 px (+/- 4.6)
optical centre: 1927.4, 1074.8
field of view: 70.9 x 43.7 degrees, 78.5 diagonal
distortion k1 k2 p1 p2 k3: -0.0696 +0.0473 +0.0007 -0.0005 -0.0071
coverage: 100%
reach: top left 94%, top right 95%, bottom left 95%, bottom right 96%
PASS
installed: ~/.local/state/obsbot-tiny2/lens.json
```

| Line | Meaning |
|---|---|
| `views` | The number of views in the solution. `removed:` lists the pictures that did not agree with the others. |
| `RMS error` | The typical difference (root mean square) between the found corners and the calculated corners. |
| `focal length` | The horizontal and the vertical value in pixels, and the uncertainty of the horizontal value. |
| `optical centre` | The pixel where the axis of the lens meets the picture. |
| `field of view` | The horizontal, vertical and diagonal angle of the picture. |
| `distortion` | Five values of the OpenCV lens model. |
| `coverage`, `reach` | The same values as on the live page, for the views in the solution. `reach` shows each corner. |
| `PASS` or `NOT GOOD: ...` | The verdict. The reasons follow `NOT GOOD:`. |

A result passes if all these conditions are true:

| Condition | Limit |
|---|---|
| Number of views | 15 or more |
| RMS error | 0.8 pixels or less |
| Coverage | 70 % or more |
| Reach into each corner of the picture | 90 % or more |
| Uncertainty of the focal length | 0.5 % or less |

If the result passes, the command installs it as `lens.json` in the state folder. The exit status is 0 for `PASS`, and
1 for `NOT GOOD`.

### Examine the picture

Open `undistorted-check.jpg` in the session folder. It is the last view without the distortion. Straight objects must
look straight in it, for example the edge of the board or a door.

### Compare with the gimbal

`check-gimbal` compares the focal length with the angles of the gimbal. The gimbal turns, and a board that does not move
must stay in the same direction.

The lens is not on the axes of the gimbal, thus its offset has an effect on this check. If a
[lens offset](offset-calibration.md) is installed, the check uses it. For this it must know the board: from the key `"board"`
in the input file, or from the board options.

> [!IMPORTANT]
> - **Without the offset, a correct lens can fail.** An offset of some centimetres can cause a difference of about 2 % at
>   1.5 m, and 6 % at 0.5 m. These values are from a simulation with a correct lens and a forward offset of 24 mm. Use a
>   board 3 m away or more.
> - **With the offset, a wrong lens can pass.** The offset is from the same lens, so it can hide a lens error. A board 3 m
>   away or more is better here also.
> - **The check ignores the picture rotation and the signs.** You cannot use it for a camera that needs these settings.
>
> See also [Examine the lens calibration](offset-calibration.md#examine-the-lens-calibration).

To see the board at 3 m, you need a larger board, for example with squares of 50 mm. With 9x7 squares and its margin, that
board is 460 mm x 360 mm, thus it does not fit on A3 paper. Fix the board, and aim the camera at it. Then this program makes
the input file. It moves the camera, and it sets the AI features to off:

```python
import json
import time

import cv2

from obsbot_tiny2 import Camera
from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.calibration.lens import BoardDetector, load_lens
from obsbot_tiny2.calibration.pointing import take_still_picture
from obsbot_tiny2.capture import open_capture

lens, views = load_lens(), []
detector = BoardDetector(BoardSpec(square_mm=50, marker_mm=37.5))
size = tuple(lens["image_size"])

with Camera.open() as camera:
    camera.disable_ai()                         # the camera stores this setting
    camera.set_focus(lens["focus"])
    camera.set_zoom(0)
    time.sleep(2)                               # the zoom needs 1 to 2 seconds
    start = camera.read_pose()
    with open_capture(camera, *size) as video:
        for pan, tilt in ((0, 0), (15, 0), (-15, 0), (0, 8), (0, -8)):
            camera.move_to(start.pan_degrees + pan, start.tilt_degrees + tilt)
            time.sleep(1)                       # let the move start
            still = take_still_picture(camera, video)
            corners = detector.detect(cv2.cvtColor(still.picture, cv2.COLOR_BGR2GRAY))
            if len(corners) == detector.spec.corner_count:      # each view needs all corners
                views.append({"pan": still.pose.pan_degrees, "tilt": still.pose.tilt_degrees,
                              "corners": [corners[number] for number in sorted(corners)]})

with open("sweep.json", "w") as file:
    json.dump({"size": size, "board": detector.spec.to_dict(), "views": views}, file)
print(f"{len(views)} views")
```

```sh
obsbot-tiny2 calibrate check-gimbal sweep.json
```

This example is from synthetic pictures, with an installed offset:

```text
The check uses the installed lens offset. The distance of the board is 2.97 m.
The offset is from the same lens, so it can hide a lens error. For a better check, use a board 3 m away or more.
difference between the board directions with this lens: 0.033 degrees
best focal length scale: 1.003 (difference 0.005 degrees)
PASS
```

| Line | Meaning |
|---|---|
| `The check uses ...` | Tells if the check uses the installed offset. If it does not, the line gives the reason. |
| `difference between the board directions` | How much the directions of the board disagree with this lens. |
| `best focal length scale` | The factor for the focal length that makes the directions agree best. |
| `PASS` or `NOT GOOD: ...` | The result passes if the factor is 0.99 to 1.01. |

Without the offset, the same input file gave a factor of 1.011 and `NOT GOOD: the best focal length is different by +1.1 %`.
The Python program above is not tested with a camera. `calibrate check-gimbal` is tested with a sweep from
a camera.

## If it fails

### NOT GOOD

If the result does not pass, the command does not install it. Add views to the same session. The command prints the
folder:

```sh
obsbot-tiny2 calibrate lens capture --add <folder>
```

The session keeps its board and its focus level. The capture stops when it has 3 new views or more, all five
angles, a coverage of 70 % and a reach of 90 %. A request can still show at that time. The capture stops at the latest
after 30 new views.

| Reason after `NOT GOOD:` | Cause | Remedy |
|---|---|---|
| `there are only <number> views (minimum 15)` | You stopped too early, or the solution removed many views. | Add views. |
| `the RMS error is <value> px (maximum 0.8)` | The board is not flat, or the board options are wrong. The board can also be blurred. | Examine the board and the light. Start a new session. |
| `the board covers <value> of the picture (minimum 70%)` | Large areas of the picture had no board. | Add views at the edges. |
| `the reach into the <corner> corner of the picture is <value> (minimum 90%)` | No board corner was near that picture corner. | Add views in that corner. Move a part of the board out of the picture. |
| `the uncertainty of the focal length is <value> (maximum 0.5%)` | The views are too similar, or most of them are face on. | Add tilted views at different distances. |

### The page does not keep a view

| What you see | Cause | Remedy |
|---|---|---|
| No orange points | The board is too far, too dark, or not the board of the options. | Hold it approximately 1 m from the camera, or nearer. Use more light. Make sure that `--squares` and `--dictionary` are correct. |
| Orange points on a part of the board | Glare or blur hides the markers. | Turn the board away from the lamp. |
| Orange points, but no `KEPT` | The board moves, or the view is almost the same as an earlier view. | Put the board against a support. Do the instruction after `next`. |

### Messages

| Message | Cause | Remedy |
|---|---|---|
| `only <number> views show sufficient corners; a good calibration needs 15 or more` | Fewer than 4 views are usable, thus there is no solution. | Add views with `--add`. |
| `you cannot use <options> with --add: an earlier session keeps its own values` | `--add` does not accept `--focus-levels` or board options. | Remove the options. |
| `the focus level of that session is <level>; you cannot change it` | `--focus` is different from the level of the session. | Remove `--focus`. |
| `cannot read the picture <file>` | A picture of the session is missing or damaged. | Start a new session. |
| `cannot write the picture <file>: ...` | The disk is full, or you cannot write to the folder. | Make space, then use `--add`. |
| `<file> is not from a lens calibration: <names> not found` | The folder is from a different step. | Give a folder in `lens/`. |
| `cannot use port <port>: ... Select a different port.` | A different program uses the port. | Add `--port` with a different number. |
| `these AI features are still on: <names>` | The camera did not set the features to off. | Start the command again. See [Troubleshooting](../troubleshooting.md#the-camera-moves-without-a-command). |
| `The check does not use the installed lens offset: the board is not known; ...` | The input file has no key `"board"`. | Give the board options, or add the key. |
| `The check does not use the installed lens offset: each view must contain the <number> corners of the board. ...` | A view has too few corners, or the board options are wrong. | Use only views with all corners. Examine the board options. |
| `The check does not use the installed lens offset: the corners of a view do not agree with the board; ...` | The corners are not in the order of their numbers, or the board is wrong. | Make the file with the program on this page. |
| `the check needs two views or more` | `sweep.json` has too few views. | Make sure that all board corners are visible in each pose. |

For messages about the camera, the video and the files, see [Calibration problems](troubleshooting.md).

## Accuracy

There is no accuracy value from a real camera. The report gives an estimate for your lens. The software keeps the
uncertainty in `lens.json`, and the [offset calibration](offset-calibration.md#accuracy) uses it.

The uncertainty does not include a board that is not flat or a wrong distortion model. Compare the results of the
model with points that you measured.

## Limits

- **One focus level.** The lens is correct only at the level of the calibration. Lock the focus at this level before you
  use the calibration.
- **Zoom level 0.** The command sets it at the start. Do not change the zoom during the capture. The software does not
  examine the zoom again.
- **The size of the markers.** OpenCV ignores a marker with a perimeter of less than 3 % of the picture width. At
  3840x2160, that is a marker side of less than 29 pixels. The largest distance of the default board depends
  on the focal length, the tilt and the blur. A board with larger squares operates at a larger distance. The table shows a
  simulation with rendered pictures, in steps of 0.1 m. It gives the largest distance with 24 visible corners or more:

  | Focal length | Face on | 30 degrees | 45 degrees | 45 degrees, with a blur of 2 pixels |
  |---|---|---|---|---|
  | 2400 pixels | 1.5 m | 1.4 m | 1.3 m | 1.2 m |
  | 2700 pixels | 1.7 m | 1.5 m | 1.5 m | 1.3 m |

- **One picture shape.** The calibration uses 3840x2160 pictures. The library also uses it for 1920x1080 and 1280x720.
  On a Tiny 2 Lite, the camera makes the smaller pictures from the full picture. This is not tested on
  a Tiny 2.
- **The focus search is for large distances.** The default levels are 0 to 20. In one test on a Tiny 2 Lite, they were
  sufficient for objects at 3 m or more. For a nearer area, see [The focus](#the-focus).

## The focus

The focus stays locked after the capture. The level is in `lens.json`, in the key `focus`. Lock the same level before
you use the calibration, if a program changed it:

```sh
obsbot-tiny2 calibrate lens focus 10      # lock the focus at level 10
obsbot-tiny2 calibrate lens focus auto    # set automatic focus again
```

The offset calibration and the floor calibration lock this level themselves. The servers do not.

A higher level is for a smaller distance. If your area is nearer than 3 m, give other levels for the search, or lock the
focus yourself:

```sh
obsbot-tiny2 calibrate lens capture --focus-levels 20,30,40
obsbot-tiny2 calibrate lens capture --focus 30
```

You cannot use `--focus` and `--focus-levels` together. During the calibration, the near board is not fully sharp. This
is not a problem for the corner detection.

## Use a different computer

The live page accepts connections from this computer only. The token in the address is random for each run, thus other
users of the computer cannot open the page. To see the page on a different computer, forward the port with SSH:

```sh
ssh -L 8765:127.0.0.1:8765 user@camera-host
```

Start the capture on the camera computer with `--no-open`. Then open the full address that the command prints. This
is not tested with SSH.

## Files

A session is in `lens/<session>/` in the state folder. It contains the pictures, `session.json`, `lens.json` and
`undistorted-check.jpg`. Only your user can open the folder.

> [!CAUTION]
> The pictures show your room. Do not put them in a public issue or a repository.

See [Calibration files](files.md) to copy or delete the files. To calculate the lens again from the pictures, without a
camera:

```sh
obsbot-tiny2 calibrate lens solve <folder>
```

## Options

`calibrate lens capture`:

| Option | Function |
|---|---|
| `--focus LEVEL` | Lock the focus at this level, 0 to 100, and do not search. |
| `--focus-levels A,B,C` | Search for the focus in these levels (default 0,2,4 and so on to 20). |
| `--views N` | The number of views (default 30). With `--add`, the maximum number of new views. |
| `--add FOLDER` | Continue an earlier session with its focus and its board. |
| `--squares ACROSSxDOWN` | The number of squares (default 9x7). |
| `--square-mm MM` | The measured side of a square (default 25). |
| `--marker-mm MM` | The measured side of a marker (default 0.75 of a square). |
| `--dictionary NAME` | The marker dictionary (default `DICT_4X4_50`). |
| `--port PORT` | The port of the live page (default 8765). |
| `--no-open` | Do not open the page in the browser. |
| `--seconds S` | Stop the capture of the views after this time (default: no limit). |

Other commands:

| Command | Function |
|---|---|
| `calibrate lens solve FOLDER` | Calculate the lens again. `--force` installs a result that does not pass. |
| `calibrate lens focus LEVEL` | Lock the focus at a level from 0 to 100, or set `auto`. |
| `calibrate check-gimbal SWEEP [LENS]` | Compare a lens with the gimbal. The default is the installed lens. It accepts `--squares`, `--square-mm`, `--marker-mm` and `--dictionary`. One of them, or the key `"board"` in SWEEP, is necessary to use the lens offset. |

`calibrate --state FOLDER lens capture` uses a different state folder.

## Next

- [Offset calibration](offset-calibration.md), for near objects
- [Floor calibration](floor-calibration.md)
