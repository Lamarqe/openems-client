"""Schedule of the energy scheduler of an edge."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, NamedTuple

from .exceptions import OpenEMSError

if TYPE_CHECKING:
    from .openems import OpenEMSComponent


class EssMode(StrEnum):
    """Planned mode of the battery."""

    ZERO = "zero"
    GRID_BUY_LIMIT = "grid_buy_limit"
    GRID_SELL_LIMIT = "grid_sell_limit"
    EMERGENCY_CAPACITY_RESERVE = "emergency_capacity_reserve"
    FUSE_PROTECTION = "fuse_protection"
    BALANCING = "balancing"
    DELAY_DISCHARGE = "delay_discharge"
    CHARGE_FROM_GRID = "charge_from_grid"
    CHARGE_FROM_GRID_25 = "charge_from_grid_25"
    CHARGE_FROM_GRID_50 = "charge_from_grid_50"
    CHARGE_FROM_GRID_75 = "charge_from_grid_75"
    CHARGE_FROM_GRID_100 = "charge_from_grid_100"
    DELAY_CHARGE = "delay_charge"
    DISCHARGE_CONSUMPTION = "discharge_consumption"
    DISCHARGE_TO_GRID = "discharge_to_grid"
    LIMIT_CHARGE = "limit_charge"
    FORCE_CHARGE = "force_charge"
    FORCE_DISCHARGE = "force_discharge"
    PEAK_SHAVING = "peak_shaving"
    AVOID_GRID_SELL_LIMIT = "avoid_grid_sell_limit"


class PeriodType(StrEnum):
    """Type of a period of the schedule."""

    HISTORY = "history"
    PREDICTION = "prediction"


# fixed resolutions of the energy scheduler of OpenEMS
_PERIOD_DURATIONS = {
    PeriodType.HISTORY: timedelta(minutes=5),
    PeriodType.PREDICTION: timedelta(minutes=15),
}

# modes of the single ESS controller (EssMode of OpenEMS)
_ESS_SINGLE_MODES = {
    0: EssMode.ZERO,
    1: EssMode.GRID_BUY_LIMIT,
    2: EssMode.GRID_SELL_LIMIT,
    3: EssMode.EMERGENCY_CAPACITY_RESERVE,
    4: EssMode.FUSE_PROTECTION,
    10: EssMode.BALANCING,
    20: EssMode.DELAY_DISCHARGE,
    24: EssMode.CHARGE_FROM_GRID_25,
    25: EssMode.CHARGE_FROM_GRID_50,
    26: EssMode.CHARGE_FROM_GRID_75,
    27: EssMode.CHARGE_FROM_GRID_100,
    30: EssMode.DELAY_CHARGE,
    31: EssMode.DISCHARGE_CONSUMPTION,
    34: EssMode.DISCHARGE_TO_GRID,
    40: EssMode.LIMIT_CHARGE,
    50: EssMode.FORCE_CHARGE,
    51: EssMode.FORCE_DISCHARGE,
}
# modes of the Time-of-Use tariff controller (StateMachine of the controller)
_TIME_OF_USE_MODES = {
    0: EssMode.DELAY_DISCHARGE,
    1: EssMode.BALANCING,
    3: EssMode.CHARGE_FROM_GRID,
    4: EssMode.DISCHARGE_TO_GRID,
    5: EssMode.PEAK_SHAVING,
    6: EssMode.DELAY_CHARGE,
    7: EssMode.LIMIT_CHARGE,
    8: EssMode.AVOID_GRID_SELL_LIMIT,
    9: EssMode.DISCHARGE_CONSUMPTION,
    10: EssMode.FUSE_PROTECTION,
}
_ESS_SINGLE_FACTORY = "Ess.Controller.Single"
_TIME_OF_USE_FACTORY = "Controller.Ess.Time-Of-Use-Tariff"
_EVSE_FACTORY = "Evse.Controller.Single"


class _ModeSource(NamedTuple):
    """Channel of a controller which has the same enum as its schedule mode."""

    channel: str
    # None if the mode is not a mode of the battery
    ess_modes: dict[int, EssMode] | None = None


# by factory ID, the response does not name the channel
_MODE_SOURCES = {
    _ESS_SINGLE_FACTORY: _ModeSource("ActualMode", _ESS_SINGLE_MODES),
    _TIME_OF_USE_FACTORY: _ModeSource("StateMachine", _TIME_OF_USE_MODES),
    _EVSE_FACTORY: _ModeSource("ActualMode"),
}
# the single ESS controller takes precedence, as in the OpenEMS UI
_ESS_FACTORIES = (_ESS_SINGLE_FACTORY, _TIME_OF_USE_FACTORY)


@dataclass(frozen=True, kw_only=True)
class ScheduleHandler:
    """Plan of a single controller, mode as reported by the edge."""

    mode: int | None = None
    # option key of the mode channel of the controller, eg "surplus"
    mode_key: str | None = None
    # None if the component is not known
    factory_id: str | None = None
    managed_consumption: float | None = None


@dataclass(frozen=True, kw_only=True)
class SchedulePeriod:
    """Period of the schedule. Powers in W, unknown values are None."""

    time: datetime
    type: PeriodType
    # 5 minutes for the history, 15 minutes for predictions
    duration: timedelta
    pv_power: float | None
    consumption_power: float | None
    unmanaged_consumption_power: float | None
    grid_power: float | None
    # positive while discharging
    ess_discharge_power: float | None
    ess_soc: float | None
    ess_mode: EssMode | None
    wallbox_power: float | None
    # per kWh, in the currency of the edge
    grid_buy_price: float | None
    grid_sell_price: float | None
    # by component ID
    handlers: dict[str, ScheduleHandler]


def schedule_start(start: datetime) -> str:
    """Return the "from" parameter of getSchedule.

    The offset of "start" is kept: the edge determines the start of the day in it.
    It also rounds down to the quarter hour. Raise ValueError for a time without
    time zone.
    """
    if start.utcoffset() is None:
        raise ValueError("The start of the schedule needs a time zone")
    return start.isoformat()


def parse_schedule(
    result: dict[str, Any], components: Mapping[str, OpenEMSComponent]
) -> list[SchedulePeriod]:
    """Parse the result of getSchedule, raise OpenEMSError if it is unexpected.

    The components of the edge identify the controllers and name their modes.
    """
    try:
        return [_parse_period(entry, components) for entry in result["data"]]
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        raise OpenEMSError("The edge returned an unexpected schedule") from err


def _parse_handler(
    handler: dict[str, Any], component: OpenEMSComponent | None
) -> ScheduleHandler:
    mode = handler.get("mode")
    factory_id = component.factory_id if component else None
    mode_key = None
    source = _MODE_SOURCES.get(factory_id or "")
    if component and source and mode is not None:
        mode_key = component.option_key(source.channel, mode)
    return ScheduleHandler(
        mode=mode,
        mode_key=mode_key,
        factory_id=factory_id,
        managed_consumption=handler.get("managedConsumption"),
    )


def _parse_period(
    entry: dict[str, Any], components: Mapping[str, OpenEMSComponent]
) -> SchedulePeriod:
    values: dict[str, Any] = entry.get("_sum") or {}
    handlers = {
        handler["id"]: _parse_handler(handler, components.get(handler["id"]))
        for handler in entry.get("eshs") or []
    }
    wallbox = [
        handler.managed_consumption
        for handler in handlers.values()
        if handler.factory_id == _EVSE_FACTORY
        and handler.managed_consumption is not None
    ]
    period_type = PeriodType(str(entry["type"]).lower())
    return SchedulePeriod(
        time=datetime.fromisoformat(entry["timestamp"]),
        type=period_type,
        duration=_PERIOD_DURATIONS[period_type],
        pv_power=values.get("ProductionActivePower"),
        consumption_power=values.get("ConsumptionActivePower"),
        unmanaged_consumption_power=values.get("UnmanagedConsumptionActivePower"),
        grid_power=values.get("GridActivePower"),
        ess_discharge_power=values.get("EssDischargePower"),
        ess_soc=values.get("EssSoc"),
        ess_mode=_ess_mode(handlers),
        wallbox_power=sum(wallbox) if wallbox else None,
        grid_buy_price=_per_kwh(values.get("GridBuyPrice")),
        grid_sell_price=_per_kwh(values.get("GridSellPrice")),
        handlers=handlers,
    )


def _per_kwh(price: float | None) -> float | None:
    """Convert a price per MWh into a price per kWh."""
    return None if price is None else round(price / 1000, 5)


def _ess_mode(handlers: dict[str, ScheduleHandler]) -> EssMode | None:
    for factory_id in _ESS_FACTORIES:
        modes = _MODE_SOURCES[factory_id].ess_modes
        for handler in handlers.values():
            if modes and handler.factory_id == factory_id and handler.mode is not None:
                return modes.get(handler.mode)
    return None
