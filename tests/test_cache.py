"""Tests for the cache files of the special agent."""

import importlib.machinery
import importlib.util
import pickle
import sys
from pathlib import Path
from types import ModuleType

import pytest

AGENT_PATH = Path(__file__).parent.parent / "plugins/veeam_rest/libexec/agent_veeam_rest"


def _load_agent() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("agent_veeam_rest_cache", str(AGENT_PATH))
    spec = importlib.util.spec_from_loader("agent_veeam_rest_cache", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


agent = _load_agent()


class Exploit:
    """Creates a file when unpickled."""

    def __init__(self, target: Path):
        self.target = target

    def __reduce__(self):
        return (Path.touch, (self.target,))


@pytest.fixture
def cache_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "get_cache_dir", lambda: tmp_path)
    return tmp_path


def test_data_is_restored_with_its_timestamp(cache_dir):
    data = [{"name": "Jöb", "settings": {"enabled": True}, "lastRun": None}]
    timestamp = agent.store_cached_section("vbr", "jobs", data)
    assert agent.load_cached_section("vbr", "jobs", 60) == (data, timestamp)


def test_expired_data_is_not_used(cache_dir):
    agent.store_cached_section("vbr", "jobs", [1])
    assert agent.load_cached_section("vbr", "jobs", -1) is None


def test_cache_file_cannot_execute_code(cache_dir):
    target = cache_dir / "executed"
    agent.get_cache_path("vbr", "jobs").write_bytes(pickle.dumps(Exploit(target)))
    assert agent.load_cached_section("vbr", "jobs", 60) is None
    assert not target.exists()


@pytest.mark.parametrize("content", ["", "[]", "{}", '{"timestamp": "x", "data": 1}'])
def test_damaged_cache_file_is_ignored(cache_dir, content):
    agent.get_cache_path("vbr", "jobs").write_text(content)
    assert agent.load_cached_section("vbr", "jobs", 60) is None


def test_results_of_running_jobs_can_be_cached(cache_dir):
    run_results: dict = {}
    agent.resolve_running_jobs(NoJobs(), [{"id": "o1", "lastRunFailed": True}], [], {}, run_results)
    assert run_results
    agent.store_cached_section("vbr", "backup_results", run_results)
    stored = agent.load_cached_section("vbr", "backup_results", 60)
    assert stored is not None and stored[0] == run_results


class NoJobs:
    def get_job_states(self) -> list[dict]:
        return []

    def get_backup_info_map(self) -> dict[str, dict]:
        return {}


def test_cache_outside_of_checkmk_is_private(monkeypatch, tmp_path):
    # Not in /tmp, where other users could create the directory first
    monkeypatch.setitem(sys.modules, "cmk.utils", None)
    monkeypatch.setenv("HOME", str(tmp_path))
    cache_dir = agent.get_cache_dir()
    assert cache_dir.is_relative_to(tmp_path)
    assert cache_dir.stat().st_mode & 0o777 == 0o700
