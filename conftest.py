"""Rules for all tests."""

import subprocess

import pytest


class _RealVideo(BaseException):
    """A test tried to start the video of a camera. No `except Exception` of a server can catch this."""


@pytest.fixture(autouse=True)
def no_real_video(monkeypatch):
    """Stop a test that starts the video of a real camera. A test must replace the capture."""
    start_process = subprocess.Popen.__init__

    def start(self, arguments, *args, **options):
        if "avfoundation" in arguments:
            raise _RealVideo("a test started ffmpeg with a camera")
        start_process(self, arguments, *args, **options)

    monkeypatch.setattr(subprocess.Popen, "__init__", start)
    try:
        import cv2
    except ImportError:
        return

    def open_video(*arguments, **options):
        raise _RealVideo("a test opened a video device with OpenCV")

    monkeypatch.setattr(cv2, "VideoCapture", open_video)
