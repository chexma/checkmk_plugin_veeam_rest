"""Tests for the monitoring of job settings (GitHub issue #8)."""

import importlib.machinery
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from cmk.agent_based.v2 import Result, Service, State

from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_jobs import (
    check_plugin_veeam_rest_jobs,
    check_veeam_rest_jobs,
    discover_veeam_rest_jobs,
    parse_veeam_rest_jobs,
)

AGENT_PATH = Path(__file__).parent.parent / "plugins/veeam_rest/libexec/agent_veeam_rest"


def _load_agent() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("agent_veeam_rest_set", str(AGENT_PATH))
    spec = importlib.util.spec_from_loader("agent_veeam_rest_set", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


agent = _load_agent()

ALL_ON = {"enabled": True, "scheduled": True, "encrypted": True}


# --- Special agent -----------------------------------------------------------------


class FakeAPI:
    def __init__(self, jobs: list[dict] | None):
        self.jobs = jobs

    def get_jobs(self) -> list[dict]:
        if self.jobs is None:
            raise agent.VeeamAPIError("HTTP 500", status=500)
        return self.jobs


def _settings(job: dict) -> dict:
    (state,) = agent.add_job_settings(FakeAPI([{"id": "j1", **job}]), [{"id": "j1"}])
    return state["settings"]


ENCRYPTION = {"isEnabled": True, "encryptionPasswordId": "secret-id"}


@pytest.mark.parametrize(
    "job",
    [
        {"storage": {"advancedSettings": {"storageData": {"encryption": ENCRYPTION}}}},
        {"storage": {"advancedSettings": {"encryption": ENCRYPTION}}},  # Entra ID tenant
        {"target": {"advancedSettings": {"storageData": {"encryption": ENCRYPTION}}}},  # copy
        {"backupRepository": {"advancedSettings": {"storageData": {"encryption": ENCRYPTION}}}},
        {"encryption": ENCRYPTION},  # file backup copy
    ],
)
def test_encryption_is_found_for_all_job_types(job):
    assert _settings(job) == {"encrypted": True}


def test_settings_of_a_disabled_job_without_schedule():
    job = {"isDisabled": True, "schedule": {"runAutomatically": False}, "storage": None}
    assert _settings(job) == {"enabled": False, "scheduled": False}


def test_jobs_without_settings_are_kept():
    jobs = [{"id": "unknown", "name": "A"}]
    assert agent.add_job_settings(FakeAPI([]), jobs) == [{"id": "unknown", "name": "A"}]


def test_job_states_survive_a_failed_request():
    jobs = [{"id": "j1", "name": "A"}]
    assert agent.add_job_settings(FakeAPI(None), jobs) == [{"id": "j1", "name": "A"}]


# --- Check -------------------------------------------------------------------------


def _section(settings: dict | None, status: str = "Inactive") -> Any:
    job: dict[str, Any] = {"name": "J", "type": "BackupCopy", "status": status}
    if settings is not None:
        job["settings"] = settings
    return parse_veeam_rest_jobs([[json.dumps([job])]])


def _check(discovered: dict | None, current: dict | None, **params: Any) -> list[Result]:
    (service,) = discover_veeam_rest_jobs(_section(discovered))
    merged = {
        **(check_plugin_veeam_rest_jobs.check_default_parameters or {}),
        **service.parameters,
        **params,
    }
    status = "Disabled" if current and current.get("enabled") is False else "Inactive"
    results = check_veeam_rest_jobs("Backup Copy - J", merged, _section(current, status))
    return [r for r in results if isinstance(r, Result)]


def _worst(results: list[Result]) -> State:
    return State.worst(*(r.state for r in results))


def test_settings_are_stored_at_discovery():
    assert list(discover_veeam_rest_jobs(_section(ALL_ON))) == [
        Service(item="Backup Copy - J", parameters={"discovered_settings": ALL_ON})
    ]
    assert list(discover_veeam_rest_jobs(_section(None))) == [Service(item="Backup Copy - J")]


def test_unchanged_settings_are_ok_and_only_in_the_details():
    results = _check(ALL_ON, ALL_ON)
    assert _worst(results) is State.OK
    assert Result(state=State.OK, notice="Backup encryption: enabled") in results
    assert Result(state=State.OK, notice="Automatic schedule: enabled") in results


@pytest.mark.parametrize(
    "setting, text",
    [
        ("scheduled", "Automatic schedule: disabled (at discovery: enabled)"),
        ("encrypted", "Backup encryption: disabled (at discovery: enabled)"),
        ("enabled", "Job: disabled (at discovery: enabled)"),
    ],
)
def test_changed_setting_is_a_warning(setting, text):
    results = _check(ALL_ON, {**ALL_ON, setting: False})
    assert Result(state=State.WARN, summary=text) in results


def test_change_is_reported_in_both_directions():
    results = _check({**ALL_ON, "encrypted": False}, ALL_ON)
    text = "Backup encryption: enabled (at discovery: disabled)"
    assert Result(state=State.WARN, summary=text) in results


@pytest.mark.parametrize("name, state", [("ok", State.OK), ("crit", State.CRIT)])
def test_state_of_a_change_is_configurable(name, state):
    results = _check(ALL_ON, {**ALL_ON, "encrypted": False}, settings_change_state=name)
    assert _worst(results) is state


def test_service_discovered_before_the_update_does_not_alert():
    results = _check(None, {**ALL_ON, "encrypted": False})
    assert _worst(results) is State.OK
    assert Result(state=State.OK, notice="Backup encryption: disabled") in results


def test_missing_settings_do_not_alert():
    assert _worst(_check(ALL_ON, None)) is State.OK
