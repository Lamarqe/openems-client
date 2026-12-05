"""Tests for the helpers which are independent of openems and HA classes."""

import pytest

from openems_client.helpers import base_hostname, edge_identifier


@pytest.mark.parametrize(
    ("hostname", "multi_edge", "identifier"),
    [
        pytest.param("fems12345", False, "fems12345", id="single_edge"),
        pytest.param("fems12345", True, "fems12345", id="multi_edge_fems"),
        pytest.param("openems", True, "openems 0", id="multi_edge_openems"),
    ],
)
def test_edge_identifier(hostname: str, multi_edge: bool, identifier: str) -> None:
    """Only edges without a unique FEMS number get the edge ID on multi edge backends."""
    assert edge_identifier(hostname, "0", multi_edge) == identifier
    assert base_hostname(identifier) == hostname
