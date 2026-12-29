"""OOPS! 隔离执行单元测试：白名单校验与容器调用错误映射（不依赖 Docker/网络）。"""
import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from oops import server


class FakeResult:
    def __init__(self, returncode=0, stdout=b"", stderr=b""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


@pytest.fixture
def client(monkeypatch):
    server._cache.update(ts=0.0, ok=False, detail="")
    with TestClient(server.app) as test_client:
        yield test_client


def test_validate_rules_whitelist():
    assert server.validate_rules([2, 2, 3]) == [2, 3]
    for bad in ([], None, "2", [1], [37], [39], [40], [41], [True], ["2"]):
        with pytest.raises(HTTPException) as info:
            server.validate_rules(bad)
        assert info.value.status_code == 422


def test_health_reports_readiness(client, monkeypatch):
    monkeypatch.setattr(server, "_image_ready", lambda: (True, ""))
    data = client.get("/health").json()
    assert data == {"ok": True, "detail": "", "mode": "offline-container"}


def test_image_ready_probes_docker_and_caches(monkeypatch):
    server._cache.update(ts=0.0, ok=False, detail="")
    calls = []

    def missing(*args, **kwargs):
        calls.append(args)
        raise FileNotFoundError("docker")
    monkeypatch.setattr(server.subprocess, "run", missing)
    ok, detail = server._image_ready()
    assert ok is False and "无法调用容器运行时" in detail
    # 10 秒内命中缓存，不再调用容器运行时
    assert server._image_ready() == (ok, detail) and len(calls) == 1

    server._cache.update(ts=0.0, ok=False, detail="")
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: FakeResult(1))
    ok, detail = server._image_ready()
    assert ok is False and server.OOPS_IMAGE in detail

    server._cache.update(ts=0.0, ok=False, detail="")
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: FakeResult(0))
    assert server._image_ready() == (True, "")


def test_scan_rejects_invalid_rules_and_empty_xml(client, monkeypatch):
    monkeypatch.setattr(server, "_image_ready", lambda: (True, ""))
    assert client.post("/scan", json={"xml": "<rdf/>", "rules": [37]}).status_code == 422
    assert client.post("/scan", json={"xml": "<rdf/>", "rules": []}).status_code == 422
    assert client.post("/scan", json={"xml": "   ", "rules": [2]}).status_code == 422
    assert client.post("/scan", json={"xml": "<rdf/>", "rules": ["x"]}).status_code == 422


def test_scan_returns_unavailable_when_image_missing(client, monkeypatch):
    monkeypatch.setattr(server, "_image_ready", lambda: (False, "本地镜像不可用"))
    resp = client.post("/scan", json={"xml": "<rdf/>", "rules": [2]})
    assert resp.status_code == 503


def test_scan_runs_offline_container_and_maps_errors(client, monkeypatch):
    monkeypatch.setattr(server, "_image_ready", lambda: (True, ""))
    calls = []

    def fake_run(command, input=None, capture_output=True, timeout=None):
        calls.append((command, input))
        return FakeResult(0, json.dumps({"checkers": [2], "pitfalls": {}, "exceptions": []}).encode())

    monkeypatch.setattr(server.subprocess, "run", fake_run)
    ok = client.post("/scan", json={"xml": "<rdf:RDF/>", "rules": [2]})
    assert ok.status_code == 200 and ok.json()["checkers"] == [2]
    command, sent = calls[0]
    assert "--network=none" in command and "--pull=never" in command and "--read-only" in command
    assert command[-2] == server.OOPS_IMAGE and command[-1] == "2"
    assert sent == "<rdf:RDF/>".encode("utf-8")

    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: FakeResult(1, b"", b"failed"))
    assert client.post("/scan", json={"xml": "<rdf/>", "rules": [2]}).status_code == 422

    def timeout_run(*args, **kwargs):
        raise server.subprocess.TimeoutExpired(cmd="docker", timeout=1)

    monkeypatch.setattr(server.subprocess, "run", timeout_run)
    assert client.post("/scan", json={"xml": "<rdf/>", "rules": [2]}).status_code == 504

    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: FakeResult(0, b"not json"))
    assert client.post("/scan", json={"xml": "<rdf/>", "rules": [2]}).status_code == 502
