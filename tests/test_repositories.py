"""Tests for the repository and scale-out repository checks."""

import json
from typing import Any

from cmk.agent_based.v2 import Metric, Result, Service, State

from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_repositories import (
    check_plugin_veeam_rest_repositories,
    check_plugin_veeam_rest_sobr_tiers,
    check_veeam_rest_repositories,
    check_veeam_rest_sobr_tiers,
    discover_veeam_rest_sobr_tiers,
    parse_veeam_rest_repositories,
)
from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_scaleout_repositories import (
    check_veeam_rest_scaleout_repositories,
)


def test_usage_metric_has_the_name_known_to_graphs_and_perfometer():
    section = {"Local - R1": {"name": "R1", "capacityGB": 100.0, "freeGB": 50.0}}
    params = check_plugin_veeam_rest_repositories.check_default_parameters
    assert params is not None
    results = list(check_veeam_rest_repositories("Local - R1", params, section))
    names = [r.name for r in results if isinstance(r, Metric)]
    assert "veeam_rest_repository_used_percent" in names
    assert "repository_used_percent" not in names


def test_enabled_sobr_tiers_are_shown():
    sobr = {
        "performanceTier": {"performanceExtents": [{"name": "E1", "status": ["Normal"]}]},
        "capacityTier": {"isEnabled": True},
        "archiveTier": {"isEnabled": True},
    }
    results = list(check_veeam_rest_scaleout_repositories("S1", {}, {"S1": sobr}))
    assert Result(state=State.OK, notice="Capacity tier: enabled") in results
    assert Result(state=State.OK, notice="Archive tier: enabled") in results


# --- Repositories without a capacity (object storage reports -1) -----------------------


def test_repository_without_capacity_shows_only_used_space():
    repo = {"name": "Vault", "capacityGB": -1.0, "freeGB": -1.0, "usedSpaceGB": 10.0}
    params = {"usage_levels": ("fixed", (80.0, 90.0)), "free_space_levels": ("fixed", (2.0, 1.0))}
    results = list(check_veeam_rest_repositories("R", params, {"R": repo}))
    assert results[:2] == [
        Result(state=State.OK, summary="Used: 10.7 GB, no capacity reported"),
        Metric("veeam_rest_repository_used", 10.0 * 1024**3),
    ]
    assert [r for r in results if isinstance(r, Metric)] == [results[1]]
    assert all(r.state is State.OK for r in results if isinstance(r, Result))


# --- SOBR tiers (GitHub issue #7) ------------------------------------------------------


def _extent(
    name: str, capacity: float, free: float, tier: str = "Performance", **extra: Any
) -> dict[str, Any]:
    details = {"membership": "SOBR1", "scaleOutRepositoryId": "s1", "extentType": tier}
    return {
        "name": name,
        "type": "LinuxHardened",
        "capacityGB": capacity,
        "freeGB": free,
        "usedSpaceGB": 5.0,
        "isOnline": True,
        "scaleOutRepositoryDetails": details,
        **extra,
    }


def _check_tier(
    *repos: dict[str, Any], item: str = "SOBR1 Performance", **params: Any
) -> tuple[list[tuple[State, str]], dict[str, float], str]:
    """Summaries with state, metrics and details of a tier."""
    section = parse_veeam_rest_repositories([[json.dumps(repos)]])
    assert section is not None
    defaults = check_plugin_veeam_rest_sobr_tiers.check_default_parameters or {}
    results = list(check_veeam_rest_sobr_tiers(item, {**defaults, **params}, section))
    return (
        [(r.state, r.summary) for r in results if isinstance(r, Result) and r.summary],
        {r.name: r.value for r in results if isinstance(r, Metric)},
        "\n".join(r.details for r in results if isinstance(r, Result)),
    )


def test_one_service_per_sobr_and_tier():
    repos = [
        _extent("E1", 100, 50),
        _extent("E2", 100, 50),
        _extent("S3", -1, -1, tier="Capacity"),
        {"name": "Standalone", "type": "WinLocal"},
    ]
    section = parse_veeam_rest_repositories([[json.dumps(repos)]])
    assert section is not None
    assert list(discover_veeam_rest_sobr_tiers(section)) == [
        Service(item="SOBR1 Performance"),
        Service(item="SOBR1 Capacity"),
    ]


def test_tier_adds_up_its_extents():
    # Extents of other tiers do not count
    summaries, metrics, details = _check_tier(
        _extent("E1", 100, 10), _extent("E2", 300, 190), _extent("S3", 900, 900, tier="Capacity")
    )
    assert summaries == [
        (State.OK, "Used: 50.00%"),
        (State.OK, "Capacity: 429 GB, Free: 215 GB"),
        (State.OK, "Extents: 2"),
    ]
    assert metrics == {
        "veeam_rest_repository_used_percent": 50.0,
        "veeam_rest_repository_capacity": 400 * 1024**3,
        "veeam_rest_repository_free": 200 * 1024**3,
        "veeam_rest_repository_used": 200 * 1024**3,
    }
    assert "E1: Used: 90.00%, Free: 10.7 GB" in details


def test_levels_apply_to_the_tier_not_to_a_single_extent():
    full = _extent("E1", 100, 0)
    assert _check_tier(full, _extent("E2", 300, 300))[0][0][0] is State.OK
    assert _check_tier(full, _extent("E2", 100, 30))[0][0][0] is State.WARN
    assert _check_tier(full, _extent("E2", 100, 10))[0][0][0] is State.CRIT


def test_free_space_levels_apply_to_the_tier():
    levels = ("fixed", (30.0 * 1024**3, 15.0 * 1024**3))
    summaries, _metrics, _details = _check_tier(
        _extent("E1", 1000, 10), _extent("E2", 10, 10), usage_levels=None, free_space_levels=levels
    )
    assert [state for state, text in summaries if text.startswith("Free:")] == [State.WARN]


def test_offline_extent_is_left_out_and_reported():
    summaries, metrics, _details = _check_tier(
        _extent("E1", 100, 50), _extent("E2", 0, 0, isOnline=False)
    )
    assert (State.WARN, "Extents: 2, offline: E2") in summaries
    assert metrics["veeam_rest_repository_capacity"] == 100 * 1024**3


def test_tier_with_all_extents_offline_is_critical():
    summaries, metrics, _details = _check_tier(_extent("E1", 100, 50, isOnline=False))
    assert summaries == [(State.CRIT, "Extents: 1, offline: E1")]
    assert metrics == {}


def test_object_storage_tier_shows_only_used_space():
    summaries, metrics, _details = _check_tier(
        _extent("A", -1, -1, tier="Capacity"),
        _extent("B", -1, -1, tier="Capacity"),
        item="SOBR1 Capacity",
    )
    assert summaries == [
        (State.OK, "Used: 10.7 GB, no capacity reported"),
        (State.OK, "Extents: 2"),
    ]
    assert metrics == {"veeam_rest_repository_used": 10 * 1024**3}


def test_vanished_tier_yields_nothing():
    assert _check_tier(_extent("E1", 100, 50), item="SOBR2 Performance") == ([], {}, "")
