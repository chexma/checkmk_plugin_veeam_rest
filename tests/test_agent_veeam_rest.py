"""Tests for the special agent: pagination, token reuse and password handling."""

import argparse
import importlib.machinery
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

AGENT_PATH = Path(__file__).parent.parent / "plugins/veeam_rest/libexec/agent_veeam_rest"


def _load_agent() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("agent_veeam_rest", str(AGENT_PATH))
    spec = importlib.util.spec_from_loader("agent_veeam_rest", loader)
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
            raise agent.requests.exceptions.HTTPError(f"HTTP {self.status_code}")


class FakeVeeam:
    """Minimal stand-in for the token endpoint and a paginated list endpoint."""

    def __init__(self, items: list[int] | None = None, max_page_size: int = 500):
        self.items = items or []
        self.max_page_size = max_page_size
        self.token_requests: list[str] = []
        self.valid_access_tokens: set[str] = set()
        self.valid_refresh_tokens: set[str] = set()
        self._counter = 0

    def post(self, url, data, **_kwargs):
        grant = data["grant_type"]
        self.token_requests.append(grant)
        if grant == "refresh_token" and data["refresh_token"] not in self.valid_refresh_tokens:
            return FakeResponse(400, {"errorCode": "InvalidToken"})
        if grant == "refresh_token":
            self.valid_refresh_tokens.discard(data["refresh_token"])
        self._counter += 1
        access, refresh = f"access{self._counter}", f"refresh{self._counter}"
        self.valid_access_tokens.add(access)
        self.valid_refresh_tokens.add(refresh)
        return FakeResponse(
            200, {"access_token": access, "refresh_token": refresh, "expires_in": 900}
        )

    def get(self, session, url, params: dict, **_kwargs):
        token = session.headers.get("Authorization", "").removeprefix("Bearer ")
        if token not in self.valid_access_tokens:
            return FakeResponse(401, {"message": "Unauthorized"})
        skip = params["skip"]
        page = self.items[skip : skip + min(params["limit"], self.max_page_size)]
        return FakeResponse(200, {"data": page, "pagination": {"total": len(self.items)}})


@pytest.fixture
def veeam(monkeypatch):
    fake = FakeVeeam()
    monkeypatch.setattr(agent.requests, "post", fake.post)
    monkeypatch.setattr(
        agent.requests.Session,
        "get",
        lambda session, url, **kwargs: fake.get(session, url, **kwargs),
    )
    return fake


def _api(tmp_path: Path, user: str = "admin") -> Any:
    store = agent.TokenStore(tmp_path / "token.json", owner=f"{user}@veeam:9419")
    return agent.VeeamRestAPI("veeam", 9419, user, "secret", token_store=store)


def test_pagination_with_server_capped_page_size(veeam, tmp_path):
    veeam.items = list(range(250))
    veeam.max_page_size = 100  # server returns fewer items than requested
    assert _api(tmp_path)._get_paginated("/api/v1/x", limit=500) == list(range(250))


def test_pagination_stops_on_empty_page(veeam, tmp_path, monkeypatch):
    veeam.items = list(range(10))
    api = _api(tmp_path)
    monkeypatch.setattr(api, "_get", lambda *_a, **_k: {"data": [], "pagination": {"total": 10}})
    assert api._get_paginated("/api/v1/x") == []


def test_first_run_logs_in_and_stores_token(veeam, tmp_path):
    _api(tmp_path)
    assert veeam.token_requests == ["password"]
    stored = json.loads((tmp_path / "token.json").read_text())
    assert stored["access_token"] == "access1"
    assert (tmp_path / "token.json").stat().st_mode & 0o777 == 0o600


def test_valid_token_is_reused(veeam, tmp_path):
    _api(tmp_path)
    _api(tmp_path)._get_paginated("/api/v1/x")
    assert veeam.token_requests == ["password"]


def test_expiring_token_is_refreshed(veeam, tmp_path):
    _api(tmp_path)
    token_file = tmp_path / "token.json"
    stored = json.loads(token_file.read_text())
    stored["expires_at"] = 0
    token_file.write_text(json.dumps(stored))
    _api(tmp_path)._get_paginated("/api/v1/x")
    assert veeam.token_requests == ["password", "refresh_token"]


def test_invalid_refresh_token_falls_back_to_password(veeam, tmp_path):
    _api(tmp_path)
    token_file = tmp_path / "token.json"
    stored = json.loads(token_file.read_text())
    stored.update(expires_at=0, refresh_token="revoked")
    token_file.write_text(json.dumps(stored))
    _api(tmp_path)
    assert veeam.token_requests == ["password", "refresh_token", "password"]


def test_revoked_access_token_is_renewed_mid_run(veeam, tmp_path):
    api = _api(tmp_path)
    veeam.valid_access_tokens.clear()
    veeam.items = [1, 2]
    assert api._get_paginated("/api/v1/x") == [1, 2]
    assert veeam.token_requests == ["password", "refresh_token"]


def test_token_of_other_user_is_ignored(veeam, tmp_path):
    _api(tmp_path, user="admin")
    _api(tmp_path, user="monitoring")
    assert veeam.token_requests == ["password", "password"]


def test_resolve_password_direct():
    args = argparse.Namespace(password="plain", password_id=None)
    assert agent.resolve_password(args) == "plain"
