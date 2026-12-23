"""Settings for all tests."""

import tempfile

import pytest


@pytest.fixture(autouse=True)
def private_temporary_folder(tmp_path_factory, monkeypatch):
    """Keep the lock files of the tests away from the lock files of the user and of other test runs.

    The programs that a test starts use the same folder.
    """
    monkeypatch.setenv("TMPDIR", str(tmp_path_factory.mktemp("temporary")))
    monkeypatch.setattr(tempfile, "tempdir", None)
