---
title: "Floor calibration"
weight: 50
description: "Find the height, roll and pitch of the camera from marks on the floor."
---

## Purpose

The floor calibration finds the height of the camera above the floor, and the roll and the pitch of its base. It
calculates them from distances between marks that you measure with a tape. With the lens calibration, this lets you change
a pixel into a [point on the floor](../guides/pixel-to-floor.md).

The result is correct for one position of the camera. If the camera moves, do this step again. The lens calibration and the
offset calibration stay correct.

> [!NOTE]
> **Technical preview.** This step is a [technical preview](../concepts/supported-cameras.md#technical-preview).

## Before you start

What must be done:

- The [lens calibration](lens-calibration.md) must be installed.
- If you measure near objects, do the [offset calibration](offset-calibration.md) first. This step uses its result, if it
  is installed.
- Fix the camera in its final position. It must not move after this step.

> [!CAUTION]
> The command sets all AI features to off, because they can move the camera. The camera stores this setting, and the
> command does not set the features to on again.

The equipment and the room:

- 4 to 6 small marks, for example crosses of tape. Each mark needs a clear centre.
- A tape measure.
- A flat floor. All marks must be on the same level.
- Sufficient light to see the marks in the picture.

If the camera hangs upside down, read [Camera upside down](#camera-upside-down) first. The lens calibration must be from
the upright camera.

### Where to put the marks

- Put some marks near the camera and some far from it. If all marks are at almost the same distance, the height is not
  certain.
- Example for a camera at a height of 2 m: two marks at 1.5 to 2 m and two marks at 4 to 5 m, measured on the floor from the
  point below the camera. The example report on this page uses such marks.
- Put them also to the left and to the right.
- The marks that are farthest apart are the most important.
- Put them in the area where you want to measure later.

```text
        C                       D        far

                   E

             A             B             near

                [ camera ]
```

## Steps

1. Put the marks on the floor.
2. Start the live page.

   ```sh
   obsbot-tiny2 calibrate floor mark
   ```

   The command sets the AI features to off, and tells which features were on. It locks the focus at the level of the lens
   calibration, and sets the zoom to 0. The focus stays locked. The
   command prints the address of the page, `http://127.0.0.1:8770/<token>/`, and opens it in your browser.

3. If the page does not open, copy the full address into a browser. You must see the moving picture, and `ready` in
   the status.
4. Aim the camera at a mark with the buttons `up`, `down`, `left` and `right`. The number is the step in degrees, 1 or 5.
   Wait until the picture does not move.
5. Zoom in with `1x`, `2x`, `3x` or `4x`. Wait until the picture does not change. A larger zoom makes the click more
   accurate.
6. Click the centre of the mark in the picture. A yellow cross and the name `A` show at that position.
7. Do steps 4 to 6 for each mark. The next marks get the names `B`, `C` and so on. Each mark must be in the list below
   `Marks`.
8. Measure the distance between two marks with the tape, from centre to centre.
9. Write the two names and the distance in metres below `Distances`, then select `add`. Use a decimal
   point, for example `1.825`. The page refuses a comma. The distance must be in the list below `Distances`.
10. Do steps 8 and 9 for 4 distances or more. Include the marks that are farthest apart.
11. Optional: measure the height of the camera above the floor. Write it below `Camera height`, then select `set`.
    For an [independent check](#examine-the-height), do not write it.
12. Select `Solve`. The report shows below the buttons and in the terminal.
13. Turn the camera to a different view of the marks. After a solution, the page draws each mark where the model puts it.
    The yellow crosses must be on the real marks.
14. Press Ctrl-C in the terminal to end. The command prints the folder of the session.

The page and the zoom buttons record the zoom level of each mark. Do not change the zoom or the pose with a different
program while the page is open.

### The live page

| Part of the page | Function |
|---|---|
| Picture | The video. The grey cross is the centre of the picture. Click a mark to record it. |
| `Aim` | Turns the camera by 1 or 5 degrees. The page waits until the gimbal is still. |
| `Zoom` | `1x`, `2x`, `3x` and `4x` are the zoom levels 0, 33, 67 and 100. |
| `board` | Records the centre of a ChArUco board that lies flat on the floor as a mark. |
| `Marks` | The recorded marks with their pan, tilt and zoom. `remove` also removes the distances of the mark. |
| `Distances` | The measured distances. `remove` removes one distance. |
| `Camera height` | The measured height. To remove the height, set an empty field. The page refuses 0 and negative values. |
| `Solve` | Calculates the result. If it passes, the page also installs it. |
| Status | The last action or the last error, and the pose and the zoom level of the camera. |

To use a board as a mark, put it flat on the floor. Aim at it, zoom in until it is large, then select `board`. All its
corners must be in the picture. Measure the distances from the centre of its pattern. If the board is not the default
board, give its options at the start.

### The camera height

The height is the distance from the floor to the point where the axes of the gimbal meet. The library does not know where
this point is on the body: see [Where are the gimbal axes?](offset-calibration.md#where-are-the-gimbal-axes). Measure to the
middle of the lens with the camera at tilt 0. This can cause an error of a few centimetres. The calibration calculates the
height, thus your value is optional.

The solution uses your value with an uncertainty of 3 cm, thus the result can be slightly different. A measured height
helps if the marks are at almost the same distance.

You need 3 distances, or 2 distances and the height, to calculate a result. You need 4 distances for a result that passes.

## The result

This example is from a simulated camera and synthetic marks. It does not show the values of a real camera:

```text
camera height: 1.996 m (+/- 1.3 cm)
roll: +1.54 degrees (+/- 0.11)
pitch: -1.94 degrees (+/- 0.15)
A-B: measured 1.825 m, model 1.823 m, error -0.2 cm
A-C: measured 2.536 m, model 2.536 m, error +0.0 cm
A-D: measured 3.777 m, model 3.782 m, error +0.5 cm
B-C: measured 3.114 m, model 3.115 m, error +0.1 cm
B-D: measured 2.753 m, model 2.749 m, error -0.4 cm
C-D: measured 2.749 m, model 2.747 m, error -0.2 cm
RMS error: 0.3 cm
mark A: x -0.80 m, y +1.50 m
mark B: x +1.00 m, y +1.80 m
mark C: x -1.20 m, y +4.01 m
mark D: x +1.50 m, y +4.50 m
PASS
installed: ~/.local/state/obsbot-tiny2/floor.json
```

| Line | Meaning |
|---|---|
| `camera height` | The calculated height and its uncertainty. It also shows the height that you measured, if there is one. |
| `roll` | How far the base leans to one side. It is near 0, or near 180 for a camera that hangs upside down. |
| `pitch` | How far the base leans up (positive) or down (negative). |
| `camera upside down`, `picture rotated`, `pan sign`, `tilt sign` | The settings. The line shows only if one of them is not the default. |
| `A-B` | One distance: your value, the value of the model, and the difference. |
| `RMS error` | The typical difference of all distances. |
| `mark A` | The position of the mark. x is to the right and y is forward at pan 0. The origin is on the floor below the camera. |
| `PASS` or `NOT GOOD: ...` | The verdict. The reasons follow `NOT GOOD:`. |

A result passes if all these conditions are true:

| Condition | Limit |
|---|---|
| RMS error of the distances | 3 cm or less |
| Largest distance error | 6 cm or less |
| Number of distances | 4 or more |
| Uncertainty of the height | 5 cm or less |
| Roll | 45 degrees or less from the expected roll (0, or 180 with `--inverted`) |

If the result passes, the page installs it as `floor.json` in the state folder. If not, the page shows `not installed`.

### Examine the height

Your tape is an independent check of the result:

1. Do the calibration without a height, from 4 distances or more.
2. Measure the height of the lens above the floor with the tape. Do not write it on the page.
3. Compare it with `camera height` in the report.

The point of the axes is not exactly known, thus we expect a difference of a few centimetres. If the difference is
10 cm or more, examine the marks and the distances. These two values are not tested.

### Examine a point

After a PASS, measure one more point on the floor that is not a mark. Compare it with
[`pixel_to_floor`](../guides/pixel-to-floor.md#find-a-floor-point).

## If it fails

### NOT GOOD

This example, from the same synthetic marks, has one wrong distance, A-D. Its value is 25 cm too large:

```text
A-B: measured 1.825 m, model 1.862 m, error +3.7 cm
A-C: measured 2.536 m, model 2.525 m, error -1.1 cm
A-D: measured 4.027 m, model 3.914 m, error -11.3 cm
B-C: measured 3.114 m, model 3.100 m, error -1.4 cm
B-D: measured 2.753 m, model 2.839 m, error +8.6 cm
C-D: measured 2.749 m, model 2.820 m, error +7.1 cm
RMS error: 6.7 cm
```

One wrong value changes the errors of the other distances also. Look for the largest error, and measure that distance
again first.

| Reason after `NOT GOOD:` | Cause | Remedy |
|---|---|---|
| `the distances do not agree: ...` | A distance or a mark is wrong. The names of two marks can also be exchanged. | Measure the distance with the largest error again. Then examine the clicks of its two marks. |
| `the direction of a mark does not meet the floor` | A mark is at or above the horizon, or the result is wrong. | Remove the mark. Examine `--inverted` and the signs. |
| `the roll is <value> degrees, but the roll of an upright camera is near 0 degrees; ...` | The `--inverted` setting is wrong. | Start a new session with the correct setting. |
| `there are only <number> distances, and the check needs 4 or more` | Too few distances. | Add distances. |
| `the uncertainty of the height is <value> cm; ...` | The marks are at almost the same distance from the camera. | Add marks nearer and farther away, or give the height. |

Correct the marks or the distances on the page, then select `Solve` again. To continue after you closed the page:

```sh
obsbot-tiny2 calibrate floor mark --resume <folder>
```

The session keeps its lens, height and settings. It does not keep the board. If you use a different board, give its
options again.

### Messages on the page

The page shows `error:` and one of these texts. You can continue after each of them.

| Message | Cause | Remedy |
|---|---|---|
| `the solution needs 3 distances, or 2 distances and the camera height` | Too few measurements. | Add distances. |
| `there is no mark '<name>'` | A name below `Distances` is wrong. | Use a name from the list of marks. |
| `a distance needs two different marks and a length in metres` | The two names are the same, or the length is 0 or negative. | Use two different names and a positive length. |
| `'1,825' has a comma; use a point: 1.825` | The value has a decimal comma. | Write it with a point. The page keeps your text in the field. |
| `'<text>' is not a length in metres; use for example 1.825` | The text is not a plain number. It can contain a unit. | Write only the number, in metres. |
| `<value> m is more than 100 m; the unit is the metre. Is the value in millimetres?` | The value is not in metres. | Write the value in metres. |
| `the camera height must be more than 0 m; to remove the height, set an empty field` | The height is 0 or negative. | Write the height in metres, or set an empty field. |
| `there is no board in the picture; aim at the board and zoom in` | The software does not see all corners of the board. | Aim at the board and zoom in. Examine the board options. |
| `there is no picture from the camera` | The video did not start yet. | Wait, then try again. |
| `there are too many marks` | There are 26 marks. | Remove a mark. |
| `the gimbal did not become still in 3 s` | A different program moves the camera, or something touches it. | Stop the other program, then try again. |
| `the video stopped: ...` | A program closed the video, or the camera is disconnected. This text has no `error:`. | End the command, then use `--resume`. |

### Messages of the command

| Message | Cause | Remedy |
|---|---|---|
| `there is no file <folder>/lens.json` | No lens calibration is installed. | Do the [lens calibration](lens-calibration.md). |
| `you cannot use <options> with --resume: an earlier session keeps its own values` | `--resume` does not accept `--lens`, `--height`, `--inverted`, `--picture-rotated`, `--pan-sign` or `--tilt-sign`. | Remove the options, or start a new session. |
| `<file> is not from a floor calibration: <names> not found` | The folder is from a different step. | Give a folder in `floor/`. |
| `cannot use port <port>: ... Select a different port.` | A different program uses the port. | Add `--port` with a different number. |
| `the camera height must be more than 0 m`, or `<value> m is more than 100 m; ...` | The value of `--height` is wrong. | Give the height in metres. |
| `these AI features are still on: <names>` | The camera did not set the features to off. | Start the command again. See [Troubleshooting](../troubleshooting.md#the-camera-moves-without-a-command). |
| `warning: The lens offset in offset.json is from a different lens calibration and has no effect. ...` | You installed a new lens after the offset calibration. The result does not use the offset. | Do the instruction in the message. |

For messages about the camera, the video and the files, see [Calibration problems](troubleshooting.md).

## Accuracy

There is no accuracy value from a real camera. The solution assumes these errors:

| Source | Value |
|---|---|
| A measured distance | 1 cm, as one standard deviation |
| The measured camera height | 3 cm, as one standard deviation |

These facts limit the accuracy of a floor point later:

- The angle readings of a still gimbal change by up to 0.2 degrees (measured on a Tiny 2 Lite).
- An angle error of 1 degree can be 0.3 m on the floor at a distance of 5 m.
  This value is for a camera height of approximately 1.5 m.
  The error increases quickly with the distance.
- Without the offset calibration, near points have a [larger error](offset-calibration.md#when-the-offset-is-important).

`metres_per_degree` in the result of [`locate_pixel`](../guides/points-and-aiming.md) tells the effect of an angle error
for each point.

## Limits

- **No yaw.** Distances do not contain a direction. Thus y is the direction of pan 0. You can
  [set the yaw yourself](../guides/pixel-to-floor.md#the-model-does-not-find-the-yaw).
- **No signs.** The calibration does not find the sign of the pan or the tilt.
- **A flat floor.** The model does not know steps, slopes or carpets.
- **The lens offset.** The floor calibration does not find it. It uses the result of the
  [offset calibration](offset-calibration.md), if it is installed. After a new offset,
  [calculate the floor again](offset-calibration.md#calculate-the-floor-again).
- **One lens.** A session keeps its lens. After a new lens calibration, mark the floor again. The model gives a
  warning until you do it: see [What to do again after a change](overview.md#what-to-do-again-after-a-change).
- **An object hides the floor.** See [Limits](../guides/pixel-to-floor.md#limits) for the limits of the model.

## Camera upside down

Do the lens calibration with the camera upright, before you attach it upside down. The lens file must be from a picture
that the camera does not turn. Do the offset calibration before also, if you can. Then attach the camera.

If the camera hangs upside down, add `--inverted`:

```sh
obsbot-tiny2 calibrate floor mark --inverted
```

A camera upside down needs three independent settings. The calibration finds the roll. It does not find the signs.

| Setting | Meaning |
|---|---|
| `--inverted` | The search starts at a roll of 180 degrees. |
| `--picture-rotated yes` or `no` | `yes` if the camera turns the picture by 180 degrees. The default with `--inverted` is `yes`. This option needs a value here. In the offset step, it has none. |
| `--pan-sign -1`, `--tilt-sign -1` | The reported angle is opposite to the angle of the camera body. |

Find the picture rotation and the signs before you mark the floor. These steps come from the definitions in the camera
model. They are not tested with a camera that hangs upside down.

1. Look at a picture of the camera. If the picture is upright although the camera hangs upside down, the camera turns the
   picture. Use `--picture-rotated yes`. If the picture is upside down, use `no`.
2. Move the camera to its zero pose: `obsbot-tiny2 move --pan 0 --tilt 0 --wait`.
3. Send a pan of 20 degrees: `obsbot-tiny2 move --pan 20 --wait`.
4. Think of the camera body as if it stands upright. A positive pan must turn the body to its own left. If it turns to its
   own right, use `--pan-sign -1`.
5. Send a tilt of 20 degrees: `obsbot-tiny2 move --tilt 20 --wait`.
6. A positive tilt must turn the lens away from the base of the camera. If it turns to the base, use `--tilt-sign -1`.

## Use a different computer

The page accepts connections from this computer only. To use it from a different computer, forward the port with SSH:

```sh
ssh -L 8770:127.0.0.1:8770 user@camera-host
```

Start the command on the camera computer with `--no-open`. Then open the full address that the command prints. This
is not tested with SSH.

## Files

A session is in `floor/<session>/` in the state folder. It contains `session.json` (the marks, the distances, the height
and the settings), `lens.json` (a copy of the lens) and `floor.json`. It contains no pictures. The page writes each change
immediately, thus you can continue the session later. Only your user can open the folder.

Keep the session. You need it to calculate the floor again after a new offset. See [Calibration files](files.md) to copy or
delete the files.

To calculate again from a session, without a camera:

```sh
obsbot-tiny2 calibrate floor solve <folder>
```

## Options

`calibrate floor mark`:

| Option | Function |
|---|---|
| `--lens FILE` | A lens file (default: the installed lens). |
| `--height METRES` | The measured height of the camera above the floor. |
| `--resume FOLDER` | Continue an earlier session. |
| `--inverted` | The camera hangs upside down. |
| `--picture-rotated yes` or `no` | The value is necessary. Tells if the camera turns the picture by 180 degrees (default `yes` with `--inverted`, else `no`). |
| `--pan-sign 1` or `-1` | `-1` if the reported pan is opposite to the pan of the camera body (default 1). |
| `--tilt-sign 1` or `-1` | `-1` if the reported tilt is opposite to the tilt of the camera body (default 1). |
| `--squares ACROSSxDOWN` | The number of squares of a board on the floor (default 9x7). |
| `--square-mm MM` | The side of a square (default 25). It does not change the result. |
| `--marker-mm MM` | The side of a marker (default 0.75 of a square). It does not change the result. |
| `--dictionary NAME` | The marker dictionary (default `DICT_4X4_50`). It does not change the result. |
| `--port PORT` | The port of the live page (default 8770). |
| `--no-open` | Do not open the page in the browser. |
| `--seconds S` | Close the page after this time (default: no limit). |

`calibrate floor solve FOLDER` calculates the result again. It uses the offset that is installed now. `--force` installs a
result that does not pass. The exit status is 0 for `PASS`, and 1 for `NOT GOOD`. `floor mark` always gives 0 at its end.

`calibrate --state FOLDER floor mark` uses a different state folder.

## Next

- [Floor points from pixels](../guides/pixel-to-floor.md)
- [Points and aiming](../guides/points-and-aiming.md)
