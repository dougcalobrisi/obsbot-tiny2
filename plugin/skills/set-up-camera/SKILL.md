---
name: set-up-camera
description: Set up an OBSBOT Tiny 2 or Tiny 2 Lite camera for use with Claude. Make sure that the camera answers, that no AI feature moves it, that pictures operate, and save the first presets.
when_to_use: The user connects the camera for the first time, asks to set up or check the camera, or a tool of the obsbot-tiny2 server fails and the cause is not clear.
---

# Set up the camera

A checklist. Do the steps in their order. Stop at the first step that fails, tell the user the exact
error text, and tell them what to do.

Claude Code names the tools of the server `mcp__plugin_obsbot-tiny2_obsbot-tiny2__<tool>`.

## Tools used

- `list_cameras`, `get_status`, `get_ai_status` (they read only)
- `disable_ai` (it changes a setting that the camera stores)
- `take_picture` (it sends a picture of the room to Claude)
- `aim`, `save_preset`, `list_presets`, `select_camera` (they move the camera, change the presets or
  change the camera)

## Rules

- **The camera is a physical device in a private room.** Tell the user before the first move. Ask before
  the first picture. Do not ask if the user already agreed in this conversation, or if the instructions of
  the server say that the user permits pictures without a question.
- **The server can have limits.** `get_status` shows them in `limits`. If the server refuses a tool, tell
  the user which setting refuses it. Do not try a different tool to get the same result.
- **Do not guess a fix.** Report the error text of the tool as it is.
- **An error names an option of the server.** `--read-only` and `--presets-only` are the plugin setting
  Access. `--no-pictures` is the setting "Let Claude take pictures". `--pan-range` and `--tilt-range` are
  the settings "Pan range" and "Tilt range". Tell the user the setting.

## Steps

1. **Find the camera.** Call `list_cameras`.
   - No camera: ask the user to connect it with a USB data cable, directly to the computer. A cable
     for power only gives a green light on the camera, but no camera in the list.
   - `supported` is false: tell the user that the library does not support this model.
   - Two or more cameras: ask which one to use, then call `select_camera`.
2. **Read the status.** Call `get_status`. Report the model, the pose, the zoom and `limits`.
3. **Examine the AI features.** Call `get_ai_status`. If `on` is not empty, tell the user that the camera
   can move without a command. Ask if you can call `disable_ai`. Tell them that the camera stores this
   setting, and that these tools cannot set AI tracking or tracking at power-on to on again. If the server
   has the tool `enable_ai`, it can set the other features to on again. Call it only if the user asks for it.
4. **Try a small move.** If `limits.read_only` or `limits.presets_only` is true, do not do this step and
   step 6. Tell the user that the setting Access refuses moves, and go to step 5. If not, tell the user
   that the camera will turn. Call `aim` with `pan` 10, `relative`
   true and `wait` true. Then call `aim` with `pan` -10, `relative` true and `wait` true. The pose must
   come back to its first value within 1 degree.
5. **Try a picture.** If `limits.no_pictures` is false, ask the user if the rule above requires it, then
   call `take_picture` with `still` true. Describe the picture in one sentence, so that the user knows that it is their room.
   - `the camera sends no video`: on macOS, the program that started Claude Code needs the Camera
     permission. Tell the user to open System Settings > Privacy & Security > Camera, to allow their
     terminal, and to start it again. Pictures on macOS also need ffmpeg (`brew install ffmpeg`).
   - `... is not installed`: a package or ffmpeg is missing. Tell the user the install command from
     the error text.
6. **Offer presets.** Ask the user if they want to save places as presets. If yes, for each place: ask
   where it is, call `aim` with `wait` true, ask if the view is correct, then call `save_preset`.
   At the end, call `list_presets` and show the result.

## Report

Give a short table: each step, and "OK" or the problem. Then tell the user what they can do next, for
example the skills `scan-room` and `visit-presets`.
