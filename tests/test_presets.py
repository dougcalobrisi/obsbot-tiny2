"""Tests of the preset store and the PTZ controller, with a camera in memory."""

import fcntl
import json
import logging
import os
import threading
from pathlib import Path

import pytest

from obsbot_tiny2 import ObsbotError, Pose, TransportError
from obsbot_tiny2.presets import (
    MAX_PRESETS,
    MINIMUM_SECONDS_BETWEEN_MOVES,
    PresetStore,
    PtzController,
    PtzInvalidArgumentError,
    PtzPose,
    PtzPreset,
    PtzPresetNotFoundError,
    PtzUnavailableError,
    default_preset_path,
)
from obsbot_tiny2.testing import FakeCamera


class SlowFailingCamera(FakeCamera):
    """With `lag`, a move does not change the pose. The `fail_*` flags make calls fail."""

    def __init__(self) -> None:
        super().__init__()
        self.lag = self.fail_moves = self.fail_reads = False

    def move_to(self, pan=None, tilt=None):
        if self.fail_moves:
            raise TransportError("input/output error")
        old = self.pan, self.tilt
        super().move_to(pan, tilt)
        if self.lag:
            self.pan, self.tilt = old

    def read_pose(self):
        if self.fail_reads:
            raise TransportError("no answer")
        return super().read_pose()

    @property
    def moves(self):
        return [call[1:] for call in self.calls if call[0] == "move_to"]

    @property
    def zoom_settings(self):
        return [call[1] for call in self.calls if call[0] == "set_zoom"]


class FakeClocks:
    def __init__(self) -> None:
        self.wall_seconds = 1_800_000_000.0
        self.monotonic_seconds = 100.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.monotonic_seconds += seconds


def make_controller(camera=None, store=None, start_preset_name=None):
    camera = camera or SlowFailingCamera()
    clocks = FakeClocks()
    controller = PtzController(camera, store or PresetStore(None), start_preset_name=start_preset_name,
                               wall_clock=lambda: clocks.wall_seconds,
                               monotonic_clock=lambda: clocks.monotonic_seconds, sleep=clocks.sleep)
    return controller, camera, clocks


def test_aim_moves_pan_and_tilt_together_and_sets_the_zoom():
    controller, camera, _ = make_controller()
    snapshot = controller.aim(20.0, -10.0, 50)
    assert camera.moves == [(20.0, -10.0)] and camera.zoom_settings == [50]
    assert snapshot.pose == PtzPose(20.0, -10.0, 50) == snapshot.target
    assert not snapshot.moving and snapshot.pose_note == ""


def test_only_the_given_values_change():
    controller, camera, _ = make_controller()
    controller.aim(20.0, -10.0, 50)
    controller.aim(tilt=5.0)
    assert camera.moves[-1] == (20.0, 5.0)
    assert camera.zoom_settings == [50]
    controller.aim(zoom=70)
    assert len(camera.moves) == 2 and camera.zoom_settings == [50, 70]
    assert controller.snapshot().target == PtzPose(20.0, 5.0, 70)


def test_the_first_move_keeps_the_axis_where_the_camera_points():
    store = PresetStore(None)
    store.set_last_target(PtzPose(-60.0, 0.0, 0))
    camera = SlowFailingCamera()
    camera.pan, camera.zoom = 45.0, 30
    controller, _, _ = make_controller(camera, store)
    controller.aim(tilt=5.0)
    assert camera.moves == [(45.0, 5.0)]
    assert controller.snapshot().target == PtzPose(45.0, 5.0, 30)


def test_a_relative_move_starts_from_the_reported_pose():
    controller, camera, clocks = make_controller()
    controller.aim(10.0, 0.0, 20)
    clocks.monotonic_seconds += 5
    camera.pan = 12.3
    snapshot = controller.aim(5.0, -2.0, 10, relative=True)
    assert camera.moves[-1] == (17.3, -2.0)
    assert snapshot.target == PtzPose(17.3, -2.0, 30)


def test_relative_steps_stay_whole_when_the_gimbal_stops_a_little_short():
    controller, camera, clocks = make_controller()
    controller.aim(20.0, 0.0)
    clocks.monotonic_seconds += 5
    camera.pan, camera.tilt = 19.66, 0.05
    snapshot = controller.aim(-10.0, relative=True)
    assert camera.moves[-1] == (10.0, 0.0) and snapshot.target.pan == 10.0


def test_the_zoom_comes_from_the_camera():
    controller, camera, _ = make_controller()
    camera.set_zoom(40)
    assert controller.save_preset("desk").presets[0].pose.zoom == 40
    assert controller.aim(zoom=5, relative=True).pose.zoom == 45


@pytest.mark.parametrize("values", [
    {"pan": 151.0}, {"tilt": -71.0}, {"zoom": 101}, {"zoom": -1},
    {"pan": float("nan")}, {"zoom": float("inf")}, {},
])
def test_a_value_out_of_range_is_refused_and_nothing_moves(values):
    controller, camera, _ = make_controller()
    with pytest.raises(PtzInvalidArgumentError):
        controller.aim(**values)
    assert camera.calls == []


def test_a_relative_move_beyond_the_range_is_refused():
    controller, camera, _ = make_controller()
    controller.aim(140.0, 0.0)
    with pytest.raises(PtzInvalidArgumentError, match="pan 160"):
        controller.aim(20.0, relative=True)
    assert camera.moves == [(140.0, 0.0)]


def test_the_snapshot_shows_moving_until_the_camera_arrives():
    controller, camera, _ = make_controller()
    camera.lag = True
    snapshot = controller.aim(30.0, 0.0)
    assert snapshot.moving and snapshot.pose.pan == 0.0 and snapshot.target.pan == 30.0
    camera.pan = 29.6
    assert not controller.snapshot().moving


def test_the_snapshot_shows_the_target_when_the_camera_does_not_report_the_pose():
    controller, camera, _ = make_controller()
    controller.aim(15.0, 5.0)
    camera.fail_reads = True
    snapshot = controller.snapshot()
    assert (snapshot.pose.pan, snapshot.pose.tilt) == (15.0, 5.0)
    assert "did not report pan and tilt" in snapshot.pose_note and not snapshot.moving


def test_a_failed_move_keeps_the_old_target():
    store = PresetStore(None)
    controller, camera, _ = make_controller(store=store)
    controller.aim(10.0, 0.0)
    camera.fail_moves = True
    with pytest.raises(PtzUnavailableError, match="did not do the move"):
        controller.aim(50.0, 0.0)
    assert controller.snapshot().target.pan == 10.0
    assert store.last_target.pan == 10.0


def test_there_is_a_minimum_time_between_moves():
    controller, _, clocks = make_controller()
    controller.aim(1.0, 0.0)
    controller.aim(2.0, 0.0)
    assert clocks.sleeps == [pytest.approx(MINIMUM_SECONDS_BETWEEN_MOVES)]
    clocks.monotonic_seconds += 5
    controller.aim(3.0, 0.0)
    assert len(clocks.sleeps) == 1


def test_a_preset_is_saved_from_the_reported_pose_then_recalled_and_deleted():
    controller, camera, clocks = make_controller()
    controller.aim(20.0, -10.0, 40)
    camera.pan = 20.04
    snapshot = controller.save_preset("Front door")
    assert snapshot.presets == [PtzPreset("Front door", PtzPose(20.0, -10.0, 40), clocks.wall_seconds)]
    controller.aim(-45.0, 0.0, 0)
    controller.recall_preset("Front door")
    assert camera.moves[-1] == (20.0, -10.0) and camera.zoom_settings[-1] == 40
    assert controller.delete_preset("Front door").presets == []
    with pytest.raises(PtzPresetNotFoundError, match="no preset 'Front door'"):
        controller.recall_preset("Front door")
    with pytest.raises(PtzPresetNotFoundError):
        controller.delete_preset("Front door")


def test_preset_names_and_the_preset_limit():
    controller, _, _ = make_controller()
    for good_name in ("a", "Desk close-up", "view_2.b", "x" * 40):
        controller.save_preset(good_name)
    for bad_name in ("", " leading space", "x" * 41, "semi;colon", "slash/name", "-dash-first", "newline\n"):
        with pytest.raises(PtzInvalidArgumentError):
            controller.save_preset(bad_name)
    for preset_number in range(MAX_PRESETS - 4):
        controller.save_preset(f"p{preset_number}")
    with pytest.raises(PtzInvalidArgumentError, match="already 50"):
        controller.save_preset("one too many")
    controller.save_preset("a")  # The controller can replace a preset at the limit.


def test_a_preset_is_not_saved_when_the_pose_cannot_be_read():
    controller, camera, _ = make_controller()
    camera.fail_reads = True
    with pytest.raises(PtzUnavailableError, match="not saved"):
        controller.save_preset("blind")


def test_the_start_pose_is_the_start_preset_or_the_last_target_or_nothing(tmp_path, caplog):
    path = tmp_path / "presets.json"
    first, _, _ = make_controller(store=PresetStore(path))
    first.aim(30.0, -5.0, 10)
    first.save_preset("Home")
    first.aim(-60.0, 0.0, 0)

    restarted, camera, _ = make_controller(store=PresetStore(path))
    restarted.aim_at_start_pose()
    assert camera.moves == [(-60.0, 0.0)] and camera.zoom_settings == [0]

    with_preset, camera, _ = make_controller(store=PresetStore(path), start_preset_name="Home")
    with_preset.aim_at_start_pose()
    assert camera.moves == [(30.0, -5.0)] and camera.zoom_settings == [10]

    with caplog.at_level(logging.WARNING):
        missing, camera, _ = make_controller(store=PresetStore(path), start_preset_name="Gone")
    assert "does not exist" in caplog.text
    missing.aim_at_start_pose()
    assert camera.moves == [(30.0, -5.0)]  # The last target is now the pose of "Home".

    fresh, camera, _ = make_controller(store=PresetStore(tmp_path / "none.json"))
    fresh.aim_at_start_pose()
    assert camera.moves == []


def test_a_failed_move_to_the_start_pose_goes_to_the_log(caplog):
    store = PresetStore(None)
    store.set_last_target(PtzPose(10.0, 0.0, 0))
    controller, camera, _ = make_controller(store=store)
    camera.fail_moves = True
    with caplog.at_level(logging.WARNING):
        controller.aim_at_start_pose()
    assert "cannot move to the start pose" in caplog.text


def test_the_preset_file_keeps_its_content(tmp_path):
    path = tmp_path / "state" / "presets.json"
    store = PresetStore(path)
    store.save_preset(PtzPreset("b", PtzPose(1.0, 2.0, 3), 10.0))
    store.save_preset(PtzPreset("A", PtzPose(4.0, 5.0, 6), 20.0))
    store.set_last_target(PtzPose(7.0, 8.0, 9))
    document = json.loads(path.read_text())
    assert document["format"] == 1 and [entry["name"] for entry in document["presets"]] == ["A", "b"]
    assert sorted(path.parent.iterdir()) == [path, path.with_name("presets.json.lock")]  # No temporary file.
    reloaded = PresetStore(path)
    assert [preset.name for preset in reloaded.presets] == ["A", "b"]
    assert reloaded.find("b").pose == PtzPose(1.0, 2.0, 3)
    assert reloaded.last_target == PtzPose(7.0, 8.0, 9)


def test_two_stores_on_one_file_do_not_lose_presets(tmp_path):
    path = tmp_path / "presets.json"
    first, second = PresetStore(path), PresetStore(path)
    first.save_preset(PtzPreset("a", PtzPose(0.0, 0.0, 0), 1.0))
    second.set_last_target(PtzPose(1.0, 0.0, 0))
    assert [preset.name for preset in first.presets] == ["a"]


@pytest.mark.parametrize("contents", [
    "{not json", "[]", "\udcff", '{"format": 99}', '{"format": 1, "presets": [{"name": "x"}]}',
])
def test_an_unreadable_preset_file_is_moved_and_the_store_starts_empty(tmp_path, contents, caplog):
    path = tmp_path / "presets.json"
    path.write_bytes(contents.encode("utf-8", "surrogateescape"))
    with caplog.at_level(logging.WARNING):
        store = PresetStore(path)
    assert store.presets == [] and store.last_target is None
    assert not path.exists()
    assert (tmp_path / "presets.json.unusable").read_bytes() == contents.encode("utf-8", "surrogateescape")
    assert "is not valid" in caplog.text


def fail(*_args, **_kwargs):
    raise PermissionError("permission denied")


def test_a_failed_write_changes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "presets.json"
    store = PresetStore(path)
    store.save_preset(PtzPreset("a", PtzPose(0.0, 0.0, 0), 1.0))
    before = path.read_text()
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail)
        with pytest.raises(PtzUnavailableError, match="cannot write"):
            store.save_preset(PtzPreset("x", PtzPose(0.0, 0.0, 0), 1.0))
    assert path.read_text() == before
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["presets.json", "presets.json.lock"]


def test_a_read_error_keeps_the_file_and_raises(tmp_path, monkeypatch):
    path = tmp_path / "presets.json"
    store = PresetStore(path)
    store.save_preset(PtzPreset("a", PtzPose(0.0, 0.0, 0), 1.0))
    before = path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", fail)
        for operation in (lambda: store.presets, lambda: store.find("a"), lambda: store.delete_preset("a"),
                          lambda: store.save_preset(PtzPreset("b", PtzPose(0.0, 0.0, 0), 1.0))):
            with pytest.raises(PtzUnavailableError, match="cannot read"):
                operation()
    assert path.read_bytes() == before
    assert not (tmp_path / "presets.json.unusable").exists()


def test_a_change_waits_for_the_lock_of_another_program(tmp_path):
    path = tmp_path / "presets.json"
    store = PresetStore(path)
    descriptor = os.open(tmp_path / "presets.json.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(descriptor, fcntl.LOCK_EX)
    writer = threading.Thread(target=store.set_last_target, args=(PtzPose(1.0, 0.0, 0),), daemon=True)
    try:
        writer.start()
        writer.join(0.2)
        assert writer.is_alive() and not path.exists()
    finally:
        os.close(descriptor)
    writer.join(5.0)
    assert store.last_target == PtzPose(1.0, 0.0, 0)


def test_a_missing_preset_is_an_error_of_this_package():
    with pytest.raises(ObsbotError, match="no preset 'x'"):
        PresetStore(None).delete_preset("x")


def test_a_tilt_that_rounds_to_zero_is_not_stored_as_minus_zero(tmp_path):
    path = tmp_path / "presets.json"
    controller, camera, _ = make_controller(store=PresetStore(path))
    camera.tilt = -0.01
    controller.save_preset("Level")
    controller.aim(tilt=-0.04)
    assert "-0.0" not in path.read_text()


def test_the_default_preset_path(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OBSBOT_TINY2_STATE", raising=False)
    assert default_preset_path() == tmp_path / ".local/state/obsbot-tiny2/presets.json"
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path / "env"))
    assert default_preset_path() == tmp_path / "env" / "presets.json"
    assert default_preset_path(tmp_path / "given") == tmp_path / "given" / "presets.json"


def test_the_controller_continues_when_the_preset_file_cannot_be_read(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(Path, "read_text", fail)
    with caplog.at_level(logging.WARNING):
        controller, camera, _ = make_controller(store=PresetStore(tmp_path / "presets.json"), start_preset_name="Home")
        controller.aim_at_start_pose()
        snapshot = controller.aim(10.0, 0.0)
    assert camera.moves == [(10.0, 0.0)] and snapshot.presets == []
    assert "cannot read the preset file" in caplog.text
    for operation in (controller.save_preset, controller.recall_preset, controller.delete_preset):
        with pytest.raises(PtzUnavailableError, match="cannot read"):
            operation("Home")


class MovingCamera(SlowFailingCamera):
    """The gimbal is on its way: `wait_until_still` returns the end of the move."""

    end = Pose(20.0, 0.0)
    during_wait = None

    def wait_until_still(self, timeout_seconds=5.0, tolerance_degrees=0.2):
        if self.during_wait:
            self.during_wait()
        if self.end is None:
            raise TimeoutError("the gimbal continues to move")
        self.pan, self.tilt = self.end.pan_degrees, self.end.tilt_degrees
        return self.end


def moving_controller():
    store = PresetStore(None)
    store.set_last_target(PtzPose(20.0, 0.0, 0))
    camera = MovingCamera()
    camera.pan = 3.0
    controller, _, _ = make_controller(camera, store)
    return controller, camera, store


def test_a_move_in_progress_is_not_replaced():
    controller, camera, store = moving_controller()
    controller.aim(tilt=5.0)
    assert camera.moves == [(20.0, 5.0)]
    assert store.last_target == PtzPose(20.0, 5.0, 0)


def test_a_gimbal_that_does_not_stop_gives_an_error():
    controller, camera, store = moving_controller()
    camera.end = None
    with pytest.raises(PtzUnavailableError, match="continues to move"):
        controller.aim(tilt=5.0)
    assert camera.moves == [] and store.last_target == PtzPose(20.0, 0.0, 0)


def test_a_snapshot_can_run_during_the_wait():
    controller, camera, _ = moving_controller()
    finished = []

    def take_snapshot():
        thread = threading.Thread(target=lambda: finished.append(controller.snapshot()), daemon=True)
        thread.start()
        thread.join(5.0)

    camera.during_wait = take_snapshot
    controller.aim(tilt=5.0)
    assert len(finished) == 1


def test_a_move_of_another_thread_during_the_wait_is_kept():
    controller, camera, _ = moving_controller()
    camera.during_wait = lambda: controller.aim(-40.0, 0.0)
    controller.aim(tilt=5.0)
    assert camera.moves == [(-40.0, 0.0), (-40.0, 5.0)]


def test_an_axis_that_is_not_given_stays_where_another_program_moved_it():
    controller, camera, clocks = make_controller()
    controller.aim(10.0, 0.0)
    clocks.monotonic_seconds += 5
    camera.pan = 60.0
    controller.aim(tilt=5.0)
    assert camera.moves[-1] == (60.0, 5.0)


@pytest.mark.parametrize("values", [{"tilt": 5.0}, {"pan": 5.0}, {"pan": 5.0, "tilt": 0.0, "relative": True}])
def test_nothing_moves_when_a_necessary_pose_cannot_be_read(values):
    controller, camera, _ = make_controller()
    camera.pan, camera.fail_reads = 45.0, True
    with pytest.raises(PtzUnavailableError, match="does not move"):
        controller.aim(**values)
    assert camera.calls == []


def test_a_relative_zoom_needs_the_zoom_of_the_camera(monkeypatch):
    controller, camera, _ = make_controller()
    monkeypatch.setattr(camera, "get_zoom", fail)
    with pytest.raises(PtzUnavailableError, match="cannot read the zoom"):
        controller.aim(zoom=5, relative=True)
    assert camera.calls == []


def test_a_new_controller_without_a_stored_target_is_not_moving():
    camera = SlowFailingCamera()
    camera.pan = 45.0
    controller, _, _ = make_controller(camera)
    snapshot = controller.snapshot()
    assert not snapshot.moving and snapshot.target == snapshot.pose == PtzPose(45.0, 0.0, 0)


def test_a_move_during_a_zoom_move_keeps_the_zoom_target(monkeypatch):
    """On macOS, the camera reports a level between the old zoom and the new one for 1 to 2 s."""
    store = PresetStore(None)
    controller, camera, clocks = make_controller(store=store)
    controller.aim(zoom=20)
    clocks.monotonic_seconds += 10.0
    controller.aim(zoom=0)
    monkeypatch.setattr(camera, "get_zoom", lambda: 16)
    assert controller.aim(pan=5.0).target == PtzPose(5.0, 0.0, 0)
    assert store.last_target == PtzPose(5.0, 0.0, 0)
    assert controller.aim(zoom=5, relative=True).target.zoom == 5


def test_a_zoom_failure_during_a_zoom_move_keeps_the_zoom_target(monkeypatch):
    store = PresetStore(None)
    controller, camera, clocks = make_controller(store=store)
    controller.aim(zoom=20)
    clocks.monotonic_seconds += 10.0
    controller.aim(zoom=0)
    monkeypatch.setattr(camera, "get_zoom", lambda: 16)

    def fail(level):
        raise OSError("no answer")

    monkeypatch.setattr(camera, "set_zoom", fail)
    with pytest.raises(PtzUnavailableError):
        controller.aim(pan=20.0, zoom=50)
    assert store.last_target == PtzPose(20.0, 0.0, 0)


def test_a_move_after_a_zoom_move_reads_the_zoom_of_the_camera(monkeypatch):
    """After the zoom move, a different program can change the zoom. The camera then has the correct value."""
    controller, camera, clocks = make_controller()
    controller.aim(zoom=20)
    clocks.monotonic_seconds += 10.0
    monkeypatch.setattr(camera, "get_zoom", lambda: 40)
    assert controller.aim(pan=5.0).target == PtzPose(5.0, 0.0, 40)


def test_a_zoom_move_records_the_reported_pose_and_no_false_target():
    store = PresetStore(None)
    controller, camera, _ = make_controller(store=store)
    camera.fail_reads = True
    controller.aim(zoom=10)
    assert store.last_target is None
    camera.pan, camera.fail_reads = 45.0, False
    controller.aim(zoom=20)
    assert store.last_target == PtzPose(45.0, 0.0, 20)


def test_a_zoom_failure_after_a_move_records_the_new_pan_and_tilt(monkeypatch):
    store = PresetStore(None)
    controller, camera, _ = make_controller(store=store)
    camera.zoom = 40
    monkeypatch.setattr(camera, "set_zoom", fail)
    with pytest.raises(PtzUnavailableError, match="did not do the move"):
        controller.aim(30.0, 0.0, 50)
    assert store.last_target == PtzPose(30.0, 0.0, 40) == controller.snapshot().target
    controller.aim(tilt=5.0)
    assert camera.moves[-1] == (30.0, 5.0)


def test_a_bad_value_is_refused_before_the_wait():
    controller, camera, _ = moving_controller()
    camera.end = None
    with pytest.raises(PtzInvalidArgumentError, match="pan 151"):
        controller.aim(151.0)
    assert camera.moves == []


def test_a_zoom_move_of_another_thread_during_the_wait_keeps_the_still_pose():
    controller, camera, clocks = make_controller(MovingCamera())
    controller.aim(10.0, 0.0)
    clocks.monotonic_seconds += 5
    camera.pan = 60.0
    camera.end = Pose(60.0, 0.0)
    camera.during_wait = lambda: controller.aim(zoom=30)
    controller.aim(tilt=5.0)
    assert camera.moves[-1] == (60.0, 5.0)


class LateStartCamera(SlowFailingCamera):
    """The gimbal starts `START_DELAY_SECONDS` after a move. Until then, the pose stays and looks still."""

    START_DELAY_SECONDS = 0.4

    def __init__(self, clocks: FakeClocks) -> None:
        super().__init__()
        self.clocks = clocks
        self.pending = None

    def move_to(self, pan=None, tilt=None):
        old = self.read_pose()
        super().move_to(pan, tilt)
        self.pending = (self.clocks.monotonic_seconds + self.START_DELAY_SECONDS, self.pan, self.tilt)
        self.pan, self.tilt = old.pan_degrees, old.tilt_degrees

    def read_pose(self):
        if self.pending and self.clocks.monotonic_seconds >= self.pending[0]:
            (_, self.pan, self.tilt), self.pending = self.pending, None
        return super().read_pose()


def late_start_controller(clocks, camera, store):
    return PtzController(camera, store, monotonic_clock=lambda: clocks.monotonic_seconds, sleep=clocks.sleep)


def test_a_second_move_before_the_gimbal_starts_keeps_the_first_move():
    clocks = FakeClocks()
    camera = LateStartCamera(clocks)
    controller = late_start_controller(clocks, camera, PresetStore(None))
    controller.aim(20.0, 0.0)
    controller.aim(tilt=5.0)
    assert camera.moves == [(20.0, 0.0), (20.0, 5.0)]


def test_two_quick_relative_steps_add():
    clocks = FakeClocks()
    camera = LateStartCamera(clocks)
    controller = late_start_controller(clocks, camera, PresetStore(None))
    controller.aim(0.0, 0.0)
    controller.aim(5.0, relative=True)
    controller.aim(5.0, relative=True)
    assert camera.moves[-1] == (10.0, 0.0)


def test_a_new_controller_waits_for_the_move_of_another_controller_to_start():
    clocks = FakeClocks()
    camera, store = LateStartCamera(clocks), PresetStore(None)
    late_start_controller(clocks, camera, store).aim(20.0, 0.0)
    second = late_start_controller(clocks, camera, store)
    second.aim(tilt=5.0)
    assert 0.5 in clocks.sleeps
    assert camera.moves[-1] == (20.0, 5.0)


class SettlingCamera(SlowFailingCamera):
    """The pose is final only after `wait_until_still`. Each zoom reading uses the next level."""

    def __init__(self, zoom_levels, final_pan: float | None = 20.0) -> None:
        super().__init__()
        self.zoom_levels = list(zoom_levels)
        self.final_pan = final_pan
        self.pan = 1.9

    def wait_until_still(self, timeout_seconds=5.0, tolerance_degrees=0.2):
        if self.final_pan is None:
            raise TimeoutError("the gimbal did not become still in 5 s")
        self.pan = self.final_pan
        return self.read_pose()

    def get_zoom(self):
        if self.zoom_levels:
            self.zoom = self.zoom_levels.pop(0)
        return super().get_zoom()


def test_a_save_waits_until_the_gimbal_and_the_zoom_are_still():
    controller, _, clocks = make_controller(SettlingCamera([0, 12, 31, 50, 50]))
    assert controller.save_preset("desk").presets[0].pose == PtzPose(20.0, 0.0, 50)
    assert clocks.sleeps == [0.3] * 4


@pytest.mark.parametrize(("camera", "text"), [
    (SettlingCamera([0], final_pan=None), "gimbal did not become still"),
    (SettlingCamera(range(100)), "zoom did not stop in 4 s"),
])
def test_a_save_of_a_camera_that_does_not_become_still_is_refused(camera, text):
    controller, _, clocks = make_controller(camera)
    with pytest.raises(PtzUnavailableError, match=text):
        controller.save_preset("desk")
    assert controller.snapshot().presets == []
    assert sum(clocks.sleeps) < 4.5


def test_the_store_makes_a_private_folder(tmp_path):
    path = tmp_path / "state" / "presets.json"
    PresetStore(path).set_last_target(PtzPose(1.0, 2.0, 3))
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_an_invalid_argument_is_an_obsbot_error_and_a_value_error():
    controller, _, _ = make_controller()
    with pytest.raises(ObsbotError) as caught:
        controller.save_preset("../x")
    assert isinstance(caught.value, ValueError)


def test_check_target_gets_the_exact_target_of_each_move_and_can_refuse_it():
    targets = []

    class Controller(PtzController):
        def check_target(self, target, *, moves_pan_tilt):
            targets.append((target, moves_pan_tilt))
            if target.pan > 20:
                raise PtzInvalidArgumentError("too far")

    camera, store = FakeCamera(), PresetStore(None)
    store.save_preset(PtzPreset("far", PtzPose(20.04, 0.0, 5), 0.0))
    controller = Controller(camera, store)
    controller.aim(pan=10, tilt=0)
    controller.aim(pan=5, relative=True)
    controller.aim(zoom=30)
    calls = list(camera.calls)
    for move in (lambda: controller.recall_preset("far"), lambda: controller.aim(pan=6, relative=True)):
        with pytest.raises(PtzInvalidArgumentError, match="too far"):
            move()
    assert targets == [(PtzPose(10.0, 0.0, 0), True), (PtzPose(15.0, 0.0, 0), True), (PtzPose(15.0, 0.0, 30), False),
                       (PtzPose(20.04, 0.0, 5), True), (PtzPose(21.0, 0.0, 30), True)]
    assert camera.calls == calls
    assert controller.snapshot().target == PtzPose(15.0, 0.0, 30)


@pytest.mark.parametrize("move", ["aim", "recall_preset"])
def test_a_move_returns_its_own_target_also_if_a_newer_move_started(move):
    camera, store = FakeCamera(), PresetStore(None)
    store.save_preset(PtzPreset("a", PtzPose(10.0, 0.0, 0), 0.0))
    controller = PtzController(camera, store)
    read_pose = camera.read_pose

    def move_then_read():
        camera.read_pose = read_pose
        controller.aim(pan=-20, tilt=0)
        return read_pose()

    def move_to(pan, tilt):
        del camera.move_to
        camera.move_to(pan, tilt)
        camera.read_pose = move_then_read  # The next reading is after the command, outside the lock.

    camera.move_to = move_to
    snapshot = controller.aim(pan=10, tilt=0) if move == "aim" else controller.recall_preset("a")
    assert snapshot.target.pan == 10.0
    assert controller.snapshot().target.pan == -20.0
