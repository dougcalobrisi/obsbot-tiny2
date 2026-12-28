---
title: "Tutorial: a picture at each preset"
weight: 20
description: "Write a program that moves the camera to each preset, takes a picture and saves it. Then test it without a camera."
---

In this tutorial you write a program that moves the camera to each preset, takes a picture and saves
it. Then you test the program without a camera.

## Before you start

1. [Install the package](../get-started/installation.md) with the `vision` extra. On macOS, also install ffmpeg.
2. Make sure that `obsbot-tiny2 status` operates.

## Step 1: stop the AI features

An AI feature can move the camera while your program uses it. Show the features:

```sh
obsbot-tiny2 ai status
```

If a feature is on, set all of them to off:

```sh
obsbot-tiny2 ai off
```

> [!WARNING]
> The camera stores these settings. They stay off after you disconnect the camera. The library
> can set most of them to on again, but not AI tracking. See [AI features](../guides/ai-features.md).

## Step 2: save some presets

Aim the camera at a place, then save a preset. Do this for two or three places.

```sh
obsbot-tiny2 move --pan 30 --tilt -10 --wait
obsbot-tiny2 zoom 20
obsbot-tiny2 preset save door

obsbot-tiny2 move --pan -30 --tilt -20 --wait
obsbot-tiny2 zoom 0
obsbot-tiny2 preset save table
```

The command and the [REST server](../servers/rest.md) select the preset file of the camera. Python selects
the same file with `camera_preset_store`.

## Step 3: write the program

Save this program as `sweep.py`.

```python
"""Take one picture at each preset."""

import time
from pathlib import Path

from obsbot_tiny2 import Camera
from obsbot_tiny2.discovery import list_cameras
from obsbot_tiny2.presets import PtzController, camera_preset_store

ZOOM_SECONDS = 2.0          # the zoom changes over 1 to 2 seconds
SETTLE_SECONDS = 1.0        # time for the automatic exposure


def take_picture(video, seconds):
    """Read pictures for `seconds`, and return the last one."""
    end = time.monotonic() + seconds
    picture = video.read()
    while time.monotonic() < end:
        picture = video.read()
    return picture


def sweep(camera, video, store, folder, save, sleep=time.sleep, settle_seconds=SETTLE_SECONDS):
    """Save a picture of each preset in `folder`. Return the names of the files."""
    controller = PtzController(camera, store)
    files = []
    for preset in store.presets:
        controller.recall_preset(preset.name, source="sweep")
        camera.wait_until_still(timeout_seconds=15.0)
        sleep(ZOOM_SECONDS)
        path = folder / f"{preset.name}.jpg"
        save(path, take_picture(video, settle_seconds))
        files.append(path)
    return files


def main():
    import cv2

    from obsbot_tiny2.capture import open_capture

    def save(path, picture):
        if not cv2.imwrite(str(path), picture):
            raise OSError(f"cannot write {path}")

    with Camera.open() as camera:
        store = camera_preset_store(camera.info, list_cameras)
        if not store.presets:
            raise SystemExit("save a preset first: obsbot-tiny2 preset save NAME")
        folder = Path("sweep")
        folder.mkdir(exist_ok=True)
        with open_capture(camera, width=1920, height=1080) as video:
            for path in sweep(camera, video, store, folder, save):
                print(path)


if __name__ == "__main__":
    main()
```

Run it:

```sh
python sweep.py
```

The program prints the path of each picture, for example `sweep/door.jpg`. The presets are in the
order of their names.

## How the program operates

- `camera_preset_store` reads the preset file of the camera. With one camera, this is usually
  `presets.json`. See [Several cameras](../guides/several-cameras.md).
- `recall_preset` moves the gimbal and sets the zoom. It returns before the move ends.
- `wait_until_still` waits for pan and tilt only. Thus the program also sleeps for 2 seconds, until the
  zoom is complete.
- `open_capture` keeps only the newest picture. The program reads pictures for one second, so that
  the automatic exposure can change. See [Pictures](../guides/capture.md).

## Step 4: test without a camera

`sweep` gets the camera, the video and the `save` function as arguments. Thus, a test can give it
substitutes. Save this file as `test_sweep.py` next to `sweep.py`.

```python
from pathlib import Path

from obsbot_tiny2.presets import PresetStore, PtzController
from obsbot_tiny2.testing import FakeCamera
from sweep import sweep


class FakeVideo:
    def read(self):
        return "a picture"


def test_sweep_saves_a_picture_for_each_preset():
    camera = FakeCamera()
    store = PresetStore(None)   # presets in memory only
    camera.move_to(pan=30.0, tilt=-10.0)
    PtzController(camera, store).save_preset("door")
    camera.move_to(pan=-30.0, tilt=-20.0)
    PtzController(camera, store).save_preset("table")
    saved = []

    files = sweep(camera, FakeVideo(), store, Path("out"), lambda path, picture: saved.append(path),
                  sleep=lambda seconds: None, settle_seconds=0)

    assert saved == files == [Path("out/door.jpg"), Path("out/table.jpg")]
    assert camera.calls[-2:] == [("move_to", -30.0, -20.0), ("set_zoom", 0)]
```

```sh
pip install pytest
pytest test_sweep.py
```

The test does not show how much time a real camera needs. Do a test run with your camera too.

## If it fails

| What you see | What to do |
|---|---|
| `no OBSBOT camera is connected` | Connect the camera, then run `obsbot-tiny2 list`. |
| `... is not installed. Install it with: ...` | Run the command in the message. |
| `the camera sends no video: ...` | On macOS, give your terminal the Camera permission. |
| `save a preset first: obsbot-tiny2 preset save NAME` | Do step 2. |
| `the gimbal did not become still in 15 s` | Run `obsbot-tiny2 ai off`. |
| A picture shows the wrong place | Make sure that no AI feature and no other program moves the camera. |

See [Troubleshooting](../troubleshooting.md) for all messages.

## Next

- [Test your code](../guides/testing-your-code.md)
- [Calibration](../calibration/overview.md#the-order): which steps you need, and their order
- [Python API](../reference/python-api.md)
