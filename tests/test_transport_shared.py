"""Tests of the checks that the two transports share."""

from dataclasses import replace

import pytest

from obsbot_tiny2.errors import CameraNotFoundError, UnsupportedModelError
from obsbot_tiny2.transports._shared import check_identity, model_from_name
from obsbot_tiny2.transports.base import CameraInfo

LITE = CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", "0x01100000", 0x3564, 1, "ABC")


@pytest.mark.parametrize("name, model", [
    ("OBSBOT Tiny 2", "Tiny 2"),
    ("OBSBOT Tiny 2 Lite", "Tiny 2 Lite"),
    ("obsbot tiny 2 lite", "Tiny 2 Lite"),
    ("OBSBOT TINY 2", "Tiny 2"),
    ("OBSBOT Tiny 2S", "OBSBOT Tiny 2S"),
    ("OBSBOT Tiny 20", "OBSBOT Tiny 20"),
    ("OBSBOT Meet 2", "OBSBOT Meet 2"),
])
def test_the_product_name_selects_the_model(name, model):
    assert model_from_name(name) == model


def test_check_identity():
    check_identity(LITE, replace(LITE))
    with pytest.raises(UnsupportedModelError, match="Meet 2"):
        check_identity(LITE, replace(LITE, model="OBSBOT Meet 2", name="OBSBOT Meet 2"))
    for change in ({"serial_number": "DEF"}, {"product_id": 2}, {"model": "Tiny 2", "name": "OBSBOT Tiny 2"}):
        with pytest.raises(CameraNotFoundError, match="not connected now"):
            check_identity(LITE, replace(LITE, **change))
