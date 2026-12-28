# Changelog

This file records all notable changes to this project. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `obsbot-tiny2 ai on`, `Camera.enable_ai`, `POST /v1/ai/on` and the MCP tool `enable_ai` set an AI feature to
  on: auto zoom, zone tracking and the four gestures. They cannot set AI tracking or tracking at power-on to on.
- A server with `--read-only`, `--presets-only`, or a smaller pan or tilt range refuses this action.

### Fixed

- The skill `time-lapse` obeys the setting "Let Claude take pictures".
- The skill `scan-room` puts the camera back also if the scan stops early.

## [0.1.1] - 2026-12-24

This release changes the Claude Code plugin. The library and the MCP server have no changes.

### Changed

- The Claude Code plugin is now in the folder `plugin/`, with an icon and its own README.
- The plugin starts the server with `uv run` and a lock file, not with `uvx`. The plugin and the server thus
  have the same version. The plugin now needs an installed Python 3.12 or later: `uv python install 3.13`
  installs one.
- To get a new version of the server in the plugin, update the plugin:
  `claude plugin update obsbot-tiny2@obsbot-tiny2`.

## [0.1.0] - 2026-12-23

This is the first release. It supports the OBSBOT Tiny 2 Lite and Tiny 2 on Linux and macOS.

All tests with a camera used a Tiny 2 Lite, on macOS and on Linux. They covered camera control, presets,
pictures, recording, bursts, the REST server and the MCP server.

These functions are a
[technical preview](https://doug.sh/docs/obsbot-tiny2/concepts/supported-cameras/#technical-preview):
calibration and the functions that use it, two cameras at the same time, and the Tiny 2. See the
[table of tested functions](https://doug.sh/docs/obsbot-tiny2/concepts/supported-cameras/).

### Added

Camera control:

- The `Camera` class: pan and tilt moves, pose readings, zoom, focus and exposure readings. The core package
  has no dependencies.
- Camera discovery, with one transport for Linux and one for macOS. Neither needs `sudo` or a driver.
- `CameraInfo.port` identifies the USB port of a camera. `--device`, `Camera.open` and `select_camera` accept it.
- AI features: read the state of each feature and set all of them to off.
- Named presets (pan, tilt and zoom), stored in a JSON file, with the `PtzController` class. A subclass
  can refuse a move.
- With two or more cameras, each camera has its own preset file, which starts as a copy of `presets.json`.
- `FakeCamera`, to test code without a camera.
- Type information in the two packages.

Pictures and video, with the `vision` extra for pictures:

- Pictures from the camera: the module `obsbot_tiny2.capture`.
- The first pictures after the video starts are discarded, because they can be bad.
- Bursts of different pictures with their times: `Capture.burst` and `save_burst`.
- Video files: the module `obsbot_tiny2.recording`, with an optional file of the pose and the zoom.

Calibration:

- A ChArUco board to print, on paper or with a 3D printer. The documentation has the files of the default
  board.
- Calibration of the lens with a ChArUco board.
- Calibration of the lens offset, which is the position and the rotation of the lens on the gimbal.
- Calibration of the position of the camera from floor marks.
- A map from pixels to floor points for one fixed pose (a homography).
- A check of the lens calibration against the angles of the gimbal.
- A camera model that changes a point in a picture into a point on the floor, and back.
- Room points that are not on the floor: a horizontal plane at any height, a wall, a line of sight, and the
  pixel of a room point. The camera model also calculates the pose that centres a pixel or a point.
- `obsbot_tiny2.calibration.pointing`: a picture together with its pose and zoom, and the `Pointer` class.

Commands:

- `obsbot-tiny2` with `list`, `status`, `pose`, `move`, `zoom`, `focus`, `ai` and `preset`.
- `obsbot-tiny2 capture`, `burst` and `record`.
- `obsbot-tiny2 calibrate` with `board`, `lens`, `offset`, `floor`, `homography` and `check-gimbal`.
- `obsbot-tiny2 serve`, which ends 8 s or less after a stop signal.

Servers:

- A REST server, `obsbot-tiny2 serve`, with a token, checks of the `Host` and `Origin` headers, and an
  OpenAPI description.
- An MCP server, in the separate package `obsbot-tiny2-mcp`.
- MCP tools for the status, the moves, zoom, focus, AI features, presets and pictures.
- A list of the cameras and a selection: the tools `list_cameras` and `select_camera`, and the endpoints
  `GET /v1/cameras` and `PUT /v1/camera`.
- `wait` lets an aim, a preset recall, `aim_at_pixel` or `aim_at_point` return after the camera is still.
- A picture comes with its pose and zoom. `still` waits until the camera is still first.
- A picture can be up to 3840 pixels wide. The default is 1280.
- Options that limit the clients: `--read-only`, `--no-pictures`, `--presets-only`, `--pan-range` and
  `--tilt-range`.
- The point actions `locate_pixel`, `aim_at_pixel` and `aim_at_point`. They are a technical preview.
- The MCP resources `obsbot://status`, `obsbot://presets` and `obsbot://cameras`, with subscriptions.
- The MCP prompts `look_around`, `set_up_presets` and `check_camera`. They tell the assistant to ask before
  it takes a picture. The option `--no-picture-question` of the MCP server removes this instruction.
- The MCP server reads its limits also from environment variables (`OBSBOT_TINY2_MCP_ACCESS` and others), for
  clients that cannot give options. A variable that the server does not know stops the server.
- The state folder for presets and calibration files, `~/.local/state/obsbot-tiny2`. The variable
  `OBSBOT_TINY2_STATE` changes it.
- A plugin for Claude Code: the MCP server with a settings page, and the skills `set-up-camera`, `scan-room`,
  `visit-presets` and `time-lapse`.

### Known problems

These results are from tests with a Tiny 2 Lite:

- The library accepts a pan from -150 to 150 degrees, but the gimbal stopped at approximately 148 degrees.
  A move to 150 or -150 with a wait can report that the camera did not go to the target. Use a pan from
  -148 to 148.
- Two programs that send requests to one camera at the same time can make one request fail. Use one
  controlling program.

[Unreleased]: https://github.com/dougcalobrisi/obsbot-tiny2/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/dougcalobrisi/obsbot-tiny2/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/dougcalobrisi/obsbot-tiny2/releases/tag/v0.1.0
