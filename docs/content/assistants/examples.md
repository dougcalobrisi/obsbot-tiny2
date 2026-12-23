---
title: "Things to ask"
weight: 20
description: "Examples of requests for an AI assistant with the camera: look, find, read, compare, save presets, and tasks that run without you."
---

These are examples of what you can ask an assistant that has the [MCP server](../servers/mcp.md). The
requests in plain sentences operate with all assistants. The commands that start with `/` are for Claude
Code with the [plugin](claude-plugin.md). Change the words to fit your room.

> [!NOTE]
> Claude Code asks for your approval of each tool call. The skills and the prompts also ask one time
> before the pictures of a task. To give the permission in the request, add a sentence such as "You have
> my permission to move the camera and to take pictures for this task."
>
> The server keeps no picture. Your client can keep the conversation, with its pictures, on your computer.

## Look

```text
What can the camera see?
```

```text
Look around from pan -60 to 60 and describe the room from left to right.
```

```text
/obsbot-tiny2:scan-room from pan -90 to 90
```

The assistant turns the camera in steps, takes a still picture at each step, and puts the camera back.
Each thing in its answer has the pan angle at which the camera saw it.

## Find a thing

```text
Is there a plant in the room? If you find it, centre the camera on it and save the view as
the preset "plant". Then put the camera back.
```

```text
Find the door. Tell me its pan and tilt, and if it is open or closed.
```

The assistant looks around, makes small moves until the thing is in the centre of the picture, and
saves a preset. The next time, "look at the plant" is one move.

## Read something far away

```text
Look at the screen on the wall, zoom in until the text is easy to read, and tell me what it shows.
Then set the zoom to 0.
```

```text
Go to the preset "printer", zoom in on its display, and read the time that remains.
```

The zoom is digital, from 0 to 100. With `still`, a picture waits until the zoom is complete.

## Use presets

```text
Save this view as "desk".
```

```text
Look at the door.
```

```text
/obsbot-tiny2:visit-presets
```

```text
Go to each preset and tell me which place has a light that is on.
```

A preset keeps the pan, the tilt and the zoom. The command line and the REST server use the same
presets, so a preset from the assistant also operates in your scripts.

## Compare places and times

```text
Take a picture at the preset "desk" and one at the preset "door". Which place has more clutter?
```

```text
Look at the preset "window" now, and again when I tell you. Then tell me what changed.
```

The assistant can compare only pictures from the same conversation. It does not keep a picture from
an earlier day.

## Count and check

```text
How many paintings hang on the walls between pan -60 and 60? Give the pan of each.
```

```text
Go to the preset "plant". Does the plant look dry?
```

```text
Is someone at the desk? Answer yes or no. Do not describe the person.
```

An answer about a picture can be wrong. Ask the assistant what it is not sure about.

## Without a move or a picture

```text
Do not move the camera and do not take a picture. Where does the camera point now, which presets
exist, and can an AI feature of the camera move it?
```

```text
/mcp__plugin_obsbot-tiny2_obsbot-tiny2__check_camera
```

These requests use only the tools that read. They are a safe first test of a new installation.

## Files on your computer

The pictures of the MCP server go to the assistant, not to a file. For files, the assistant uses the
`obsbot-tiny2` command in a shell:

```text
/obsbot-tiny2:time-lapse one picture each 10 seconds for 30 minutes, in ~/lapse
```

```text
Use the obsbot-tiny2 command to record 20 seconds of video at the preset "door", with the pose file,
to ~/door.mp4.
```

```text
Take one picture at each preset with obsbot-tiny2 capture, and save them as ~/rounds/NAME.jpg.
```

See [Video and bursts](../guides/recording.md).

## Tasks that run without you

Claude Code can run one request from a script, with no window. Give it the tools that it can use
without a question. This example examines one place and prints one line:

```sh
claude -p "Go to the preset 'door' and take a still picture. Is the door open or closed? Answer with \
one word. Then go back to the preset 'home'." \
  --allowedTools "mcp__plugin_obsbot-tiny2_obsbot-tiny2__recall_preset" \
                 "mcp__plugin_obsbot-tiny2_obsbot-tiny2__take_picture"
```

A program such as cron can run this command each hour. For a task that runs without you:

- Set the limits of the server first. In the plugin, set **Access** to `presets-only`, and set the pan
  range and the tilt range. Then the assistant can go only to the places that you selected.
- Give the permission for pictures in the request. If the task uses a skill or a prompt of the server,
  also set **Ask before a picture** to off. If not, the assistant waits for an answer that does not come.
- Permit only the tools that the task needs, as in the example.
- Tell the people in the room that the camera takes pictures without you. Each run sends a picture to
  the model provider.

To write your own agent in Python, see [Agent libraries](mcp-clients.md#agent-libraries).

## Change what the assistant can do

```text
/plugin configure obsbot-tiny2@obsbot-tiny2
```

| You want | Setting |
|---|---|
| The assistant only looks at saved places | **Access**: `presets-only` |
| The assistant moves the camera, but gets no pictures | **Let Claude take pictures**: off |
| The camera stays on one side of the room | **Pan range**, for example `-60,60` |
| The assistant only reads the status | **Access**: `read-only`, and pictures off |
| The skills and the prompts of the server do not ask before a picture | **Ask before a picture**: off |

If the server refuses a request, the assistant tells you why. The error text of the server names an
option: [Settings](claude-plugin.md#settings) shows the setting for each option.

```text
Turn the camera to pan 90.
```

```text
The server permits only a pan from -60 to 60. I can turn to 60, or you can change the pan range.
```

## Write a clear request

- **Say where to look.** A preset name or a pan range is faster than "look everywhere".
- **Say what to do at the end.** For example "then put the camera back" or "then set the zoom to 0".
- **Say what you want back.** For example "answer yes or no" or "give the pan of each".
- **Give the permission in the request** if you do not want a question in the middle of the task.
- **Ask what is not sure.** "Tell me what you are not sure about" shows the weak parts of the answer.
