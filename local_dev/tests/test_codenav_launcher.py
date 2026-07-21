import os
import subprocess
import threading
import time

import pytest

from local_dev.codenav_mcp_management import codenav_agent_launcher as launcher
from local_dev.codenav_mcp_management.codenav_agent_launcher import (
    _launch_bare_child,
    _touch_lease_if_record_exists,
    build_child_command,
    find_real_binary,
    infer_client_type,
)
from local_dev.codenav_mcp_management.session_cleanup import CLAUDE_RETENTION_JSON
from local_dev.codenav_mcp_management.codenav_mcp.paths import Scope
from local_dev.codenav_mcp_management.codenav_mcp.registry import Lease, ServerRecord, locked_registry
from local_dev.codenav_mcp_management.codenav_mcp.watchdog import ShutdownStats


@pytest.fixture(autouse=True)
def stub_launcher_lease_factory(monkeypatch):
    """Keep launcher-flow tests from invoking the macOS process probe."""

    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.make_launcher_lease",
        lambda lease_id, now=None: Lease(
            lease_id,
            os.getpid(),
            time.time() if now is None else now,
            "test launcher identity",
        ),
    )


@pytest.fixture(autouse=True)
def stub_codenav_cli_resolution(monkeypatch):
    """Launcher-flow 테스트는 codenav CLI가 해석되는 머신을 모델링한다.

    해석 자체(PATH/uv tool bin/uvx fallback)의 동작은 test_external_cli.py와
    test_launcher_phases.py가 검증한다.
    """

    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.codenav_server_command",
        lambda: ["codenav"],
    )


def _stub_isolated_preflight_overview(monkeypatch, tmp_path):
    """Keep interactive launcher tests away from inherited user stores."""

    temp_home = tmp_path / "home"
    temp_home.mkdir()
    monkeypatch.setenv("HOME", str(temp_home))
    monkeypatch.setenv("CODEX_HOME", str(temp_home / ".codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(temp_home / ".claude"))

    def fail_real_inventory(*args, **kwargs):
        pytest.fail("real preflight inventory must not run")

    monkeypatch.setattr(launcher, "_inventory_for_preflight", fail_real_inventory)
    monkeypatch.setattr(
        launcher,
        "_memory_inventory_for_preflight",
        fail_real_inventory,
    )
    snapshot = launcher.InventorySnapshot(
        inventory=None,
        error="synthetic session inventory",
        memory_inventory=None,
        memory_error="synthetic memory inventory",
    )
    monkeypatch.setattr(
        launcher,
        "_render_preflight_overview_v2",
        lambda **kwargs: snapshot,
    )
    return snapshot


def test_infer_client_type_from_program_name():
    assert infer_client_type("codex") == "codex"
    assert infer_client_type("/tmp/claude") == "claude"


def test_build_codex_command_injects_runtime_mcp_url():
    cmd, cleanup = build_child_command(
        client_type="codex",
        real_binary="/opt/homebrew/bin/codex",
        mcp_url="http://127.0.0.1:9000/mcp",
        child_args=["--help"],
    )

    assert cmd == [
        "/opt/homebrew/bin/codex",
        "-c",
        'mcp_servers.codenav.url="http://127.0.0.1:9000/mcp"',
        "--help",
    ]
    cleanup()


def test_build_claude_command_uses_temp_mcp_config():
    cmd, cleanup = build_child_command(
        client_type="claude",
        real_binary="/opt/homebrew/bin/claude",
        mcp_url="http://127.0.0.1:9000/mcp",
        child_args=["--help"],
    )

    assert cmd[0] == "/opt/homebrew/bin/claude"
    assert cmd[1].startswith("--mcp-config=")
    config_path = cmd[1].split("=", 1)[1]
    assert os.path.exists(config_path)
    assert cmd[2:] == ["--settings", CLAUDE_RETENTION_JSON, "--help"]
    cleanup()
    assert not os.path.exists(config_path)


def test_build_claude_command_does_not_swallow_positional_args():
    cmd, cleanup = build_child_command(
        client_type="claude",
        real_binary="/opt/homebrew/bin/claude",
        mcp_url="http://127.0.0.1:9000/mcp",
        child_args=["mcp", "list"],
    )

    assert cmd[1].startswith("--mcp-config=")
    assert cmd[2:] == [
        "--settings",
        CLAUDE_RETENTION_JSON,
        "mcp",
        "list",
    ]
    cleanup()


def test_bare_claude_launch_arms_native_retention(monkeypatch):
    calls = []

    class Result:
        returncode = 0

    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.run",
        lambda cmd: calls.append(cmd) or Result(),
    )

    assert _launch_bare_child(
        ["-c"], client_type="claude", real_binary="/fake/claude"
    ) == 0
    assert calls == [
        ["/fake/claude", "--settings", CLAUDE_RETENTION_JSON, "-c"]
    ]


def test_touch_lease_if_record_exists_reattaches_missing_lease(monkeypatch, tmp_path):
    scope = Scope(tmp_path, "codex")
    now = 123.0
    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.make_launcher_lease",
        lambda lease_id, now=None: Lease(lease_id, 4321, now, "launcher identity"),
    )
    with locked_registry(scope) as registry:
        registry.record = ServerRecord(
            server_pid=111,
            mcp_url="http://127.0.0.1:9000/mcp",
            dashboard_url="http://127.0.0.1:24000",
            project_root=str(tmp_path.resolve()),
            client_type="codex",
            started_at=time.time(),
            leases={},
        )

    touched = _touch_lease_if_record_exists(scope, "lease-a", threading.Event(), now=now)

    assert touched is True
    with locked_registry(scope) as registry:
        assert registry.record is not None
        assert registry.record.leases["lease-a"] == Lease(
            "lease-a",
            4321,
            now,
            "launcher identity",
        )


def test_touch_lease_if_record_exists_refuses_when_stop_is_set(monkeypatch, tmp_path):
    scope = Scope(tmp_path, "codex")
    stop = threading.Event()
    stop.set()
    calls = []
    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.make_launcher_lease",
        lambda lease_id, now=None: calls.append((lease_id, now)) or Lease(lease_id, 4321, now),
    )
    with locked_registry(scope) as registry:
        registry.record = ServerRecord(
            server_pid=111,
            mcp_url="http://127.0.0.1:9000/mcp",
            dashboard_url="http://127.0.0.1:24000",
            project_root=str(tmp_path.resolve()),
            client_type="codex",
            started_at=time.time(),
            leases={},
        )

    touched = _touch_lease_if_record_exists(scope, "lease-a", stop, now=123.0)

    assert touched is False
    assert calls == []
    with locked_registry(scope) as registry:
        assert registry.record is not None
        assert registry.record.leases == {}


def test_initial_launcher_lease_includes_launcher_identity(monkeypatch, tmp_path):
    monkeypatch.delenv("CODENAV_AGENT_INTERACTIVE", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()

    class Record:
        mcp_url = "http://127.0.0.1:9000/mcp"
        dashboard_url = "http://127.0.0.1:9001"

    class Proc:
        def poll(self):
            return 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    leases = []
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.make_launcher_lease",
        lambda lease_id, now=None: Lease(lease_id, 4321, now or 123.0, "launcher identity"),
    )
    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.ensure_server",
        lambda scope, lease: leases.append(lease) or Record(),
    )
    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.find_real_binary",
        lambda client: "/opt/homebrew/bin/codex",
    )
    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher._remove_lease_and_shutdown_if_empty",
        lambda scope, lease_id: None,
    )
    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.Popen",
        lambda cmd, cwd=None: Proc(),
    )

    from local_dev.codenav_mcp_management.codenav_agent_launcher import main

    assert main([]) == 0
    assert leases
    assert leases[0].launcher_identity == "launcher identity"



def test_launcher_prints_mcp_progress_and_clears_before_child(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()

    class Record:
        mcp_url = "http://127.0.0.1:9000/mcp"
        dashboard_url = "http://127.0.0.1:9001"

    class Proc:
        def poll(self):
            return 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    import io as _io
    events = []

    def fake_ensure_server(scope, lease):
        events.append(("ensure",))
        return Record()

    def fake_popen(cmd, cwd=None):
        events.append(("popen",))
        return Proc()

    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_QUIET", "1")
    monkeypatch.setenv("CODENAV_AGENT_CLEAR_BEFORE_CHILD", "1")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_STATUS", "installed")
    _stub_isolated_preflight_overview(monkeypatch, tmp_path)
    # Mock preflight to avoid stdin interaction
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_preflight_v2",
                        lambda **kw: 0, raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_codenav_init_v2",
                        lambda **kw: "managed", raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_memory_choice_v2",
                        lambda **kw: "keep", raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_session_choice_v2",
                        lambda **kw: "retention_5d", raising=False)
    from local_dev.codenav_mcp_management.codenav_agent_launcher import LaunchPrepSummary
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_launch_prep_v2",
                        lambda **kw: LaunchPrepSummary(cleanup_deleted=0, native_eligible=0),
                        raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.ensure_server", fake_ensure_server)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.find_real_binary", lambda client: "/opt/homebrew/bin/codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._remove_lease_and_shutdown_if_empty", lambda scope, lease_id: None)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.Popen", fake_popen)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.run", lambda cmd, **kwargs: None)

    from local_dev.codenav_mcp_management.codenav_agent_launcher import main

    assert main([]) == 0
    # v2 uses _start_mcp_with_spinner: ensure_server is called, then popen
    assert any(e[0] == "ensure" for e in events)
    assert any(e[0] == "popen" for e in events)
    # v2 clears terminal before child when CODENAV_AGENT_CLEAR_BEFORE_CHILD=1
    output = capsys.readouterr().out
    assert "\x1b[3J\x1b[H\x1b[2J" in output


def test_launcher_status_can_be_suppressed_by_zsh_adapter(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("CODENAV_AGENT_INTERACTIVE", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()

    class Record:
        mcp_url = "http://127.0.0.1:9000/mcp"
        dashboard_url = "http://127.0.0.1:9001"

    class Proc:
        def poll(self):
            return 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_QUIET", "1")
    monkeypatch.setattr("sys.stderr.isatty", lambda: True)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.ensure_server", lambda scope, lease: Record())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.find_real_binary", lambda client: "/opt/homebrew/bin/codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._remove_lease_and_shutdown_if_empty", lambda scope, lease_id: None)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.Popen", lambda cmd, cwd=None: Proc())

    from local_dev.codenav_mcp_management.codenav_agent_launcher import main

    assert main([]) == 0
    assert "codenav launcher:" not in capsys.readouterr().err


def test_launcher_opens_dashboard_for_interactive_agent(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()

    class Record:
        mcp_url = "http://127.0.0.1:9000/mcp"
        dashboard_url = "http://127.0.0.1:9001"

    class Proc:
        def poll(self):
            return 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    calls = []
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_STATUS", "installed")
    _stub_isolated_preflight_overview(monkeypatch, tmp_path)
    # Mock preflight/init/launch-prep to avoid stdin interaction
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_preflight_v2",
                        lambda **kw: 0, raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_codenav_init_v2",
                        lambda **kw: "managed", raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_memory_choice_v2",
                        lambda **kw: "keep", raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_session_choice_v2",
                        lambda **kw: "retention_5d", raising=False)
    from local_dev.codenav_mcp_management.codenav_agent_launcher import LaunchPrepSummary
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_launch_prep_v2",
                        lambda **kw: LaunchPrepSummary(cleanup_deleted=0, native_eligible=0),
                        raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.ensure_server", lambda scope, lease: Record())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.find_real_binary", lambda client: "/opt/homebrew/bin/codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._remove_lease_and_shutdown_if_empty", lambda scope, lease_id: None)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.Popen", lambda cmd, cwd=None: Proc())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.run", lambda cmd, **kwargs: calls.append((cmd, kwargs)))

    from local_dev.codenav_mcp_management.codenav_agent_launcher import main

    assert main([]) == 0
    assert any(
        cmd == ["open", "http://127.0.0.1:9001"]
        for cmd, _ in calls
    )


def test_launcher_prints_shutdown_stats_for_interactive_agent(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()

    class Record:
        mcp_url = "http://127.0.0.1:9000/mcp"
        dashboard_url = "http://127.0.0.1:9001"

    class Proc:
        def poll(self):
            return 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    stats = ShutdownStats(
        sessions_before=2,
        sessions_closed=1,
        sessions_remaining=1,
        server_was_running=True,
        server_stopped=False,
    )
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_QUIET", "1")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_STATUS", "installed")
    _stub_isolated_preflight_overview(monkeypatch, tmp_path)
    # Mock preflight/init/launch-prep to avoid stdin interaction
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_preflight_v2",
                        lambda **kw: 0, raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_codenav_init_v2",
                        lambda **kw: "managed", raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_memory_choice_v2",
                        lambda **kw: "keep", raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_session_choice_v2",
                        lambda **kw: "retention_5d", raising=False)
    from local_dev.codenav_mcp_management.codenav_agent_launcher import LaunchPrepSummary
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._run_launch_prep_v2",
                        lambda **kw: LaunchPrepSummary(cleanup_deleted=0, native_eligible=0),
                        raising=False)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.ensure_server", lambda scope, lease: Record())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.find_real_binary", lambda client: "/opt/homebrew/bin/codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._remove_lease_and_shutdown_if_empty", lambda scope, lease_id: stats)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.Popen", lambda cmd, cwd=None: Proc())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.run", lambda cmd, **kwargs: None)

    from local_dev.codenav_mcp_management.codenav_agent_launcher import main

    assert main([]) == 0
    output = capsys.readouterr().out
    # v2 renders a summary box on exit, not the v1 event-style lines
    assert "summary" in output
    # codex block banner is part of the summary box header. Strip ANSI escapes
    # because the title now ships as a per-cell pink↔purple gradient.
    import re as _re
    plain = _re.sub(r"\x1b\[[0-9;]*m", "", output)
    assert "██████╗" in plain


def test_launcher_uses_project_root_from_zsh_adapter(monkeypatch, tmp_path):
    monkeypatch.delenv("CODENAV_AGENT_INTERACTIVE", raising=False)
    displayed_root = tmp_path / "project"
    cwd = displayed_root / "nested"
    cwd.mkdir(parents=True)
    monkeypatch.chdir(cwd)

    class Record:
        mcp_url = "http://127.0.0.1:9000/mcp"
        dashboard_url = "http://127.0.0.1:9001"

    class Proc:
        def poll(self):
            return 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    scopes = []
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(displayed_root))
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.ensure_server", lambda scope, lease: scopes.append(scope) or Record())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.find_real_binary", lambda client: "/opt/homebrew/bin/codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._remove_lease_and_shutdown_if_empty", lambda scope, lease_id: None)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.Popen", lambda cmd, cwd=None: Proc())

    from local_dev.codenav_mcp_management.codenav_agent_launcher import main

    assert main([]) == 0
    assert scopes[0].project_root == displayed_root.resolve()


def test_find_real_binary_uses_env_override(monkeypatch, tmp_path):
    real = tmp_path / "codex-real"
    real.write_text("#!/bin/sh\n")
    real.chmod(0o755)
    monkeypatch.setenv("CODENAV_REAL_CODEX", str(real))

    assert find_real_binary("codex") == str(real)


def test_find_real_binary_rejects_missing_env_override(monkeypatch):
    monkeypatch.setenv("CODENAV_REAL_CODEX", "/missing/codex")

    with pytest.raises(RuntimeError, match="CODENAV_REAL_CODEX"):
        find_real_binary("codex")


def test_launcher_registers_and_removes_codex_lease(monkeypatch, tmp_path):
    monkeypatch.delenv("CODENAV_AGENT_INTERACTIVE", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()

    class Record:
        mcp_url = "http://127.0.0.1:9000/mcp"
        dashboard_url = "http://127.0.0.1:9001"

    class Proc:
        def poll(self):
            return 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    commands = []
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.ensure_server", lambda scope, lease: Record())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.find_real_binary", lambda client: "/opt/homebrew/bin/codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._remove_lease_and_shutdown_if_empty", lambda scope, lease_id: None)
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.Popen", lambda cmd, cwd=None: commands.append(cmd) or Proc())

    from local_dev.codenav_mcp_management.codenav_agent_launcher import main

    assert main(["--help"]) == 0
    assert commands[0][0] == "/opt/homebrew/bin/codex"
    assert commands[0][1] == "-c"


def test_signal_handler_defers_registry_cleanup_to_finally(monkeypatch, tmp_path):
    monkeypatch.delenv("CODENAV_AGENT_INTERACTIVE", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()

    class Record:
        mcp_url = "http://127.0.0.1:9000/mcp"
        dashboard_url = "http://127.0.0.1:9001"

    handlers = {}
    events = []

    class Proc:
        def poll(self):
            return None

        def wait(self):
            events.append("wait-start")
            handlers[1](1, None)
            events.append("wait-end")
            return 0

        def terminate(self):
            events.append("terminate")

    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.ensure_server", lambda scope, lease: Record())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.find_real_binary", lambda client: "/opt/homebrew/bin/codex")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.subprocess.Popen", lambda cmd, cwd=None: Proc())
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher.signal.signal", lambda signum, handler: handlers.setdefault(signum, handler))
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_agent_launcher._remove_lease_and_shutdown_if_empty", lambda scope, lease_id: events.append("remove"))

    from local_dev.codenav_mcp_management.codenav_agent_launcher import main

    assert main([]) == 0
    assert events == ["wait-start", "terminate", "wait-end", "remove"]


def test_launcher_does_not_own_agent_cleanup():
    import local_dev.codenav_mcp_management.codenav_agent_launcher as launcher

    assert not hasattr(launcher, "cleanup_before_launch")
    assert not hasattr(launcher, "format_cleanup_status")
