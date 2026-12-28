---
title: "Calibration problems"
weight: 80
description: "All messages of the calibration commands, the camera model and the calibrated server actions, with their causes and remedies."
---

Search this page for a part of your message. A `<...>` in a message is a value that changes. In the terminal, a message
starts with `obsbot-tiny2:`.

> [!NOTE]
> **Technical preview.** The calibration is a [technical preview](../concepts/supported-cameras.md#technical-preview). Thus
> this page contains the messages of the code. A real camera can cause other problems. If you find one,
> [open an issue](https://github.com/dougcalobrisi/obsbot-tiny2/issues), without a picture of your room.

For messages about the connection of the camera, read [Troubleshooting](../troubleshooting.md).

## Symptoms without a message

| Symptom | What to examine |
|---|---|
| The offset step fails again and again | See [The step fails again and again](offset-calibration.md#the-step-fails-again-and-again). |
| The live page does not open | Open the full address from the terminal, with its token. The page operates only on the same computer. |
| The live page is black or shows `waiting for the camera` | A different program can use the video. On macOS, the terminal needs the [Camera permission](../get-started/installation.md#macos-permission-for-pictures). |
| The lens page does not keep a view | See [The page does not keep a view](lens-calibration.md#the-page-does-not-keep-a-view). |
| The camera moves without a command | Run `obsbot-tiny2 ai off`. The commands `lens capture`, `offset capture` and `floor mark` also set the AI features to off. |
| An aim at a pixel turns the camera the wrong way | The picture rotation or a sign is wrong. See [Camera upside down](floor-calibration.md#camera-upside-down). |
| The floor points of an object are too far away | The pixel is on the object and not on the floor. See [An object hides the floor](../guides/pixel-to-floor.md#an-object-hides-the-floor). |
| All floor points were good, but now they are wrong | The camera moved, the focus changed, or you installed a new lens calibration. See [What to do again after a change](overview.md#what-to-do-again-after-a-change). |
| Floor points are wrong only near the camera | Do the [offset calibration](offset-calibration.md). |
| Floor points are wrong immediately after a move or a zoom | The picture and the pose do not belong together. See [A picture with its pose](../guides/points-and-aiming.md#a-picture-with-its-pose). |

## Warnings

A warning does not stop the command.

| Warning | Cause | Remedy |
|---|---|---|
| `the state folder <folder> is in the git work tree <tree>. The files can show your room. Do not commit them.` | A commit can publish the files. | Use a state folder out of the repository. |
| `The lens offset in offset.json is from a different lens calibration and has no effect. Do the offset calibration again with: ... offset capture, or delete the file.` | You installed a new lens after the offset calibration. The software does not use `offset.json`. | Do the [offset calibration](offset-calibration.md) again, or delete `offset.json`. Then mark the floor again before you use the model. |
| `The lens offset in offset.json is from a different lens calibration and has no effect. This floor session keeps its earlier lens. To use the offset, mark the floor again with: ... floor mark.` | You calculated an old floor session with `floor solve`. | Do the [floor calibration](floor-calibration.md) again. |
| ``The floor calibration is from a different lens calibration, so its results can be wrong. ... Do not use `floor solve` or `--resume`, because an earlier session keeps its lens.`` | You installed a new lens after the floor calibration. The model continues to use all floor values with the new lens. If the floor calibration contains a lens offset, the model uses that offset also. | Do the steps in the warning: the [offset calibration](offset-calibration.md) again, if the warning asks for it, then `obsbot-tiny2 calibrate floor mark`. |
| `The floor calibration does not use the installed lens offset, so the offset has no effect. Calculate it again with: ...` | The floor calibration is older than the offset. The model uses the old floor values. | [Calculate the floor again](offset-calibration.md#calculate-the-floor-again). |
| `The installed floor calibration does not use this offset. ...` | You installed a new offset with `offset capture` or `offset solve`. | Do the command in the message. It calculates the floor again, or it marks the floor again if the lens is also new. |

In Python, a warning is a `UserWarning`, and `CameraModel.notices` contains its text. In a server, `error_sources` of the
result contains it.

If the state folder is not the default folder, the commands in the messages contain `--state FOLDER`.

## Files and sessions

| Message | Cause | Remedy |
|---|---|---|
| `there is no file <folder>/lens.json`, `.../floor.json` or `.../offset.json` | This calibration is not installed, or the state folder is wrong. | Do the calibration. Make sure that `--state` and `OBSBOT_TINY2_STATE` name the [correct folder](files.md#the-state-folder). |
| `there is no file <folder>/session.json` | The folder is not a session folder. | Give the full path of a session, for example `.../floor/20260131-140500`. |
| `cannot read <file>: ...` | You do not have access to the file, or it is not JSON. | Examine the permission of the file, or do the calibration again. |
| `<file> does not contain a JSON object` | The content of the file is wrong. | Do the calibration again. |
| `<file> has the format <value>; the correct format is 1` | The file is from a different version, or it is not a calibration file. | Do the calibration again. |
| `<file> is not a lens file: <name> is missing` | The file is not a lens calibration. | Give a `lens.json` file. |
| `<file> is damaged: ...` | A value in the file is not correct. | Calculate the session again with `solve`, or do the calibration again. |
| `<file> is not from a lens calibration: ...`, or `a floor calibration`, or `an offset calibration` | The session is from a different step. | Give a folder in `lens/`, `floor/` or `offset/`. |
| `<file> does not contain a mount` | `floor.json` is not from the floor calibration. | Do the floor calibration again. |
| `the mount values are not correct: ...` | A value in `floor.json` is wrong. | Do the floor calibration again. |
| `the lens offset values are not correct: ...` | A value in `offset.json` is wrong. | Calculate the offset session again with `solve`. |
| `the floor calibration is damaged: the lens values are not correct` | A value in `floor.json` is wrong. | Calculate the floor session again with `solve`. |
| `the board dimensions are not correct: ...` | A value in `session.json` is wrong. | Do the calibration again. |
| `you cannot use <options> with --add: ...`, or `with --resume: ...` | An earlier session keeps its own values. | Remove the options, or start a new session. |

In Python, a message about a file is a `CalibrationError`:

```python
from obsbot_tiny2.calibration import CalibrationError
```

## The live page

| Message | Cause | Remedy |
|---|---|---|
| `Open the page with the full URL from the program.` | The address has no token, or the token of an earlier run. | Open the full address that the command prints. |
| `cannot use port <port>: ... Select a different port.` | A different program uses the port. | Add `--port` with a different number. |
| `There is no such page.` | The end of the address is wrong. | Open the full address that the command prints. |

The page shows other messages below its buttons: see [Messages on the page](#messages-on-the-page). The texts
`the click is not in the picture`, `an aim step must be 30 degrees or less`, `there is no such distance`,
`there is no action <path>`, `the request is too large` and `the request is not a JSON object` show only if a program sends
its own requests to the page. Use the buttons of the page.

## AI features

The commands `lens capture`, `offset capture` and `floor mark` set all AI features to off before they start the video.

| Message | Cause | Remedy |
|---|---|---|
| `AI features set to off: <names>. The camera stores this setting.` | These features were on. This is not an error. | Nothing. To set a feature to on again, see [AI features](../guides/ai-features.md). |
| `these AI features are still on: <names>` | The camera did not set the features to off. | Start the command again. See [Troubleshooting](../troubleshooting.md#the-camera-moves-without-a-command). |

## Software and video

| Message | Cause | Remedy |
|---|---|---|
| `numpy is not installed. ...` or `OpenCV is not installed. ...` | The `vision` extra is missing. | Run `pip install "obsbot-tiny2[vision]"`. |
| `this OpenCV version has no ChArUco detector. ...` or `... no ChArUco board. ...` | The OpenCV package is too old. | Run the command in the message. |
| `the camera sends no video: ...` | A program uses the video, or the terminal has no permission. | See [Pictures](../troubleshooting.md#pictures). |
| `the camera does not supply 3840x2160 pictures; ...` | The calibration needs 3840x2160 pictures, and the camera did not give them. | Close other programs that use the video, then try again. |

## Board

These messages are from `calibrate board`. The other steps also show the messages about squares, markers and
dictionaries.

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

## Lens calibration

### The lens report shows NOT GOOD

| Reason after `NOT GOOD:` | Cause | Remedy |
|---|---|---|
| `there are only <number> views (minimum 15)` | You stopped too early, or the solution removed many views. | Add views. |
| `the RMS error is <value> px (maximum 0.8)` | The board is not flat, or the board options are wrong. The board can also be blurred. | Examine the board and the light. Start a new session. |
| `the board covers <value> of the picture (minimum 70%)` | Large areas of the picture had no board. | Add views at the edges. |
| `the reach into the <corner> corner of the picture is <value> (minimum 90%)` | No board corner was near that picture corner. | Add views in that corner. Move a part of the board out of the picture. |
| `the uncertainty of the focal length is <value> (maximum 0.5%)` | The views are too similar, or most of them are face on. | Add tilted views at different distances. |

### Messages of the lens calibration

| Message | Cause | Remedy |
|---|---|---|
| `only <number> views show sufficient corners; a good calibration needs 15 or more` | Fewer than 4 views are usable, thus there is no solution. | Add views with `--add`. |
| `the focus level of that session is <level>; you cannot change it` | `--focus` is different from the level of the session. | Remove `--focus`. |
| `cannot read the picture <file>` | A picture of the session is missing or damaged. | Start a new session. |
| `cannot write the picture <file>: ...` | The disk is full, or you cannot write to the folder. | Make space, then use `--add`. |
| `the check needs two views or more` | `sweep.json` has too few views. | Make sure that all board corners are visible in each pose. |
| ``'<text>' is not a focus level; use `auto` or 0 to 100`` | The level is not a number. | Give `auto`, or a level from 0 to 100. |
| `'<text>' is not a list of focus levels; use for example 20,30,40` | The form of `--focus-levels` is wrong. | Give numbers with commas between them. |
| `The check uses no lens offset. ...` | No offset is installed. A correct lens can fail with a near board. | Use a board 3 m away or more, or do the [offset calibration](offset-calibration.md). |
| `The check does not use the installed lens offset: the board is not known; ...` | The input file has no key `"board"`. | Give the board options, or add the key. |
| `The check does not use the installed lens offset: each view must contain the <number> corners of the board. ...` | A view has too few corners, or the board options are wrong. | Use only views with all corners. Examine the board options. |
| `The check does not use the installed lens offset: the corners of a view do not agree with the board; ...` | The corners are not in the order of their numbers, or the board is wrong. | Make the file with [this program](lens-calibration.md#compare-with-the-gimbal). |
| `the sweep data is not correct: ...` | The input file of `check-gimbal` has a missing or wrong value. | Make the file with [this program](lens-calibration.md#compare-with-the-gimbal). |
| `NOT GOOD: the best focal length is different by <value> %` | `check-gimbal` found a difference of more than 1 %. The lens has an error, or the check did not use the lens offset. | See [Compare with the gimbal](lens-calibration.md#compare-with-the-gimbal). |

## Offset calibration

### The offset report shows NOT GOOD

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

### Messages of the offset calibration

| Message | Cause | Remedy |
|---|---|---|
| `the lens file contains no focus level. ...` | Your `--lens` file has no level, and the focus is automatic. | Lock the focus with the command in the message. |
| `the picture shows <number> of <number> board corners; ...` | The camera does not see one half of the board. | Aim at the board. Examine the board options. If the board is not sharp, increase its distance. |
| `the position of the board is not clear; turn the board to the camera` | The software cannot calculate the position of the board. | Turn the face of the board to the camera. |
| `no pose keeps the board in the picture; ...` | The board is at the edge of the picture or too near. | Aim at the centre of the board, or increase the distance. |
| `<pose>: not kept, the picture shows <number> board corners` | One pose has fewer than 8 corners. | Nothing, if 12 views or more are good. |
| `<pose>: not kept, the gimbal moved while the software took the picture` | The pose changed by more than 0.3 degrees. | Nothing, if 12 views or more are good. |
| `<pose>: not kept, the gimbal did not become still in 5 s` | The gimbal continued to move. | Nothing, if 12 views or more are good. If it occurs often, examine the support. |
| `only <number> views show sufficient corners; a good calibration needs 12 or more` | Fewer than 4 views are usable. | Capture again. |
| `the position of the board is not clear in a view` | One view gives no position of the board. | Capture again, with the board more to the front. |
| `the calibration needs 4 views or more` | `--views` is too small. | Give 12 or more. |
| `the distances of the board are <value> m and <value> m; ...` | `compare` needs a difference of 0.3 m or more. | Capture again at a different distance. |
| `the two results are not from the same lens calibration` | You installed a new lens between the two sessions. | Capture the two sessions again. |
| `the result of <folder> does not pass: ...` | A session is not good enough for `compare`. | Correct the reason in the message, then capture again. |
| `NOT GOOD: the offset changes with the distance of the board; ...` | The lens calibration has a large error. | Do the lens calibration again. |

## Floor calibration

### The floor report shows NOT GOOD

| Reason after `NOT GOOD:` | Cause | Remedy |
|---|---|---|
| `the distances do not agree: ...` | A distance or a mark is wrong. The names of two marks can also be exchanged. | Measure the distance with the largest error again. Then examine the clicks of its two marks. |
| `the direction of a mark does not meet the floor` | A mark is at or above the horizon, or the result is wrong. | Remove the mark. Examine `--inverted` and the signs. |
| `the roll is <value> degrees, but the roll of an upright camera is near 0 degrees; ...` | The `--inverted` setting is wrong. | Start a new session with the correct setting. |
| `there are only <number> distances, and the check needs 4 or more` | Too few distances. | Add distances. |
| `the uncertainty of the height is <value> cm; ...` | The marks are at almost the same distance from the camera. | Add marks nearer and farther away, or give the height. |

### Messages on the page

| Message | Cause | Remedy |
|---|---|---|
| `the solution needs 3 distances, or 2 distances and the camera height` | Too few measurements. | Add distances. |
| `there is no mark '<name>'` | A name below `Distances` is wrong. | Use a name from the list of marks. |
| `a distance needs two different marks and a length in metres` | The two names are the same, or the length is 0 or negative. | Use two different names and a positive length. |
| `'1,825' has a comma; use a point: 1.825` | The value has a decimal comma. | Write it with a point. The page keeps your text in the field. |
| `'<text>' is not a length in metres; use for example 1.825` | The text is not a plain number. It can contain a unit. | Write only the number, in metres. |
| `<value> m is more than 100 m; the unit is the metre. Is the value in millimetres?` | The value is not in metres. | Write the value in metres. |
| `the camera height must be more than 0 m; to remove the height, set an empty field` | The height is 0 or negative. The option `--height` gives the same message without the second part. | Write the height in metres, or set an empty field. |
| `there is no board in the picture; aim at the board and zoom in` | The software does not see all corners of the board. | Aim at the board and zoom in. Examine the board options. |
| `there is no picture from the camera` | The video did not start yet. | Wait, then try again. |
| `there are too many marks` | There are 26 marks. | Remove a mark. |
| `the gimbal did not become still in 3 s` | A different program moves the camera, or something touches it. | Stop the other program, then try again. |
| `the video stopped: ...` | A program closed the video, or the camera is disconnected. This text has no `error:`. | End the command, then use `--resume`. |

## Homography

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

## Servers

These messages are from `locate_pixel`, `aim_at_pixel` and `aim_at_point`. The REST server gives them in the field
`message`, and the MCP server gives them as a tool error.

| Message | Cause | Remedy |
|---|---|---|
| `there is no <name> calibration: the file <name>.json is not in the state folder; ...` | The server does not find the file. | Do the calibration. If you used `--state`, start the server with [`OBSBOT_TINY2_STATE`](files.md#the-state-folder). |
| `cannot use <file> in the state folder; see the log of the server` | The file is damaged. The log contains the full message. | Read the log of the server, then see [Files and sessions](#files-and-sessions). |
| `there is no floor calibration, so it is not known if the camera turns its picture by 180 degrees. ...` | `aim_at_pixel` has no floor calibration and no `picture_rotated_180`. | Give `picture_rotated_180`: `false` for an upright camera. Or do the floor calibration. |
| `picture_rotated_180 does not agree with the value in floor.json; ...` | The value of the request is different from the calibration. | Remove `picture_rotated_180` from the request. |
| `floor.json does not contain the height of the camera; ...` | You wrote the file without a height. | Do the floor calibration. |
| `lens.json is for pictures of <width>x<height>, but the pictures of the server have the aspect ratio 16:9; ...` | The lens calibration is for a different picture shape. | Do the lens calibration again. |
| `the calibration belongs to the camera at <address>, but the open camera is at <address>. ...` | A different camera is open, or the camera is at a different USB port. | Select the first camera. After a change of the port, start the server again. |
| `the server does not know if the calibration belongs to this camera. ...` | The server started without `--device`, and a client selected a camera. | Start the server with `--device`. See [Calibrations of each camera](../guides/several-cameras.md#calibrations-of-each-camera). |
| `the line of sight at this pixel does not meet the plane at <value> m within 40 m of the camera; ...` | The pixel is at or above the horizon, or too far away. | Use a pixel that shows the floor. |
| `the pose of the picture is not known, because ...` | The request has no pose, and the camera did not become still. | Give the values that came with the picture, or run `obsbot-tiny2 ai off`. |
| `the pixel (<u>, <v>) is not in the picture of <width>x<height>` | The pixel or `width` is wrong. | Give the width of the picture that contains the pixel. |
| `give the pan, the tilt and the zoom of the picture together, or none of them` | One of the three values is missing. | Give all three values that came with the picture. |
| `the <name> <value> of the picture is not in the range <minimum> to <maximum> of the camera` | A value of the pose is wrong. | Give the values that came with the picture. |

## Camera model in Python

These errors are `ValueError`, and an error of an aim is `AimError`, which is also a `ValueError`. The servers show many of
these texts also.

| Message | Cause | Remedy |
|---|---|---|
| `the height of the camera is unknown; do the floor calibration` | The `Mount` has no height. | Do the floor calibration, or set `height_m`. |
| `the camera cannot point there: that needs pan <value> and tilt <value>, ...` | The target is out of the range of the gimbal. | Select a different target. `AimError.pose` contains the pose. |
| `the target is almost directly below or above the camera. ...` | For such a target, each pan is correct. | Aim at a target some centimetres away, or use the tilt in the message. |
| `no pose of the gimbal puts this direction at the anchor; ...` | The anchor is too far from the centre. | Use an anchor nearer to the centre. |
| `the point is too near to the lens` | The point is at the camera. | Select a different point. |
| `the size <size> and the lens size <size> have different aspect ratios` | The picture does not have the shape of the lens calibration. | Use a 16:9 picture. Give the correct `size`. |
| `the pixel (<u>, <v>) is not in the picture of <width>x<height>` | The pixel or `size` is wrong. | Give the `size` of the picture that contains the pixel. |
| `the pixel must be two finite numbers`, or `the anchor ...` | The value is not a pixel. | Give `[u, v]`. |
| `the pose must have finite angles, not <pose>` | An angle is NaN or infinity. | Read the pose of the camera again. |
| `the zoom <value> is not in the range 0 to 100` | The zoom is not a level. | Give the zoom level, not the magnification. |
| `the coordinates of the point must be finite numbers`, or `a coordinate of the point is larger than ...` | The point is wrong. The unit is the metre. | Give the point in metres. |
| `the surface needs a point and a normal of finite numbers, ...` | The normal is zero, or a value is not a number. | Give a vector at 90 degrees to the surface. |
| `the <name> limits must be a minimum and then a maximum, not <limits>` | `pan_limits` or `tilt_limits` is wrong. | Give the smaller value first. |
| `the direction of the target is not a finite number; ...` | A value of the lens or the mount is wrong. | Do the calibration again. |
| `a lens offset needs the distance of the board for each view` | You gave `lens_offset_m` to `gimbal_check` without `distances`. | Calculate them with `board_distances`. |
| `there is no picture for this pixel; call take_picture first` | The `Pointer` has no picture. | Call `take_picture`, or give a picture. |
| `the zoom changed during the picture`, or `the camera moved <value> degrees during the picture` | Something moves or zooms the camera. This is a `TimeoutError`. | Run `obsbot-tiny2 ai off`. Then try again. |
| `the zoom did not become still in <seconds> s` | The zoom continues to change. This is a `TimeoutError`. | Stop the program that changes the zoom. |
| `settle_seconds <value> must be in the range 0 to timeout_seconds <value>` | The two times do not agree. | Increase `timeout_seconds`. |
| `an earlier session keeps its board; ...`, or `an earlier session keeps its lens, height and settings; ...` | `add_to` or `resume` does not accept these arguments. | Remove the arguments. |
| ``the focus level is set, thus there is no search and `focus_levels` has no effect`` | You gave `focus` and `focus_levels`. | Give one of the two. |
| `give one focus level or more` | `focus_levels` is empty. | Give one level or more. |
| `the number of pixels per millimetre must be more than 0` | `pixels_per_mm` is wrong. | Give a positive number. |

Some functions give `NaN` and no error. A row is `NaN` if the line of sight does not meet the surface within 40 m. A
pixel is `NaN` if the point is behind the camera or far out of the view.

## Still not solved?

[Open an issue](https://github.com/dougcalobrisi/obsbot-tiny2/issues). Include the output of `obsbot-tiny2 --version`, the
model, the operating system, the complete message, and the report of the calibration. Do not include pictures of your
room.
