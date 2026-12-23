import pytest

from obsbot_tiny2 import Pose, TransportError
from obsbot_tiny2.cli import main
from obsbot_tiny2.testing import FakeCamera


def test_fake_camera_keeps_its_state():
    with FakeCamera(ai_on=("auto zoom",)) as camera:
        camera.move_to(pan=20.0)
        camera.move_to(tilt=-5.0)
        camera.set_zoom(40)
        camera.set_focus(3)
        assert camera.read_pose() == Pose(20.0, -5.0)
        assert camera.get_zoom() == 40
        assert camera.get_focus().auto is False
        assert camera.disable_ai() == ["auto zoom"]
        assert not any(camera.read_ai().values())
    assert camera.closed


def test_fake_camera_refuses_values_out_of_range():
    camera = FakeCamera()
    with pytest.raises(ValueError):
        camera.move_to(pan=200.0)
    with pytest.raises(ValueError):
        camera.set_zoom(101)


def test_fake_camera_can_fail():
    camera = FakeCamera()
    camera.failure = TransportError("no answer")
    with pytest.raises(TransportError):
        camera.read_pose()


def test_command_without_arguments_prints_help(capsys):
    assert main([]) == 2
    assert "obsbot-tiny2" in capsys.readouterr().out


def test_fake_camera_refuses_the_types_that_camera_refuses():
    camera = FakeCamera()
    for call in (lambda: camera.move_to(pan=True), lambda: camera.move_to(tilt="5"),
                 lambda: camera.set_zoom(1.5), lambda: camera.set_zoom(True), lambda: camera.set_focus(2.5)):
        with pytest.raises(ValueError):
            call()
    assert camera.calls == []


def test_fake_camera_refuses_the_wait_values_that_camera_refuses():
    camera = FakeCamera()
    for arguments in ({"timeout_seconds": float("nan")}, {"tolerance_degrees": -0.1},
                      {"tolerance_degrees": float("nan")}):
        with pytest.raises(ValueError):
            camera.wait_until_still(**arguments)
    assert camera.wait_until_still(timeout_seconds=0.0, tolerance_degrees=0.0) == Pose(0.0, 0.0)
