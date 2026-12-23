from pathlib import Path

from obsbot_tiny2 import presets
from obsbot_tiny2.calibration import state as calibration_state
from obsbot_tiny2.state import DEFAULT_STATE_FOLDER, STATE_ENVIRONMENT_VARIABLE, state_folder


def test_the_presets_and_the_calibration_files_use_the_same_folder(monkeypatch, tmp_path):
    monkeypatch.delenv(STATE_ENVIRONMENT_VARIABLE, raising=False)
    assert state_folder() == Path(DEFAULT_STATE_FOLDER).expanduser()
    monkeypatch.setenv(STATE_ENVIRONMENT_VARIABLE, str(tmp_path))
    assert presets.default_preset_path().parent == tmp_path
    assert calibration_state.lens_path().parent == tmp_path
    assert presets.default_preset_path(state_folder=tmp_path / "given").parent == tmp_path / "given"
