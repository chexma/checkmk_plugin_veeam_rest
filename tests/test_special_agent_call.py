"""Tests for the command line built by the server-side call."""

from collections.abc import Mapping
from typing import Any

import pytest
from cmk.server_side_calls.v1 import HostConfig, IPv4Config, Secret

from cmk_addons.plugins.veeam_rest.server_side_calls.special_agent import (
    special_agent_veeam_rest,
)


def _arguments(params: Mapping[str, Any]) -> list[str | Secret]:
    host = HostConfig(name="vbr", ipv4_config=IPv4Config(address="192.0.2.1"))
    base = {"username": "admin", "password": Secret(0)}
    (command,) = special_agent_veeam_rest({**base, **params}, host)
    return list(command.command_arguments)


@pytest.mark.parametrize("params", [{}, {"api_version": "auto"}])
def test_api_version_is_left_to_the_agent_by_default(params):
    assert "--api-version" not in _arguments(params)


def test_configured_api_version_is_passed():
    arguments = _arguments({"api_version": "rev2"})
    assert arguments[arguments.index("--api-version") + 1] == "1.3-rev2"
