"""Tests for the REST API revision handling of the special agent.

Veeam answers with HTTP 500 if a response contains values (e.g. job types)
that the requested API revision does not know, so the revision must match the
server. The response models differ between the revisions.
"""

import importlib.machinery
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_jobs import (
    parse_veeam_rest_jobs,
)
from cmk_addons.plugins.veeam_rest.agent_based.veeam_rest_repositories import (
    parse_veeam_rest_repositories,
)

AGENT_PATH = Path(__file__).parent.parent / "plugins/veeam_rest/libexec/agent_veeam_rest"


def _load_agent() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("agent_veeam_rest_rev", str(AGENT_PATH))
    spec = importlib.util.spec_from_loader("agent_veeam_rest_rev", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


agent = _load_agent()


class FakeResponse:
    def __init__(self, status_code: int, body: object):
        self.status_code = status_code
        self._body = body

    def json(self) -> object:
        return self._body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise agent.requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=self)


class FakeServer:
    """Records path and x-api-version of each GET and returns canned bodies."""

    def __init__(self, newest: int):
        self.known = [f"1.3-rev{n}" for n in range(1, newest + 1)]
        self.bodies: dict[str, object] = {}
        self.requests: list[tuple[str, str]] = []

    def get(self, session, url, **_kwargs):
        path = url.split(":9419", 1)[1]
        revision = session.headers["x-api-version"]
        self.requests.append((path, revision))
        if revision not in self.known:
            return FakeResponse(400, {"errorCode": "NotSupported"})
        return FakeResponse(200, self.bodies.get(path, {"data": [], "pagination": {"total": 0}}))

    def revisions(self, path: str) -> list[str]:
        return [revision for p, revision in self.requests if p == path]


@pytest.fixture
def connect(monkeypatch):
    def _connect(newest: int, **kwargs: Any) -> tuple[Any, FakeServer]:
        server = FakeServer(newest)
        token = {"access_token": "a", "refresh_token": "r", "expires_in": 900}
        monkeypatch.setattr(agent.requests, "post", lambda *_a, **_k: FakeResponse(200, token))
        monkeypatch.setattr(
            agent.requests.Session, "get", lambda session, url, **kw: server.get(session, url, **kw)
        )
        return agent.VeeamRestAPI("veeam", 9419, "admin", "secret", **kwargs), server

    return _connect


# --- Choice of the revision -------------------------------------------------------


@pytest.mark.parametrize("newest", [1, 2, 3])
def test_newest_revision_of_the_server_is_used(connect, newest):
    # Found by trying: the role Backup Viewer cannot read the server's build number
    api, server = connect(newest)
    api.get_repository_states()
    path = "/api/v1/backupInfrastructure/repositories/states"
    assert server.revisions(path) == [f"1.3-rev{newest}"]


def test_revision_is_determined_once(connect):
    api, server = connect(3)
    api.get_repository_states()
    api.get_proxy_states()
    assert server.revisions("/api/v1/jobs/states") == ["1.3-rev3"]


def test_no_request_for_the_revision_if_nothing_is_fetched(connect):
    _api, server = connect(3)
    assert server.requests == []


def test_oldest_revision_is_used_if_none_is_accepted(connect):
    api, server = connect(0)
    with pytest.raises(agent.VeeamAPIError, match="repositories"):
        api.get_repository_states()
    assert server.requests[-1][1] == "1.3-rev1"


def test_timeout_is_not_taken_for_an_old_server(connect, monkeypatch):
    api, server = connect(3)

    def time_out(*_args, **_kwargs):
        raise agent.requests.exceptions.Timeout

    with monkeypatch.context() as context:
        context.setattr(agent.requests.Session, "get", time_out)
        with pytest.raises(agent.VeeamAPIError, match="jobs/states"):
            api.get_job_states()
    api.get_license()  # the server is back
    assert server.revisions("/api/v1/license") == ["1.3-rev3"]


def test_configured_revision_is_used_without_trying(connect):
    api, server = connect(3, api_version="1.3-rev2")
    api.get_job_states()
    assert server.requests == [("/api/v1/jobs/states", "1.3-rev2")]


# --- Response models of newer revisions ---------------------------------------------


def test_license_dates_of_the_license_sections(connect):
    # Since rev2 the dates are per license section; the check needs the earliest one
    api, server = connect(2)
    server.bodies["/api/v1/license"] = {
        "status": "Valid",
        "instanceLicenseSummary": {
            "expirationDate": "2027-06-01T00:00:00Z",
            "supportExpirationDate": "2027-03-01T00:00:00Z",
        },
        "socketLicenseSummary": {
            "expirationDate": "2027-02-01T00:00:00Z",
            "supportExpirationDate": None,
        },
    }
    license_info = api.get_license()
    assert license_info["expirationDate"] == "2027-02-01T00:00:00Z"
    assert license_info["supportExpirationDate"] == "2027-03-01T00:00:00Z"


def test_license_dates_of_rev1_are_kept(connect):
    api, server = connect(1)
    body = {"expirationDate": "2027-01-01T00:00:00Z", "instanceLicenseSummary": {}}
    server.bodies["/api/v1/license"] = body
    assert api.get_license() == body


def test_perpetual_license_has_no_dates(connect):
    api, server = connect(2)
    server.bodies["/api/v1/license"] = {"status": "Valid", "socketLicenseSummary": None}
    assert "expirationDate" not in api.get_license()


@pytest.mark.parametrize(
    "newest, body",
    [
        (2, {"items": [{"id": "1"}]}),
        (3, {"data": [{"id": "1"}], "pagination": {"total": 1}}),
    ],
)
def test_security_best_practices_in_both_formats(connect, newest, body):
    api, server = connect(newest)
    server.bodies["/api/v1/securityAnalyzer/bestPractices"] = body
    assert api.get_security_best_practices() == [{"id": "1"}]


# --- Service names must not depend on the revision ------------------------------------


@pytest.mark.parametrize(
    "old, new",
    [
        ("DDBoost", "DellDataDomain"),
        ("HPStoreOnceIntegration", "HPEStoreOnce"),
        ("Quantum", "QuantumDXi"),
        ("SmartObjectS3", "S3Integrated"),
        ("HPStoreOnceCloudBank", "HPEStoreOnceCloudBank"),
    ],
)
def test_renamed_repository_types_keep_their_item(old, new):
    def items(repo_type: str) -> list[str]:
        section = parse_veeam_rest_repositories([[f'[{{"name": "R1", "type": "{repo_type}"}}]']])
        assert section is not None
        return list(section)

    assert items(new) == items(old)


def test_failover_cluster_job_is_shown_as_windows_agent():
    section = parse_veeam_rest_jobs(
        [['[{"name": "SQL", "type": "WindowsAgentBackupFailoverCluster"}]']]
    )
    assert section is not None
    assert list(section) == ["Windows Agent - SQL"]
