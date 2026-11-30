"""Tests for the test helpers, which run a real backend on a FakeConnection."""

from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import MagicMock

import pytest

from openems_client.exceptions import OpenEMSConnectionError
from openems_client.model import ChannelKind
from openems_client.openems import OpenEMSBackend
from openems_client.testing import EdgeRequest, FakeConnection

COMPONENTS: dict[str, Any] = {
    "_host": {"Hostname": "fems1", "properties": {}, "channels": []},
    "meter0": {
        "properties": {},
        "channels": [
            {"id": "ActivePower", "type": "INTEGER", "unit": "W", "accessMode": "RO"}
        ],
    },
}


@pytest.fixture
async def backend() -> AsyncGenerator[OpenEMSBackend]:
    """Return a started backend on a fake connection."""
    backend = OpenEMSBackend(FakeConnection(edge_id="0"), "0", False, COMPONENTS)
    backend.start()
    yield backend
    await backend.stop()


def _fake(backend: OpenEMSBackend) -> FakeConnection:
    assert isinstance(backend.connection, FakeConnection)
    return backend.connection


async def test_push_current_data_and_lose_connection(backend: OpenEMSBackend) -> None:
    """Channel data updates the channels, a lost connection makes them unavailable."""
    connection = _fake(backend)
    meter = backend.the_edge.components["meter0"]
    channel = meter.channels_of(ChannelKind.SENSOR)[0]
    channel.add_listener(MagicMock())

    connection.push_current_data({"meter0/ActivePower": 1500})
    assert channel.value == 1500
    assert channel.available

    connection.lose_connection()
    assert not channel.available
    assert not connection.rpc_server.connected

    connection.push_current_data({"meter0/ActivePower": 1600})
    assert channel.value == 1600
    assert channel.available


async def test_reject_login() -> None:
    """A rejected login calls the callback passed to backend.start()."""
    connection = FakeConnection()
    backend = OpenEMSBackend(connection, "0", False, COMPONENTS)
    auth_failed = MagicMock()
    backend.start(auth_failed_callback=auth_failed)

    connection.reject_login()

    auth_failed.assert_called_once()
    await backend.stop()


async def test_requests_and_results(backend: OpenEMSBackend) -> None:
    """Requests are recorded, results and errors are returned as configured."""
    connection = _fake(backend)
    edge = backend.the_edge
    connection.set_result("getSystemUpdateState", {"updated": {"version": "2026.11.1"}})

    state = await edge.get_system_update_state()

    assert state.installed_version == "2026.11.1"
    assert connection.requests[-1] == EdgeRequest(
        method="getSystemUpdateState", params={}
    )

    connection.set_result("getSystemUpdateState", OpenEMSConnectionError("down"))
    with pytest.raises(OpenEMSConnectionError):
        await edge.get_system_update_state()


async def test_stop() -> None:
    """Stopping the backend closes the connection."""
    connection = FakeConnection()
    backend = OpenEMSBackend(connection, "0", False, COMPONENTS)
    backend.start()

    await backend.stop()

    assert connection.stopped
    assert not connection.rpc_server.connected
