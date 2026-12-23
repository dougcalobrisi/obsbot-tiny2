---
title: "Aim and presets"
weight: 10
description: "Move the gimbal, wait for the end of a move, and save and use named poses."
---

## Pan and tilt

Pan and tilt are in degrees, as the camera reports them.

| Axis | Range | Positive direction |
|---|---|---|
| Pan | -150 to 150 | To the camera's left, as seen from behind the camera. |
| Tilt | -70 to 90 | Up. |

The library refuses a value that is out of range. It does not change the value to the limit.
See [Coordinates](../concepts/coordinates.md).

On a Tiny 2 Lite, the gimbal stopped at a pan of approximately 148 degrees and a tilt of approximately 89
degrees. A move to a pan of 150 or -150 with `--wait` can fail. Use a pan from -148 to 148.

## Move from the command line

```sh
obsbot-tiny2 move --pan 30 --tilt -10      # go to a pose
obsbot-tiny2 move --tilt 0                 # change the tilt only
obsbot-tiny2 move --pan 5 --relative       # turn 5 degrees to the left
obsbot-tiny2 move --pan 0 --tilt 0 --wait  # wait, then show the pose
obsbot-tiny2 pose                          # show the pose
```

`--relative` waits until the gimbal is still, then adds your values to that pose.

## Move from Python

```python
from obsbot_tiny2 import Camera

with Camera.open() as camera:
    camera.move_to(pan=30.0, tilt=-10.0)
    camera.wait_until_still()

    camera.move_to(tilt=0.0)              # None keeps the pan
    pose = camera.wait_until_still()
    print(pose.pan_degrees, pose.tilt_degrees)
```

`move_to` returns before the move ends.

`wait_until_still` returns when all readings across 0.5 seconds agree within `tolerance_degrees`
(default 0.4). It raises `TimeoutError` if the gimbal continues to move after `timeout_seconds`
(default 20). The longest move, a pan of 300 degrees, took 7.4 s on macOS and 7.9 s on Linux, on a
Tiny 2 Lite.

We measured this on a Tiny 2 Lite on macOS: when `wait_until_still` returns, the pose is within
approximately 0.5 degrees of the final pose. For the time that a move needs, see
[Coordinates](../concepts/coordinates.md).

The gimbal can stop some tenths of a degree before the target. Do not expect a pose that is
exactly equal to the target.

## Presets

A preset is a name for a pan, a tilt and a zoom level. It does not contain the focus.

```sh
obsbot-tiny2 preset save desk      # save the current pose and zoom
obsbot-tiny2 preset list
obsbot-tiny2 preset go desk        # move to the preset
obsbot-tiny2 preset delete desk    # this does not use the camera
```

`preset save` first waits until the gimbal and the zoom are still. This can take some seconds. If the
camera does not become still, the command shows a one-line error and saves nothing.
`PtzController.save_preset` does the same.

A name has 1 to 40 characters. Use ASCII letters, digits, spaces, `-`, `_` and `.`. Start with a letter or
a digit. You can save a maximum of 50 presets. `preset save` with a name that exists replaces the
preset.

`preset go` returns before the move ends.

### The preset file

With one camera, the presets are in `presets.json` in the state folder, `~/.local/state/obsbot-tiny2`.
With two or more cameras, [each camera has its own file](several-cameras.md#presets-of-each-camera).
The environment
variable `OBSBOT_TINY2_STATE` changes the folder. The option `--presets-file` selects a different
file for one command:

```sh
obsbot-tiny2 preset list --presets-file ./presets.json
```

The command and the servers use the same rule for the file. If the content of the file is not valid, the
library moves it to `presets.json.unusable` and starts with no presets.

### Presets from Python

`PtzController` moves one camera and keeps the presets in a `PresetStore`.

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.discovery import list_cameras
from obsbot_tiny2.presets import PtzController, camera_preset_store

with Camera.open() as camera:
    store = camera_preset_store(camera.info, list_cameras)     # the preset file of this camera
    controller = PtzController(camera, store)
    controller.aim(pan=20.0, tilt=-5.0, zoom=40)
    controller.aim(pan=-5.0, relative=True)     # offsets
    controller.save_preset("desk")
    controller.recall_preset("desk")

    snapshot = controller.snapshot()
    print(snapshot.pose, snapshot.moving)
    print([preset.name for preset in snapshot.presets])
```

- `aim` accepts a pan, a tilt and a zoom level. A value that you do not give stays as it is.
- `aim` rounds pan and tilt to 0.1 degrees. It can wait until the gimbal is still before a move.
- `snapshot().moving` is true while pan or tilt is not at the target.
- `PresetStore(None)` keeps the presets in memory only.

`PtzController` can also move to a start pose when your program starts. Give `start_preset_name` to
the constructor, then call `aim_at_start_pose()`. Without that preset, the camera moves to the last
target.

## See also

- [Recipes](recipes.md)
- [AI features](ai-features.md): if the camera moves without a command.
- [REST server](../servers/rest.md): aim the camera from a different language.
- [Python API](../reference/python-api.md)
