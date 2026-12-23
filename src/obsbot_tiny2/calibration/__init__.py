"""Calibration of the lens and of the position of the camera.

- `state`: the folder that contains the calibration files.
- `homography`: a map from pixels to floor points for one fixed pose. It uses the standard library only.
- `board_print`: the files of a ChArUco board to print.
- `lens`: the lens calibration with a ChArUco board.
- `model`: the full map from a pixel, a pose and a zoom level to a floor point.
- `pointing`: a picture with its pose, the room point at a pixel, and the aim at a pixel or a point.
- `floor`: the height, the roll and the pitch of the camera, from distances between floor marks.
- `offset`: the position of the lens on the gimbal, with a ChArUco board that does not move.

`board_print`, `lens`, `model`, `pointing`, `floor` and `offset` need the `vision` extra. An import of one of
these modules raises `MissingDependencyError` if the extra is not installed.
"""

from obsbot_tiny2.calibration.state import CalibrationError

__all__ = ["CalibrationError"]
