---
title: "Safety"
weight: 60
description: "What to examine before a program or an assistant controls the camera."
---

## The gimbal moves

The gimbal is a physical object that moves. A command from a program, a server or an assistant can
move it at any time.

- Keep the area around the gimbal clear. Keep cables away from it.
- Do not hold the gimbal while it moves.
- The library refuses a pan or a tilt that is out of range. It does not know the objects in the room.

## Limit a server first

The best protection is in the server, because it does not depend on the client or the assistant. Start
`obsbot-tiny2 serve` or `obsbot-tiny2-mcp` with the options that your use permits:

| Your need | Option |
|---|---|
| The client only reads the state and takes pictures | `--read-only` |
| The room must not be in a picture | `--no-pictures` |
| The camera goes only to positions that you saved | `--presets-only` |
| The camera must not turn to a part of the room | `--pan-range=MIN,MAX` and `--tilt-range=MIN,MAX` |

The server refuses a request that is out of these limits. But the limits do not protect against
everything:

- The server does not move the camera at its start. If the camera already points out of the range, it stays
  there, and the server takes pictures there. Aim it into the range first.
- The two servers use the same preset files. A client of a server without limits can change the
  presets of a `--presets-only` server. Use a separate `--presets-file`.
- Other programs and the AI features of the camera can move the camera out of the range.

See [REST server](../servers/rest.md#limit-what-a-client-can-do) and
[MCP server](../servers/mcp.md#limit-what-a-client-can-do).

The range is for the direction of the camera, not for the edges of the picture. The picture also shows
objects at the sides of that direction.

## The camera can move by itself

An AI feature that is on can move the gimbal or the zoom without a command. To stop this, set the AI
features to off with `obsbot-tiny2 ai off`. See [AI features](../guides/ai-features.md).

## Pictures show a private room

- Point the camera only at places that you agree to show.
- Tell the persons in the view that the camera can turn and take pictures.
- A picture from the MCP server goes to the assistant. The assistant can send it to its model provider.
- The server keeps no picture. Your client can keep the conversation, with its pictures, on your computer.
- To prevent pictures, start the server with `--no-pictures`.
- Also use the approval function of your MCP client. Set it to ask before it calls `take_picture` or a tool
  that moves the camera.

## The REST server

- The server does not use TLS. Other computers on a network can read the token and the pictures.
- Protect the server with a token.
- Keep the server off public networks.

See [Network safety](../servers/rest.md#network-safety).
