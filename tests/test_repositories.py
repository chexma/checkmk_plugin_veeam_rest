"""Tests for the repository and scale-out repository checks."""

from cmk.agent_based.v2 import Metric, Result, State

from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_repositories import (
    check_plugin_veeam_rest_repositories,
    check_veeam_rest_repositories,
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
