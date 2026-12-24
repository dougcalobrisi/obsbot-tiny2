---
name: visit-presets
description: Go to each saved preset of an OBSBOT Tiny 2 camera, take a still picture there, and report what each place shows. It can also examine one named preset.
when_to_use: The user asks to check each preset, to look at a named place such as the door or the desk, to compare the places, or to tell if something changed at a place.
---

# Visit the presets

Move the camera to each preset, take one picture at each, and report what each place shows.

Claude Code names the tools of the server `mcp__plugin_obsbot-tiny2_obsbot-tiny2__<tool>`.

## Tools used

- `list_presets`, `get_status` (they read only)
- `recall_preset`, `aim` (they move the camera)
- `take_picture` (it sends a picture of the room to Claude)

## Rules

- **Ask one time before the pictures** of this task. Do not ask if the user already agreed in this
  conversation, or if the instructions of the server say that the user permits pictures without a
  question. If the user says no, stop.
- **Wait for a still camera.** Call `recall_preset` with `wait` true, and `take_picture` with `still`
  true. A preset also sets the zoom, and `still` waits for it.
- **Put the camera back.** At the end, go back to the pose and the zoom from the start.
- **Change no preset.** This skill does not call `save_preset` or `delete_preset`.
- **Do not say more than the pictures show.** Say what you are not sure about. Do not name a person.
- **An error names an option of the server.** `--read-only` and `--presets-only` are the plugin setting
  Access. `--no-pictures` is the setting "Let Claude take pictures". `--pan-range` and `--tilt-range` are
  the settings "Pan range" and "Tilt range". Tell the user the setting.

## Steps

1. Call `get_status`. Remember `pose` and `zoom`. Read `limits`.
2. Call `list_presets`. If there are no presets, tell the user, and offer the prompt `set_up_presets`
   of the server. Stop.
3. Select the presets: the names that the user gave, or all of them. If a name is not in the list,
   tell the user the names that exist.
4. Tell the user which presets you will visit. Ask before the pictures, if the rule above requires it.
5. For each preset: call `recall_preset` with the name and `wait` true. Then call `take_picture` with
   `still` true.
   - If the server refuses the move because of a pan or tilt range, do not move. Tell the user, and
     continue with the next preset.
6. Call `aim` with the pose and the zoom from step 1, and `wait` true. A server with the access
   `presets-only` refuses this move: then tell the user at which preset the camera stays.

## Report

- One short paragraph for each preset: its name, its pan, tilt and zoom, and what the picture shows.
- If the user asked about a change, compare only with a picture from earlier in this conversation. If
  there is none, say that you cannot tell what changed.
- Say what you are not sure about.
