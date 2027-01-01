"""Tests for read-only local intelligence discovery."""
from sovereign_core.local_intelligence import (
    _memory_assessment, _configured_local_endpoints, local_intelligence_snapshot,
)


def test_memory_assessment_is_conservative():
    assert _memory_assessment(4 * 1024**3) == "minimal"
    assert _memory_assessment(8 * 1024**3) == "constrained"
    assert _memory_assessment(None) == "unknown"


def test_local_endpoints_require_explicit_model_configuration():
    assert _configured_local_endpoints({}) == []
    rows = _configured_local_endpoints({
        "OLLAMA_MODEL": "tiny-model",
        "OLLAMA_BASE_URL": "http://127.0.0.1:11434/v1",
    })
    assert rows == [{
        "runtime": "Ollama", "model": "tiny-model",
        "endpoint": "http://127.0.0.1:11434/v1",
        "configuration": "configured", "operational": "unverified",
    }]


def test_remote_endpoint_is_not_reported_as_local():
    rows = _configured_local_endpoints({
        "OLLAMA_MODEL": "remote-model",
        "OLLAMA_BASE_URL": "https://remote.example/v1",
    })
    assert rows == []


def test_snapshot_is_read_only_and_never_claims_inference_success(tmp_path):
    result = local_intelligence_snapshot(
        project_root=tmp_path, env={}, home=tmp_path
    )
    assert result["mode"] == "read_only_discovery"
    assert result["summary"]["local_inference_operational"] is False
    assert result["summary"]["operational_status"] == "not_configured"
    assert result["safety"] == {
        "network_requests": 0, "processes_started": 0,
        "files_modified": 0, "downloads_started": 0,
    }
    assert result["hardware"]["project_disk"] is not None
    assert isinstance(result["hardware"]["cpu_instruction_features"], dict)
