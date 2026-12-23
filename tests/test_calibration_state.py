import json
import math
from pathlib import Path

import pytest

from obsbot_tiny2.calibration import CalibrationError, state
from obsbot_tiny2.state import STATE_ENVIRONMENT_VARIABLE, state_folder


def test_the_argument_has_priority_over_the_environment(monkeypatch, tmp_path):
    monkeypatch.delenv(STATE_ENVIRONMENT_VARIABLE, raising=False)
    assert state_folder() == Path("~/.local/state/obsbot-tiny2").expanduser()
    monkeypatch.setenv(STATE_ENVIRONMENT_VARIABLE, str(tmp_path / "environment"))
    assert state.lens_path() == tmp_path / "environment" / "lens.json"
    assert state.floor_path(tmp_path / "argument") == tmp_path / "argument" / "floor.json"
    assert state.offset_path(tmp_path / "argument") == tmp_path / "argument" / "offset.json"


def test_each_session_gets_a_new_folder(tmp_path):
    folders = [state.make_session_folder("lens", tmp_path) for _ in range(3)]
    assert len(set(folders)) == 3
    assert all(folder.is_dir() and folder.parent == tmp_path / "lens" for folder in folders)


def test_only_the_user_can_open_the_new_folders(tmp_path):
    session = state.make_session_folder("lens", tmp_path / "state")
    state.write_json(tmp_path / "other" / "file.json", {})
    for folder in (session, session.parent, tmp_path / "state", tmp_path / "other"):
        assert folder.stat().st_mode & 0o777 == 0o700


def test_finds_a_git_work_tree(tmp_path):
    assert state.git_work_tree(tmp_path / "work" / "state") is None
    (tmp_path / "work" / ".git").mkdir(parents=True)
    assert state.git_work_tree(tmp_path / "work" / "state") == (tmp_path / "work").resolve()


def test_numbers_that_json_does_not_have_become_null(tmp_path):
    path = tmp_path / "file.json"
    state.write_json(path, {"a": math.nan, "b": [1.5, -math.inf], "c": {"d": (math.inf, "NaN")}})
    json.loads(path.read_text(), parse_constant=pytest.fail)
    assert state.read_json(path) == {"a": None, "b": [1.5, None], "c": {"d": [None, "NaN"]}}


def test_only_the_user_can_read_the_files(tmp_path):
    path = tmp_path / "file.json"
    path.write_text("{}")
    path.with_name("file.json.tmp").write_text("an old file")
    state.write_json(path, {"a": 1})
    assert path.stat().st_mode & 0o777 == 0o600
    assert state.read_json(path) == {"a": 1}


def test_json_files(tmp_path):
    path = tmp_path / "new" / "file.json"
    state.write_json(path, {"format": 1, "value": 2})
    assert state.read_json(path, 1)["value"] == 2
    assert [p.name for p in path.parent.iterdir()] == ["file.json"]
    with pytest.raises(CalibrationError, match="correct format is 2"):
        state.read_json(path, 2)
    with pytest.raises(CalibrationError, match="there is no file"):
        state.read_json(tmp_path / "missing.json")
    for text in ("{", "[]"):
        path.write_text(text)
        with pytest.raises(CalibrationError):
            state.read_json(path)
