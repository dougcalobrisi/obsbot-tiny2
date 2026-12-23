"""Tests of the recordings. No test opens a camera: ffmpeg records a generated video, or a fake OpenCV does."""

import json
import os
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
from types import SimpleNamespace

import pytest

from obsbot_tiny2 import MissingDependencyError, TransportError
from obsbot_tiny2 import capture as capture_module
from obsbot_tiny2 import recording as recording_module
from obsbot_tiny2.camera import Camera
from obsbot_tiny2.capture import CaptureError, _VideoUse
from obsbot_tiny2.cli import main
from obsbot_tiny2.recording import open_recording, poses_path_for, record_video
from obsbot_tiny2.testing import FakeCamera

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                                  reason="the ffmpeg program is not installed")
SIZE = (640, 360)


def find_software_encoder():
    """Tell if the tests must use libx264 in place of VideoToolbox.

    VideoToolbox uses a service of macOS and sometimes the hardware. The result of the tests must not depend
    on them, for example in a virtual machine.
    """
    if sys.platform != "darwin" or shutil.which("ffmpeg") is None:
        return False
    return "libx264 " in subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True,
                                        timeout=60).stdout


SOFTWARE_ENCODER = find_software_encoder()


def software_encoder(width, height, fps):
    return ["-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-g", str(2 * fps)]


def generated_video(device, width, height, fps):
    return ["-re", "-f", "lavfi", "-i", f"testsrc2=s={width}x{height}:r={fps}"]


@pytest.fixture
def camera():
    return FakeCamera()


@pytest.fixture
def source(monkeypatch):
    """Replace the camera with a generated video. A test can set `source.arguments`."""
    replacement = SimpleNamespace(arguments=generated_video)
    monkeypatch.setattr(recording_module, "_camera_input", lambda *values: replacement.arguments(*values))
    if SOFTWARE_ENCODER:
        monkeypatch.setattr(recording_module, "_h264_arguments", software_encoder)
    return replacement


def picture_times(path):
    """Decode the complete file, and return the time of each picture."""
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", path, "-f", "null", "-"], check=True, timeout=60)
    output = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time",
                             "-of", "csv=p=0", path], check=True, timeout=60, capture_output=True, text=True).stdout
    return sorted(float(line.strip(",")) for line in output.split())


def process_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_until(condition, timeout_seconds=15):
    deadline = time.monotonic() + timeout_seconds
    while not condition():
        assert time.monotonic() < deadline, "the condition did not become true"
        time.sleep(0.05)


# Recordings with ffmpeg.

@needs_ffmpeg
def test_stop_gives_a_playable_file_and_leaves_no_process(source, camera, tmp_path):
    with open_recording(tmp_path / "video.mp4", camera, *SIZE) as recording:
        assert not recording.wait(0.7)
        result = recording.stop()
        assert recording.stop() is result
    assert not process_exists(recording._process.pid)
    assert recording._guard.returncode is not None
    times = picture_times(result.path)
    assert len(times) == result.pictures > 15
    assert times[0] == 0 and times[-1] == pytest.approx(result.seconds, abs=0.05)
    assert (result.codec, result.width, result.height, result.poses_path) == ("h264", *SIZE, None)
    assert not _VideoUse._active


@needs_ffmpeg
def test_the_recording_ends_after_the_given_time(source, camera, tmp_path):
    result = record_video(tmp_path / "video.mkv", 1.0, camera, *SIZE)
    assert result.pictures == len(picture_times(result.path)) == pytest.approx(30, abs=1)


@needs_ffmpeg
def test_the_file_keeps_the_time_of_each_picture(source, camera, tmp_path):
    def uneven(device, width, height, fps):
        # The times are not multiples of 1/30 s, and the clock is the clock of `time.monotonic()`.
        start = time.monotonic()
        return ["-re", "-f", "lavfi", "-i", f"testsrc2=s={width}x{height}:r={fps},settb=1/1000,"
                f"setpts='floor({start * 1000:.0f}+N*40+7*mod(N,3))'"]

    source.arguments = uneven
    before = time.monotonic()
    result = record_video(tmp_path / "video.mp4", 0.8, camera, *SIZE)
    assert result.start_source == "camera"
    assert before - 0.01 <= result.start_monotonic_seconds < time.monotonic()
    assert abs(result.start_unix_seconds - time.time()) < 30
    assert picture_times(result.path)[:4] == pytest.approx([0, 0.047, 0.094, 0.120], abs=0.002)


@needs_ffmpeg
def test_a_clock_that_is_not_the_monotonic_clock_gives_an_estimate(source, camera, tmp_path):
    before = time.monotonic()
    source.arguments = lambda *values: ["-itsoffset", "0", *generated_video(*values)]
    with open_recording(tmp_path / "video.mp4", camera, *SIZE) as recording:
        pass
    result = recording.stop()
    if before > 60:             # The clock of a computer that started now can also be near 0.
        assert result.start_source == "estimate"
    # ffmpeg reads the first 0.5 s of a generated video at once. The estimate must not be before the start.
    assert before <= result.start_monotonic_seconds < time.monotonic()


@needs_ffmpeg
def test_the_camera_moves_during_a_recording_and_the_pose_file_shows_it(source, camera, tmp_path):
    with open_recording(tmp_path / "video.mp4", camera, *SIZE, pose_camera=camera, poses_per_second=20) as recording:
        time.sleep(0.3)
        camera.move_to(pan=30.0)
        camera.set_zoom(40)
        time.sleep(0.3)
        camera.failure = TransportError("no answer")
        time.sleep(0.2)
        camera.failure = None
        time.sleep(0.2)
    result = recording.stop()
    assert result.poses_path == tmp_path / "video.poses.jsonl"
    header, *lines = [json.loads(line) for line in result.poses_path.read_text().splitlines()]
    assert header == {"type": "video", "format": 1, "file": "video.mp4", "start_source": result.start_source,
                      "start_monotonic_seconds": result.start_monotonic_seconds,
                      "start_unix_seconds": result.start_unix_seconds}
    poses = [line for line in lines if line["type"] == "pose"]
    assert (poses[0]["pan_degrees"], poses[0]["zoom"]) == (0.0, 0)
    assert (poses[-1]["pan_degrees"], poses[-1]["zoom"]) == (30.0, 40)
    assert {"type": "error", "message": "no answer"}.items() <= next(
        line for line in lines if line["type"] == "error").items()
    for line in lines:
        assert line["video_seconds"] == pytest.approx(
            line["monotonic_seconds"] - result.start_monotonic_seconds, abs=1e-6)


@needs_ffmpeg
def test_a_recording_that_does_not_start_leaves_no_file(source, camera, tmp_path):
    source.arguments = lambda *values: ["-i", "/no/such/file.mp4"]
    with pytest.raises(CaptureError, match="(?i)did not start.*no such file"):
        open_recording(tmp_path / "video.mp4", camera, pose_camera=camera)
    source.arguments = lambda device, width, height, fps: generated_video(device, 320, 180, fps)
    with pytest.raises(CaptureError, match="does not supply 640x360 pictures; it supplies 320x180"):
        open_recording(tmp_path / "video.mp4", camera, *SIZE)
    assert not list(tmp_path.iterdir())
    assert not _VideoUse._active


@needs_ffmpeg
def test_a_video_that_stops_early_is_an_error(source, camera, tmp_path):
    source.arguments = lambda *values: [*generated_video(*values)[:-1], "testsrc2=s=640x360:r=30:d=0.5"]
    recording = open_recording(tmp_path / "video.mp4", camera, *SIZE)
    assert recording.wait(10)
    for _ in range(2):
        with pytest.raises(CaptureError, match="the video stopped after 0"):
            recording.stop()
    assert len(picture_times(tmp_path / "video.mp4")) == 15      # The file stays.
    with pytest.raises(KeyError), recording:                     # The first error is more important.
        raise KeyError


def stalled_video(device, width, height, fps):
    """The time of the pictures increases by one hour after one second. Thus ffmpeg waits."""
    return ["-re", "-f", "lavfi", "-i", f"testsrc2=s={width}x{height}:r={fps},setpts='PTS+gte(N,30)*3600/TB'"]


@needs_ffmpeg
def test_ctrl_c_during_stop_does_not_hide_a_damaged_file(source, camera, tmp_path, monkeypatch):
    monkeypatch.setattr(recording_module, "_CLOSE_TIMEOUT_SECONDS", 4.0)
    source.arguments = stalled_video
    recording = open_recording(tmp_path / "video.mp4", camera, *SIZE)
    time.sleep(2)
    # A shell can start the tests in the background with an ignored SIGINT.
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    timer = threading.Timer(1, os.kill, (os.getpid(), signal.SIGINT))
    timer.start()
    try:
        with pytest.raises(KeyboardInterrupt):
            recording.stop()
    finally:
        signal.signal(signal.SIGINT, previous)
    with pytest.raises(CaptureError, match="can be damaged"):
        recording.stop()


@needs_ffmpeg
@pytest.mark.skipif(sys.platform != "darwin", reason="VideoToolbox is a part of macOS")
@pytest.mark.skipif("CI" in os.environ, reason="VideoToolbox is not reliable in the virtual machines of the CI")
def test_videotoolbox(camera, tmp_path, monkeypatch):
    monkeypatch.setattr(recording_module, "_camera_input", generated_video)
    assert "h264_videotoolbox" in recording_module._h264_arguments(*SIZE, 30)
    result = record_video(tmp_path / "video.mp4", 0.5, camera, *SIZE)
    assert len(picture_times(result.path)) == result.pictures


@pytest.fixture
def ffmpeg_that_does_not_end(monkeypatch):
    """Simulate a process that waits in a driver: SIGTERM and SIGKILL have no effect."""
    class Process(subprocess.Popen):
        def terminate(self):
            if self.args[0] != "ffmpeg":
                super().terminate()

        def kill(self):
            if self.args[0] != "ffmpeg":
                super().kill()

    processes = []

    def start(*arguments, **options):
        processes.append(Process(*arguments, **options))
        return processes[-1]

    monkeypatch.setattr(recording_module, "subprocess", SimpleNamespace(**{**vars(subprocess), "Popen": start}))
    monkeypatch.setattr(recording_module, "_CLOSE_TIMEOUT_SECONDS", 1.0)

    def end():
        for process in processes:
            if process.args[0] == "ffmpeg" and process.returncode is None:
                os.kill(process.pid, signal.SIGKILL)
        wait_until(lambda: not _VideoUse._active)             # `_supervise` releases the camera.
        wait_until(lambda: all(process.poll() is not None for process in processes))

    yield end
    end()


@needs_ffmpeg
def test_stop_returns_if_ffmpeg_does_not_end(source, camera, tmp_path, ffmpeg_that_does_not_end):
    source.arguments = stalled_video
    recording = open_recording(tmp_path / "video.mp4", camera, *SIZE)
    time.sleep(2)
    began = time.monotonic()
    for _ in range(2):
        with pytest.raises(CaptureError, match=r"does not end, also after SIGKILL.*can be damaged"):
            recording.stop()
    assert time.monotonic() - began < 10
    assert recording._guard.poll() is None                    # It stops ffmpeg if this program ends.
    with pytest.raises(CaptureError, match="uses the video"):
        open_recording(tmp_path / "other.mp4", camera, *SIZE)
    ffmpeg_that_does_not_end()
    assert recording.wait(10)


@needs_ffmpeg
def test_a_start_that_fails_returns_if_ffmpeg_does_not_end(source, camera, tmp_path, monkeypatch,
                                                           ffmpeg_that_does_not_end):
    monkeypatch.setattr(recording_module, "_VIDEO_TIMEOUT_SECONDS", 1.0)
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)                                           # ffmpeg waits for a writer.
    source.arguments = lambda *values: ["-f", "rawvideo", "-video_size", "640x360", "-i", str(pipe)]
    began = time.monotonic()
    with pytest.raises(CaptureError, match="did not start.* does not end, also after SIGKILL"):
        open_recording(tmp_path / "video.mp4", camera, *SIZE, pose_camera=camera)
    assert time.monotonic() - began < 10
    assert [file.name for file in tmp_path.iterdir()] == ["pipe"]


@needs_ffmpeg
def test_a_start_without_pictures_is_an_error(source, camera, tmp_path, monkeypatch):
    monkeypatch.setattr(recording_module, "_VIDEO_TIMEOUT_SECONDS", 1.0)
    monkeypatch.setattr(recording_module, "_CLOSE_TIMEOUT_SECONDS", 2.0)
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    source.arguments = lambda *values: ["-f", "rawvideo", "-video_size", "640x360", "-i", str(pipe)]
    with pytest.raises(CaptureError, match="did not start"):
        open_recording(tmp_path / "video.mp4", camera, *SIZE)
    assert not _VideoUse._active


@needs_ffmpeg
def test_a_camera_that_sends_no_more_pictures_is_an_error(source, camera, tmp_path, monkeypatch):
    monkeypatch.setattr(recording_module, "_VIDEO_TIMEOUT_SECONDS", 3.0)
    monkeypatch.setattr(recording_module, "_CLOSE_TIMEOUT_SECONDS", 2.0)
    source.arguments = stalled_video
    recording = open_recording(tmp_path / "video.mkv", camera, *SIZE)
    assert recording.wait(20)
    with pytest.raises(CaptureError, match="sent no pictures for 3 s"):
        recording.stop()
    assert not process_exists(recording._process.pid)


@needs_ffmpeg
def test_mjpeg_copies_the_pictures_of_the_camera(source, tmp_path, monkeypatch):
    sent = tmp_path / "sent.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=3", "-c:v", "mjpeg", sent],
                   check=True, timeout=60)
    source.arguments = lambda *values: ["-re", "-i", str(sent)]
    monkeypatch.setattr(sys, "platform", "linux")
    result = record_video(tmp_path / "video.avi", 1.0, "/dev/video9", *SIZE)
    assert result.codec == "mjpeg" and len(picture_times(result.path)) == result.pictures

    def checksums(path):
        output = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-c", "copy", "-f", "framemd5", "-"], check=True,
                                capture_output=True, text=True, timeout=60).stdout
        return [line.split(",")[-1].strip() for line in output.splitlines() if not line.startswith("#")]

    assert checksums(result.path) == checksums(sent)[:result.pictures]


@needs_ffmpeg
def test_overwrite_replaces_the_files_when_the_recording_is_complete(source, camera, tmp_path):
    path, link = tmp_path / "video.mp4", tmp_path / "link.mp4"
    path.write_text("old")
    link.symlink_to(path)
    with open_recording(link, camera, *SIZE, overwrite=True, pose_camera=camera) as recording:
        assert path.read_text() == "old"
    assert link.is_symlink() and recording.stop().path == path
    assert picture_times(path) and '"file": "link.mp4"' in (tmp_path / "link.poses.jsonl").read_text()
    assert sorted(file.name for file in tmp_path.iterdir()) == ["link.mp4", "link.poses.jsonl", "video.mp4"]


@needs_ffmpeg
def test_overwrite_keeps_the_old_file_after_a_failure(source, camera, tmp_path):
    path = tmp_path / "video.mp4"
    path.write_text("old")
    source.arguments = lambda device, width, height, fps: generated_video(device, 320, 180, fps)
    with pytest.raises(CaptureError, match="does not supply"):
        open_recording(path, camera, *SIZE, overwrite=True)
    assert [file.name for file in tmp_path.iterdir()] == ["video.mp4"]
    source.arguments = lambda *values: [*generated_video(*values)[:-1], "testsrc2=s=640x360:r=30:d=0.5"]
    recording = open_recording(path, camera, *SIZE, overwrite=True)
    assert recording.wait(10)
    with pytest.raises(CaptureError, match="The old file did not change. The new video is .*video.new-.*mp4"):
        recording.stop()
    assert path.read_text() == "old"
    [new] = tmp_path.glob("video.new-*.mp4")
    assert picture_times(new)


@needs_ffmpeg
def test_only_the_user_can_read_the_files(source, camera, tmp_path):
    result = record_video(tmp_path / "video.mp4", 0.3, camera, *SIZE, pose_camera=camera)
    (tmp_path / "old.mkv").touch(mode=0o644)
    replaced = record_video(tmp_path / "old.mkv", 0.3, camera, *SIZE, overwrite=True)
    for file in (result.path, result.poses_path, replaced.path):
        assert file.stat().st_mode & 0o777 == 0o600


@needs_ffmpeg
def test_the_estimate_of_the_start_time(source, camera, tmp_path):
    """The estimate must agree with the time from the source. The limit is large for slow test computers."""
    source.arguments = lambda device, width, height, fps: [
        "-re", "-f", "lavfi", "-i", f"testsrc2=s={width}x{height}:r={fps},settb=1/1000000,"
        f"setpts='floor({time.monotonic() * 1e6:.0f}+N*1000000/{fps})'"]
    with open_recording(tmp_path / "video.mp4", camera, *SIZE, fps=10) as recording:
        pass
    assert recording.stop().start_source == "camera"
    assert recording._estimated_start == pytest.approx(recording._input_start, abs=1.5)


@needs_ffmpeg
def test_a_second_user_of_the_camera_gets_an_error(source, camera, tmp_path):
    with open_recording(tmp_path / "first.mp4", camera, *SIZE):
        with pytest.raises(CaptureError, match="a recording in this program uses the video"):
            open_recording(tmp_path / "second.mp4", camera, *SIZE)
    assert not (tmp_path / "second.mp4").exists()
    use = _VideoUse(capture_module._capture_device(camera, "ffmpeg" if sys.platform == "darwin" else "opencv"))
    try:
        with pytest.raises(CaptureError, match="an open capture in this program uses the video"):
            open_recording(tmp_path / "second.mp4", camera, *SIZE)
    finally:
        use.release()


PROGRAM = """
import os, sys, time
from obsbot_tiny2 import recording
from obsbot_tiny2.camera import Camera
from obsbot_tiny2.cli import main
from obsbot_tiny2.testing import FakeCamera
Camera.open = lambda device=None: FakeCamera()
recording._camera_input = lambda device, width, height, fps: [
    "-re", "-f", "lavfi", "-i", f"testsrc2=s={width}x{height}:r={fps}"]
start = recording._FfmpegRecording._start_guard
def show_the_process(self):
    start(self)
    print(self._process.pid, flush=True)
recording._FfmpegRecording._start_guard = show_the_process
"""


def start_program(*lines):
    if SOFTWARE_ENCODER:
        lines = (f"recording._h264_arguments = lambda *values: {software_encoder(*SIZE, 30)!r}", *lines)
    program = subprocess.Popen([sys.executable, "-c", PROGRAM + "\n".join(lines)], stdout=subprocess.PIPE, text=True,
                               start_new_session=True)
    return program, int(program.stdout.readline())


@needs_ffmpeg
@pytest.mark.parametrize("send", [os.kill, os.killpg])        # To Python only, and as a terminal does.
def test_the_record_command_saves_the_file_after_ctrl_c(send, tmp_path):
    path = tmp_path / "video.mp4"
    program, pid = start_program(f"sys.exit(main(['record', {str(path)!r}, '--poses']))")
    assert "Push Ctrl-C" in program.stdout.readline()
    time.sleep(0.5)
    send(program.pid, signal.SIGINT)
    time.sleep(0.01)
    send(program.pid, signal.SIGINT)                          # The user pushes Ctrl-C two times.
    output, _ = program.communicate(timeout=30)
    assert program.returncode == 0
    assert "saved " in output
    assert picture_times(path)
    assert (tmp_path / "video.poses.jsonl").read_text()
    assert not process_exists(pid)


@needs_ffmpeg
@pytest.mark.parametrize("last_line", ["os.kill(os.getpid(), 9)", "sys.exit(0)"])
def test_a_program_that_ends_without_stop_leaves_no_process(last_line, tmp_path):
    path = tmp_path / "video.mp4"
    program, pid = start_program(f"running = recording.open_recording({str(path)!r}, FakeCamera())", "time.sleep(0.5)",
                                 last_line)
    program.communicate(timeout=30)
    wait_until(lambda: not process_exists(pid))
    assert picture_times(path)


@needs_ffmpeg
def test_a_crash_while_the_camera_sends_no_pictures_leaves_no_process(tmp_path):
    source = stalled_video("", *SIZE, 30)
    program, pid = start_program(f"recording._camera_input = lambda *values: {source!r}",
                                 f"running = recording.open_recording({str(tmp_path / 'video.mp4')!r}, FakeCamera(), "
                                 f"{SIZE[0]}, {SIZE[1]})", "time.sleep(3)", "os.kill(os.getpid(), 9)")
    try:
        program.communicate(timeout=30)
        wait_until(lambda: not process_exists(pid))
    finally:
        if process_exists(pid):
            os.kill(pid, signal.SIGKILL)


@needs_ffmpeg
def test_a_forked_child_does_not_keep_the_recording(tmp_path):
    path = tmp_path / "video.mp4"
    program, pid = start_program(
        f"running = recording.open_recording({str(path)!r}, FakeCamera())",
        "if os.fork() == 0:",
        "    for descriptor in (0, 1, 2): os.close(descriptor)",
        "    time.sleep(20)",
        "    os._exit(0)",
        "time.sleep(0.5)",
        "os.kill(os.getpid(), 9)")
    group = program.pid
    try:
        program.communicate(timeout=30)
        wait_until(lambda: not process_exists(pid), 10)
        assert picture_times(path)
        os.killpg(group, 0)                                   # The child still runs, and the lock is free.
        device = recording_module._capture_device(FakeCamera(), "ffmpeg" if sys.platform == "darwin" else "opencv")
        _VideoUse(device, recording=True).release()
    finally:
        os.killpg(group, signal.SIGKILL)


# Checks that need no ffmpeg.

def test_the_guard_does_not_stop_a_different_process():
    """The process ID can belong to a different process after ffmpeg ended."""
    # The program sets SIGINT, because a shell can start the tests with an ignored SIGINT.
    program = ("import signal, time; signal.signal(signal.SIGINT, signal.SIG_DFL); "
               "print('ready', flush=True); time.sleep(30)")
    other = subprocess.Popen([sys.executable, "-c", program], stdout=subprocess.PIPE)
    try:
        assert other.stdout.readline() == b"ready\n"
        # A wrong start time represents a new process with the old ID.
        program = recording_module._GUARD_PROGRAM.replace('first=$(start_time "$1")', "first=different")
        assert program != recording_module._GUARD_PROGRAM
        subprocess.run(["/bin/sh", "-c", program, "sh", str(other.pid)], stdin=subprocess.DEVNULL, timeout=20)
        assert other.poll() is None
        subprocess.run(["/bin/sh", "-c", recording_module._GUARD_PROGRAM, "sh", str(other.pid)],
                       stdin=subprocess.DEVNULL, timeout=20)
        assert other.wait(5) == -signal.SIGINT
    finally:
        other.kill()
        other.communicate()


def test_a_symbolic_link_to_nothing(camera, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    link = tmp_path / "video.mp4"
    link.symlink_to(tmp_path / "missing.mp4")
    for overwrite in (False, True):
        with pytest.raises(CaptureError, match="video.mp4 exists"):
            open_recording(link, camera, overwrite=overwrite)
    assert [file.name for file in tmp_path.iterdir()] == ["video.mp4"]


def test_two_programs_that_start_with_one_file_name(camera, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    (tmp_path / "video.mp4").write_text("other")
    monkeypatch.setattr(recording_module.os.path, "lexists", lambda path: False)
    with pytest.raises(CaptureError, match="video.mp4 exists"):
        open_recording(tmp_path / "video.mp4", camera)
    assert (tmp_path / "video.mp4").read_text() == "other"


def test_a_system_that_is_not_supported_gets_a_clear_error():
    program = textwrap.dedent("""
        import os, random, sys
        sys.modules["fcntl"] = None
        del os.getuid, os.register_at_fork
        from obsbot_tiny2 import capture, recording
        sys.platform = "win32"
        for start in (capture.open_capture, lambda: recording.open_recording("video.mp4")):
            try:
                start()
            except capture.CaptureError as error:
                assert "Linux and macOS only" in str(error)
            else:
                sys.exit("no error")
        capture._VideoUse("camera").release()
    """)
    subprocess.run([sys.executable, "-c", program], check=True, timeout=60)


def test_an_existing_file_stays(camera, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    (tmp_path / "video.mp4").write_text("old")
    with pytest.raises(CaptureError, match="video.mp4 exists"):
        open_recording(tmp_path / "video.mp4", camera)
    (tmp_path / "other.poses.jsonl").write_text("old")
    with pytest.raises(CaptureError, match="other.poses.jsonl exists"):
        open_recording(tmp_path / "other.mp4", camera, pose_camera=camera)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["other.poses.jsonl", "video.mp4"]
    assert (tmp_path / "video.mp4").read_text() == "old"


def test_bad_values(camera, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    for name, options, text in (
            ("a.mp4", {"width": 0}, "width"), ("a.mp4", {"fps": 29.9}, "fps"), ("a.mp4", {"seconds": 0}, "time"),
            ("a.mp4", {"poses_per_second": 100}, "poses each second"), ("a.txt", {}, "must end in"),
            ("a.avi", {}, "Linux only"), ("a.mkv", {"codec": "mjpeg"}, "Linux only"),
            ("a.mp4", {"codec": "x"}, "unknown codec"), ("a.mp4", {"backend": "x"}, "unknown backend"),
            ("a.mp4", {"backend": "opencv", "codec": "h264"}, "cannot write H.264")):
        with pytest.raises(ValueError, match=text):
            open_recording(tmp_path / name, camera, **options)
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(CaptureError, match="Linux and macOS"):
        open_recording(tmp_path / "a.mp4", camera)
    assert not list(tmp_path.iterdir())


def test_missing_ffmpeg_gives_the_install_command(camera, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(MissingDependencyError, match="brew install ffmpeg"):
        open_recording(tmp_path / "video.mp4", camera)
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(MissingDependencyError, match="apt install ffmpeg"):
        open_recording(tmp_path / "video.mkv", "/dev/video9", backend="ffmpeg", codec="mjpeg")
    assert not list(tmp_path.iterdir())
    assert not _VideoUse._active


def test_an_old_ffmpeg_gives_the_necessary_version(camera, tmp_path, monkeypatch):
    program = tmp_path / "ffmpeg"
    program.write_text("#!/bin/sh\necho \"[error] Unrecognized option 'fps_mode'.\" >&2\nexit 1\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(CaptureError, match="Install version 5.1 or later"):
        open_recording(tmp_path / "video.mkv", "/dev/video9", codec="mjpeg")


ENCODERS = """Encoders:
 V..... = Video
 ------
 V....D libx264              H.264
 V....D h264_videotoolbox    VideoToolbox H.264 Encoder
"""


@pytest.mark.parametrize("platform, device, name, expected", [
    ("darwin", None, "a.mp4", "-f avfoundation -pixel_format nv12 -framerate 30 -video_size 1280x720 "
                              "-i OBSBOT Tiny 2 Lite:none | -c:v h264_videotoolbox"),
    ("linux", "/dev/video9", "a.mp4", "-f v4l2 -input_format mjpeg -framerate 30 -video_size 1280x720 "
                                      "-i /dev/video9 | -c:v libx264"),
    ("linux", 9, "a.avi", "-i /dev/video9 | -c:v copy"),
])
def test_the_ffmpeg_command(platform, device, name, expected, camera, tmp_path, monkeypatch):
    commands = []

    def refuse(command, **options):
        commands.append(command)
        raise FileNotFoundError

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(recording_module.shutil, "which", lambda name: name)
    monkeypatch.setattr(recording_module.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=ENCODERS))
    monkeypatch.setattr(recording_module.subprocess, "Popen", refuse)
    with pytest.raises(MissingDependencyError):
        open_recording(tmp_path / name, camera if device is None else device, seconds=5)
    [command] = commands
    text = " ".join(command)
    assert all(part in text for part in expected.split(" | "))
    assert "-t 5.000000" in text and command[-1] == f"file:{tmp_path / name}"


def test_an_ffmpeg_without_an_h264_encoder(camera, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(recording_module.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=""))
    with pytest.raises(CaptureError, match="no H.264 encoder"):
        open_recording(tmp_path / "video.mp4", "/dev/video9", backend="ffmpeg")
    assert not list(tmp_path.iterdir())


def test_the_names_that_can_be_one_camera(monkeypatch):
    def conflict(first, second):
        use = _VideoUse(first, recording=True)
        try:
            _VideoUse(second).release()
        except CaptureError:
            return True
        finally:
            use.release()
        return False

    assert conflict("OBSBOT Tiny 2", "OBSBOT Tiny 2 Lite") and conflict("OBSBOT Tiny 2 Lite", "OBSBOT Tiny 2")
    assert not conflict("OBSBOT Tiny 2", "Other camera") and not conflict("/dev/video1", "/dev/video10")
    monkeypatch.setattr(sys, "platform", "linux")
    assert conflict("/dev/video9", 9) and conflict("9", "/dev/video9") and not conflict(1, 9)
    first, second = _VideoUse("a"), _VideoUse("a")            # Two captures: the operating system decides.
    first.release()
    second.release()
    assert not _VideoUse._active


@pytest.mark.parametrize("other, own, message", [(False, True, "a different program uses the video"),
                                                 (True, False, "a different program records the video"),
                                                 (False, False, None)])
def test_a_different_program_uses_the_video(other, own, message):
    program = subprocess.Popen([sys.executable, "-c", f"""
from obsbot_tiny2.capture import _VideoUse
use = _VideoUse("Test camera", recording={other})
print("ready", flush=True)
input()
"""], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert program.stdout.readline() == "ready\n"
        if message is None:
            _VideoUse("Test camera", recording=own).release()
        else:
            with pytest.raises(CaptureError, match=message):
                _VideoUse("Test camera", recording=own)
    finally:
        program.kill()
        program.communicate()
    _VideoUse("Test camera", recording=own).release()         # The system removed the lock.


@pytest.mark.vision
def test_a_recording_and_the_pictures_of_a_server(camera, fake_opencv, tmp_path):
    from obsbot_tiny2.presets import PresetStore, PtzController
    from obsbot_tiny2.service import CameraService, UnavailableError

    service = CameraService(camera, PtzController(camera, PresetStore(None)))
    try:
        service._read_picture(1280)
        service._read_picture(1920)                           # The video starts again with a larger size.
        with pytest.raises(CaptureError, match="an open capture"):
            open_recording(tmp_path / "video.mp4", camera)
        service._close_capture()
        with open_recording(tmp_path / "video.mp4", camera):
            with pytest.raises((CaptureError, UnavailableError), match="a recording in this program"):
                service._read_picture(1280)
        service._read_picture(1280)
    finally:
        service.close()


def test_poses_path():
    assert poses_path_for("folder/video.mp4").as_posix() == "folder/video.poses.jsonl"


# Recordings with a fake OpenCV.

@pytest.fixture
def fake_opencv(monkeypatch):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    state = SimpleNamespace(written=[], released=0, codec=None, opens=True, rate=100.0, ended=False)

    class FakeVideo:
        def __init__(self, device, api):
            self.values = {}
            self.count = 0

        def isOpened(self):
            return True

        def set(self, name, value):
            self.values[name] = value

        def get(self, name):
            return float(self.values[name])

        def read(self):
            time.sleep(1 / state.rate)
            self.count += 1
            return (False, None) if state.ended else (True, np.full((2, 2, 3), self.count % 256, np.uint8))

        def release(self):
            pass

    class FakeWriter:
        def __init__(self, path, codec, fps, size):
            state.codec, state.fps, state.size = codec, fps, size

        def isOpened(self):
            return state.opens

        def write(self, picture):
            state.written.append(int(picture[0, 0, 0]))

        def release(self):
            state.released += 1

    monkeypatch.setattr(cv2, "VideoCapture", FakeVideo)
    monkeypatch.setattr(cv2, "VideoWriter", FakeWriter)
    monkeypatch.setattr(cv2, "VideoWriter_fourcc", lambda *letters: "".join(letters))
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(recording_module.shutil, "which", lambda name: None)
    return state


@pytest.mark.vision
def test_opencv_records_if_there_is_no_ffmpeg(fake_opencv, tmp_path):
    result = record_video(tmp_path / "video.mp4", 0.5, "/dev/video9", fps=20)
    assert (fake_opencv.codec, fake_opencv.fps, fake_opencv.size) == ("mp4v", 20.0, (1280, 720))
    assert (result.codec, result.pictures, result.seconds, result.start_source) == ("mp4v", 10, 0.45, "arrival")
    assert len(fake_opencv.written) == 10 and fake_opencv.released == 1
    assert not _VideoUse._active


@pytest.mark.vision
def test_opencv_repeats_pictures_of_a_slow_camera(fake_opencv, tmp_path):
    fake_opencv.rate = 10.0
    with open_recording(tmp_path / "video.avi", "/dev/video9", fps=50) as recording:
        time.sleep(0.8)
    result = recording.stop()
    assert fake_opencv.codec == "MJPG"
    assert len(set(fake_opencv.written)) < len(fake_opencv.written)
    # The last picture is in the video at the time when it arrived, plus or minus a half of 1/50 s.
    times = [last - result.start_monotonic_seconds for _, last in recording._source.arrivals]
    assert result.seconds > 0.4
    assert any(abs(arrival - result.seconds) < 0.011 for arrival in times)


@pytest.mark.vision
def test_opencv_failures(fake_opencv, tmp_path):
    fake_opencv.opens = False
    with pytest.raises(CaptureError, match="cannot write"):
        open_recording(tmp_path / "video.mp4", "/dev/video9")
    assert not list(tmp_path.iterdir()) and not _VideoUse._active
    fake_opencv.opens = True
    recording = open_recording(tmp_path / "video.mp4", "/dev/video9")
    with pytest.raises(CaptureError, match="a recording in this program"):
        capture_module.open_capture("/dev/video9")
    fake_opencv.ended = True
    assert recording.wait(5)
    with pytest.raises(CaptureError, match="sends no video"):
        recording.stop()
    assert fake_opencv.released == 2


@pytest.mark.vision
@pytest.mark.parametrize("suffix", [".mp4", ".mov", ".mkv", ".avi"])
def test_opencv_writes_a_real_file(suffix, fake_opencv, tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    monkeypatch.undo()                                        # Use the real `VideoWriter`.
    np = pytest.importorskip("numpy")

    class GeneratedVideo:
        def __init__(self, *arguments):
            self.values = {}

        def isOpened(self):
            return True

        def set(self, name, value):
            self.values[name] = value

        def get(self, name):
            return float(self.values[name])

        def read(self):
            time.sleep(0.01)
            return True, np.zeros((240, 320, 3), np.uint8)

        def release(self):
            pass

    real_capture = cv2.VideoCapture
    monkeypatch.setattr(cv2, "VideoCapture", GeneratedVideo)
    result = record_video(tmp_path / f"video{suffix}", 0.5, 0, 320, 240, 20, backend="opencv")
    video, count = real_capture(str(result.path)), 0
    while video.read()[0]:
        count += 1
    assert count == result.pictures == 10


# The command.

def test_the_record_command_gives_its_options(camera, tmp_path, monkeypatch, capsys):
    calls = []

    class FakeRecording:
        def __enter__(self):
            return self

        def __exit__(self, *error):
            pass

        def wait(self, timeout_seconds):
            os.kill(os.getpid(), signal.SIGINT)
            return False

        def stop(self):
            return SimpleNamespace(width=1920, height=1080, seconds=2.0, pictures=60, poses_path=tmp_path / "poses")

    def fake_open(*arguments, **options):
        calls.append((camera.closed, arguments, options))
        return FakeRecording()

    monkeypatch.setattr(Camera, "open", lambda device=None: camera)
    monkeypatch.setattr(recording_module, "open_recording", fake_open)
    (tmp_path / ".git").mkdir()
    path = tmp_path / "video.mp4"
    assert main(["record", str(path), "--width", "1920", "--height", "1080", "--seconds", "9", "--poses"]) == 0
    [(closed, arguments, options)] = calls
    assert not closed and arguments == (path, camera.info, 1920, 1080, 30)
    assert options == {"seconds": 9.0, "codec": "auto", "overwrite": False, "pose_camera": camera,
                       "poses_per_second": 5.0}
    output = capsys.readouterr()
    assert "(1920x1080, 2.0 s, 60 pictures)" in output.out and "poses" in output.out
    assert "git work tree" in output.err
    # Without --poses, the command releases the control of the camera.
    assert main(["record", str(path)]) == 0
    assert calls[1][0] and calls[1][2]["pose_camera"] is None


def test_the_module_needs_no_vision_packages():
    program = textwrap.dedent("""
        import sys
        sys.modules["numpy"] = sys.modules["cv2"] = None
        import obsbot_tiny2.recording
    """)
    subprocess.run([sys.executable, "-c", program], check=True, timeout=60)
