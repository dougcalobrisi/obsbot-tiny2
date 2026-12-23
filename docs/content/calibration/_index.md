---
title: "Calibration"
description: "Measure the lens and the position of the camera, to find where a thing in a picture is in the room."
weight: 25
bookFlatSection: true
---

Measure the lens and the position of the camera, to find where a thing in a picture is in the room.

Read the [overview](overview.md) first. It tells which steps you need, and if you need them.

> [!NOTE]
> **Technical preview.** The calibration is a [technical preview](../concepts/supported-cameras.md#technical-preview). The
> [overview](overview.md#what-is-tested) tells what was tested with a camera.

The steps, in their order:

1. [Make a calibration board](make-a-board.md): print the ChArUco board and measure it.
2. [Lens calibration](lens-calibration.md): measure the lens with the board.
3. [Offset calibration](offset-calibration.md): find the position of the lens on the gimbal. This step is
   optional.
4. [Floor calibration](floor-calibration.md): find the height, the roll and the pitch of the camera.

For a camera that does not move, one step can replace steps 1 to 4:

- [Homography](homography.md): a map from pixels to floor points for one fixed pose.

More information:

- [Calibration files](files.md): what each file contains, and how to protect, copy and delete the files.
- [Calibration problems](troubleshooting.md): the messages, their causes and their remedies.

To use a calibration, read [Floor points from pixels](../guides/pixel-to-floor.md) and
[Points and aiming](../guides/points-and-aiming.md).
