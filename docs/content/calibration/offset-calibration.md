---
title: "Offset calibration"
weight: 40
description: "Find the position of the lens on the gimbal, for correct positions of near objects."
---

## Purpose

The lens is not on the axes of the gimbal. Thus the lens moves when the gimbal turns. The offset calibration finds two
values:

- The lens offset: the position of the lens from the gimbal axes.
- The correction: the small fixed rotation between the gimbal angles and the direction of the lens.

This step is optional. Do it if you measure objects that are nearer than approximately 2 m, or if you need the highest
accuracy.

> [!NOTE]
> **Technical preview.** This step is a [technical preview](../concepts/supported-cameras.md#technical-preview). All accuracy values on this page are from
> simulations.

### When the offset is important

The offset is important for near objects. If the model ignores an offset of 20 mm, the largest direction error is in this
table. The values are calculated from the geometry, for a focal length of approximately 3000 pixels:

| Distance from the lens | Direction error | Error in a 3840x2160 picture |
|---|---|---|
| 0.5 m | 2.3 degrees | 120 pixels |
| 2 m | 0.6 degrees | 30 pixels |
| 5 m | 0.2 degrees | 12 pixels |

The angle readings of a still gimbal change by up to 0.2 degrees (measured on a Tiny 2 Lite). Thus, at 5 m, an offset of
20 mm has approximately the same effect as this error. The correction is important at all distances.

A direction error of 20 mm at the object can be larger on the floor. If the camera looks down at 30 degrees, the error
on the floor is up to 40 mm.

## Before you start

What must be done:

- The [lens calibration](lens-calibration.md) must be installed.
- You must know the [measured size of the squares](make-a-board.md#measure-the-board). The offset has the same relative
  error as this size.

The room:

- Attach the board to a wall or a stand, with its face to the camera. A tilt of up to 30 degrees is good. The board must
  not move.
- Put the camera 0.5 to 1 m from the board. Nearer than 0.4 m, the range of the gimbal is smaller and the board can be less
  sharp.
- Fix the base of the camera with tape, because the gimbal moves 25 times.
- Make sure that the gimbal can turn freely, and that the cable is long enough.
- Use bright, even light without glare. Nothing must move between the camera and the board.

Do this calibration with the camera upright on a table, if you can, before you attach it in its final position. The
result stays correct when you move the camera.

> [!CAUTION]
> The camera moves without more commands: up to 60 degrees of pan and 40 degrees of tilt from the start pose.
>
> The command also sets all AI features to off, because AI tracking can move the camera. The camera stores this setting,
> and the command does not set the features to on again.

## Steps

1. Attach the board and the camera.
2. Set the zoom to 0, and set the AI features to off.

   ```sh
   obsbot-tiny2 zoom 0
   obsbot-tiny2 ai off
   ```

3. Aim the camera at the centre of the board. The two angles are an example.

   ```sh
   obsbot-tiny2 move --pan 0 --tilt -10 --wait
   ```

4. Take a picture.

   ```sh
   obsbot-tiny2 capture board.jpg
   ```

   You must see the full board near the centre of the picture. If the board is not in the centre, change the two angles
   and take a new picture.

5. Start the calibration. Give the measured size of a square.

   ```sh
   obsbot-tiny2 calibrate offset capture --square-mm 25.1
   ```

6. Do not touch the board, the camera or the table until the command ends. This takes approximately 1 to 2 minutes, calculated
   from the waits in the code.

This step has no live page. The command does this work:

1. It sets the AI features to off, and prints which features were on.
2. It locks the focus at the level of the lens calibration, and sets the zoom to 0. The focus stays locked.
3. It finds the board, and calculates which poses keep 75 % or more of the board corners in the picture.
4. It turns the gimbal to 25 different poses. At each pose it waits until the gimbal is still, reads the pose, and takes a
   new picture.
5. It moves the camera back to the start pose, and sets the start zoom again.
6. It calculates the offset and prints a report.

The command prints one line for each pose. This example is from synthetic pictures:

```text
The camera moves now. Do not touch the board or the camera base.
AI features set to off: AI tracking. The camera stores this setting.
the focus is locked at level 10
the board is approximately 0.67 m from the lens
1/25 pan -0 tilt +0: 48 corners
2/25 pan -9 tilt +2: 48 corners
3/25 pan -9 tilt -6: 48 corners
```

You must see the correct distance in the line `the board is approximately ...`, and most of the corners in most lines. The command selects poses with 75 % or more of the corners in the picture. A line
with `not kept` tells that a pose gave no view. At the end, the camera goes back to its start pose.

To stop, press Ctrl-C. The command then calculates a result from the views that it has.

## The result

This example is from synthetic pictures. The true offset in them is 4 mm right, 12 mm up and 24 mm forward. The example
does not show the values of a real camera:

```text
views: 25 used
range: pan 60 degrees, tilt 30 degrees, 31 degrees across the sweep
board distance: 0.68 m
lens offset right: +3.2 mm (+/- 1.1, from the noise 0.1)
lens offset down: -11.1 mm (+/- 1.2, from the noise 0.1)
lens offset forward: +23.5 mm (+/- 1.1, from the noise 0.1)
rotation about right: +0.53 degrees (+/- 0.07, from the noise 0.04)
rotation about down: -0.43 degrees (+/- 0.05, from the noise 0.01)
rotation about forward: +0.79 degrees (+/- 0.03, from the noise 0.03)
RMS error: 0.10 px, gimbal angles 0.16 degrees
PASS
PASS means that the views agree. It does not prove the lens calibration. ...
This calibration is a technical preview. Compare the offset with a ruler.
installed: ~/.local/state/obsbot-tiny2/offset.json (this calibration is a technical preview)
```

| Line | Meaning |
|---|---|
| `views` | The number of views in the solution. `removed:` lists the numbers of the views that did not agree. |
| `range` | How far the gimbal turned. `across the sweep` is small if the pan and the tilt always change together. |
| `board distance` | The median distance from the lens to the middle of the board. |
| `lens offset` | The position of the lens from the gimbal axes. The directions are those of the picture. A negative `down` is up. |
| `rotation` | The correction, as a rotation about the three directions. |
| `+/-` | The uncertainty with the noise and the expected errors of the lens and the square size, as one standard deviation. |
| `from the noise` | The uncertainty from the noise only. More views decrease only this value. |
| `RMS error` | The difference between the found corners and the calculated corners. |
| `gimbal angles` | The difference between the reported angles and the angles that agree with the pictures. |

A result passes if all these conditions are true:

| Condition | Limit |
|---|---|
| Number of good views | 12 or more |
| Removed views | 25 % or less |
| Range of pan, range of tilt, and range across the sweep | 10 degrees or more for each |
| Distance of the board | 1.5 m or less |
| RMS error of the corners | 1.5 pixels or less at 3840x2160 |
| RMS error of the gimbal angles | 0.5 degrees or less |
| Uncertainty of each part of the offset | 5 mm or less |
| Length of the offset, and angle of the correction | 100 mm or less, and 10 degrees or less |

If the result passes, the command installs it as `offset.json` in the state folder. A new result replaces the old one. To
see the installed result again:

```sh
obsbot-tiny2 calibrate offset show
```

### Where are the gimbal axes?

The offset is the position of the lens from the point where the pan axis and the tilt axis meet. The library does not know
where this point is on the body. Its code tells only that the lens is a few centimetres away. The calibration finds the
distance, thus you do not need to measure it.

A comparison with a ruler is thus only approximate. Turn the camera to find a point near the centre of the two rotations,
and measure from there to the front of the lens. An offset with a wrong direction shows a problem. A difference of
some millimetres shows nothing.

## Calculate the floor again

If you did the floor calibration before, calculate it again after each new `offset.json`. New measurements are not
necessary:

```sh
obsbot-tiny2 calibrate floor solve ~/.local/state/obsbot-tiny2/floor/<session>
```

The offset command prints this command with the correct folder. A new floor calibration uses the installed offset.

The reason: a floor calibration without the offset contains a part of the correction in its roll and pitch. If the model
then adds the correction, it has its effect two times. We examined this in one
simulated room. The camera height was 2 m, the correction 0.9 degrees, and the points were 2 to 5 m away. The floor error
increased from 3 cm to 22 cm. Thus `CameraModel.load` does not add a new offset to an earlier floor calibration. It
gives a warning, and it uses the offset that the floor calibration was made with.

Other cases:

- **A new lens calibration.** Do the offset calibration again, then mark the floor again. The model does not use an
  `offset.json` from a different lens. But it continues to use all values of the old floor calibration, also the old
  offset in them. It gives a [warning](troubleshooting.md#warnings) until you mark the floor again. Its results can be
  wrong. `floor solve` is not sufficient, because a floor session keeps its old lens.
- **You delete `offset.json`.** The floor calibration keeps the offset that it was made with. To remove the offset,
  calculate the floor again.
- **You wrote `floor.json` with measured values**, and not from marks. The model uses the new offset immediately.

## Examine the lens calibration

PASS means that the views agree. It does not prove the lens calibration. The uncertainty in the report uses the values in
the lens file, and the lens can have a larger error than its file says.

A simulation shows the effect of a lens error. Its conditions are:

- 100 pairs of calibrations for each row. The board is at 0.5 m and at 1 m.
- The board turns at random by up to 20 degrees, or up to 30 degrees, about each of its three axes.
- The 25 poses are from the pose selection of the command. The angle noise is 0.2 degrees, and the corner noise 0.3 pixels.
- The focal length is approximately 3000 pixels. The lens has only the error of the row.

A focal length error of 1 % moved the forward offset by these values, for 90 % of the runs. All these results passed:

| Angles of the board | At 0.5 m | At 1 m |
|---|---|---|
| Up to 20 degrees | 3.4 to 7.5 mm | 7.5 to 14.8 mm |
| Up to 30 degrees | 1.8 to 6.8 mm | 4.2 to 14.1 mm |

An error of 0.01 in the distortion value k1 moved it by 4 to 9 mm. This is for 0.7 m and
angles of up to 20 degrees.

To look for a large error, capture the board from two distances. The difference must be 0.3 m or more:

1. Put the board 1 m from the camera, and do the offset calibration.
2. Put the board 0.5 m from the camera, and do the offset calibration again.
3. Compare the two sessions:

   ```sh
   obsbot-tiny2 calibrate offset compare <folder1> <folder2>
   ```

> [!TIP]
> The last result that passes stays installed. Thus capture the nearer board last, because its result is more accurate. To
> install a different session, use `obsbot-tiny2 calibrate offset solve <folder>`.

This example is from synthetic pictures with a good lens:

```text
board distances: 0.68 m and 1.08 m
difference right: -0.7 mm (maximum 1.9)
difference down: +0.3 mm (maximum 2.0)
difference forward: +0.0 mm (maximum 1.9)
the two results agree
This calibration is a technical preview. Compare the offset with a ruler.
```

The offset does not depend on the distance of the board, but the effect of a lens error does. `maximum` is the largest
difference that the uncertainty permits. If a session does not pass only because of the RMS error or the uncertainty, the
command compares it also. A large lens error can be the cause.

The comparison finds only large errors. The table is from the simulation above. The good lens has random errors: 0.2 %
for the focal length, 5 pixels for the optical centre and 0.25 % for the square size.

| Focal length error | Found, angles up to 20 degrees | Found, angles up to 30 degrees |
|---|---|---|
| None, with the good lens | 2 of 100: a false alarm | 1 of 100: a false alarm |
| 1 % | 45 of 100 | 28 of 100 |
| 2 % | 83 of 100 | 76 of 100 |
| 3 % | 87 of 100 | 85 of 100 |

The result depends much on the angle of the board and on the poses. A different simulation used
one fixed board angle and 20 poses. There, the comparison found 0 of 12 errors of 2 %, and 2 of 12 errors of 3 %. Thus
"the two results agree" does not prove the lens.

If the results do not agree, do the lens calibration again.

## If it fails

### NOT GOOD

If the result does not pass, the command does not install it. You cannot add views to an offset session. Correct the
conditions, then capture again.

| Reason after `NOT GOOD:` | Cause | Remedy |
|---|---|---|
| `there are only <number> good views (minimum 12)` | You stopped the command, or many poses gave no view. | Capture again. Read the lines with `not kept`. |
| `<number> of <number> views do not agree with the others; ...` | The board or the camera base moved. | Attach the two better, then capture again. |
| `the range of the pan is <value> degrees (minimum 10); ...` or `the range of the tilt ...` | Only a small range keeps the board in the picture. | Aim at the centre of the board. Increase the distance if it is less than 0.5 m. |
| `the pan and the tilt change together, ...` | The gimbal turned about almost one axis. | Aim at the centre of the board, and capture all 25 poses. |
| `the board is <value> m from the lens (maximum 1.5 m); ...` | The board is too far. | Put it 0.5 to 1 m from the camera. |
| `the gimbal angles have an RMS error of <value> degrees (maximum 0.5)` | The gimbal could not move freely, or the camera base moved. | Make sure that nothing touches the camera. |
| `the result is not probable: ...` | A sign or the picture rotation is wrong. | See [Camera upside down](floor-calibration.md#camera-upside-down). |
| `the RMS error is <value> px (maximum 1.50); ...` | The board is not flat or not sharp, or the lens calibration is not good. | Put the board 0.5 to 1 m from the camera. Examine the lens calibration. |
| `the uncertainty of the offset is too large: ...` | The board is too far, or the lens calibration is not accurate. | Put the board nearer, or improve the lens calibration. |

### The step fails again and again

If the result does not pass after two or three captures, go back to the lens calibration:

1. Make sure that you gave the measured `--square-mm`, and the same board options as for the lens calibration.
2. Read the report of the lens calibration again: `obsbot-tiny2 calibrate lens solve <folder>`. Give the session of the
   installed lens, because the command installs a result that passes.
3. Look at the RMS error. The limit is 0.8 pixels. A value near the limit can come from a board that is not flat.
4. Look at the uncertainty after `focal length`. For a good lens calibration, it is 0.2 % or less: 6 pixels for a focal
   length of 3000 pixels. The limit of 0.5 % is sufficient for the lens step, but an offset can then fail at 0.7 m.
5. Look at `cx` and `cy` in `standard_deviations` of `lens.json`. For a good lens calibration, they are 5 pixels or less.
6. Add tilted views near the corners with `--add`, or make a new lens calibration.
7. Put the board at 0.5 m, then do the offset calibration again.

If it continues to fail, you can use the lens and the floor calibration without an offset.

### Messages

| Message | Cause | Remedy |
|---|---|---|
| `there is no file <folder>/lens.json` | No lens calibration is installed. | Do the [lens calibration](lens-calibration.md). |
| `these AI features are still on: <names>` | The camera did not set the features to off. | Start the command again. See [Troubleshooting](../troubleshooting.md#the-camera-moves-without-a-command). |
| `the lens file contains no focus level. ...` | Your `--lens` file has no level, and the focus is automatic. | Lock the focus with the command in the message. |
| `the picture shows <number> of <number> board corners; ...` | The camera does not see one half of the board. | Aim at the board. Examine the board options. If the board is not sharp, increase its distance. |
| `the position of the board is not clear; turn the board to the camera` | The software cannot calculate the position of the board. | Turn the face of the board to the camera. |
| `no pose keeps the board in the picture; ...` | The board is at the edge of the picture or too near. | Aim at the centre of the board, or increase the distance. |
| `<pose>: not kept, the picture shows <number> board corners` | One pose has fewer than 8 corners. | Nothing, if 12 views or more are good. |
| `<pose>: not kept, the gimbal moved while the software took the picture` | The pose changed by more than 0.3 degrees. | Nothing, if 12 views or more are good. |
| `<pose>: not kept, the gimbal did not become still in 5 s` | The gimbal continued to move. | Nothing, if 12 views or more are good. If it occurs again and again, examine the support. |
| `only <number> views show sufficient corners; a good calibration needs 12 or more` | Fewer than 4 views are usable. | Capture again. |
| `the position of the board is not clear in a view` | One view gives no position of the board. | Capture again, with the board more to the front. |
| `the calibration needs 4 views or more` | `--views` is too small. | Give 12 or more. |
| `<file> is not from an offset calibration: <names> not found` | The folder is from a different step. | Give a folder in `offset/`. |
| `the distances of the board are <value> m and <value> m; ...` | `compare` needs a difference of 0.3 m or more. | Capture again at a different distance. |
| `the two results are not from the same lens calibration` | You installed a new lens between the two sessions. | Capture the two sessions again. |
| `the result of <folder> does not pass: ...` | A session is not good enough for `compare`. | Correct the reason in the message, then capture again. |
| `NOT GOOD: the offset changes with the distance of the board; ...` | The lens calibration has a large error. | Do the lens calibration again. |

For messages about the camera, the video and the files, see [Calibration problems](troubleshooting.md).

## Accuracy

These values are from a simulation, not from a camera. Each value is from 100 simulated calibrations with
random offsets, random angles of the board and random poses. Each calibration has 25 views, an angle noise of 0.2
degrees and a corner noise of 0.3 pixels. The values are one standard deviation, for the least accurate
of the three directions.

The good lens has an uncertainty of 0.2 % for the focal length and 5 pixels for the optical centre. The poor
lens has 0.5 % and 15 pixels.

| Distance of the board | From the noise only | Total with a good lens | Total with a poor lens |
|---|---|---|---|
| 0.5 m | 0.2 mm | 1.5 mm | 3.9 mm |
| 0.7 m | 0.3 mm | 2.0 mm | 5.3 mm, usually does not pass |
| 1 m | 0.6 mm | 2.8 mm | 7.4 mm, does not pass |
| 1.5 m | 1.1 mm | 4.0 mm, passes in fewer than one half of the runs | 10.4 mm, does not pass |

The values are approximate. They change with the angle of the board and with the poses.

The lens calibration limits the accuracy, not the gimbal noise. The lens error increases with the distance.
Thus use a good lens calibration and a board at 0.5 to 1 m. A nearer board is more accurate.

A real camera can be less accurate. The focus is locked for a larger distance, thus a near board is
not fully sharp. The uncertainty also does not include an error of the distortion values.

## Limits

- **A PASS does not prove the lens calibration.** See
  [Examine the lens calibration](#examine-the-lens-calibration).
- **One axis is not sufficient.** If only the pan changes, two values are not visible: the offset along the pan axis (down),
  and the rotation about it. If only the tilt changes, the hidden part is the offset to the right. The same occurs if
  the pan and the tilt always change together. The result then does not pass.
- **The zero point of the pan is not visible.** A constant pan error looks the same as a turned board. The yaw of the
  `Mount` contains it.
- **A gap between the axes is not visible.** The gimbal can have a small distance between its two axes. Such a gap can
  be at right angles to the two axes. It then adds approximately 0.7 of its length to the forward offset. This value
  is from a simulation of gaps of 5 mm and 10 mm, with the board at 0.5 to 1 m: 0.6 to 0.8. The RMS error does not
  show it. Two runs at different distances or tilts also do not show it. The model stays as accurate as the pictures,
  but the forward value is then not the true position of the lens. Only a ruler can show the gap.
- **An error of the optical centre** goes into the correction and the offset. The model uses the three together, thus a
  part of the error has no effect.
- **Zoom level 0.** The command sets it. Do not change the zoom during the calibration.
- **One camera.** The file does not record the camera that it belongs to.

## The method

This is a hand-eye calibration. The board has one fixed position. The software finds the offset and the
correction for which all views agree about that position.

1. For each view, `cv2.solvePnPGeneric` gives the position of the board from its corners. A flat board has two
   possible positions. The software selects a reference rotation from the positions with the smaller pixel
   error. For each view, it then uses the position that agrees best with the reference.
2. `cv2.calibrateHandEye` gives a first result. The software tries five methods, and uses the one with
   the smallest pixel error.
3. A least-squares solution decreases the pixel errors of all corners. The unknowns are the position of
   the board, the offset, the correction, and a small angle error for each axis in each view.
4. The software removes views that do not agree with the others, and calculates again.

The angle errors in step 3 are important. An angle error of 0.2 degrees moves the picture by 10 pixels,
but the corners are accurate to less than 1 pixel. In a simulation of 20 calibrations
at 1 m, a solution without the angle errors had an offset error of 13 mm. With them, the noise caused an error of less than
1 mm.

## Files

A session is in `offset/<session>/` in the state folder. It contains `session.json` (the board, the settings, the angles
and the board corners), `lens.json` (a copy of the lens) and `offset.json`. It contains no pictures. Only your user can
open the folder. See [Calibration files](files.md) to copy or delete the files.

To calculate again from a session, without a camera:

```sh
obsbot-tiny2 calibrate offset solve <folder>
```

## Options

`calibrate offset capture`:

| Option | Function |
|---|---|
| `--lens FILE` | A lens file (default: the installed lens). |
| `--views N` | The number of poses (default 25). |
| `--picture-rotated` | The camera hangs upside down and turns the picture by 180 degrees. This option has no value here. In the floor step, it needs `yes` or `no`. |
| `--pan-sign 1` or `-1` | `-1` if the reported pan is opposite to the pan of the camera body (default 1). |
| `--tilt-sign 1` or `-1` | `-1` if the reported tilt is opposite to the tilt of the camera body (default 1). |
| `--squares ACROSSxDOWN` | The number of squares (default 9x7). |
| `--square-mm MM` | The measured side of a square (default 25). |
| `--marker-mm MM` | The measured side of a marker (default 0.75 of a square). |
| `--dictionary NAME` | The marker dictionary (default `DICT_4X4_50`). |

The signs and the picture rotation have the same meaning as for the
[floor calibration](floor-calibration.md#camera-upside-down). It is easier to calibrate the offset with the camera upright.
Then these options are not necessary.

Other commands:

| Command | Function |
|---|---|
| `calibrate offset solve FOLDER` | Calculate the offset again. `--force` installs a result that does not pass. |
| `calibrate offset compare FOLDER1 FOLDER2` | Compare two sessions with the board at different distances. It installs nothing. The exit status is 0 only if the results agree and the two sessions pass. |
| `calibrate offset show` | Show the installed offset. |

`calibrate --state FOLDER offset capture` uses a different state folder.

## Next

[Floor calibration](floor-calibration.md)
