"""Tests for the backup object pipeline of the special agent and the piggyback check."""

import importlib.machinery
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

from cmk.agent_based.v2 import Result, State

from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_vm_backup import (
    check_veeam_rest_vm_backup,
)
from cmk_addons.plugins.veeam_rest.lib import parse_backup_records

AGENT_PATH = Path(__file__).parent.parent / "plugins/veeam_rest/libexec/agent_veeam_rest"


def _load_agent() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("agent_veeam_rest_bo", str(AGENT_PATH))
    spec = importlib.util.spec_from_loader("agent_veeam_rest_bo", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


agent = _load_agent()


class FakeAPI:
    def __init__(
        self,
        chains: dict[str, list[dict]] | None = None,
        backups: dict[str, dict] | None = None,
        jobs: list[dict] | None = None,
        sessions: dict[str, dict] | None = None,
    ):
        self.chains = chains or {}
        self.backups = backups or {}
        self.jobs = jobs or []
        self.sessions = sessions or {}
        self.session_requests: list[str] = []

    def get_backup_objects_for_backup(self, backup_id: str) -> list[dict]:
        if backup_id not in self.chains:
            raise agent.VeeamAPIError("not found", status=404)
        return self.chains[backup_id]

    def get_backup_info_map(self) -> dict[str, dict]:
        return self.backups

    def get_job_states(self) -> list[dict]:
        return self.jobs

    def get_session(self, session_id: str) -> dict:
        self.session_requests.append(session_id)
        return self.sessions[session_id]


def _rp(name: str, backup_id: str, created: str, malware: str = "Clean", **extra: Any) -> dict:
    return {
        "id": f"rp-{name}-{created}",
        "name": name,
        "backupId": backup_id,
        "creationTime": created,
        "malwareStatus": malware,
        **extra,
    }


# --- Attribution of restore points ------------------------------------------------


def test_single_object_chain_ignores_restore_point_name():
    # Linux agent: restore point named by IP, object by host name
    objects = [{"id": "o1", "name": "linux01", "platformId": "p"}]
    api = FakeAPI(chains={"b1": [{"id": "o1", "name": "linux01"}]})
    points = [_rp("10.0.0.5", "b1", "2026-10-08T01:00:00Z")]
    assert agent.group_restore_points_by_object(api, objects, points) == {"o1": points}


def test_shared_chain_uses_name_without_id_suffix():
    objects = [{"id": "o1", "name": "\\\\fs\\share1"}, {"id": "o2", "name": "\\\\fs\\share2"}]
    api = FakeAPI(chains={"b1": objects})
    p1 = _rp("\\\\fs\\share1 Id: 1", "b1", "2026-10-08T01:00:00Z")
    p2 = _rp("\\\\fs\\share2 Id: 2", "b1", "2026-10-08T01:00:00Z")
    assert agent.group_restore_points_by_object(api, objects, [p1, p2]) == {
        "o1": [p1],
        "o2": [p2],
    }


def test_unresolvable_chain_falls_back_to_name():
    objects = [{"id": "o1", "name": "VM1", "platformId": "p"}]
    points = [_rp("vm1", "unknown", "2026-10-08T01:00:00Z", platformId="p")]
    assert agent.group_restore_points_by_object(FakeAPI(), objects, points) == {"o1": points}


def test_chain_object_with_other_id_is_mapped_by_name():
    objects = [{"id": "o1", "name": "VM1"}]
    api = FakeAPI(chains={"b1": [{"id": "other", "name": "VM1"}]})
    points = [_rp("VM1", "b1", "2026-10-08T01:00:00Z")]
    assert agent.group_restore_points_by_object(api, objects, points) == {"o1": points}


# --- Enrichment, merge and session fallback ------------------------------------------


def test_same_machine_in_two_chains_is_merged():
    objects = [
        {"id": "primary", "name": "VM1", "restorePointsCount": 14, "lastRunFailed": False},
        {"id": "copy", "name": "vm1", "restorePointsCount": 30, "lastRunFailed": False},
    ]
    api = FakeAPI(
        chains={"b-primary": [objects[0]], "b-copy": [objects[1]]},
        backups={
            "b-primary": {"jobId": "j1", "jobName": "Primary"},
            "b-copy": {"jobId": "j2", "jobName": "Copy"},
        },
    )
    points = [
        _rp("VM1", "b-primary", "2026-10-08T22:00:00Z"),
        _rp("VM1", "b-primary", "2026-10-01T22:00:00Z", malware="Infected"),
        _rp("VM1", "b-copy", "2026-10-08T04:00:00Z"),
    ]
    result = agent.enrich_backup_objects(api, objects, "vbr", None, points)
    assert len(result) == 1
    merged = result[0]
    assert merged["id"] == "primary"  # holds the newest restore point
    assert merged["jobName"] == "Primary"
    assert merged["latestRestorePoint"]["creationTime"] == "2026-10-08T22:00:00Z"
    assert merged["restorePointsCount"] == 30
    assert merged["worstMalwareStatus"] == "Infected"


def _agent_backup_setup(objects_count: int, result: str) -> tuple[FakeAPI, list[dict], list]:
    objects = [{"id": "o1", "name": "WIN01", "type": "Computer", "restorePointsCount": 5}]
    api = FakeAPI(
        chains={"b1": objects},
        backups={"b1": {"jobId": "j1", "jobName": "Agent WIN01"}},
        jobs=[
            {
                "id": "j1",
                "name": "Agent WIN01",
                "objectsCount": objects_count,
                "sessionId": "s1",
                "status": "Enabled",
            }
        ],
        sessions={
            "s1": {
                "state": "Stopped",
                "creationTime": "2026-10-08T22:00:00Z",
                "endTime": "2026-10-08T22:30:00Z",
                "result": {"result": result, "message": "VSS failed"},
            }
        },
    )
    return api, objects, [_rp("WIN01", "b1", "2026-10-08T22:10:00Z")]


def test_agent_backup_gets_result_from_job_session():
    api, objects, points = _agent_backup_setup(objects_count=1, result="Warning")
    (obj,) = agent.enrich_backup_objects(api, objects, "vbr", [], points)
    assert obj["taskData"]["source"] == "jobSession"
    assert obj["taskData"]["durationSeconds"] == 1800
    assert obj["warningInfo"] == {
        "warningMessage": "VSS failed",
        "warningTitle": "Agent WIN01",
        "jobName": "Agent WIN01",
        "severity": "Warning",
    }


def test_job_with_several_objects_is_not_attributed():
    api, objects, points = _agent_backup_setup(objects_count=3, result="Failed")
    (obj,) = agent.enrich_backup_objects(api, objects, "vbr", [], points)
    assert "taskData" not in obj
    assert "warningInfo" not in obj
    assert api.session_requests == []


def test_task_data_takes_precedence_over_job_session():
    api, objects, points = _agent_backup_setup(objects_count=1, result="Failed")
    tasks = [{"name": "WIN01", "endTime": "2026-10-08T22:30:00Z", "result": {"result": "Success"}}]
    (obj,) = agent.enrich_backup_objects(api, objects, "vbr", tasks, points)
    assert "source" not in obj["taskData"]
    assert api.session_requests == []


# --- Piggyback section of several backup servers --------------------------------------


def _record(created: str, count: int, **extra: Any) -> list[str]:
    record = {
        "name": "VM1",
        "restorePointsCount": count,
        "latestRestorePoint": {"creationTime": created, "malwareStatus": "Clean"},
        **extra,
    }
    return [json.dumps(record)]


def test_parse_merges_records_of_several_servers():
    section = parse_backup_records(
        [
            _record("2026-10-08T22:00:00Z", 14, backupServer="vbr1"),
            _record(
                "2026-10-07T22:00:00Z",
                30,
                backupServer="vbr2",
                lastRunFailed=True,
                worstMalwareStatus="Suspicious",
            ),
        ]
    )
    assert section is not None
    assert section["backupServer"] == "vbr1"
    assert section["restorePointsCount"] == 30
    assert section["lastRunFailed"] is True
    assert section["worstMalwareStatus"] == "Suspicious"


def test_parse_single_record():
    section = parse_backup_records([_record("2026-10-08T22:00:00Z", 14)])
    assert section is not None and section["restorePointsCount"] == 14


def test_check_shows_older_malware_finding_and_job_session():
    section = parse_backup_records(
        [
            _record(
                "2026-10-08T22:00:00Z",
                14,
                worstMalwareStatus="Infected",
                taskData={"source": "jobSession", "result": {"result": "Success"}},
            )
        ]
    )
    assert section is not None
    results = [
        r
        for r in check_veeam_rest_vm_backup("VM1", {"malware_status_states": {}}, section)
        if isinstance(r, Result)
    ]
    assert Result(state=State.CRIT, summary="Older restore point malware scan: Infected") in results
    assert any("Last job session: Success" in r.details for r in results)
