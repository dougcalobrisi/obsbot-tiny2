---
title: "Calibration overview"
weight: 10
description: "Which calibration you need, the order of the steps, and what to do again after a change."
---

A picture shows where a thing is in the picture, but not where it is in the room. A calibration measures the
lens and the position of the camera. With these values, the library changes a pixel into a direction, and a
direction into a point on the floor in metres.

You do not need a calibration to control the camera. You need one only if a program must know where a thing
is, or must turn the camera to a thing in a picture.

## What is tested

> [!NOTE]
> The calibration is a [technical preview](../concepts/supported-cameras.md#technical-preview). The table shows what ran with a camera.

| Part | What was tested |
|---|---|
| Live page of the lens calibration | It started on macOS and showed pictures. No other part of a live page ran with a camera. |
| `calibrate lens solve` and `calibrate check-gimbal` | Tested with pictures and a sweep from a Tiny 2 Lite. See the note below the table. |
| Capture of the lens views, and the offset and floor calibration | Tested with synthetic pictures and synthetic data only. |
| Accuracy values of the offset calibration and of the point tools | All values are from simulations or from geometry. |
| Board files | Verified: the software rendered them and found all corners. No file is printed. The board of the lens test was a 3D-printed plate with the same default pattern. |

The lens test used 60 pictures at 3840x2160. The calculation used 59 of them and gave an RMS error of
0.56 pixels. The result did not pass, because the board corners reached only 85 % of the way into one
corner of the picture. With this lens, `calibrate check-gimbal` gave a difference of 0.50 degrees and a best
focal length scale of 1.002, from a sweep of 30 views.

A value with the label "from a simulation" is not a promise for your camera. A value with the label "measured
on a Tiny 2 Lite" is from a separate test of the camera, not from a calibration. Nothing here was tested on a
Tiny 2.

Compare the first results with points that you measured. If you complete a calibration,
[send a report](https://github.com/dougcalobrisi/obsbot-tiny2/issues). Do not attach pictures that show your
room.

## Which calibration do you need?

| What do you want to do? | Calibration |
|---|---|
| Move the camera, zoom, use presets, take pictures | None |
| Put a thing from a picture in the centre of the picture | [Lens](lens-calibration.md). Without a floor calibration, also give the picture rotation, and the signs if they are -1: see [Points and aiming](../guides/points-and-aiming.md#look-at-that). |
| Find floor points with a camera that does not move or zoom | [Homography](homography.md) |
| Find floor points with a camera that turns and zooms | [Lens](lens-calibration.md) and [floor](floor-calibration.md) |
| Turn the camera to a point in the room | [Lens](lens-calibration.md) and [floor](floor-calibration.md) |
| Measure points near the camera, or get the highest accuracy | [Lens](lens-calibration.md), [offset](offset-calibration.md) and [floor](floor-calibration.md) |

"Near" is less than approximately 2 m. The [offset page](offset-calibration.md) shows the size of the error
without an offset calibration.

## The order

Do the steps in this order: board, lens, offset, floor. The offset calibration is optional. Each step uses the
results of the steps before it.

```mermaid
flowchart TD
  BOARD["1. Board<br/>print and measure"]
  LENS["2. Lens<br/>calibrate lens capture"]
  OFFSET["3. Offset, optional<br/>calibrate offset capture"]
  FLOOR["4. Floor<br/>calibrate floor mark"]
  MODEL["CameraModel.load()<br/>and the servers"]
  BOARD -- "printed board, --square-mm" --> LENS
  BOARD -- "printed board, --square-mm" --> OFFSET
  LENS -- "lens.json" --> OFFSET
  LENS -- "lens.json" --> FLOOR
  OFFSET -- "offset.json" --> FLOOR
  LENS -- "lens.json" --> MODEL
  OFFSET -- "offset.json" --> MODEL
  FLOOR -- "floor.json" --> MODEL
```

The files are in the state folder. The default is `~/.local/state/obsbot-tiny2`. See
[Calibration files](files.md).

The homography is separate. It uses no board and no other calibration, and it writes `homography.json`.
`CameraModel` and the servers do not use that file.

### A camera on a ceiling

Do the lens calibration with the camera upright, before you attach it upside down. The lens file must be from a picture
that the camera does not turn. The best order is:

1. Put the camera upright on a table. Do the lens calibration.
2. Keep it on the table, and do the offset calibration, if you want it.
3. Attach the camera to the ceiling.
4. Find [the picture rotation and the signs](floor-calibration.md#camera-upside-down).
5. Mark the floor.

The lens and the offset stay correct when you move the camera.

## Equipment and time

All steps need the `vision` extra. Only the calculation of the homography does not need it. On macOS, the steps that use
the video also need ffmpeg. See [Pictures](../guides/capture.md).

| Step | Equipment | Time |
|---|---|---|
| Board | A paper printer and a stiff plate, or a 3D printer for two filaments. Calipers or a steel rule. | The time of your printer |
| Lens | The board. Space for it approximately 1 m from the camera. | Approximately 25 s for the focus search (calculated). Then approximately 10 minutes to hold the board at 30 positions (estimate). |
| Offset | The board, on a support that cannot move, 0.5 to 1 m from the camera. | Approximately 10 minutes to attach the board (estimate). Then approximately 1 to 2 minutes without work (calculated). |
| Floor | 4 to 6 small marks. A tape measure. | Approximately 20 to 30 minutes for 4 marks and 6 distances (estimate). |
| Homography | 5 marks. A tape measure. | Approximately 15 to 20 minutes (estimate). |

A calculated time is from the waits in the code. An estimate is for the work by hand. No time is measured with a
camera.

## What each step measures

| Step | It measures | It cannot measure |
|---|---|---|
| Board | Nothing. You measure the squares. | |
| Lens | The focal length, the optical centre and the distortion, at one focus level. | The position of the lens or of the camera. |
| Offset | The position of the lens from the gimbal axes. The small fixed rotation between the gimbal angles and the lens. | A gap between the pan axis and the tilt axis. The zero point of the pan. An error of the lens calibration, with certainty. |
| Floor | The height of the camera. The roll and the pitch of its base. | The yaw of the base. The sign of the pan or the tilt. The shape of a floor that is not flat. |
| Homography | The map from pixels to floor points for one pose and one zoom level. | All other poses and zoom levels. The distortion of the lens. |

No step can tell what a pixel shows. See [Limits](../guides/pixel-to-floor.md#limits) for the limits of the
model.

## What to do again after a change

| What changed? | What to do |
|---|---|
| The camera moved, or something pushed it. | Mark the floor again: `obsbot-tiny2 calibrate floor mark`. The lens and the offset stay correct. |
| You attach the camera upside down. | Find [the picture rotation and the signs](floor-calibration.md#camera-upside-down), then mark the floor again. The lens and the offset stay correct. |
| The same camera is at a different USB port. | The files stay correct. If a server operates, start it again. |
| The camera has a different focus level. | Lock the focus at the level of the lens calibration again. |
| You need a different focus level permanently. | Do all steps again, from the lens calibration. |
| The camera has a different zoom level. | Nothing. The model uses the zoom level of each picture. A homography must be made again. |
| You installed a new lens calibration. | Do the offset calibration again, if you use it. Then mark the floor again. |
| You installed a new offset, after the floor calibration. | Calculate the floor again from the saved marks: `obsbot-tiny2 calibrate floor solve <folder>`. |
| You deleted `offset.json`. | Calculate the floor again, with the same command. The old floor file contains the old offset. |
| You use a different camera. | Do all steps again, in a [separate state folder](../guides/several-cameras.md#calibrations-of-each-camera). |

> [!IMPORTANT]
> After a new lens calibration, always mark the floor again. Until then, the model uses all values of the old floor
> calibration with the new lens, thus its results can be wrong. `calibrate floor solve` and `--resume` do not help, because a
> floor session keeps its old lens.

`CameraModel.load` gives a warning in these cases, and a server puts it in `error_sources`:

- The floor calibration is from a different lens calibration.
- The installed offset is from a different lens calibration.
- The floor calibration does not use the installed offset.

See [Calibration problems](troubleshooting.md).

## Next

[Make a calibration board](make-a-board.md)
