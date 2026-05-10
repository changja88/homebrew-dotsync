import json
import os
import time

from local_dev.codenav_mcp_management.codenav_mcp.paths import Scope
from local_dev.codenav_mcp_management.codenav_mcp.registry import (
    Lease,
    ServerRecord,
    locked_registry,
    remove_lease,
    record_belongs_to_scope,
    touch_lease,
)


def test_registry_adds_and_removes_lease(tmp_path):
    scope = Scope(tmp_path, "codex")
    record = ServerRecord(
        server_pid=123,
        mcp_url="http://127.0.0.1:9000/mcp",
        dashboard_url="http://127.0.0.1:24000",
        project_root=str(tmp_path.resolve()),
        client_type="codex",
        started_at=1.0,
        leases={},
    )

    with locked_registry(scope) as registry:
        registry.record = record
        touch_lease(registry, Lease("lease-a", os.getpid(), time.time()))

    with locked_registry(scope) as registry:
        assert registry.record is not None
        assert "lease-a" in registry.record.leases
        remove_lease(registry, "lease-a")

    with locked_registry(scope) as registry:
        assert registry.record is not None
        assert registry.record.leases == {}


def test_registry_missing_file_loads_no_record(tmp_path):
    scope = Scope(tmp_path, "claude")

    with locked_registry(scope) as registry:
        assert registry.record is None


def test_registry_loads_old_record_without_proxy_fields(tmp_path):
    scope = Scope(tmp_path, "codex")
    path = tmp_path / ".codenav" / "dotsync-mcp" / "codex" / "registry.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({
            "version": 1,
            "record": {
                "server_pid": 123,
                "mcp_url": "http://127.0.0.1:9000/mcp",
                "dashboard_url": "http://127.0.0.1:24000",
                "project_root": str(tmp_path.resolve()),
                "client_type": "codex",
                "started_at": 1.0,
                "leases": {},
            },
        })
    )

    with locked_registry(scope) as registry:
        assert registry.record is not None
        assert registry.record.upstream_mcp_url is None
        assert registry.record.proxy_pid is None


def test_registry_persists_proxy_fields(tmp_path):
    scope = Scope(tmp_path, "codex")
    with locked_registry(scope) as registry:
        registry.record = ServerRecord(
            server_pid=123,
            mcp_url="http://127.0.0.1:9001/mcp",
            dashboard_url="http://127.0.0.1:24000",
            project_root=str(tmp_path.resolve()),
            client_type="codex",
            started_at=1.0,
            leases={},
            upstream_mcp_url="http://127.0.0.1:9000/mcp",
            proxy_pid=456,
        )

    with locked_registry(scope) as registry:
        assert registry.record is not None
        assert registry.record.mcp_url == "http://127.0.0.1:9001/mcp"
        assert registry.record.upstream_mcp_url == "http://127.0.0.1:9000/mcp"
        assert registry.record.proxy_pid == 456


def test_registry_persists_managed_process_identities(tmp_path):
    scope = Scope(tmp_path, "codex")
    with locked_registry(scope) as registry:
        registry.record = ServerRecord(
            server_pid=123,
            mcp_url="http://127.0.0.1:9001/mcp",
            dashboard_url="http://127.0.0.1:24000",
            project_root=str(tmp_path.resolve()),
            client_type="codex",
            started_at=1.0,
            leases={},
            upstream_mcp_url="http://127.0.0.1:9000/mcp",
            proxy_pid=456,
            watchdog_pid=789,
            server_identity="codenav identity",
            proxy_identity="proxy identity",
            watchdog_identity="watchdog identity",
        )

    with locked_registry(scope) as registry:
        assert registry.record is not None
        assert registry.record.server_identity == "codenav identity"
        assert registry.record.proxy_identity == "proxy identity"
        assert registry.record.watchdog_identity == "watchdog identity"


def test_registry_treats_corrupt_json_as_no_record(tmp_path):
    scope = Scope(tmp_path, "codex")
    path = tmp_path / ".codenav" / "dotsync-mcp" / "codex" / "registry.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")

    with locked_registry(scope) as registry:
        assert registry.record is None


def _record_for_scope(scope: Scope) -> ServerRecord:
    return ServerRecord(
        server_pid=111,
        mcp_url="http://127.0.0.1:9000/mcp",
        dashboard_url="http://127.0.0.1:24000",
        project_root=str(scope.project_root),
        client_type=scope.client_type,
        started_at=1.0,
        leases={"lease": Lease("lease", 222, 1.0)},
        upstream_mcp_url="http://127.0.0.1:9001/mcp",
        proxy_pid=333,
    )


def test_record_belongs_to_scope_accepts_matching_scope(tmp_path):
    scope = Scope(tmp_path / "repo", "codex")

    assert record_belongs_to_scope(_record_for_scope(scope), scope) is True


def test_record_belongs_to_scope_rejects_wrong_project(tmp_path):
    scope = Scope(tmp_path / "repo", "codex")
    record = _record_for_scope(Scope(tmp_path / "other", "codex"))

    assert record_belongs_to_scope(record, scope) is False


def test_record_belongs_to_scope_rejects_wrong_client(tmp_path):
    scope = Scope(tmp_path / "repo", "codex")
    record = _record_for_scope(Scope(tmp_path / "repo", "claude"))

    assert record_belongs_to_scope(record, scope) is False
