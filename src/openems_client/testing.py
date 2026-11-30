"""Run a real OpenEMSBackend in tests, without an OpenEMS system.

The backend classifies the channels of the edge configuration as usual, while a
FakeConnection takes the place of the websocket connection:

    connection = FakeConnection(edge_id="0")
    backend = OpenEMSBackend(connection, "0", False, components)
    backend.start()
    connection.push_current_data({"_sum/GridActivePower": 1500})

Only the methods of this module are meant for tests, the attributes the backend
uses on the connection may change with any release.
"""

from collections.abc import Callable
from dataclasses import dataclass
import time
from typing import Any

import aiohttp

from .connection import OpenEMSWebSocketConnection
from .const import CONN_TYPE_DIRECT_EDGE
from .helpers import connection_url

_COMPONENT_JSON_API = "componentJsonApi"


@dataclass(frozen=True, kw_only=True)
class EdgeRequest:
    """A request sent to the edge.

    For requests to a component (componentJsonApi), method and params are the ones
    of the request to the component, eg updateComponentConfig.
    """

    method: str
    params: dict[str, Any]


class _FakeRpcServer:
    """Stand-in for the jsonrpc websocket server of the connection.

    Like jsonrpc_base, assigning edgeRpc registers the handler for requests of the
    edge, while calling edgeRpc sends a request to the edge.
    """

    def __init__(self, connection: FakeConnection) -> None:
        object.__setattr__(self, "_connection", connection)
        object.__setattr__(self, "_handler", None)
        self.connected = True

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "edgeRpc":
            object.__setattr__(self, "_handler", value)
        else:
            object.__setattr__(self, name, value)

    def __getattr__(self, name: str) -> Any:
        if name == "edgeRpc":
            return self._connection._answer  # noqa: SLF001
        raise AttributeError(name)

    async def subscribeEdges(self, **kwargs: Any) -> None:
        """Accept the subscription of the edges."""


class FakeConnection(OpenEMSWebSocketConnection):
    """Connection of a backend in tests, it answers requests without a system."""

    def __init__(
        self,
        *,
        edge_id: str = "0",
        conn_type: str = CONN_TYPE_DIRECT_EDGE,
        host: str = "192.0.2.1",
        username: str = "x",
        password: str = "user",
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        """Create the connection, connected and answering with empty results."""
        # no websocket is created, so the connection does not call its base class
        self.conn_url = connection_url(conn_type, host)
        self.conn_type = conn_type
        self.username = username
        self.password = password
        self.session = session
        self.rpc_server = _FakeRpcServer(self)
        self.rpc_server_task = None
        self._reconnect_task = None
        self._last_data_received = time.time()
        self._receiving_data = True
        self.edge_id = edge_id
        # requests sent to the edge, in their order
        self.requests: list[EdgeRequest] = []
        # True after the backend was stopped
        self.stopped = False
        self._results: dict[str, Any] = {}
        self._connection_lost_callback: Callable[[], None] | None = None
        self._auth_failed_callback: Callable[[], None] | None = None

    def set_result(self, method: str, result: Any) -> None:
        """Answer requests with the given method, raise the result if it is an exception.

        For requests to a component, method is the one of the request to the
        component, eg getSystemUpdateState. Other requests are answered with {}.
        """
        self._results[method] = result

    def push_current_data(self, data: dict[str, Any]) -> None:
        """Send channel values, like the edge does for the subscribed channels.

        Data only arrives on a working connection, so it is connected afterwards.
        """
        self.rpc_server.connected = True
        self.rpc_server._handler(  # noqa: SLF001
            edgeId=self.edge_id, payload={"method": "currentData", "params": data}
        )

    def lose_connection(self) -> None:
        """Report a lost connection, like the reconnect logic does."""
        self.rpc_server.connected = False
        if self._connection_lost_callback is not None:
            self._connection_lost_callback()

    def reject_login(self) -> None:
        """Report a rejected login of a reconnect, the reconnects stop then."""
        if self._auth_failed_callback is not None:
            self._auth_failed_callback()

    def enable_reconnect(
        self,
        connection_lost_callback: Callable[[], None],
        auth_failed_callback: Callable[[], None] | None = None,
    ) -> None:
        """Store the callbacks, lose_connection and reject_login call them."""
        self._connection_lost_callback = connection_lost_callback
        self._auth_failed_callback = auth_failed_callback

    async def stop(self) -> None:
        """Close the connection."""
        self.stopped = True
        self.rpc_server.connected = False

    async def _answer(self, edgeId: str, payload: dict[str, Any]) -> dict[str, Any]:
        request = payload
        if payload["method"] == _COMPONENT_JSON_API:
            request = payload["params"]["payload"]
        method: str = request["method"]
        self.requests.append(
            EdgeRequest(method=method, params=request.get("params", {}))
        )
        result = self._results.get(method, {})
        if isinstance(result, Exception):
            raise result
        return {"payload": {"result": result}}
