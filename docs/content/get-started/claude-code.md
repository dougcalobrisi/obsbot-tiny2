---
title: "Use it with Claude Code"
weight: 25
description: "Install the Claude Code plugin and let Claude set up the camera, in five minutes."
---

This page takes approximately five minutes. At the end, Claude can aim the camera, use presets and take
pictures. You do not install the Python package for this: the plugin gets it.

> [!WARNING]
> Claude can move a physical camera, and it can see a private room through it. A picture goes to
> Claude and to its model provider. Read [Safety](../concepts/safety.md) first.

## 1. Prepare the computer

1. Install [uv](https://docs.astral.sh/uv/) and [Claude Code](https://code.claude.com/docs/en/overview).
2. Make sure that Python 3.12 or later is installed. This command installs it: `uv python install 3.13`.
3. On macOS, install ffmpeg for pictures: `brew install ffmpeg`.
4. Connect the camera with a USB data cable. On Linux, give your user access to the camera: see
   [Installation](installation.md#linux-give-your-user-access-to-the-camera).

## 2. Install the plugin

Start Claude Code and type these two commands:

```text
/plugin marketplace add dougcalobrisi/obsbot-tiny2
/plugin install obsbot-tiny2@obsbot-tiny2
```

Claude Code shows the settings of the plugin. Keep the defaults for now. They give Claude full control
of the camera, and Claude Code asks you before each tool call.

## 3. Let Claude set up the camera

```text
/obsbot-tiny2:set-up-camera
```

Claude finds the camera and reads its status. It makes sure that no AI feature moves the camera. Then it
tries a small move and a picture, and it offers to save presets. If a step fails, Claude tells you which
one, and what to do.

On macOS, the first picture can fail with `the camera sends no video`. Then give the Camera permission to
your terminal in **System Settings > Privacy & Security > Camera**, and start the terminal again.

## 4. Use the camera

Ask with plain sentences, or use a skill:

```text
What can the camera see?
Turn the camera to the door and save this view as "door".
/obsbot-tiny2:scan-room from pan -60 to 60
/obsbot-tiny2:visit-presets
```

## 5. Set the limits

When the camera operates, decide what Claude can do without you. Run
`/plugin configure obsbot-tiny2@obsbot-tiny2` and change the settings, for example:

- **Access** `presets-only`: Claude moves the camera only to the presets that you saved.
- **Pan range** `-60,60`: the camera does not turn away from the area that you agree to show.
- **Let Claude take pictures** off: Claude can move the camera, but it gets no pictures.

Then type `/mcp` and connect the server again. The server enforces these settings. Claude cannot change
them.

## Next

- [Things to ask](../assistants/examples.md): examples of requests, from a look around the room to a task
  that runs without you.
- [Claude Code plugin](../assistants/claude-plugin.md): all the settings, the skills and the tool approvals.
- [Tutorial: an AI assistant that uses the camera](../tutorials/mcp-assistant.md): the same server, one step
  at a time, without the plugin.
- [MCP clients](../assistants/mcp-clients.md): other assistants and agent libraries.
