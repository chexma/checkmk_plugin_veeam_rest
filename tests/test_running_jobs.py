"""Tests for the backup result while a job is running (GitHub issue #6).

Veeam reports lastRunFailed=true for objects of a running job although nothing
failed. The flag is only meaningful once the job has finished.
"""

import importlib.machinery
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from cmk.agent_based.v2 import Result, State

from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_backup_objects import (
    check_veeam_rest_backup_objects,
)
from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_vm_backup import (
    check_veeam_rest_vm_backup,
)

AGENT_PATH = Path(__file__).parent.parent / "plugins/veeam_rest/libexec/agent_veeam_rest"

YESTERDAY = "2026-10-30T23:10:00Z"
JOB_START = "2026-10-31T22:55:00Z"
DURING_JOB = "2026-10-31T23:01:00Z"


def _load_agent() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("agent_veeam_rest_run", str(AGENT_PATH))
    spec = importlib.util.spec_from_loader("agent_veeam_rest_run", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


agent = _load_agent()


class FakeAPI:
    """Two jobs, "primary" and "copy", each with one backup chain of the same name."""

    def __init__(self, primary: str = "Stopped", copy: str = "Stopped"):
        self.jobs = [
            {"id": f"job-{name}", "name": name, "status": status, "objectsCount": 9}
            | {"sessionId": f"session-{name}", "lastRun": JOB_START}
            for name, status in (("primary", primary), ("copy", copy))
        ]

    def get_job_states(self) -> list[dict]:
        return self.jobs

    def get_backup_info_map(self) -> dict[str, dict]:
        return {n: {"jobId": f"job-{n}", "jobName": n} for n in ("primary", "copy")}

    def get_backup_objects_for_backup(self, backup_id: str) -> list[dict]:
        return [{"id": "o1", "name": "VM1"}]


def _object(failed: bool = True, **extra: Any) -> dict:
    return {"id": "o1", "name": "VM1", "restorePointsCount": 5, "lastRunFailed": failed, **extra}


def _point(created: str, backup_id: str = "primary") -> dict:
    return {"name": "VM1", "backupId": backup_id, "creationTime": created}


def _enrich(
    api: FakeAPI,
    objects: list[dict],
    points: list[dict],
    tasks: list[dict] | None = None,
    run_results: dict | None = None,
) -> dict:
    (obj,) = agent.enrich_backup_objects(api, objects, "vbr", tasks, points, run_results)
    return obj


@pytest.mark.parametrize("status", ["Starting", "Running", "Stopping"])
def test_flag_of_a_running_job_is_no_failure(status):
    obj = _enrich(FakeAPI(primary=status), [_object()], [_point(YESTERDAY)])
    assert obj["lastRunFailed"] is False
    assert obj["jobRunning"] is True


@pytest.mark.parametrize("status", ["Stopped", "Inactive", "Enabled", "Idle"])
def test_failure_of_a_finished_job_is_kept(status):
    obj = _enrich(FakeAPI(primary=status), [_object()], [_point(YESTERDAY)])
    assert obj["lastRunFailed"] is True
    assert "jobRunning" not in obj


def test_failure_of_the_previous_run_is_kept_while_the_job_runs():
    run_results: dict = {}
    _enrich(FakeAPI(), [_object()], [_point(YESTERDAY)], run_results=run_results)
    running = FakeAPI(primary="Running")
    for _ in range(2):  # must survive several agent runs
        obj = _enrich(
            running, [_object(failed=False)], [_point(YESTERDAY)], run_results=run_results
        )
        assert obj["lastRunFailed"] is True


def test_restore_point_of_the_running_job_clears_a_previous_failure():
    run_results: dict = {}
    _enrich(FakeAPI(), [_object()], [_point(YESTERDAY)], run_results=run_results)
    points = [_point(YESTERDAY), _point(DURING_JOB)]
    obj = _enrich(FakeAPI(primary="Running"), [_object()], points, run_results=run_results)
    assert obj["lastRunFailed"] is False


def test_job_is_found_by_its_task_without_recent_restore_point():
    # Restore points older than "Fetch data from last" are not fetched
    tasks = [{"name": "VM1", "sessionId": "session-primary", "state": "Working", "endTime": None}]
    obj = _enrich(FakeAPI(primary="Running"), [_object()], [], tasks)
    assert obj["lastRunFailed"] is False


def test_running_task_without_end_time_next_to_a_finished_one():
    tasks = [
        {"name": "VM1", "sessionId": "old", "endTime": YESTERDAY},
        {"name": "VM1", "sessionId": "session-primary", "endTime": None},
    ]
    obj = _enrich(FakeAPI(primary="Running"), [_object()], [], tasks)
    assert obj["lastRunFailed"] is False


def test_same_object_in_two_chains_without_backup_id():
    # 1.3-rev1: the newest restore point is from the copy chain, the primary job runs
    objects = [_object(), _object(failed=False)]
    points = [_point(YESTERDAY), _point("2026-10-31T04:00:00Z", "copy")]
    obj = _enrich(FakeAPI(primary="Running"), objects, points)
    assert obj["lastRunFailed"] is False


def test_failure_of_the_other_chain_is_kept():
    # Since 1.3-rev2 the object names its chain: the copy job really failed
    objects = [_object(backupId="primary"), _object(backupId="copy")]
    points = [_point(YESTERDAY), _point(YESTERDAY, "copy")]
    obj = _enrich(FakeAPI(primary="Running"), objects, points)
    assert obj["lastRunFailed"] is True
    assert obj["jobRunning"] is True


def test_results_of_removed_objects_are_forgotten():
    run_results = {("gone", None): True}
    _enrich(FakeAPI(), [_object()], [_point(YESTERDAY)], run_results=run_results)
    assert run_results == {("o1", None): True}


def test_checks_show_that_the_job_is_running():
    obj = _object(failed=False, jobRunning=True)
    notice = Result(
        state=State.OK, notice="Backup job is running, showing the result of the previous run"
    )
    assert notice in list(check_veeam_rest_vm_backup("VM1", {}, obj))
    assert notice in list(check_veeam_rest_backup_objects("VM1", {}, {"VM1": obj}))
