---
title: "Video and bursts"
weight: 45
description: "Record a video file, or take a burst of pictures with their times."
---

You can record the video of the camera to a file, or take a number of pictures one after the other.

> [!NOTE]
> Recordings and bursts are tested with a Tiny 2 Lite on macOS and on Linux. Make a short test recording
> before you record something important. See the
> [table of tested functions](../concepts/supported-cameras.md#what-is-tested).

> [!WARNING]
> Videos and bursts show the room where the camera is. Do not commit them to a repository. The
> commands print a warning if the files go into a git work tree. Only you can open the new
> folders and files that the library makes. The library does not change the mode of a folder that exists.

## What you need

| Function | macOS | Linux |
|---|---|---|
| Record | ffmpeg 5.1 or later | ffmpeg 5.1 or later, or the `vision` extra |
| Burst | ffmpeg 5.1 or later and the `vision` extra | the `vision` extra |

On macOS, install ffmpeg with `brew install ffmpeg`. On Debian and Ubuntu, use
`sudo apt install ffmpeg`. Make sure that the version is 5.1 or later: `ffmpeg -version`.
The automated tests ran with ffmpeg 8.0, 8.0.1 and 9.1. The tests with a camera used 8.0 on macOS and 7.1 on Linux. Versions
5.1 to 7.0 are not tested.

## Record a video

```sh
obsbot-tiny2 record video.mp4 --seconds 10
obsbot-tiny2 record long.mkv --width 1920 --height 1080
```

```text
recording video.mp4. Push Ctrl-C to stop.
saved video.mp4 (1280x720, 10.0 s, 300 pictures)
```

Without `--seconds`, the recording continues until you push Ctrl-C. The command then closes the file
correctly, so that you can play it. Wait until the command prints `saved`.

The command does not replace a file. Use `--overwrite` to permit it. The recording then has a temporary
name, for example `video.new-abc123.mp4`, in the same folder. It replaces the old file when it is
complete. If the recording fails, the old file stays, and the error gives the name of the new file.

The video has no sound. Its first pictures can be black: the camera can send such pictures after the start of
the video. A `Capture`, a burst and the OpenCV backend discard them, but ffmpeg writes them to the file.

An `.mp4` or `.mov` file is not playable if the computer stops during the recording. For a long
recording, use `.mkv`. A player can usually show an `.mkv` file that is not complete.

### File types

| `--codec` | File names | What it does |
|---|---|---|
| `h264` | `.mp4`, `.mov`, `.mkv` | The computer encodes the video. The files are small, and most players can show them. |
| `mjpeg` | `.avi`, `.mkv`, `.mov` | Linux only. ffmpeg copies the pictures of the camera. The work for the computer is small, but the files are large. |
| `auto` | all (`.avi`: Linux only) | `h264`, but `mjpeg` for `.avi`. This is the default. |

On macOS, the VideoToolbox encoder of the system makes H.264. On Linux, the `libx264` encoder makes it with the
processor. A small computer can be too slow for large pictures. Then use a smaller size, or
`mjpeg`.

On Linux without ffmpeg, OpenCV writes the file. It writes MPEG-4 Part 2, or MJPEG for `.avi`.
OpenCV writes files with a constant rate. Thus the library repeats or skips pictures to keep the
correct speed.

## Record from Python

`record_video` records for a given time and returns the data of the recording. `open_recording`
records until you stop it.

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.recording import open_recording, record_video

with Camera.open() as camera:
    result = record_video("ten-seconds.mp4", 10, camera)
    print(result.pictures, result.seconds)

    with open_recording("move.mp4", camera, width=1920, height=1080) as recording:
        camera.move_to(pan=30.0)
        camera.wait_until_still()
    print(recording.stop().path)      # The same result again. The recording stopped above.
```

- `open_recording` returns when the first picture is in the file.
- `recording.wait(timeout_seconds)` waits for the end. It returns false if the recording continues.
- `recording.stop()` closes the file. It raises `CaptureError` if the video stopped before its time.
- The end of the `with` block also closes the file, after an error or Ctrl-C too.
- If your program crashes, a small guard process stops ffmpeg. This takes up to 5 seconds if the camera
  sends no pictures.
- `stop()` always ends. If ffmpeg does not end after SIGKILL, for example because a driver blocks it, `stop()`
  raises `CaptureError` with the process ID after approximately 15 seconds. The camera can then stay in use.
- After Ctrl-C during `stop()`, call `stop()` again to get the result or the error.

## Move the camera during a recording

Control of the camera does not use the video. You can move the gimbal, change the zoom and read the
pose during a recording. A recording with a pose file is tested on macOS and on Linux while the same
program moved the gimbal. With a pose file, do not move the camera from a different program: see
[Record the poses](#record-the-poses).

## Record the poses

To know the direction of the camera in each picture, write a pose file:

```sh
obsbot-tiny2 record video.mp4 --seconds 10 --poses
```

The file `video.poses.jsonl` has one JSON object on each line. The first line describes the video. Each
subsequent line is one reading:

```json
{"type": "video", "format": 1, "file": "video.mp4", "start_monotonic_seconds": 5012.31, "start_unix_seconds": 1790000000.0, "start_source": "camera"}
{"type": "pose", "pan_degrees": 10.2, "tilt_degrees": -5.0, "zoom": 0, "monotonic_seconds": 5012.51, "uncertainty_seconds": 0.03, "video_seconds": 0.2}
```

- `video_seconds` is the time of the reading on the clock of the video. The first picture is at 0. A
  reading before the first picture has a negative time.
- `uncertainty_seconds` is half of the time that the reading took.
- On Linux, `zoom` is the target level at once. The picture shows this zoom 1 to 2 seconds later.
- A line with the type `error` replaces a reading that failed. The recording continues.
- `start_source` tells how the library knows the time of the first picture. The table shows the values.

| `start_source` | Where the time comes from | Error |
|---|---|---|
| `camera` | The operating system gave the time of the picture to ffmpeg. | The recordings on macOS and on Linux gave this source. Its accuracy is not measured. |
| `arrival` | The picture arrived in the program (OpenCV). | The time from the exposure to the arrival. It is not measured. |
| `estimate` | The library calculated it from the progress of ffmpeg. | See below. |

The library uses `estimate` only if the time from the operating system is not on the correct clock. We
compared the estimate with generated video that has exact times, on one Mac, at 10 and 30 pictures each second:

- VideoToolbox: 0.2 to 0.6 s late.
- libx264: 0.1 s early to 0.3 s late.
- A copy of MJPEG pictures: not measured.

A slow computer can make the error larger. The delay of a camera is not included.

The default is 5 readings each second. `--poses-per-second` changes it, up to 20. The camera can
answer more slowly than this. In Python, give `pose_camera=camera` to `open_recording`.

> [!NOTE]
> The delay between the pose and the picture is not measured. During a move, a picture and a
> reading with the same time can show different directions. Use the pictures of a still gimbal for
> measurements.

With `--poses`, the command also uses the control of the camera. Do not control the camera from a
different program at the same time. Without `--poses`, a different program can control the camera.

## Take a burst

```sh
obsbot-tiny2 burst pictures --count 10
obsbot-tiny2 burst slow --count 5 --interval 2
```

```text
saved 10 pictures in pictures (1280x720)
```

The folder must be new or empty. It then contains `picture-0001.jpg`, `picture-0002.jpg` and so on.
The file `burst.json` contains the times of the pictures:

```json
{"file": "picture-0001.jpg", "monotonic_seconds": 5012.31, "unix_seconds": 1790000000.0, "video_index": 31}
```

A burst never contains the same picture two times. With the interval 0, it takes each new picture. If the
computer writes the files too slowly, the burst misses pictures. Then the values of `video_index` are
not consecutive.

If the camera is too slow for the interval, the burst stops with an error. The folder keeps the pictures
that arrived before the error, and `complete` in `burst.json` is false.

In Python, `burst` keeps the pictures in memory and `save_burst` writes them to a folder:

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.capture import open_capture, save_burst

with Camera.open() as camera, open_capture(camera) as video:
    for taken in video.burst(5, interval_seconds=0.5):
        print(taken.monotonic_seconds, taken.picture.shape)
    save_burst(video, "pictures", 10)
```

## One user of the video

A recording must be the only user of the video. If a `Capture` or a recording in your program uses the
camera, `open_recording` raises `CaptureError`. `open_capture` does the same during a recording.

Only one program at a time can use the video for a recording. This also applies to the REST server
and the MCP server:

- A server uses the video after a picture. It stops the video after 60 seconds, or after the time in
  `--video-timeout`. Until then, `record` gives an error. With `--video-timeout 0`, stop the server first.
- During a recording, a server cannot take a picture. Its other functions operate.

The library uses a locked file in the folder for temporary files. The system removes the lock when the
program ends. The lock has these limits:

- It cannot see a program that does not use this library, for example a video call. Close such programs
  first. If the camera sends no pictures, the recording stops with an error after 10 seconds.
- It cannot see the programs of a different user.
- The programs must have the same `TMPDIR`. A systemd service with `PrivateTmp=yes` has a different one.
- If the library cannot make the file, there is no lock and no message. On Linux, a different user can
  cause this with a folder of the same name in `/tmp`.
- On macOS, the lock uses the camera name. In one program, `OBSBOT Tiny 2` and `OBSBOT Tiny 2 Lite` can be
  the same camera. In two programs, they are different. An OpenCV number is always different from a name.

If your program makes a child with `os.fork()`, the child does not keep the lock or the recording. Stop
the recording in the parent only.

## See also

- [Pictures](capture.md)
- [Aim and presets](aim-and-presets.md)
- [Python API](../reference/python-api.md#recording)
