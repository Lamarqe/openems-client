"""Tests for the schedule of the energy scheduler."""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from openems_client.exceptions import OpenEMSConnectionError, OpenEMSError
from openems_client.helpers import to_snake_case
from openems_client.openems import OpenEMSBackend, OpenEMSComponent
from openems_client.schedule import EssMode, PeriodType, parse_schedule, schedule_start
from openems_client.testing import FakeConnection

# custom component IDs, the controllers are found by their factory ID
ESS = "battery_control"
TARIFF = "tariff"
EVSE = "garage"
PERIOD: dict[str, Any] = {
    "timestamp": "2026-12-24T01:30:00Z",
    "type": "PREDICTION",
    "_sum": {"GridBuyPrice": 203.8, "ConsumptionActivePower": 11544},
    "eshs": [
        {"id": ESS, "mode": 25},
        {"id": EVSE, "mode": 2, "managedConsumption": 11040},
    ],
}


def _controller(
    factory_id: str, channel: str, options: dict[str, int]
) -> dict[str, Any]:
    return {
        "factoryId": factory_id,
        "properties": {},
        "channels": [
            {
                "id": channel,
                "category": "ENUM",
                "type": "INTEGER",
                "accessMode": "RO",
                "unit": "",
                "options": options,
            }
        ],
    }


COMPONENTS: dict[str, Any] = {
    "_host": {"Hostname": "fems1", "properties": {}, "channels": []},
    ESS: _controller(
        "Ess.Controller.Single",
        "ActualMode",
        {"Undefined": -1, "Balancing": 10, "Charge from Grid (50%)": 25, "New": 99},
    ),
    TARIFF: _controller(
        "Controller.Ess.Time-Of-Use-Tariff",
        "StateMachine",
        {"Delay Discharge": 0, "Charge Grid": 3},
    ),
    EVSE: _controller(
        "Evse.Controller.Single", "ActualMode", {"Zero": 0, "Surplus": 2}
    ),
}


def _backend() -> OpenEMSBackend:
    return OpenEMSBackend(FakeConnection(edge_id="0"), "0", False, COMPONENTS)


def _components() -> dict[str, OpenEMSComponent]:
    return _backend().the_edge.components


async def test_get_schedule() -> None:
    """The request keeps the offset of the start, the periods are parsed."""
    backend = _backend()
    connection = backend.connection
    assert isinstance(connection, FakeConnection)
    connection.set_result("getSchedule", {"data": [PERIOD]})

    start = datetime(2026, 12, 23, 21, 44, 12, tzinfo=timezone(timedelta(hours=1)))
    (period,) = await backend.the_edge.get_energy_schedule(start)

    assert connection.requests[-1].method == "getSchedule"
    assert connection.requests[-1].params == {"from": "2026-12-23T21:44:12+01:00"}
    assert period.time == datetime(2026, 12, 24, 1, 30, tzinfo=UTC)
    assert period.type is PeriodType.PREDICTION
    assert period.duration == timedelta(minutes=15)
    assert period.ess_mode is EssMode.CHARGE_FROM_GRID_50
    assert period.consumption_power == 11544
    assert period.wallbox_power == 11040
    assert period.grid_buy_price == 0.2038
    assert period.pv_power is None
    assert period.handlers[EVSE].mode_key == "surplus"
    assert period.handlers[ESS].mode_key == to_snake_case("Charge from Grid (50%)")


async def test_get_schedule_error() -> None:
    """Errors of the request are passed on."""
    backend = _backend()
    connection = backend.connection
    assert isinstance(connection, FakeConnection)
    connection.set_result("getSchedule", OpenEMSConnectionError("lost"))

    with pytest.raises(OpenEMSConnectionError):
        await backend.the_edge.get_energy_schedule(datetime.now(UTC))


@pytest.mark.parametrize(
    ("component_id", "mode", "expected", "mode_key"),
    [
        (TARIFF, 0, EssMode.DELAY_DISCHARGE, "delay_discharge"),
        (TARIFF, 3, EssMode.CHARGE_FROM_GRID, "charge_grid"),
        # a mode missing in EssMode is still named
        (ESS, 99, None, "new"),
        (ESS, -1, None, None),
        # the default component ID alone says nothing
        ("ctrlEssSingle0", 10, None, None),
    ],
)
def test_ess_mode(
    component_id: str, mode: int, expected: EssMode | None, mode_key: str | None
) -> None:
    """Modes depend on the controller, unknown ones are None."""
    result = {"data": [PERIOD | {"eshs": [{"id": component_id, "mode": mode}]}]}
    (period,) = parse_schedule(result, _components())
    assert period.ess_mode is expected
    assert period.handlers[component_id].mode_key == mode_key
    assert period.wallbox_power is None


def test_single_controller_takes_precedence() -> None:
    """With both ESS controllers the single controller decides."""
    eshs = [{"id": TARIFF, "mode": 0}, {"id": ESS, "mode": 10}]
    (period,) = parse_schedule({"data": [PERIOD | {"eshs": eshs}]}, _components())
    assert period.ess_mode is EssMode.BALANCING


def test_history_period() -> None:
    """History periods last 5 minutes."""
    result = {"data": [PERIOD | {"type": "HISTORY"}]}
    (period,) = parse_schedule(result, _components())
    assert period.type is PeriodType.HISTORY
    assert period.duration == timedelta(minutes=5)


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"data": [{}]},
        {"data": None},
        # the type is required, like the timestamp
        {"data": [{"timestamp": "2026-12-24T01:30:00Z"}]},
        {"data": [PERIOD | {"type": "FUTURE"}]},
    ],
)
def test_unexpected_schedule(result: dict[str, Any]) -> None:
    """An unexpected result raises an OpenEMSError."""
    with pytest.raises(OpenEMSError):
        parse_schedule(result, {})


def test_start_without_time_zone() -> None:
    """A time without time zone is rejected."""
    with pytest.raises(ValueError, match="time zone"):
        schedule_start(datetime(2026, 12, 23, 20, 0))
