---
title: "Tutorial: a row of pictures from Python"
weight: 10
description: "Use the Python library: open the camera, move it, wait, take pictures, and test the program without a camera."
---

In this tutorial you write a program that turns the camera across the room in five steps. It takes a
picture at each step and writes the pose of each picture to a file. Then you test the program without a
camera.

## Before you start

1. [Install the package](../get-started/installation.md) with the `vision` extra. On macOS, also install ffmpeg.
2. Make sure that `obsbot-tiny2 status` operates.
3. Make sure that the line `AI on` of the status shows `none`. An AI feature can move the camera while
   your program uses it. If a feature is on, run `obsbot-tiny2 ai off`. The camera stores this setting,
   and the library cannot set AI tracking to on again. See [AI features](../guides/ai-features.md).

## Step 1: open the camera and read it

Start Python and type these lines. A `with` block closes the camera at its end.

```python
from obsbot_tiny2 import Camera

with Camera.open() as camera:
    print(camera.info.model, camera.info.device)
    print(camera.read_pose())
```

```text
Tiny 2 Lite 0x01100000
Pose(pan_degrees=0.08, tilt_degrees=0.02)
```

Your device is different. A positive pan is to the left of the camera, and a positive tilt is up. See
[Coordinates](../concepts/coordinates.md).

## Step 2: move, and wait for the end of the move

`move_to` returns immediately, before the move ends. `wait_until_still` waits for the end and returns
the pose.

```python
with Camera.open() as camera:
    camera.move_to(pan=20.0, tilt=5.0)
    pose = camera.wait_until_still()
    print(f"pan {pose.pan_degrees:.1f}, tilt {pose.tilt_degrees:.1f}")
```

```text
pan 19.9, tilt 5.0
```

The camera does not go to the exact value. A difference of 0.2 degrees is usual.

## Step 3: see what the library refuses

The library does not change a bad value to the nearest good value. It raises `ValueError`, and the
camera does not move.

```python
with Camera.open() as camera:
    try:
        camera.move_to(pan=200.0)
    except ValueError as error:
        print("refused:", error)
```

```text
refused: pan 200.0 is not in the range -150 to 150 degrees
```

## Step 4: write the program

Save this program as `scan.py`.

```python
"""Take a row of pictures across the room."""

import json
import time
from pathlib import Path

from obsbot_tiny2 import Camera

PANS = [-40.0, -20.0, 0.0, 20.0, 40.0]
TILT = 0.0
SETTLE_SECONDS = 1.0        # time for the automatic exposure


def take_picture(video, seconds):
    """Read pictures for `seconds`, and return the last one."""
    end = time.monotonic() + seconds
    picture = video.read()
    while time.monotonic() < end:
        picture = video.read()
    return picture


def scan(camera, video, folder, save, pans=PANS, tilt=TILT, settle_seconds=SETTLE_SECONDS):
    """Save one picture for each pan in `folder`. Return one record for each picture."""
    records = []
    for number, pan in enumerate(pans, start=1):
        camera.move_to(pan=pan, tilt=tilt)
        pose = camera.wait_until_still()
        path = folder / f"picture-{number:02d}.jpg"
        save(path, take_picture(video, settle_seconds))
        records.append({"file": path.name, "pan": pose.pan_degrees, "tilt": pose.tilt_degrees})
    return records


def main():
    import cv2

    from obsbot_tiny2.capture import open_capture

    def save(path, picture):
        if not cv2.imwrite(str(path), picture):
            raise OSError(f"cannot write {path}")

    folder = Path("scan")
    folder.mkdir(exist_ok=True)
    with Camera.open() as camera:
        start = camera.wait_until_still()
        try:
            with open_capture(camera, width=1920, height=1080) as video:
                records = scan(camera, video, folder, save)
        finally:
            camera.move_to(start.pan_degrees, start.tilt_degrees)
    (folder / "scan.json").write_text(json.dumps(records, indent=2))
    for record in records:
        print(record["file"], f"pan {record['pan']:.1f}, tilt {record['tilt']:.1f}")


if __name__ == "__main__":
    main()
```

Run it:

```sh
python scan.py
```

```text
picture-01.jpg pan -39.8, tilt -0.0
picture-02.jpg pan -20.1, tilt 0.0
picture-03.jpg pan -0.1, tilt 0.0
picture-04.jpg pan 19.8, tilt 0.1
picture-05.jpg pan 39.9, tilt 0.0
```

The folder `scan` now contains five pictures and the file `scan.json`.

> [!WARNING]
> The pictures show your room. Do not commit them to a repository.

## How the program operates

- `open_capture` starts the video one time, before the first move. Control of the camera operates while
  the video runs.
- The video keeps only the newest picture. After a move, the program reads pictures for one second, so
  that the picture is new and the automatic exposure is stable. See [Pictures](../guides/capture.md).
- The record has the pose that the camera reported, not the pose that the program requested.
- The `finally` block sends the camera back to its first pose, also after an error or Ctrl-C.
- `scan` does not import OpenCV, and it gets the camera, the video and the `save` function as arguments.
  Thus a test can give it substitutes.

## Step 5: test without a camera

`FakeCamera` has the methods of `Camera`, and it needs no hardware. Save this file as `test_scan.py`
next to `scan.py`.

```python
from pathlib import Path

from obsbot_tiny2.testing import FakeCamera
from scan import scan


class FakeVideo:
    def read(self):
        return "a picture"


def test_scan_saves_one_picture_for_each_pan():
    camera = FakeCamera()
    saved = []

    records = scan(camera, FakeVideo(), Path("out"), lambda path, picture: saved.append(path),
                   pans=[-10.0, 10.0], settle_seconds=0.0)

    assert saved == [Path("out/picture-01.jpg"), Path("out/picture-02.jpg")]
    assert [record["pan"] for record in records] == [-10.0, 10.0]
    assert camera.read_pose().pan_degrees == 10.0
```

```sh
pip install pytest
pytest test_scan.py
```

```text
1 passed in 0.01s
```

The test does not show how much time a real camera needs. See [Test your code](../guides/testing-your-code.md).

## If it fails

| What you see | What to do |
|---|---|
| `no OBSBOT camera is connected` | Connect the camera, then run `obsbot-tiny2 list`. |
| `... is not installed. Install it with: ...` | Run the command in the message. |
| `the camera sends no video: ...` | On macOS, give your terminal the Camera permission. |
| `the gimbal did not become still in 20 s` | Run `obsbot-tiny2 ai off`. Stop other programs that move the camera. |

See [Troubleshooting](../troubleshooting.md) for all messages.

## Next

- [A picture at each preset](preset-pictures.md): the same idea with named poses and the zoom.
- [Recipes](../guides/recipes.md): short programs for common jobs.
- [Python API](../reference/python-api.md)
