"""Helper methods which are independent of openems and HA classes."""

import asyncio
import contextlib
import re
from typing import Any
import uuid

from yarl import URL

from .const import CONN_TYPES, ConnectionType

SNAKE_REPLACE_PATTERN = re.compile(r"[^-a-zA-Z0-9]")
# FENECON names each FEMS by its unique FEMS number
FEMS_HOSTNAME = re.compile(r"fems\d+")


def edge_identifier(hostname: str, edge_id: str, multi_edge: bool) -> str:
    """Return the identifier of an edge: its hostname, plus the edge ID if needed.

    Several edges of a multi edge backend may keep the same default hostname, the
    edge ID keeps their identifiers apart ("<hostname> <edge id>"). A FEMS is named by
    its unique FEMS number, so its identifier is the same on every connection type.
    """
    if multi_edge and not FEMS_HOSTNAME.fullmatch(hostname):
        return f"{hostname} {edge_id}"
    return hostname


def base_hostname(identifier: str) -> str:
    """Return the hostname of an edge identifier, without the edge ID.

    See edge_identifier, hostnames contain no spaces.
    """
    return identifier.split(" ", 1)[0]


def connection_url(type: str, host: str | None = None) -> URL:
    "Construct URL for the given type and host."
    default_params: ConnectionType = CONN_TYPES[type]
    if not (url_host := default_params["host"]):
        url_host = host
    return URL.build(
        scheme=default_params["scheme"],
        host="" if url_host is None else url_host,
        port=default_params["port"],
        path=default_params["path"],
    )


async def cancel_task(task: asyncio.Task[Any] | None) -> None:
    """Cancel the task and wait until it has finished."""
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def wrap_jsonrpc(method: str, **params: Any) -> dict[str, Any]:
    """Wrap a method call with parameters into a jsonrpc call."""
    return {
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
        "id": str(uuid.uuid4()),
    }


def to_snake_case(name: str) -> str:
    """Convert given name to snake_case."""
    name = SNAKE_REPLACE_PATTERN.sub("_", name).lower()
    return re.sub(r"[_-]{2,}", "_", name).strip("-_")


_TRUE_VALUES = ("1", "true", "on", "yes", "enable")
_FALSE_VALUES = ("0", "false", "off", "no", "disable")


def to_bool(value: Any) -> bool:
    """Convert booleans, 0/1 and strings like "on"/"off" to bool, else ValueError."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        if value.lower() in _TRUE_VALUES:
            return True
        if value.lower() in _FALSE_VALUES:
            return False
    raise ValueError(f"Invalid boolean: {value}")
