"""Schedule of the energy scheduler of an edge."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from .exceptions import OpenEMSError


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
# component ID prefixes, the single ESS controller takes precedence
_ESS_CONTROLLERS = (
    ("ctrlEssSingle", _ESS_SINGLE_MODES),
    ("ctrlEssTimeOfUseTariff", _TIME_OF_USE_MODES),
)
_EVSE_CONTROLLER = "ctrlEvse"


@dataclass(frozen=True, kw_only=True)
class ScheduleHandler:
    """Plan of a single controller, mode as reported by the edge."""

    mode: int | None = None
    managed_consumption: float | None = None


@dataclass(frozen=True, kw_only=True)
class SchedulePeriod:
    """Period of the schedule. Powers in W, unknown values are None."""

    time: datetime
    # "history" or "prediction"
    type: str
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
    """Return the "from" parameter of getSchedule, at a full quarter hour in UTC.

    Raise ValueError for a time without time zone.
    """
    if start.utcoffset() is None:
        raise ValueError("The start of the schedule needs a time zone")
    start = start.astimezone(UTC)
    start = start.replace(minute=start.minute // 15 * 15, second=0, microsecond=0)
    return start.isoformat().replace("+00:00", "Z")


def parse_schedule(result: dict[str, Any]) -> list[SchedulePeriod]:
    """Parse the result of getSchedule, raise OpenEMSError if it is unexpected."""
    try:
        return [_parse_period(entry) for entry in result["data"]]
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        raise OpenEMSError("The edge returned an unexpected schedule") from err


def _parse_period(entry: dict[str, Any]) -> SchedulePeriod:
    values: dict[str, Any] = entry.get("_sum") or {}
    handlers = {
        handler["id"]: ScheduleHandler(
            mode=handler.get("mode"),
            managed_consumption=handler.get("managedConsumption"),
        )
        for handler in entry.get("eshs") or []
    }
    wallbox = [
        handler.managed_consumption
        for component_id, handler in handlers.items()
        if component_id.startswith(_EVSE_CONTROLLER)
        and handler.managed_consumption is not None
    ]
    return SchedulePeriod(
        time=datetime.fromisoformat(entry["timestamp"]),
        type=str(entry.get("type", "")).lower(),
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
    for prefix, modes in _ESS_CONTROLLERS:
        for component_id, handler in handlers.items():
            if component_id.startswith(prefix) and handler.mode is not None:
                return modes.get(handler.mode)
    return None
