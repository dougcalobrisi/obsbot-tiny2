"""Tests of the prompts. The client of the SDK calls the server in this process."""

from __future__ import annotations

import re

import anyio
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError
from obsbot_tiny2_mcp import server

from obsbot_tiny2.service import ACTIONS, ServiceLimits, SharedService

PROMPTS = {"look_around": ["pan_start", "pan_end", "tilt"], "set_up_presets": ["names"], "check_camera": []}


def no_camera():
    raise AssertionError("a prompt must not open the camera")


def run(use, mode: str = "auto"):
    async def session():
        with anyio.fail_after(10):
            async with Client(server.make_server(SharedService(no_camera)), mode=mode) as client:
                return await use(client)

    return anyio.run(session)


def text_of(name: str, arguments: dict[str, str] | None = None) -> str:
    result = run(lambda client: client.get_prompt(name, arguments))
    assert [message.role for message in result.messages] == ["user"]
    return result.messages[0].content.text


def error_of(name: str, arguments: dict[str, str] | None = None) -> str:
    async def use(client):
        with pytest.raises(MCPError) as caught:
            await client.get_prompt(name, arguments)
        return str(caught.value)

    return run(use)


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_list_of_prompts(mode):
    prompts = run(lambda client: client.list_prompts(), mode).prompts
    assert {prompt.name: [item.name for item in prompt.arguments or []] for prompt in prompts} == PROMPTS
    assert all(prompt.description for prompt in prompts)
    assert not any(item.required for prompt in prompts for item in prompt.arguments or [])


@pytest.mark.parametrize("name", PROMPTS)
def test_each_prompt_asks_before_a_picture_and_names_real_tools(name):
    text = text_of(name)
    assert "Ask me before you take a picture" in text
    tools = {action.tool for action in ACTIONS}
    names = set(re.findall(r"`([a-z]+(?:_[a-z]+)*)`", text)) - {"ai_on", "limits", "relative", "still", "wait"}
    assert names and names <= tools


@pytest.mark.parametrize("name", PROMPTS)
def test_no_prompt_asks_before_a_picture_with_the_option(name):
    async def session():
        with anyio.fail_after(10):
            made = server.make_server(SharedService(no_camera), ask_before_pictures=False)
            async with Client(made) as client:
                return (await client.get_prompt(name)).messages[0].content.text

    text = anyio.run(session)
    assert "Ask me before you take a picture" not in text
    assert "ask me first" not in text
    if name != "check_camera":
        assert "You can take pictures without a question" in text


def test_look_around_keeps_its_steps_with_the_option():
    async def session():
        with anyio.fail_after(10):
            made = server.make_server(SharedService(no_camera), ask_before_pictures=False)
            async with Client(made) as client:
                return (await client.get_prompt("look_around")).messages[0].content.text

    text = anyio.run(session)
    assert [line[:2] for line in text.splitlines() if line[:1].isdigit()] == ["1.", "2.", "3.", "4.", "5.", "6."]


@pytest.mark.parametrize(("arguments", "pans", "tilt"), [
    (None, "-90, -45, 0, 45, 90", "0"),
    ({"pan_start": "60", "pan_end": "-40", "tilt": "-10"}, "60, 26.7, -6.7, -40", "-10"),
    ({"pan_start": "20", "pan_end": "20"}, "20", "0"),
])
def test_look_around_gives_the_pan_angles(arguments, pans, tilt):
    assert f"at tilt {tilt}: {pans}. " in text_of("look_around", arguments)


def test_set_up_presets_takes_names():
    assert 'Make these presets: "desk", "front door".' in text_of("set_up_presets", {"names": "desk, front door,"})
    assert "First ask me" in text_of("set_up_presets")


@pytest.mark.parametrize(("name", "arguments"), [
    ("look_around", {"pan_start": "left"}),
    ("look_around", {"pan_end": "151"}),
    ("look_around", {"tilt": "nan"}),
    ("set_up_presets", {"names": "desk, `bad`"}),
    ("set_up_presets", {"names": ",".join("abcdefghijk")}),
    ("check_camera", {"other": "1"}),
    ("explode", None),
])
def test_bad_requests(name, arguments):
    assert error_of(name, arguments)


def limited_text(name: str, limits: ServiceLimits, arguments: dict[str, str] | None = None) -> str:
    async def session():
        with anyio.fail_after(10):
            async with Client(server.make_server(SharedService(no_camera, limits))) as client:
                return (await client.get_prompt(name, arguments)).messages[0].content.text

    return anyio.run(session)


def test_look_around_obeys_the_ranges():
    limits = ServiceLimits(pan_range=(-30, 20), tilt_range=(5, 10))
    assert "at tilt 5: -30, -5, 20. " in limited_text("look_around", limits)

    async def use(client):
        with pytest.raises(MCPError, match="pan_end must be a number from -30 to 20"):
            await client.get_prompt("look_around", {"pan_end": "60"})

    async def session():
        with anyio.fail_after(10):
            async with Client(server.make_server(SharedService(no_camera, limits))) as client:
                await use(client)

    anyio.run(session)


@pytest.mark.parametrize(("name", "limits", "words", "no_tool"), [
    ("look_around", ServiceLimits(read_only=True), "you cannot\naim the camera", "`aim`"),
    ("look_around", ServiceLimits(presets_only=True), "you cannot\naim the camera", "`aim`"),
    ("look_around", ServiceLimits(no_pictures=True), "permits no\npictures", "`take_picture`"),
    ("set_up_presets", ServiceLimits(read_only=True), "you cannot save them", "`save_preset`"),
    ("set_up_presets", ServiceLimits(no_pictures=True), "ask me to examine the view", "`take_picture`"),
    ("check_camera", ServiceLimits(read_only=True), "stops you from a change", "`disable_ai`"),
])
def test_the_prompts_obey_the_options(name, limits, words, no_tool):
    text = limited_text(name, limits)
    assert words in text and no_tool not in text
