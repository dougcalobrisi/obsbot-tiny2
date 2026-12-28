---
name: scan-room
description: Look across the room with an OBSBOT Tiny 2 camera. Turn the camera in steps, take a still picture at each step, and report what is where, with the pan angle of each thing.
when_to_use: The user asks what the camera can see, asks to look around or scan the room, asks where a thing is in the room, or wants a list of what is in view with directions.
---

# Scan the room

Turn the camera through a pan range, take one picture at each stop, and describe the room from one
side to the other. Each thing in the report has the pan angle at which the camera saw it.

Claude Code names the tools of the server `mcp__plugin_obsbot-tiny2_obsbot-tiny2__<tool>`.

## Tools used

- `get_status` (it reads only)
- `aim` (it moves the camera)
- `take_picture` (it sends a picture of the room to Claude)

## Rules

- **Ask one time before the pictures** of this task. Do not ask if the user already agreed in this
  conversation, or if the instructions of the server say that the user permits pictures without a
  question. If the user says no, stop and do not move the camera.
- **Use only angles that the server permits.** `get_status` shows them in `limits`.
- **Wait for a still camera.** Call `aim` with `wait` true, and `take_picture` with `still` true. A
  picture from a camera that moves does not agree with its pose.
- **Put the camera back.** At the end, go back to the pose and the zoom from the start. Do this also if
  the scan stops early, because of an error or because the user stops it. If this move fails, tell the user.
- **Do not say more than the pictures show.** Say what you are not sure about. Do not name a person.
- **An error names an option of the server.** `--read-only` and `--presets-only` are the plugin setting
  Access. `--no-pictures` is the setting "Let Claude take pictures". `--pan-range` and `--tilt-range` are
  the settings "Pan range" and "Tilt range". Tell the user the setting.

## Steps

1. Call `get_status`. Remember `pose` and `zoom`. Read `limits`. If `ai_on` is not empty, tell the user
   that an AI feature can move the camera during the scan.
2. Select the range. The default is a pan from -90 to 90 at tilt 0. Use the range of the user if they
   gave one. Stay inside `limits.pan_range` and `limits.tilt_range`. The gimbal stops at approximately
   148 degrees, so do not use a pan beyond -148 or 148.
3. Select the stops. Put 45 degrees or less between two stops. The picture is approximately 65 degrees
   wide at zoom 0, so the pictures then overlap.
4. Tell the user the stops. Ask before the pictures, if the rule above requires it.
5. For each stop: call `aim` with the pan, the tilt, `zoom` 0 and `wait` true. Then call `take_picture`
   with `still` true. Read the pose that comes with the picture.
6. Call `aim` with the pose and the zoom from step 1, and `wait` true.

If the server refuses a tool, stop. If the camera moved, do step 6 first. Tell the user the error text and the setting that refuses it.

## Report

- Describe the room from the left side to the right side. A positive pan is to the left of the camera,
  as seen from behind it.
- For each important thing, give the pan of the picture that shows it best, and where it is in that
  picture (left, centre or right).
- If the user asked for one thing, say first if you found it, and at which pan.
- Say what you are not sure about, and which parts of the room no picture showed.
- Offer to save a place as a preset (`save_preset`) or to look again with more zoom.
