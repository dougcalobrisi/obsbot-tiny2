---
title: "Command reference"
description: "Each command and option of obsbot-tiny2."
weight: 10
---

<!-- DO NOT EDIT. scripts/gen_cli_docs.py generates this page from the CLI parsers.
     Run `make docs-cli` after you change the CLI. -->

This page shows the help text of each `obsbot-tiny2` command.
The command-line parser is the source of the text.

## `obsbot-tiny2`

```text
usage: obsbot-tiny2 [-h] [--version] [--device DEVICE] COMMAND ...

Control an OBSBOT Tiny 2 or Tiny 2 Lite camera.

positional arguments:
  COMMAND
    list           List the connected cameras.
    status         Show the model, pose, zoom, focus, exposure and AI features.
    pose           Show the pan and the tilt in degrees.
    move           Move the gimbal.
    zoom           Show or set the zoom level.
    focus          Show or set the focus.
    ai             Show, stop or start the AI features of the camera.
    preset         Save and use named poses.
    capture        Save one picture from the camera to a file.
    burst          Save a number of different pictures, and their times, to a folder.
    record         Record the video of the camera to a file. Ctrl-C stops it.
    calibrate      Calibrate the lens and the position of the camera. The order is:
                   lens, offset (optional), floor.
    serve          Start a REST server for the camera.

options:
  -h, --help       show this help message and exit
  --version        show program's version number and exit
  --device DEVICE  the camera to use, from `obsbot-tiny2 list`; not necessary with one
                   camera
```

### `obsbot-tiny2 list`

```text
usage: obsbot-tiny2 list [-h] [--json]

List the connected cameras.

options:
  -h, --help  show this help message and exit
  --json      print the result as JSON
```

### `obsbot-tiny2 status`

```text
usage: obsbot-tiny2 status [-h] [--json]

Show the model, pose, zoom, focus, exposure and AI features.

options:
  -h, --help  show this help message and exit
  --json      print the result as JSON
```

### `obsbot-tiny2 pose`

```text
usage: obsbot-tiny2 pose [-h] [--json]

Show the pan and the tilt in degrees.

options:
  -h, --help  show this help message and exit
  --json      print the result as JSON
```

### `obsbot-tiny2 move`

```text
usage: obsbot-tiny2 move [-h] [--pan D] [--tilt D] [--relative] [--wait]

Move the gimbal.

options:
  -h, --help  show this help message and exit
  --pan D     pan in degrees; positive is to the camera's left
  --tilt D    tilt in degrees; positive is up
  --relative  add the values to the current pose
  --wait      wait until the gimbal is still, then show the pose
```

### `obsbot-tiny2 zoom`

```text
usage: obsbot-tiny2 zoom [-h] [--json] [LEVEL]

Show or set the zoom level.

positional arguments:
  LEVEL       0 (widest) to 100

options:
  -h, --help  show this help message and exit
  --json      print the result as JSON
```

### `obsbot-tiny2 focus`

```text
usage: obsbot-tiny2 focus [-h] [--json] [LEVEL]

Show or set the focus.

positional arguments:
  LEVEL       0 to 100 to lock the focus, or `auto`

options:
  -h, --help  show this help message and exit
  --json      print the result as JSON
```

### `obsbot-tiny2 ai`

```text
usage: obsbot-tiny2 ai [-h] ACTION ...

Show, stop or start the AI features of the camera.

positional arguments:
  ACTION
    status    Show which AI features are on.
    off       Set all AI features to off. The camera stores these settings.
    on        Set AI features to on. The camera can then move without a command. The
              camera stores these settings.

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 ai status`

```text
usage: obsbot-tiny2 ai status [-h] [--json]

Show which AI features are on.

options:
  -h, --help  show this help message and exit
  --json      print the result as JSON
```

#### `obsbot-tiny2 ai off`

```text
usage: obsbot-tiny2 ai off [-h]

Set all AI features to off. The camera stores these settings.

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 ai on`

```text
usage: obsbot-tiny2 ai on [-h] [FEATURE ...]

Set AI features to on. The camera can then move without a command. The camera stores
these settings.

positional arguments:
  FEATURE     the name of a feature, in quotation marks; without a name, list the
              features

options:
  -h, --help  show this help message and exit
```

### `obsbot-tiny2 preset`

```text
usage: obsbot-tiny2 preset [-h] ACTION ...

Save and use named poses.

positional arguments:
  ACTION
    list      List the presets.
    save      Save the current pose and zoom as a preset.
    go        Move to a preset.
    delete    Delete a preset.

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 preset list`

```text
usage: obsbot-tiny2 preset list [-h] [--presets-file FILE] [--json]

List the presets.

options:
  -h, --help           show this help message and exit
  --presets-file FILE  one file for all cameras (default: the preset file of the camera)
  --json               print the result as JSON
```

#### `obsbot-tiny2 preset save`

```text
usage: obsbot-tiny2 preset save [-h] [--presets-file FILE] NAME

Save the current pose and zoom as a preset.

positional arguments:
  NAME                 the name of the preset

options:
  -h, --help           show this help message and exit
  --presets-file FILE  one file for all cameras (default: the preset file of the camera)
```

#### `obsbot-tiny2 preset go`

```text
usage: obsbot-tiny2 preset go [-h] [--presets-file FILE] NAME

Move to a preset.

positional arguments:
  NAME                 the name of the preset

options:
  -h, --help           show this help message and exit
  --presets-file FILE  one file for all cameras (default: the preset file of the camera)
```

#### `obsbot-tiny2 preset delete`

```text
usage: obsbot-tiny2 preset delete [-h] [--presets-file FILE] NAME

Delete a preset.

positional arguments:
  NAME                 the name of the preset

options:
  -h, --help           show this help message and exit
  --presets-file FILE  one file for all cameras (default: the preset file of the camera)
```

### `obsbot-tiny2 capture`

```text
usage: obsbot-tiny2 capture [-h] [--width WIDTH] [--height HEIGHT] [--wait SECONDS] FILE

Save one picture from the camera to a file.

positional arguments:
  FILE             the picture file, for example picture.jpg or picture.png

options:
  -h, --help       show this help message and exit
  --width WIDTH    the width in pixels (default: 1280)
  --height HEIGHT  the height in pixels (default: 720)
  --wait SECONDS   the time for the automatic exposure to become stable (default: 1.0)
```

### `obsbot-tiny2 burst`

```text
usage: obsbot-tiny2 burst [-h] --count N [--interval SECONDS] [--width WIDTH]
                          [--height HEIGHT] [--wait SECONDS]
                          FOLDER

Save a number of different pictures, and their times, to a folder.

positional arguments:
  FOLDER              a new or empty folder for the pictures

options:
  -h, --help          show this help message and exit
  --count N           the number of pictures
  --interval SECONDS  the time between two pictures; 0 takes each new picture (default:
                      0.0)
  --width WIDTH       the width in pixels (default: 1280)
  --height HEIGHT     the height in pixels (default: 720)
  --wait SECONDS      the time for the automatic exposure to become stable (default:
                      1.0)
```

### `obsbot-tiny2 record`

```text
usage: obsbot-tiny2 record [-h] [--seconds SECONDS] [--width WIDTH] [--height HEIGHT]
                           [--fps FPS] [--codec {auto,h264,mjpeg}] [--poses]
                           [--poses-per-second N] [--overwrite]
                           FILE

Record the video of the camera to a file. Ctrl-C stops it.

positional arguments:
  FILE                  the video file; the name ends in .mp4, .mov, .mkv or .avi (.avi:
                        Linux only)

options:
  -h, --help            show this help message and exit
  --seconds SECONDS     stop after this time (default: no limit)
  --width WIDTH         the width in pixels (default: 1280)
  --height HEIGHT       the height in pixels (default: 720)
  --fps FPS             the pictures each second (default: 30)
  --codec {auto,h264,mjpeg}
                        mjpeg copies the pictures of the camera and is for Linux only
                        (default: auto)
  --poses               also write the pose and the zoom to a file: video.mp4 gives
                        video.poses.jsonl
  --poses-per-second N  the number of pose readings each second (default: 5.0)
  --overwrite           replace the files if they exist, when the new recording is
                        complete
```

### `obsbot-tiny2 calibrate`

```text
usage: obsbot-tiny2 calibrate [-h] [--state FOLDER] STEP ...

Calibrate the lens and the position of the camera. The order is: lens, offset
(optional), floor.

positional arguments:
  STEP
    board         Make the files of a ChArUco board that you can print.
    lens          Calibrate the lens with a ChArUco board.
    offset        Find the position of the lens on the gimbal with a ChArUco board. This
                  calibration is a technical preview.
    floor         Find the height, roll and pitch of the camera from floor marks.
    homography    Make a map from pixels to floor points for one fixed pose.
    check-gimbal  Compare the lens calibration with the angles of the gimbal. The check
                  uses the installed lens offset if it knows the board. For this, give
                  one board option or more, or put the key "board" in SWEEP.

options:
  -h, --help      show this help message and exit
  --state FOLDER  the folder for the calibration files (default: $OBSBOT_TINY2_STATE, or
                  ~/.local/state/obsbot-tiny2)
```

#### `obsbot-tiny2 calibrate board`

```text
usage: obsbot-tiny2 calibrate board [-h] [--out FOLDER] [--overwrite]
                                    [--squares ACROSSxDOWN] [--square-mm MM]
                                    [--marker-mm MM] [--dictionary NAME]
                                    [--margin-mm MM] [--thickness-mm MM] [--inlay-mm MM]

Make the files of a ChArUco board that you can print.

options:
  -h, --help            show this help message and exit
  --out FOLDER          the folder for the files (default: the current folder)
  --overwrite           replace files that have the same name and different content
  --margin-mm MM        the white border around the pattern (default: 5)

ChArUco board:
  --squares ACROSSxDOWN
                        the number of squares (default: 9x7)
  --square-mm MM        the side of a square (default: 25)
  --marker-mm MM        the side of a marker (default: 0.75 of a square)
  --dictionary NAME     the OpenCV name of the marker dictionary (default: DICT_4X4_50)

3D-printed plate:
  --thickness-mm MM     the thickness of the plate (default: 4)
  --inlay-mm MM         the depth of the black areas from the face (default: 0.6)
```

#### `obsbot-tiny2 calibrate lens`

```text
usage: obsbot-tiny2 calibrate lens [-h] ACTION ...

Calibrate the lens with a ChArUco board.

positional arguments:
  ACTION
    capture   Capture views on a live page, then calculate the lens. The command sets
              all AI features to off, and the camera stores this setting.
    solve     Calculate the lens again from the views of a session.
    focus     Lock the focus, or set automatic focus.

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 calibrate lens capture`

```text
usage: obsbot-tiny2 calibrate lens capture [-h] [--focus LEVEL |
                                           --focus-levels LEVEL,LEVEL,...] [--views N]
                                           [--add FOLDER] [--squares ACROSSxDOWN]
                                           [--square-mm MM] [--marker-mm MM]
                                           [--dictionary NAME] [--port PORT] [--no-open]
                                           [--seconds SECONDS]

Capture views on a live page, then calculate the lens. The command sets all AI features
to off, and the camera stores this setting.

options:
  -h, --help            show this help message and exit
  --focus LEVEL         lock the focus at this level, 0 to 100, and do not search for
                        the best level
  --focus-levels LEVEL,LEVEL,...
                        the levels for the focus search (default:
                        0,2,4,6,8,10,12,14,16,18,20; in one test on a Tiny 2 Lite, these
                        were sufficient for objects at 3 m or more)
  --views N             the number of views (default: 30); with --add, the maximum
                        number of new views
  --add FOLDER          continue an earlier session with the same focus and board; add
                        only the missing views

ChArUco board:
  --squares ACROSSxDOWN
                        the number of squares (default: 9x7)
  --square-mm MM        the measured side of a square (default: 25)
  --marker-mm MM        the measured side of a marker (default: 0.75 of a square)
  --dictionary NAME     the OpenCV name of the marker dictionary (default: DICT_4X4_50)

live page:
  --port PORT           the port of the live page (default: 8765)
  --no-open             do not open the page in the browser
  --seconds SECONDS     stop after this time (default: no limit)
```

#### `obsbot-tiny2 calibrate lens solve`

```text
usage: obsbot-tiny2 calibrate lens solve [-h] [--force] FOLDER

Calculate the lens again from the views of a session.

positional arguments:
  FOLDER      the folder of the session

options:
  -h, --help  show this help message and exit
  --force     install the result if it does not pass
```

#### `obsbot-tiny2 calibrate lens focus`

```text
usage: obsbot-tiny2 calibrate lens focus [-h] LEVEL

Lock the focus, or set automatic focus.

positional arguments:
  LEVEL       `auto`, or a level from 0 to 100

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 calibrate offset`

```text
usage: obsbot-tiny2 calibrate offset [-h] ACTION ...

Find the position of the lens on the gimbal with a ChArUco board. This calibration is a
technical preview.

positional arguments:
  ACTION
    capture   Move the camera around a fixed board, then calculate the lens offset. The
              command sets all AI features to off, and the camera stores this setting.
              This calibration is a technical preview.
    solve     Calculate the lens offset again from the views of a session.
    compare   Compare two sessions with the board at different distances. A difference
              shows an error of the lens calibration.
    show      Show the installed lens offset.

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 calibrate offset capture`

```text
usage: obsbot-tiny2 calibrate offset capture [-h] [--lens FILE] [--views N]
                                             [--picture-rotated] [--pan-sign {1,-1}]
                                             [--tilt-sign {1,-1}]
                                             [--squares ACROSSxDOWN] [--square-mm MM]
                                             [--marker-mm MM] [--dictionary NAME]

Move the camera around a fixed board, then calculate the lens offset. The command sets
all AI features to off, and the camera stores this setting. This calibration is a
technical preview.

options:
  -h, --help            show this help message and exit
  --lens FILE           a lens file (default: the installed lens)
  --views N             the number of poses (default: 25)
  --picture-rotated     the camera hangs upside down and turns the picture by 180
                        degrees; this option has no value
  --pan-sign {1,-1}     -1 if the reported pan is opposite to the pan of the camera body
                        (default: 1)
  --tilt-sign {1,-1}    -1 if the reported tilt is opposite to the tilt of the camera
                        body (default: 1)

ChArUco board:
  --squares ACROSSxDOWN
                        the number of squares (default: 9x7)
  --square-mm MM        the measured side of a square (default: 25)
  --marker-mm MM        the measured side of a marker (default: 0.75 of a square)
  --dictionary NAME     the OpenCV name of the marker dictionary (default: DICT_4X4_50)
```

#### `obsbot-tiny2 calibrate offset solve`

```text
usage: obsbot-tiny2 calibrate offset solve [-h] [--force] FOLDER

Calculate the lens offset again from the views of a session.

positional arguments:
  FOLDER      the folder of the session

options:
  -h, --help  show this help message and exit
  --force     install the result if it does not pass
```

#### `obsbot-tiny2 calibrate offset compare`

```text
usage: obsbot-tiny2 calibrate offset compare [-h] FOLDER1 FOLDER2

Compare two sessions with the board at different distances. A difference shows an error
of the lens calibration.

positional arguments:
  FOLDER1     the folder of a session
  FOLDER2     the folder of a session with the board 0.3 m or more nearer or farther

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 calibrate offset show`

```text
usage: obsbot-tiny2 calibrate offset show [-h]

Show the installed lens offset.

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 calibrate floor`

```text
usage: obsbot-tiny2 calibrate floor [-h] ACTION ...

Find the height, roll and pitch of the camera from floor marks.

positional arguments:
  ACTION
    mark      Open a live page to mark the floor and calculate the position. The command
              sets all AI features to off, and the camera stores this setting.
    solve     Calculate the position again from the marks of a session.

options:
  -h, --help  show this help message and exit
```

#### `obsbot-tiny2 calibrate floor mark`

```text
usage: obsbot-tiny2 calibrate floor mark [-h] [--lens FILE] [--height METRES]
                                         [--resume FOLDER] [--inverted]
                                         [--picture-rotated {yes,no}]
                                         [--pan-sign {1,-1}] [--tilt-sign {1,-1}]
                                         [--squares ACROSSxDOWN] [--square-mm MM]
                                         [--marker-mm MM] [--dictionary NAME]
                                         [--port PORT] [--no-open] [--seconds SECONDS]

Open a live page to mark the floor and calculate the position. The command sets all AI
features to off, and the camera stores this setting.

options:
  -h, --help            show this help message and exit
  --lens FILE           a lens file (default: the installed lens)
  --height METRES       the measured height of the camera above the floor (optional)
  --resume FOLDER       continue an earlier session with its lens, height and settings
  --inverted            the camera hangs upside down
  --picture-rotated {yes,no}
                        give yes or no: tells if the camera turns the picture by 180
                        degrees (default: yes with --inverted)
  --pan-sign {1,-1}     -1 if the reported pan is opposite to the pan of the camera body
                        (default: 1)
  --tilt-sign {1,-1}    -1 if the reported tilt is opposite to the tilt of the camera
                        body (default: 1)

ChArUco board:
  --squares ACROSSxDOWN
                        the number of squares (default: 9x7)
  --square-mm MM        the measured side of a square (default: 25)
  --marker-mm MM        the measured side of a marker (default: 0.75 of a square)
  --dictionary NAME     the OpenCV name of the marker dictionary (default: DICT_4X4_50)

live page:
  --port PORT           the port of the live page (default: 8770)
  --no-open             do not open the page in the browser
  --seconds SECONDS     stop after this time (default: no limit)
```

#### `obsbot-tiny2 calibrate floor solve`

```text
usage: obsbot-tiny2 calibrate floor solve [-h] [--force] FOLDER

Calculate the position again from the marks of a session.

positional arguments:
  FOLDER      the folder of the session

options:
  -h, --help  show this help message and exit
  --force     install the result if it does not pass
```

#### `obsbot-tiny2 calibrate homography`

```text
usage: obsbot-tiny2 calibrate homography [-h] --points FILE [--image-size WIDTH,HEIGHT]
                                         [--out FILE]

Make a map from pixels to floor points for one fixed pose.

options:
  -h, --help            show this help message and exit
  --points FILE         a JSON file: {"pixels": [[u, v], ...], "floor": [[x, y], ...]}
                        with four points each, and optionally "image_size": [width,
                        height] and "pose": {"pan": 0, "tilt": 0, "zoom": 0}
  --image-size WIDTH,HEIGHT
                        the size of the picture, if the file does not contain it
                        (default: 1280,720)
  --out FILE            the file for the result (default: homography.json in the state
                        folder)
```

#### `obsbot-tiny2 calibrate check-gimbal`

```text
usage: obsbot-tiny2 calibrate check-gimbal [-h] [--squares ACROSSxDOWN] [--square-mm MM]
                                           [--marker-mm MM] [--dictionary NAME]
                                           SWEEP [LENS]

Compare the lens calibration with the angles of the gimbal. The check uses the installed
lens offset if it knows the board. For this, give one board option or more, or put the
key "board" in SWEEP.

positional arguments:
  SWEEP                 a JSON file: {"size": [width, height], "views": [{"pan": 0,
                        "tilt": 0, "corners": [[u, v], ...]}, ...]}, from a board that
                        does not move, at zoom level 0. For the lens offset, each view
                        must have all inner corners in the order of their numbers, and
                        the optional key is "board": {"squares_across": 9,
                        "squares_down": 7, "square_mm": 25, "marker_mm": 18.75,
                        "dictionary": "DICT_4X4_50"}
  LENS                  a lens file (default: the installed lens)

options:
  -h, --help            show this help message and exit

ChArUco board:
  --squares ACROSSxDOWN
                        the number of squares (default: 9x7)
  --square-mm MM        the measured side of a square (default: 25)
  --marker-mm MM        the measured side of a marker (default: 0.75 of a square)
  --dictionary NAME     the OpenCV name of the marker dictionary (default: DICT_4X4_50)
```

### `obsbot-tiny2 serve`

```text
usage: obsbot-tiny2 serve [-h] [--host HOST] [--port PORT] [--token TOKEN]
                          [--allowed-host HOST] [--allow-origin ORIGIN] [--log-requests]
                          [--presets-file FILE] [--video-timeout SECONDS] [--read-only]
                          [--no-pictures] [--presets-only] [--pan-range MIN,MAX]
                          [--tilt-range MIN,MAX]

Start a REST server that controls the camera. The server continues until you stop it
with Ctrl-C. GET /v1/openapi.json describes the endpoints. The server does not use TLS,
and it accepts a maximum of 32 connections at a time. After Ctrl-C or SIGTERM, the
program ends in 8 s or less. If the server does not stop in this time, the exit status
is 128 plus the signal number (130 or 143). A token is necessary if the host is not a
loopback address. Put it in the environment variable OBSBOT_TINY2_TOKEN: other users of
the computer can see the arguments of a command.

options:
  -h, --help            show this help message and exit
  --host HOST           the address to listen on (default: 127.0.0.1, this computer
                        only)
  --port PORT           the port to listen on (default: 8520); 0 selects a free port
  --token TOKEN         the token that each request must have; this replaces the
                        environment variable
  --allowed-host HOST   a different name of this server, for the Host header; you can
                        repeat this option
  --allow-origin ORIGIN
                        a web origin that can use the server, for example
                        https://example.com; you can repeat this option
  --log-requests        write a line to stderr for each request
  --presets-file FILE   one preset file for all cameras (default: the preset file of the
                        camera, in the state folder)
  --video-timeout SECONDS
                        stop the video this time after the last picture (default: 60); 0
                        keeps the video on

limits:
  The server refuses each request that is out of these limits. A client cannot change
  them.

  --read-only           refuse each action that moves the camera or changes a setting or
                        a preset
  --no-pictures         refuse pictures
  --presets-only        permit moves to saved presets only; refuse all other moves, and
                        refuse a change of the presets
  --pan-range MIN,MAX   refuse a move to a pan out of this range, in degrees (default:
                        -150,150)
  --tilt-range MIN,MAX  refuse a move to a tilt out of this range, in degrees (default:
                        -70,90)
```
