---
title: "Tutorial: a time-lapse and a tour video"
weight: 50
description: "Take a burst of pictures and make a time-lapse video. Then record a video while the camera turns, with the pose of each moment."
---

This tutorial has two parts. In the first part you take a picture each second and make a time-lapse
video from the pictures. In the second part you record a video while the camera turns across the room,
and you find the direction of the camera at a time in the video.

> [!WARNING]
> The pictures and the videos show your room. Do not commit them to a repository.

## Before you start

1. [Install the package](../get-started/installation.md) with the `vision` extra.
2. Install ffmpeg 5.1 or later: `brew install ffmpeg` on macOS, `sudo apt install ffmpeg` on Debian
   and Ubuntu.
3. Make sure that `obsbot-tiny2 status` operates, and that no AI feature is on.

## Part 1: a time-lapse

### Step 1: aim the camera

```sh
obsbot-tiny2 move --pan 0 --tilt 0 --wait
```

### Step 2: take the pictures

This command takes 10 pictures with one second between them. For a real time-lapse, use a larger
count and a longer interval.

```sh
obsbot-tiny2 burst lapse --count 10 --interval 1
```

```text
saved 10 pictures in lapse (1280x720)
```

The folder `lapse` contains `picture-0001.jpg` to `picture-0010.jpg`. The file `burst.json` contains
the time of each picture. The folder must be new or empty.

### Step 3: make the video

ffmpeg puts the pictures into a video. With `-framerate 5`, the video shows 5 pictures each second.
Thus 10 pictures give a video of 2 seconds.

```sh
ffmpeg -framerate 5 -i lapse/picture-%04d.jpg -c:v libx264 -pix_fmt yuv420p lapse.mp4
```

Open `lapse.mp4` in a video player. If your ffmpeg does not have `libx264`, remove `-c:v libx264`.

## Part 2: a tour video with poses

### Step 4: write the program

One program records the video and moves the camera. Save it as `tour.py`.

```python
"""Record a video while the camera turns across the room."""

from obsbot_tiny2 import Camera
from obsbot_tiny2.recording import open_recording

with Camera.open() as camera:
    camera.move_to(pan=-30.0, tilt=0.0)
    camera.wait_until_still()
    with open_recording("tour.mp4", camera, pose_camera=camera) as recording:
        camera.move_to(pan=30.0)
        camera.wait_until_still()
        camera.move_to(pan=0.0)
        camera.wait_until_still()
    result = recording.stop()
    print(result.path)
```

```sh
python tour.py
```

The program writes two files. `tour.mp4` is the video, approximately 5 seconds long.
`tour.poses.jsonl` has 5 readings of the pose for each second.

- `open_recording` returns when the first picture is in the file. Thus the video starts before the
  first move.
- The end of the `with` block closes the file, also after an error or Ctrl-C.
- `stop` after the block returns the result of the recording.
- The program does not replace a file. Delete `tour.mp4` and `tour.poses.jsonl` before you run the program
  again.

> [!NOTE]
> Use one program for the recording and the moves, as in this example. A second program that reads the
> pose at the same time can make a request fail. See
> [Can two programs control one camera?](../faq.md#can-two-programs-control-one-camera)

### Step 5: find the pose at a time in the video

Each line of the pose file is one JSON object. `video_seconds` is the time of the reading on the clock
of the video. Save this program as `pose_at.py`.

```python
"""Print the pose of the camera at a time in a recording."""

import json
import sys

file, seconds = sys.argv[1], float(sys.argv[2])
readings = [json.loads(line) for line in open(file)]
poses = [reading for reading in readings if reading["type"] == "pose"]
nearest = min(poses, key=lambda reading: abs(reading["video_seconds"] - seconds))
print(f"at {nearest['video_seconds']:.2f} s: pan {nearest['pan_degrees']:.1f}, tilt {nearest['tilt_degrees']:.1f}")
```

```sh
python pose_at.py tour.poses.jsonl 1.0
```

```text
at 1.04 s: pan 4.0, tilt 0.1
```

Your values are different. Open `tour.mp4` and go to the same time in the video. Compare the picture with
the pose.
The time of a reading has an error: see [Record the poses](../guides/recording.md#record-the-poses).

## If it fails

| What you see | What to do |
|---|---|
| `... exists. Use a different name, or tell the library to overwrite it.` | Delete the file, or use a different name. |
| `a different program records the video ...` or `the camera sends no video: ...` (part 1) | A different program has the video. Close it. A server keeps the video for 60 s after a picture. On macOS, also give your terminal the Camera permission. |
| `a different program uses the video of the camera ...` (part 2) | Close the other program. A server keeps the video for 60 s after a picture. |
| `the recording did not start: ...` (part 2) | On macOS, give your terminal the Camera permission. |
| The first pictures of the video are black | This is usual. The camera can send such pictures after the start of the video. |

See [Troubleshooting](../troubleshooting.md) for all messages.

## Next

- [Video and bursts](../guides/recording.md): file types, sizes and the pose file.
- [A row of pictures from Python](python-library.md)
