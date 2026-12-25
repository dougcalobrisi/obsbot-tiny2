---
name: time-lapse
description: Make a time-lapse video with an OBSBOT Tiny 2 camera. Take a burst of pictures with the obsbot-tiny2 command, then put them into a video file with ffmpeg. The files stay on the computer of the user.
when_to_use: The user asks for a time-lapse, for a picture at a regular interval, or for a video made from pictures of the camera.
---

# Make a time-lapse

Take a number of pictures with a fixed interval, and make a video from them. This skill uses the
`obsbot-tiny2` command in a shell, because the pictures go to files and not to Claude.

## What it needs

- The `obsbot-tiny2` command with the `vision` extra. If the command is not installed, use this command of
  the plugin in place of `obsbot-tiny2`. It runs in the folder of the plugin, thus give the full path of
  each file and folder:

  ```sh
  uv run --directory "${CLAUDE_PLUGIN_ROOT}" --project "${CLAUDE_PLUGIN_ROOT}" --frozen --isolated --no-dev --no-build --no-config --no-python-downloads "${CLAUDE_PLUGIN_ROOT}/cli.py"
  ```

- ffmpeg 5.1 or later.

## Rules

- **Obey the setting "Let Claude take pictures".** The command does not know this setting. Call the MCP tool
  `get_status` first. If `limits.no_pictures` is true, stop: take no pictures, and tell the user which setting
  refuses them. If you cannot read the status, ask the user before you take pictures.
- **The pictures show the room of the user.** Tell the user where the files go. Do not put them in a
  git repository. Do not read the pictures yourself unless the user asks.
- **One program uses the video at a time.** If the burst fails with `a different program records the
  video` or `the camera sends no video`, a different program has the video. The MCP server keeps the
  video for 60 seconds after a picture. Wait one minute and try again.
- **Do not move the camera during the burst** unless the user asks for it.
- **Tell the user the time first.** The burst takes the count multiplied by the interval.

## Steps

1. Ask the user, if they did not tell you: the view (a preset, or the pose now), the time between two
   pictures, the total time, and the folder for the files.
2. Calculate the count: the total time divided by the interval. Tell the user the count, the total
   time and the length of the video. At 10 pictures each second, 300 pictures give a video of 30 seconds.
3. Aim the camera, if the user wants a different view. Use the MCP tool `recall_preset` or `aim` with
   `wait` true, or the command:

   ```sh
   obsbot-tiny2 preset go NAME
   obsbot-tiny2 move --pan 0 --tilt 0 --wait
   ```

4. Take the pictures. The folder must be new or empty. Run the command in the background if it takes
   more than a few minutes.

   ```sh
   obsbot-tiny2 burst FOLDER --count COUNT --interval SECONDS
   ```

   It prints `saved COUNT pictures in FOLDER (1280x720)`. For larger pictures, add
   `--width 1920 --height 1080`.
5. Make the video. `-framerate` is the number of pictures for each second of video.

   ```sh
   ffmpeg -framerate 10 -i FOLDER/picture-%04d.jpg -c:v libx264 -pix_fmt yuv420p FOLDER/time-lapse.mp4
   ```

   If ffmpeg does not have `libx264`, remove `-c:v libx264`.
6. Tell the user the path of the video, its length, and the number of pictures. The file `burst.json`
   in the folder has the time of each picture.

## If it fails

| Message | What to do |
|---|---|
| `no OBSBOT camera is connected` | Ask the user to connect the camera. |
| `a different program records the video of the camera` or `the camera sends no video` | Wait 60 seconds after the last picture of the MCP server, or close the other program. On macOS, the terminal also needs the Camera permission. |
| The burst stops because the camera is too slow for the interval | Use a longer interval. The folder keeps the pictures that it took. |
