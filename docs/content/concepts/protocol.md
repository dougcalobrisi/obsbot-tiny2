---
title: "Protocol"
weight: 30
description: "The wire format of the vendor extension unit, as this library implements it."
---

This page describes the messages that the library sends to the camera and receives from it. The code
is in `obsbot_tiny2.protocol`. The `Camera` class sends the messages.

The camera has two groups of USB Video Class (UVC) controls:

- **Standard controls** for zoom, focus, exposure and gain.
- A **vendor extension unit** (unit 2) for pan, tilt and the AI features.

In tests on a Tiny 2 Lite, the standard UVC pan and tilt control did not move the gimbal reliably.
This library uses the vendor extension unit for pan and tilt. The same unit reports the pose of the
gimbal.

## Selectors

| Selector | Use | UVC requests |
|---|---|---|
| 2 | Frames: commands, queries and answers | SET_CUR, GET_CUR |
| 6 | The status block (read) and short commands (write) | GET_CUR, SET_CUR |

A transfer has the length of the selector, which the transport gets with GET_LEN. Selector 2 and the
status block have 60 bytes. The transport adds zero bytes to a shorter message.

## Frame layout

A frame has 60 bytes. All integers are little-endian.

| Bytes | Field | Content |
|---|---|---|
| 0 | Start byte | `0xAA` |
| 1 | Kind | See [Kinds](#kinds) |
| 2-3 | Sequence number | The host selects it. The answer has the same number. |
| 4-5 | Header length | 12 |
| 6-7 | Header CRC | CRC of bytes 0 to 11 with bytes 6-7 as zero |
| 8 | Constant | `0x0A` |
| 9 | Receiver | 3 (gimbal) or 4 (tracking) |
| 10-11 | Command code | |
| 12-13 | Data length | 0 to 44. A query has no data section. |
| 14-15 | Data CRC | CRC of the data length, an empty CRC field and the data |
| 16-59 | Data | Then zero bytes |

## The two CRCs

The two CRCs use the algorithm that the CRC catalogue names CRC-16/USB. Its check value for
`123456789` is `0xB4C8`. For each calculation, the two bytes of the CRC field are zero.

This example calculates the header CRC of the [worked frame](#a-worked-frame):

```python
from obsbot_tiny2.protocol import crc_16_usb

assert crc_16_usb(b"123456789") == 0xB4C8

header = bytes.fromhex("aa 25 07 00 0c 00 00 00 0a 04 44 64")  # Bytes 6-7 are zero.
assert crc_16_usb(header) == 0x557B
```

## Kinds

| Kind | Name | Direction |
|---|---|---|
| `0x25` | Command | Host to camera. No answer. |
| `0x01` | Query | Host to camera. It contains the header only. |
| `0x29` | Value answer | Camera to host |
| `0x89` | Refused answer | Camera to host |
| `0x09` | Empty answer | Camera to host |

## Commands and queries

```mermaid
sequenceDiagram
  participant H as Host
  participant C as Camera
  H->>C: SET_CUR selector 2, command frame (kind 0x25)
  Note over H: wait 0.15 s before the next message
  H->>C: SET_CUR selector 2, query frame (kind 0x01)
  loop every 50 ms, a maximum of 20 reads
    H->>C: GET_CUR selector 2
    C-->>H: 60 bytes
  end
  Note over H: accept the answer with the same sequence and command
```

A command has no answer. The camera can lose commands that have no pause between them. Thus the
library waits 0.15 s after a command before the next message.

For a query, the library reads selector 2 every 50 ms, up to 20 times. If no answer arrives, it sends
the query again. It sends a query 3 times at most.
A read can fail, because the camera can return too few bytes. The
library then reads again.

The library accepts an answer only if all of these are true:

- Byte 0 is `0xAA`.
- The sequence number and the command are those of the query.
- The header length is from 12 to 16, and the header CRC is correct.
- The kind is one of the three answer kinds.
- For a value answer: the header length is 12, the data fits in the block, and the data CRC is correct.

For an empty answer, the data is empty. For a refused answer, the library raises `TransportError`. If
the header length is 16 and bytes 12-13 are `00 02`, bytes 14-15 hold a signed code. If
not, the code is 0.

## The move command

| Field | Value |
|---|---|
| Kind | `0x25` |
| Receiver | 4 |
| Command | `0x6444` |
| Data | 12 bytes: three 32-bit floats, roll, pitch and yaw, in degrees |

The value `-1000.0` keeps an axis. The library always sends `-1000.0` for roll. A positive pitch
points the camera down, so pitch is the negative of tilt. Yaw is equal to pan.

### A worked frame

This frame moves to pan 20 and tilt -10, with sequence number 7. The tests use these bytes.

```text
aa 25 07 00 0c 00 7b 55 0a 04 44 64 0c 00 87 9b
00 00 7a c4 00 00 20 41 00 00 a0 41
(32 zero bytes)
```

| Bytes | Hex | Meaning |
|---|---|---|
| 0 | `aa` | Start byte |
| 1 | `25` | Command |
| 2-3 | `07 00` | Sequence 7 |
| 4-5 | `0c 00` | Header length 12 |
| 6-7 | `7b 55` | Header CRC `0x557B` |
| 8 | `0a` | Constant |
| 9 | `04` | Receiver 4 |
| 10-11 | `44 64` | Command `0x6444` |
| 12-13 | `0c 00` | Data length 12 |
| 14-15 | `87 9b` | Data CRC `0x9B87` |
| 16-19 | `00 00 7a c4` | Roll -1000.0: keep |
| 20-23 | `00 00 20 41` | Pitch 10.0: tilt -10 |
| 24-27 | `00 00 a0 41` | Yaw 20.0: pan 20 |

## The pose query

| Field | Value |
|---|---|
| Kind | `0x01` |
| Receiver | 3 |
| Command | `0x0043` |

This is the query with sequence number `0x1234`:

```text
aa 01 34 12 0c 00 53 ef 0a 03 43 00
(48 zero bytes)
```

The data of the answer must have 12 bytes or more. The library uses these:

| Data bytes | Content |
|---|---|
| 8-9 | Pitch, signed 16-bit, in 0.01 degrees. Tilt is the negative. |
| 10-11 | Yaw, signed 16-bit, in 0.01 degrees. This is the pan. |

## AI status and switches

An AI feature that is on can move the camera or the zoom. The camera stores these settings.

### The status block

GET_CUR on selector 6 gives 60 bytes.

| Offset | Content |
|---|---|
| `0x18` | AI tracking mode |
| `0x1C` | AI tracking submode |
| `0x20` | The tracking mode that the camera starts with. 0 is off. |

The value of `AI tracking` is `mode << 8 | submode`. It is off only if the two bytes are 0.
The block can show a new value up to 1 s late.

### Queries

| Command | Receiver | Answer |
|---|---|---|
| `0x0104` | 4 | The gesture and zone switches, one byte each |
| `0x0A84` | 4 | Auto zoom: the first byte is 0 if it is off |

### Switches

Each switch is a command frame to receiver 4 with one data byte: 0 for off, 1 for on.

| Feature | Command | Byte in the `0x0104` answer |
|---|---|---|
| `gesture: target lock` | `0x30C4` | 3 |
| `gesture: zoom` | `0x3144` | 4 |
| `gesture: dynamic zoom` | `0x3344` | 5 |
| `gesture: direction change` | `0x33C4` | 6 |
| `zone tracking` | `0x08C4` | 10 |
| `auto zoom` | `0x0A44` | (query `0x0A84`) |

The library sends 1 only for the features that you give to `enable_ai`.

### Short commands

The library writes these on selector 6. The form is tag, length, value.

| Bytes | Function |
|---|---|
| `16 02 00 00` | Stop AI tracking |
| `19 01 00` | Stop tracking at power-on |

The values that start a tracking mode are not known, so the library does not send them.

### How `disable_ai` operates

1. Read the state of each feature.
2. Send the command that stops AI tracking. Send it also if the state is off. A mode that tracks a
   person can read as off while no person is in view.
3. Send the command for each other feature that is on.
4. Read the state again, every 0.2 s, until all features are off. After 3 s, raise `TransportError`.
