"""The MCP resources. A read of a resource never moves the camera.

A client can ask for a notification when the content of a resource changes. This server sends one
only for a change that it makes itself:

- `obsbot://presets` after `save_preset`, `delete_preset` and `select_camera`.
- `obsbot://status` and `obsbot://cameras` after `select_camera`.

A client of the protocol version 2026-07-28 uses `subscriptions/listen`. An older client uses
`resources/subscribe`. The server uses the stdio transport, so it has only one client.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import anyio.to_thread
from mcp import types
from mcp.server.subscriptions import InMemorySubscriptionBus, ListenHandler, ResourceUpdated
from mcp.shared.exceptions import MCPError

from obsbot_tiny2.service import ServiceError, SharedService

logger = logging.getLogger(__name__)

MIME_TYPE = "application/json"


@dataclass(frozen=True)
class _Resource:
    uri: str
    name: str
    title: str
    description: str
    method: str
    """The action that gives the content."""


RESOURCES = (
    _Resource("obsbot://status", "status", "Camera status",
              "The same content as get_status: the camera, the pose, the zoom, the focus, the exposure and the "
              "AI features that are on. A read opens the camera, but it does not move it.", "status"),
    _Resource("obsbot://presets", "presets", "Camera presets",
              "The same content as list_presets: the saved presets. A read opens the camera, but it does not "
              "move it.", "presets"),
    _Resource("obsbot://cameras", "cameras", "Connected cameras",
              "The same content as list_cameras: the connected OBSBOT cameras. A read does not open a camera.",
              "list_cameras"),
)
_RESOURCES_BY_URI = {resource.uri: resource for resource in RESOURCES}

_CHANGES = {
    "save_preset": ("obsbot://presets",),
    "delete_preset": ("obsbot://presets",),
    "select_camera": ("obsbot://status", "obsbot://presets", "obsbot://cameras"),
}
"""The resources that an action changes."""


def _unknown_resource(uri: str) -> MCPError:
    # The `MCPServer` class of the SDK uses the same code and data.
    return MCPError(types.INVALID_PARAMS, f"unknown resource {uri!r}", {"uri": uri})


class Resources:
    """The handlers of the resources for one server."""

    def __init__(self, service: SharedService) -> None:
        self._service = service
        self._bus = InMemorySubscriptionBus()
        # The subscriptions of a client that uses `resources/subscribe`.
        self._subscribed: set[str] = set()

    def handlers(self) -> dict[str, Any]:
        """The arguments for `mcp.server.Server`."""
        return {"on_list_resources": self._list, "on_read_resource": self._read,
                "on_subscribe_resource": self._subscribe, "on_unsubscribe_resource": self._unsubscribe,
                "on_subscriptions_listen": ListenHandler(self._bus)}

    async def notify_changes(self, context: Any, method: str) -> None:
        """Tell the client which resources the action `method` changed."""
        for uri in _CHANGES.get(method, ()):
            try:
                await self._bus.publish(ResourceUpdated(uri=uri))
                if uri in self._subscribed:
                    await context.session.send_resource_updated(uri)
            except Exception:  # The action is complete, so its result must not become an error.
                logger.exception("cannot tell the client that %s changed", uri)

    async def _list(self, context: Any, parameters: types.PaginatedRequestParams | None) -> types.ListResourcesResult:
        return types.ListResourcesResult(resources=[
            types.Resource(uri=resource.uri, name=resource.name, title=resource.title,
                           description=resource.description, mime_type=MIME_TYPE)
            for resource in RESOURCES])

    async def _read(self, context: Any, parameters: types.ReadResourceRequestParams) -> types.ReadResourceResult:
        resource = _RESOURCES_BY_URI.get(parameters.uri)
        if resource is None:
            raise _unknown_resource(parameters.uri)
        try:
            # A read can wait for the camera, so it must not run in the event loop.
            result = await anyio.to_thread.run_sync(self._service.call, resource.method, {})
        except ServiceError as error:
            raise MCPError(types.INTERNAL_ERROR, str(error)) from error
        except Exception:
            logger.exception("the read of the resource %s failed", resource.uri)
            raise MCPError(types.INTERNAL_ERROR, "the server has a defect; see the log of the server") from None
        contents = types.TextResourceContents(uri=resource.uri, mime_type=MIME_TYPE, text=json.dumps(result))
        return types.ReadResourceResult(contents=[contents])

    async def _subscribe(self, context: Any, parameters: types.SubscribeRequestParams) -> types.EmptyResult:
        if parameters.uri not in _RESOURCES_BY_URI:
            raise _unknown_resource(parameters.uri)
        self._subscribed.add(parameters.uri)
        return types.EmptyResult()

    async def _unsubscribe(self, context: Any, parameters: types.UnsubscribeRequestParams) -> types.EmptyResult:
        self._subscribed.discard(parameters.uri)
        return types.EmptyResult()
