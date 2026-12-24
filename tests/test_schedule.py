"""Tests for the schedule of the energy scheduler."""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from openems_client.exceptions import OpenEMSConnectionError, OpenEMSError
from openems_client.openems import OpenEMSBackend
from openems_client.schedule import EssMode, parse_schedule, schedule_start
from openems_client.testing import FakeConnection

PERIOD: dict[str, Any] = {
    "timestamp": "2026-12-24T01:30:00Z",
    "type": "PREDICTION",
    "_sum": {"GridBuyPrice": 203.8, "ConsumptionActivePower": 11544},
    "eshs": [
        {"id": "ctrlEssSingle0", "mode": 25},
        {"id": "ctrlEvseSingle0", "mode": 2, "managedConsumption": 11040},
    ],
}


def _backend() -> OpenEMSBackend:
    components = {"_host": {"Hostname": "fems1", "properties": {}, "channels": []}}
    return OpenEMSBackend(FakeConnection(edge_id="0"), "0", False, components)


async def test_get_schedule() -> None:
    """The request starts at a quarter hour, the periods are parsed."""
    backend = _backend()
    connection = backend.connection
    assert isinstance(connection, FakeConnection)
    connection.set_result("getSchedule", {"data": [PERIOD]})

    start = datetime(2026, 12, 23, 21, 44, 12, tzinfo=timezone(timedelta(hours=1)))
    (period,) = await backend.the_edge.get_schedule(start)

    assert connection.requests[-1].method == "getSchedule"
    assert connection.requests[-1].params == {"from": "2026-12-23T20:30:00Z"}
    assert period.time == datetime(2026, 12, 24, 1, 30, tzinfo=UTC)
    assert period.type == "prediction"
    assert period.ess_mode is EssMode.CHARGE_FROM_GRID_50
    assert period.consumption_power == 11544
    assert period.wallbox_power == 11040
    assert period.grid_buy_price == 0.2038
    assert period.pv_power is None
    assert period.handlers["ctrlEvseSingle0"].mode == 2


async def test_get_schedule_error() -> None:
    """Errors of the request are passed on."""
    backend = _backend()
    connection = backend.connection
    assert isinstance(connection, FakeConnection)
    connection.set_result("getSchedule", OpenEMSConnectionError("lost"))

    with pytest.raises(OpenEMSConnectionError):
        await backend.the_edge.get_schedule(datetime.now(UTC))


@pytest.mark.parametrize(
    ("component_id", "mode", "expected"),
    [
        ("ctrlEssTimeOfUseTariff0", 0, EssMode.DELAY_DISCHARGE),
        ("ctrlEssTimeOfUseTariff0", 3, EssMode.CHARGE_FROM_GRID),
        ("ctrlEssSingle0", 99, None),
        ("ctrlOther0", 10, None),
    ],
)
def test_ess_mode(component_id: str, mode: int, expected: EssMode | None) -> None:
    """Modes depend on the controller, unknown ones are None."""
    result = {"data": [PERIOD | {"eshs": [{"id": component_id, "mode": mode}]}]}
    (period,) = parse_schedule(result)
    assert period.ess_mode is expected
    assert period.wallbox_power is None


@pytest.mark.parametrize("result", [{}, {"data": [{}]}, {"data": None}])
def test_unexpected_schedule(result: dict[str, Any]) -> None:
    """An unexpected result raises an OpenEMSError."""
    with pytest.raises(OpenEMSError):
        parse_schedule(result)


def test_start_without_time_zone() -> None:
    """A time without time zone is rejected."""
    with pytest.raises(ValueError, match="time zone"):
        schedule_start(datetime(2026, 12, 23, 20, 0))
