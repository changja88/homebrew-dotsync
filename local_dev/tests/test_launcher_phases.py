import io
import re
import subprocess
from pathlib import Path
from unittest import mock

import pytest

from local_dev.codenav_mcp_management import codenav_agent_launcher as launcher
from local_dev.codenav_mcp_management.codex_reset import (
    CodexResetResult,
)
from local_dev.codenav_mcp_management.claude_reset import ClaudeResetResult
from local_dev.codenav_mcp_management.node_preflight import NodeNeed
from local_dev.codenav_mcp_management.codenav_mcp.diagnostics import GlobalLifecycleSnapshot
from local_dev.codenav_mcp_management.session_inventory import (
    AgentInventory,
    CountStats,
)
from local_dev.codenav_mcp_management.worktree_setup import (
    install_worktree_setup_hook,
    worktree_setup_installed,
)

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip_ansi(s: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", s)


@pytest.fixture(autouse=True)
def stub_external_cli_resolution(monkeypatch):
    """이 파일의 phase 테스트는 CLI가 해석되는 머신을 기본으로 모델링한다.

    해석/설치 동작 자체를 검증하는 테스트는 개별 monkeypatch로 이 기본값을
    덮어쓴다. (autouse가 없으면 테스트 결과가 실행 머신의 codenav/codegraph
    설치 여부에 따라 달라진다.)
    """
    monkeypatch.setattr(launcher, "codenav_server_command",
                        lambda: ["codenav"], raising=False)
    monkeypatch.setattr(launcher, "codegraph_command",
                        lambda: ["codegraph"], raising=False)
    monkeypatch.setattr(
        launcher, "codenav_install_command",
        lambda: ["/stub/uv", "tool", "install", "--from",
                 "git+https://github.com/oraios/codenav", "codenav-agent"],
        raising=False)
    monkeypatch.setattr(
        launcher, "codegraph_install_command",
        lambda: ["/stub/uv", "tool", "install", "codegraphy"],
        raising=False)
    monkeypatch.setattr(
        launcher,
        "codegraph_upgrade_command",
        lambda: ["/stub/uv", "tool", "upgrade", "codegraphy"],
        raising=False,
    )
    monkeypatch.setattr(
        launcher, "_codegraph_installed_version", lambda: "0.9.47", raising=False
    )
    monkeypatch.setattr(
        launcher, "_codegraph_latest_version", lambda: "0.9.47", raising=False
    )
    # Default to a machine that needs no node runtime, so the node-runtime
    # preflight step is inert unless a test opts in. (Without this, the check
    # would read the real ~/.claude / ~/.codex and fire on machines lacking
    # node, breaking unrelated phase tests.)
    monkeypatch.setattr(
        launcher, "_client_node_need",
        lambda client: NodeNeed(generic=False, homebrew=False), raising=False)


def test_main_turns_keyboard_interrupt_into_clean_cancel(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(launcher.sys, "stdout", out)

    def interrupt(args):
        raise KeyboardInterrupt

    monkeypatch.setattr(launcher, "_main_v2", interrupt)

    try:
        rc = launcher.main([])
    except KeyboardInterrupt:
        rc = None

    visible = (
        _strip_ansi(out.getvalue())
        .replace("\r", "")
        .replace("\x1b[J", "")
    )
    assert rc == 130
    assert visible == "  ! cancelled\n"
    assert "Traceback" not in visible


def test_main_does_not_swallow_non_interrupt_exceptions(monkeypatch):
    def fail(args):
        raise RuntimeError("boom")

    monkeypatch.setattr(launcher, "_main_v2", fail)

    with pytest.raises(RuntimeError, match="boom"):
        launcher.main([])


def _set_codegraph_env(monkeypatch, *, global_="installed", graph="built",
                       integration="installed", hook="installed"):
    """Helper: set the four codegraph preflight env vars in one call."""
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_GLOBAL_STATUS", global_)
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_GRAPH_STATUS", graph)
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_INTEGRATION_STATUS", integration)
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_HOOK_STATUS", hook)


def _stub_preflight_inventory(
    monkeypatch,
    *,
    client="codex",
    sessions_total=174,
    sessions_to_delete=92,
    sessions_to_keep=82,
    records_total=None,
    records_to_delete=None,
    records_to_keep=None,
    criteria="sessions: all known homes + inactive longer than 5d",
):
    from local_dev.codenav_mcp_management.session_inventory import (
        AgentInventory,
        CountStats,
    )

    monkeypatch.setattr(
        launcher,
        "_inventory_for_preflight",
        lambda selected_client, project_root: AgentInventory(
            client=client,
            sessions=CountStats(
                total=sessions_total,
                to_delete=sessions_to_delete,
                to_keep=sessions_to_keep,
            ),
            criteria=criteria,
            records=CountStats(
                total=sessions_total if records_total is None else records_total,
                to_delete=(
                    sessions_to_delete
                    if records_to_delete is None
                    else records_to_delete
                ),
                to_keep=(
                    sessions_to_keep
                    if records_to_keep is None
                    else records_to_keep
                ),
            ),
        ),
        raising=False,
    )


def _stub_memory_inventory(
    monkeypatch,
    *,
    client="codex",
    stores=2,
    files=17,
    scope=None,
    warnings=(),
):
    from local_dev.codenav_mcp_management.memory_management import (
        MemoryInventory,
        MemoryStore,
    )

    memory_inventory = MemoryInventory(
        client=client,
        stores=tuple(
            MemoryStore(
                path=Path(f"/tmp/test-{client}-memory-{index}"),
                source="test",
                file_count=0,
            )
            for index in range(stores)
        ),
        file_count=files,
        scope=scope or (
            "all known Codex homes"
            if client == "codex"
            else "all Claude project memory + custom store"
        ),
        warnings=warnings,
    )
    monkeypatch.setattr(
        launcher,
        "scan_memory_inventory",
        lambda **kwargs: memory_inventory,
        raising=False,
    )
    return memory_inventory


@pytest.fixture(autouse=True)
def _stub_global_mcp_snapshot(monkeypatch):
    monkeypatch.setattr(
        launcher,
        "snapshot_global_lifecycle",
        lambda **kwargs: GlobalLifecycleSnapshot(
            ps_server_count=0,
            managed_server_count=0,
            orphan_server_count=0,
            lease_count=0,
            stale_lease_count=0,
        ),
        raising=False,
    )


def test_v2_preflight_renders_box_with_session_records_and_cleanup(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)
    _stub_preflight_inventory(
        monkeypatch,
        sessions_total=58,
        sessions_to_delete=35,
        sessions_to_keep=23,
        records_total=855,
        records_to_delete=358,
        records_to_keep=497,
    )
    _stub_memory_inventory(monkeypatch, stores=0, files=0)

    out = io.StringIO()
    launcher._render_preflight_overview_v2(stream=out)
    plain = _strip_ansi(out.getvalue())

    assert "sessions" in plain
    assert "├─ groups   58 total · 35 to delete · 23 to keep" in plain
    assert "├─ records  855 total · 358 to delete · 497 to keep" in plain
    assert "└─ cleanup  inactive longer than 5 days" in plain
    assert "· memory      codex" in plain
    assert "criteria" not in plain
    assert "retention" not in plain
    assert "cleanup" in plain
    box = launcher._preflight_box()
    assert "cleanup" not in {item.id for item in box.items}


def test_v2_preflight_inventory_scan_failure_renders_warning_row(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)

    def fail_scan(**kwargs):
        raise RuntimeError("inventory unavailable")

    monkeypatch.setattr(
        launcher,
        "_inventory_for_preflight",
        lambda client, project_root: fail_scan(),
    )
    memory_inventory = _stub_memory_inventory(monkeypatch, stores=0, files=0)

    box = launcher._preflight_box()
    rows = {item.id: item for item in box.items}

    assert rows["sessions"].status == "warn"
    assert "scan unavailable: inventory unavailable" in rows["sessions"].value
    assert rows["memory"].status == "info"
    assert rows["memory"].value == launcher.style_memory_tree(
        client=memory_inventory.client,
        stores=0,
        files=0,
        scope=memory_inventory.scope,
    )
    assert "cleanup" not in rows


def test_v2_preflight_offers_git_init_when_hook_step_in_non_git_repo(monkeypatch):
    """codegraph hook은 git post-commit/post-checkout 훅이라 git repo가 전제다.
    프로젝트가 git repo가 아니면 hook 단계에서 `git init`을 한 줄 동의로 제안하고,
    수락하면 init → hook install 순으로 진행해야 한다 (수동 git init 요구 없이)."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch, hook="missing")

    init_calls: list = []
    hook_calls: list = []

    out = io.StringIO()
    answers = iter(["y"])  # accept git init (which also implies hook install)
    launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: next(answers),
        is_git_repo=lambda project_root: False,
        init_git=lambda project_root: init_calls.append(project_root) or 0,
        install_codegraph_hooks=lambda project_root: hook_calls.append(project_root) or 0,
    )
    text = _strip_ansi(out.getvalue())
    assert "need a git repo" in text
    assert init_calls, "git init should run when the project is not a git repo"
    assert hook_calls, "hook install should run after git init succeeds"
    assert "initialized empty repo" in text
    assert "post-commit + post-checkout hooks installed" in text


def _node_resolver(*values):
    """A resolve_node stub returning each value in turn (last value sticks).

    Used to model node being missing on the first probe (triggering the prompt)
    and present on the post-install probe (reporting success)."""
    it = iter(values)
    state = {"last": None}

    def resolve():
        try:
            state["last"] = next(it)
        except StopIteration:
            pass
        return state["last"]

    return resolve


def test_v2_preflight_offers_node_install_when_required_and_missing(monkeypatch):
    """node를 쓰는 플러그인/MCP가 있는데 node가 없으면 `brew install node`를
    동의 프롬프트로 제안하고, 수락하면 설치 후 성공을 surface해야 한다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)  # codegraph fully installed -> no codegraph prompts

    install_calls: list = []

    out = io.StringIO()
    answers = iter(["y"])  # accept node install
    launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: next(answers),
        node_need_check=lambda client: NodeNeed(generic=True, homebrew=False),
        resolve_node=_node_resolver(None, ["/opt/homebrew/bin/node"]),
        homebrew_node_present=lambda: True,
        install_node=lambda *, stream=None: install_calls.append(1) or 0,
    )
    text = _strip_ansi(out.getvalue())
    assert install_calls, "brew install node should run"
    assert "brew install node" in text
    assert "installed at /opt/homebrew/bin/node" in text


def test_v2_preflight_runs_node_check_even_when_codegraph_unavailable(monkeypatch):
    """B1: codegraph CLI를 해석 못 해 codegraph 단계가 조기 종료돼도 node 체크는
    독립적으로 실행돼야 한다 (node와 codegraph는 무관)."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch, global_="missing")  # triggers codegraph-missing branch
    # codegraph entirely unresolvable -> cli install offer returns "unavailable",
    # which makes _run_preflight_v2 early-return from the codegraph section.
    monkeypatch.setattr(launcher, "codegraph_command", lambda: None, raising=False)
    monkeypatch.setattr(launcher, "codegraph_install_command", lambda: None, raising=False)
    monkeypatch.setattr(
        launcher, "node_install_command",
        lambda: ["/stub/brew", "install", "node"], raising=False)

    install_calls: list = []
    out = io.StringIO()
    answers = iter(["y"])  # accept node install
    launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: next(answers),
        node_need_check=lambda client: NodeNeed(generic=True, homebrew=False),
        resolve_node=_node_resolver(None, ["/opt/homebrew/bin/node"]),
        homebrew_node_present=lambda: True,
        install_node=lambda *, stream=None: install_calls.append(1) or 0,
    )
    text = _strip_ansi(out.getvalue())
    assert "cli unavailable" in text, "codegraph section should have early-returned"
    assert install_calls, "node check must still run despite codegraph early-return"
    assert "installed at /opt/homebrew/bin/node" in text


def test_v2_codenav_init_create_calls_codenav_cli(monkeypatch, tmp_path):
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "missing")

    captured = {}

    def fake_create(project_root):
        captured["root"] = project_root
        # simulate Codenav writing project.yml
        (project_root / ".codenav").mkdir(exist_ok=True)
        (project_root / ".codenav" / "project.yml").write_text("ok\n")
        return 0, ""

    monkeypatch.setattr(launcher, "_codenav_project_create", fake_create, raising=False)
    monkeypatch.setattr(launcher, "codenav_server_command", lambda: ["/fake/codenav"])
    out = io.StringIO()
    answers = iter(["y"])
    result = launcher._run_codenav_init_v2(
        project_root=tmp_path,
        stream=out,
        input_fn=lambda: next(answers),
    )
    assert result == "created"
    assert captured["root"] == tmp_path


def test_v2_codenav_init_create_failure_returns_failed(monkeypatch, tmp_path):
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "missing")
    monkeypatch.setattr(launcher, "_codenav_project_create",
                        lambda project_root: (1, ""), raising=False)
    monkeypatch.setattr(launcher, "codenav_server_command", lambda: ["/fake/codenav"])
    out = io.StringIO()
    answers = iter(["y"])
    result = launcher._run_codenav_init_v2(
        project_root=tmp_path,
        stream=out,
        input_fn=lambda: next(answers),
    )
    assert result == "failed"


def _inventory_snapshot(
    *, client="codex", total=10, to_delete=3, to_keep=7, error=None
):
    from local_dev.codenav_mcp_management.session_inventory import (
        AgentInventory,
        CountStats,
    )

    if error is not None:
        return launcher.InventorySnapshot(inventory=None, error=error)
    criteria = (
        "sessions: all projects + native retention 5d"
        if client == "claude"
        else "sessions: all known homes + inactive longer than 5d"
    )
    return launcher.InventorySnapshot(
        inventory=AgentInventory(
            client=client,
            sessions=CountStats(total=total, to_delete=to_delete, to_keep=to_keep),
            criteria=criteria,
        )
    )


def test_claude_preflight_reports_explicit_reset_without_automatic_deletion(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    monkeypatch.setattr(
        launcher,
        "scan_claude_inventory",
        lambda **kwargs: AgentInventory(
            client="claude",
            sessions=CountStats(total=10, to_delete=3, to_keep=7),
            records=CountStats(total=14, to_delete=5, to_keep=9),
            criteria="sessions: all projects + native retention 5d",
        ),
    )

    inventory = launcher._inventory_for_preflight("claude", str(tmp_path))

    assert inventory.sessions == CountStats(total=10, to_delete=0, to_keep=10)
    assert inventory.records == CountStats(total=14, to_delete=0, to_keep=14)
    assert inventory.criteria == "sessions: all projects + full reset only"
    rendered = _strip_ansi(launcher._sessions_value(inventory))
    assert "full reset on confirmation · no automatic deletion" in rendered
    assert "5 days" not in rendered


def _stub_isolated_main_preflight(monkeypatch, tmp_path):
    """Keep interactive main tests away from inherited user stores."""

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


def test_v2_start_mcp_with_spinner_returns_record_on_success(monkeypatch, tmp_path):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))

    fake_record = mock.Mock()
    fake_record.mcp_url = "http://127.0.0.1:9999/mcp"
    fake_record.dashboard_url = "http://127.0.0.1:9999/"
    monkeypatch.setattr(launcher, "ensure_server",
                        lambda scope, lease: fake_record, raising=False)

    out = io.StringIO()
    record = launcher._start_mcp_with_spinner(
        scope=mock.Mock(),
        lease=mock.Mock(),
        stream=out,
    )
    assert record is fake_record
    text = out.getvalue()
    assert "http://127.0.0.1:9999/mcp" in text


def test_v2_start_mcp_with_spinner_raises_on_failure(monkeypatch):
    def boom(scope, lease):
        raise RuntimeError("server unhealthy")
    monkeypatch.setattr(launcher, "ensure_server", boom, raising=False)

    out = io.StringIO()
    with pytest.raises(RuntimeError, match="server unhealthy"):
        launcher._start_mcp_with_spinner(scope=mock.Mock(), lease=mock.Mock(),
                                         stream=out)
    text = out.getvalue()
    assert "server unhealthy" in text or "preparing" in text


def test_v2_render_summary_box_includes_duration_and_conversation_reset():
    out = io.StringIO()
    summary = launcher._render_summary_v2(
        stream=out,
        client="codex",
        duration_seconds=125.0,
        cleanup_deleted=2,
        mcp_lifecycle="stopped",
        warnings=[],
        conversation_reset=True,
        reset_trace_targets=6,
    )
    assert summary is None  # writes to stream, no return
    text = out.getvalue()
    assert "summary" in text
    assert "2m 5s" in _strip_ansi(text) or "125" in _strip_ansi(text)
    assert (
        "2 sessions deleted · 6 conversation-state targets reset"
        in _strip_ansi(text)
    )
    assert "sessions" in _strip_ansi(text)
    assert f"\x1b[{launcher.AMBER}m" in text
    assert "memory" not in _strip_ansi(text)
    assert "stopped" in text


def test_v2_render_summary_includes_warnings():
    out = io.StringIO()
    launcher._render_summary_v2(
        stream=out,
        client="claude",
        duration_seconds=10.0,
        cleanup_deleted=0,
        mcp_lifecycle="kept",
        warnings=["codenav project create skipped"],
    )
    assert "codenav project create skipped" in out.getvalue()
    assert "sessions and memories kept" in _strip_ansi(out.getvalue())


def test_v2_shutdown_with_spinner_outputs_progress_then_done(monkeypatch):
    monkeypatch.delenv("CODENAV_AGENT_INTERACTIVE", raising=False)

    fake_stats = mock.Mock(
        sessions_before=1, sessions_closed=1, sessions_remaining=0,
        server_was_running=True, server_stopped=True,
    )

    out = io.StringIO()
    stats = launcher._stop_mcp_with_spinner(
        scope=mock.Mock(),
        lease_id="lease-1",
        server_instance_id="instance-1",
        stream=out,
        shutdown_fn=lambda scope, lease_id, server_instance_id: fake_stats,
    )
    assert stats is fake_stats
    text = out.getvalue()
    # spinner emitted "stopping" line, replaced with done line on completion
    assert "stopping" in text
    assert "stopped" in text or "done" in text


def test_v2_shutdown_with_spinner_propagates_exception(monkeypatch):
    monkeypatch.delenv("CODENAV_AGENT_INTERACTIVE", raising=False)

    def boom(scope, lease_id, server_instance_id):
        raise RuntimeError("shutdown failed")

    out = io.StringIO()
    with pytest.raises(RuntimeError, match="shutdown failed"):
        launcher._stop_mcp_with_spinner(
            scope=mock.Mock(),
            lease_id="lease-1",
            server_instance_id="instance-1",
            stream=out,
            shutdown_fn=boom,
        )
    text = out.getvalue()
    assert "stopping" in text or "shutdown failed" in text


def test_v2_main_returns_child_exit_code(monkeypatch, tmp_path):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "0")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)

    fake_record = mock.Mock()
    fake_record.mcp_url = "http://127.0.0.1:0/mcp"
    fake_record.dashboard_url = ""
    monkeypatch.setattr(launcher, "ensure_server",
                        lambda scope, lease: fake_record, raising=False)
    monkeypatch.setattr(launcher, "find_real_binary",
                        lambda client: "/usr/bin/true", raising=False)
    monkeypatch.setattr(launcher, "_remove_lease_and_shutdown_if_empty",
                        lambda scope, lease_id: mock.Mock(
                            sessions_before=1, sessions_closed=1, sessions_remaining=0,
                            server_was_running=True, server_stopped=True),
                        raising=False)

    rc = launcher._main_v2([])
    assert rc == 0


def test_codex_reset_defaults_to_keep_before_reset_scan(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")

    def unexpected_scan(**kwargs):
        raise AssertionError("keep choice must not enter the reset scan")

    monkeypatch.setattr(
        launcher,
        "scan_codex_session_catalog",
        unexpected_scan,
    )

    session_out = io.StringIO()
    sessions = launcher._run_session_choice_v2(
        stream=session_out,
        input_fn=lambda: "",
    )

    assert sessions == "keep"
    plain = _strip_ansi(session_out.getvalue())
    assert "Reset Codex sessions and memories before launch?" in plain
    assert "Keep all sessions and memories (default)" in plain
    assert "Delete all sessions, memories, and conversation traces" in plain
    assert "Select Codex sessions to force-delete" not in plain
    assert f"\x1b[{launcher.AMBER}m" in session_out.getvalue()


def test_codex_reset_choice_confirms_full_reset_without_session_catalog(
    monkeypatch,
):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")

    def unexpected_scan(**kwargs):
        raise AssertionError("full reset must not depend on a session catalog")

    monkeypatch.setattr(
        launcher,
        "scan_codex_session_catalog",
        unexpected_scan,
    )
    out = io.StringIO()
    answers = iter(("2", "yes"))

    choice = launcher._run_session_choice_v2(
        stream=out,
        input_fn=lambda: next(answers),
    )

    assert choice == "reset_all"
    plain = _strip_ansi(out.getvalue())
    assert "Reset Codex sessions and memories before launch?" in plain
    assert "Delete all sessions, memories, and conversation traces" in plain
    assert "currently running sessions" in plain
    assert "Select Codex sessions to force-delete" not in plain


def test_codex_full_reset_confirmation_cancel_keeps_everything(
    monkeypatch,
):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    answers = iter(("2", "no"))
    out = io.StringIO()

    choice = launcher._run_session_choice_v2(
        stream=out,
        input_fn=lambda: next(answers),
    )

    assert choice == "keep"
    plain = _strip_ansi(out.getvalue())
    assert "currently running sessions" in plain
    assert "Select Codex sessions to force-delete" not in plain


def test_codex_reset_action_uses_full_reset_backend(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    calls = []
    monkeypatch.setattr(
        launcher,
        "reset_all_codex_data",
        lambda **kwargs: calls.append(kwargs)
        or CodexResetResult(
            discovered_sessions=3,
            deleted_sessions=3,
            deleted_trace_targets=7,
            terminated_processes=2,
        ),
    )
    out = io.StringIO()

    result = launcher._run_codex_reset_v2(
        stream=out,
        child_args=(
            "--config",
            'sqlite_home="/tmp/codex-state"',
        ),
        working_directory=tmp_path,
    )

    assert result.succeeded
    assert calls == [
        {
            "home": Path.home(),
            "codex_home": tmp_path / ".codex",
            "working_directory": tmp_path,
            "cli_arguments": (
                "--config",
                'sqlite_home="/tmp/codex-state"',
            ),
        }
    ]
    plain = _strip_ansi(out.getvalue())
    assert "3/3 sessions" in plain
    assert "7 conversation-state targets deleted" in plain
    assert "2 runtimes stopped" in plain


def test_claude_reset_action_uses_official_purge_backend(monkeypatch, tmp_path):
    config_dir = tmp_path / ".claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config_dir))
    monkeypatch.setattr(
        launcher,
        "find_real_binary",
        lambda client: "/real/claude",
    )
    calls = []
    monkeypatch.setattr(
        launcher,
        "reset_all_claude_data",
        lambda **kwargs: calls.append(kwargs)
        or ClaudeResetResult(
            discovered_sessions=3,
            deleted_sessions=3,
            deleted_memory_stores=1,
            deleted_residual_targets=7,
            terminated_processes=2,
        ),
    )
    out = io.StringIO()

    project_root = tmp_path / "repo"
    result = launcher._run_claude_reset_v2(
        stream=out,
        project_root=project_root,
    )

    assert result.succeeded
    assert calls == [
        {
            "home": Path.home(),
            "claude_config_dir": config_dir,
            "real_claude_binary": "/real/claude",
            "current_project_root": project_root,
        }
    ]
    plain = _strip_ansi(out.getvalue())
    assert "3/3 sessions" in plain
    assert "1 memory stores deleted" in plain
    assert "7 conversation-state targets deleted" in plain
    assert "2 runtimes stopped" in plain


def test_claude_reset_rejects_explicit_empty_config_dir_without_backend_call(
    monkeypatch,
):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "")
    monkeypatch.setattr(
        launcher,
        "reset_all_claude_data",
        lambda **kwargs: pytest.fail("reset backend must not run"),
    )
    out = io.StringIO()

    result = launcher._run_claude_reset_v2(stream=out)

    assert result.succeeded is False
    assert "CLAUDE_CONFIG_DIR must not be empty" in (result.error or "")


def test_claude_cleanup_defaults_to_combined_keep(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "claude")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    session_out = io.StringIO()

    assert launcher._run_session_choice_v2(
        stream=session_out,
        input_fn=lambda: "",
    ) == "keep"
    plain = _strip_ansi(session_out.getvalue())
    assert "Reset Claude sessions and memories before launch?" in plain
    assert "Keep all sessions and memories (default)" in plain
    assert "Delete all sessions, memories, and conversation traces" in plain
    assert "automatic cleanup after 5 days" not in plain
    assert "Codex" not in plain


def test_claude_reset_choice_requires_local_cli_confirmation(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "claude")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    answers = iter(("2", "yes"))
    out = io.StringIO()

    choice = launcher._run_session_choice_v2(
        stream=out,
        input_fn=lambda: next(answers),
    )

    assert choice == "reset_all"
    plain = _strip_ansi(out.getvalue())
    assert "local Claude Code" in plain
    assert "currently running CLI sessions" in plain
    assert "Claude Desktop" not in plain
    assert "Codex" not in plain


def test_session_choice_bypasses_prompt_when_non_interactive(monkeypatch):
    monkeypatch.delenv("CODENAV_AGENT_INTERACTIVE", raising=False)
    session_out = io.StringIO()

    assert launcher._run_session_choice_v2(
        stream=session_out
    ) == "keep"
    assert session_out.getvalue() == ""


def _run_main_for_cleanup_choices(
    monkeypatch,
    tmp_path,
    *,
    client="codex",
    session_choice,
    session_choice_exception=None,
    call_public_main=False,
    captured_summary_warnings=None,
):
    (tmp_path / ".git").mkdir(exist_ok=True)
    (tmp_path / ".codenav").mkdir(exist_ok=True)
    (tmp_path / ".codenav" / "project.yml").write_text("project_name: test\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", client)
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    if client == "claude":
        monkeypatch.setenv(
            "CLAUDE_CONFIG_DIR",
            str(tmp_path / ".claude"),
        )
    _set_codegraph_env(monkeypatch)

    call_log: list[str] = []
    snapshot = _inventory_snapshot(
        client=client,
        total=1,
        to_delete=0,
        to_keep=1,
    )

    def fake_overview(*, stream=None):
        call_log.append("overview")
        return snapshot

    def fake_preflight(**kwargs):
        call_log.append("setup")
        return 0

    def fake_session_choice(**kwargs):
        call_log.append("session-choice")
        if session_choice_exception is not None:
            raise session_choice_exception
        return session_choice

    monkeypatch.setattr(launcher, "_render_preflight_overview_v2", fake_overview)
    monkeypatch.setattr(launcher, "_run_codenav_cli_install_v2", lambda **kwargs: None)
    monkeypatch.setattr(launcher, "_run_preflight_v2", fake_preflight, raising=False)
    monkeypatch.setattr(launcher, "_run_session_choice_v2", fake_session_choice,
                        raising=False)
    monkeypatch.setattr(
        launcher,
        "find_real_binary",
        lambda client: "/usr/bin/true",
    )
    monkeypatch.setattr(
        launcher,
        "_launch_bare_child",
        lambda *args, **kwargs: call_log.append("launch") or 0,
    )
    if captured_summary_warnings is not None:
        fake_record = mock.Mock(
            mcp_url="http://127.0.0.1:9999/mcp",
            dashboard_url="",
        )

        class FakeChild:
            def poll(self):
                return 0

            def terminate(self):
                return None

            def wait(self):
                return 0

        monkeypatch.setattr(
            launcher,
            "codenav_server_command",
            lambda: ["/fake/codenav"],
        )
        monkeypatch.setattr(
            launcher,
            "_start_mcp_with_spinner",
            lambda **kwargs: fake_record,
        )
        monkeypatch.setattr(
            launcher,
            "make_launcher_lease",
            lambda lease_id: mock.Mock(lease_id=lease_id),
        )
        monkeypatch.setattr(launcher, "_heartbeat_loop", lambda *args: None)
        monkeypatch.setattr(
            launcher,
            "build_child_command",
            lambda **kwargs: (["/usr/bin/true"], lambda: None),
        )
        monkeypatch.setattr(launcher, "open_dashboard_if_requested", lambda url: None)
        monkeypatch.setattr(
            launcher.subprocess,
            "Popen",
            lambda *args, **kwargs: call_log.append("launch") or FakeChild(),
        )
        monkeypatch.setattr(launcher.signal, "signal", lambda *args: None)
        monkeypatch.setattr(
            launcher,
            "_stop_mcp_with_spinner",
            lambda **kwargs: mock.Mock(
                server_stopped=True,
                server_was_running=True,
                sessions_remaining=0,
            ),
        )
        monkeypatch.setattr(
            launcher,
            "_render_summary_v2",
            lambda **kwargs: captured_summary_warnings.extend(kwargs["warnings"]),
        )

    entrypoint = launcher.main if call_public_main else launcher._main_v2
    return entrypoint([]), call_log


def test_v2_main_claude_keep_runs_no_cleanup(monkeypatch, tmp_path):
    rc, call_log = _run_main_for_cleanup_choices(
        monkeypatch,
        tmp_path,
        client="claude",
        session_choice="keep",
    )

    assert rc == 0
    assert call_log[:3] == [
        "overview",
        "setup",
        "session-choice",
    ]
    assert call_log[-1] == "launch"


def test_v2_main_claude_reset_all_uses_claude_backend(monkeypatch, tmp_path):
    reset_calls = []
    monkeypatch.setattr(
        launcher,
        "_run_claude_reset_v2",
        lambda **kwargs: reset_calls.append(kwargs)
        or ClaudeResetResult(
            discovered_sessions=4,
            deleted_sessions=4,
            deleted_memory_stores=1,
            deleted_residual_targets=6,
        ),
    )
    monkeypatch.setattr(
        launcher,
        "_run_codex_reset_v2",
        lambda **kwargs: pytest.fail("Claude reset must not call Codex backend"),
    )

    rc, call_log = _run_main_for_cleanup_choices(
        monkeypatch,
        tmp_path,
        client="claude",
        session_choice="reset_all",
    )

    assert rc == 0
    assert reset_calls == [
        {
            "stream": mock.ANY,
            "project_root": tmp_path,
        }
    ]
    assert call_log[-1] == "launch"


def test_v2_main_claude_reset_failure_aborts_before_launch(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        launcher,
        "_run_claude_reset_v2",
        lambda **kwargs: ClaudeResetResult(
            discovered_sessions=4,
            deleted_sessions=3,
            deleted_residual_targets=6,
            error="one session root remains",
        ),
    )
    monkeypatch.setattr(
        launcher,
        "_run_codex_reset_v2",
        lambda **kwargs: pytest.fail("Claude reset must not call Codex backend"),
    )

    rc, call_log = _run_main_for_cleanup_choices(
        monkeypatch,
        tmp_path,
        client="claude",
        session_choice="reset_all",
    )

    assert rc == 1
    assert "launch" not in call_log


def test_v2_main_codex_keep_runs_no_cleanup(monkeypatch, tmp_path):
    rc, call_log = _run_main_for_cleanup_choices(
        monkeypatch,
        tmp_path,
        session_choice="keep",
    )

    assert rc == 0
    assert call_log[-1] == "launch"


def test_v2_main_codex_reset_all_uses_combined_reset(
    monkeypatch,
    tmp_path,
):
    reset_calls = []
    monkeypatch.setattr(
        launcher,
        "_run_codex_reset_v2",
        lambda **kwargs: reset_calls.append(kwargs)
        or CodexResetResult(
            discovered_sessions=4,
            deleted_sessions=4,
            deleted_trace_targets=4,
        ),
    )

    rc, call_log = _run_main_for_cleanup_choices(
        monkeypatch,
        tmp_path,
        session_choice="reset_all",
    )

    assert rc == 0
    assert len(reset_calls) == 1
    assert set(reset_calls[0]) == {
        "stream",
        "child_args",
        "working_directory",
    }
    assert reset_calls[0]["child_args"] == ()
    assert reset_calls[0]["working_directory"] == tmp_path
    assert call_log[-1] == "launch"


def test_v2_main_codex_reset_failure_aborts_before_launch(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        launcher,
        "_run_codex_reset_v2",
        lambda **kwargs: CodexResetResult(
            discovered_sessions=4,
            deleted_sessions=3,
            deleted_trace_targets=7,
            error="one desktop WAL is still open",
        ),
    )

    rc, call_log = _run_main_for_cleanup_choices(
        monkeypatch,
        tmp_path,
        session_choice="reset_all",
    )

    assert rc == 1
    assert "launch" not in call_log


def test_v2_main_session_choice_ctrl_c_aborts_before_launch(
    monkeypatch,
    tmp_path,
):
    rc, call_log = _run_main_for_cleanup_choices(
        monkeypatch,
        tmp_path,
        client="claude",
        session_choice="keep",
        session_choice_exception=KeyboardInterrupt(),
        call_public_main=True,
    )

    assert rc == 130
    assert call_log[-1] == "session-choice"
    assert "launch" not in call_log


def test_v2_preflight_groups_memory_inventory_in_one_row(monkeypatch):
    """preflight overview는 box 렌더만 담당한다 — 어떤 prompt도 띄우지 않고
    memory/sessions/codenav/codegraph/context 행을 모두 한 번 그린다.
    """
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)
    _stub_preflight_inventory(
        monkeypatch,
        sessions_total=103,
        sessions_to_delete=0,
        sessions_to_keep=103,
    )
    _stub_memory_inventory(monkeypatch, client="codex", stores=2, files=17)

    out = io.StringIO()
    snapshot = launcher._render_preflight_overview_v2(stream=out)
    text = out.getvalue()
    plain = _strip_ansi(text)
    assert plain.count("· memory      codex") == 1
    assert "├─ stores   2 found" in plain
    assert "├─ files    17" in plain
    assert "└─ scope    all known Codex homes" in plain
    assert "├─ groups   103 total · 0 to delete · 103 to keep" in plain
    assert "├─ records  103 total · 0 to delete · 103 to keep" in plain
    assert "└─ cleanup  inactive longer than 5 days" in plain
    assert "criteria" not in plain
    assert "preflight" in text
    assert "codex" in text
    assert "codegraph global" in plain
    assert "codegraph graph" in plain
    assert "codegraph integration" in plain
    assert "codegraph hook" in plain
    ids = [item.id for item in launcher._preflight_box(snapshot).items]
    assert ids.count("memory") == 1
    assert ids.index("memory") + 1 == ids.index("sessions")


def test_v2_preflight_memory_scan_failure_keeps_session_row(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)
    _stub_preflight_inventory(
        monkeypatch,
        sessions_total=7,
        sessions_to_delete=2,
        sessions_to_keep=5,
    )
    monkeypatch.setattr(
        launcher,
        "scan_memory_inventory",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("memory unavailable")),
        raising=False,
    )

    out = io.StringIO()
    snapshot = launcher._render_preflight_overview_v2(stream=out)
    plain = _strip_ansi(out.getvalue())

    assert "! memory      scan unavailable: memory unavailable" in plain
    assert "sessions" in plain
    assert "├─ groups   7 total · 2 to delete · 5 to keep" in plain
    assert snapshot is not None
    assert snapshot.inventory is not None
    assert snapshot.error is None
    assert snapshot.memory_inventory is None
    assert snapshot.memory_error == "memory unavailable"


def test_v2_preflight_session_scan_failure_keeps_memory_row(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)
    memory_inventory = _stub_memory_inventory(
        monkeypatch,
        client="codex",
        stores=1,
        files=3,
    )
    monkeypatch.setattr(
        launcher,
        "_inventory_for_preflight",
        lambda client, project_root: (_ for _ in ()).throw(
            RuntimeError("sessions unavailable")
        ),
    )

    out = io.StringIO()
    snapshot = launcher._render_preflight_overview_v2(stream=out)
    plain = _strip_ansi(out.getvalue())

    assert "· memory      codex" in plain
    assert "sessions" in plain
    assert "scan unavailable: sessions unavailable" in plain
    assert snapshot is not None
    assert snapshot.inventory is None
    assert snapshot.error == "sessions unavailable"
    assert snapshot.memory_inventory is memory_inventory
    assert snapshot.memory_error is None


def test_v2_render_preflight_overview_scans_inventory_once(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)
    inventory = _inventory_snapshot().inventory
    memory_inventory = _stub_memory_inventory(monkeypatch)
    session_scan = mock.Mock(return_value=inventory)
    memory_scan = mock.Mock(return_value=memory_inventory)
    monkeypatch.setattr(launcher, "_inventory_for_preflight", session_scan)
    monkeypatch.setattr(launcher, "_memory_inventory_for_preflight", memory_scan,
                        raising=False)

    snapshot = launcher._render_preflight_overview_v2(stream=io.StringIO())

    assert snapshot is not None
    assert snapshot.inventory is inventory
    assert snapshot.error is None
    assert snapshot.memory_inventory is memory_inventory
    assert snapshot.memory_error is None
    session_scan.assert_called_once_with("codex", "/repo")
    memory_scan.assert_called_once_with("codex")


def test_preflight_box_includes_global_codenav_mcp_inventory(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)
    monkeypatch.setattr(
        launcher,
        "snapshot_global_lifecycle",
        lambda **kwargs: GlobalLifecycleSnapshot(
            ps_server_count=3,
            managed_server_count=2,
            orphan_server_count=1,
            lease_count=3,
            stale_lease_count=1,
        ),
        raising=False,
    )

    box = launcher._preflight_box()

    ids = [item.id for item in box.items]
    assert ids[ids.index("codenav") + 1] == "codenav-mcp"
    item = box.items[ids.index("codenav-mcp")]
    assert item.label == "codenav mcp"
    assert item.status == "warn"
    assert _strip_ansi(item.value) == (
        "server processes[3] → managed servers[2] · "
        "orphaned servers[1] · leases[3] · stale leases[1]"
    )


def test_preflight_box_marks_global_codenav_mcp_scan_failure_as_warn(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch)
    monkeypatch.setattr(
        launcher,
        "snapshot_global_lifecycle",
        lambda **kwargs: GlobalLifecycleSnapshot(
            ps_server_count=0,
            managed_server_count=0,
            orphan_server_count=0,
            lease_count=0,
            stale_lease_count=0,
            scan_failed=True,
        ),
        raising=False,
    )

    item = next(item for item in launcher._preflight_box().items if item.id == "codenav-mcp")

    assert item.status == "warn"
    assert item.value == "scan unavailable"


def test_v2_render_preflight_overview_skips_when_non_interactive(monkeypatch):
    """interactive=0이면 overview는 아무 것도 안 그린다."""
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "0")

    out = io.StringIO()
    launcher._render_preflight_overview_v2(stream=out)
    assert out.getvalue() == ""


def test_v2_main_clears_terminal_before_child_when_codenav_skipped(monkeypatch, tmp_path):
    """codenav init이 skipped/failed라 early-return으로 child를 띄울 때도
    CODENAV_AGENT_CLEAR_BEFORE_CHILD=1이면 화면을 청소해야 한다.
    그렇지 않으면 codex가 preflight 출력 아래에 그대로 이어붙어 가독성을 망친다.
    """
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_CLEAR_BEFORE_CHILD", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "missing")
    _set_codegraph_env(monkeypatch)
    _stub_isolated_main_preflight(monkeypatch, tmp_path)

    monkeypatch.setattr(launcher, "_run_preflight_v2",
                        lambda **kw: 0, raising=False)
    monkeypatch.setattr(launcher, "_run_codenav_init_v2",
                        lambda **kw: "skipped", raising=False)
    monkeypatch.setattr(launcher, "_run_session_choice_v2",
                        lambda **kw: "keep", raising=False)
    monkeypatch.setattr(launcher, "find_real_binary",
                        lambda client: "/usr/bin/true", raising=False)

    cleared: list = []
    monkeypatch.setattr(launcher, "clear_terminal_before_child",
                        lambda: cleared.append(True), raising=False)

    run_calls: list = []

    class _Result:
        returncode = 0

    def fake_run(cmd, *a, **k):
        run_calls.append(("run", tuple(cleared)))
        return _Result()

    monkeypatch.setattr(launcher.subprocess, "run", fake_run)

    rc = launcher._main_v2([])
    assert rc == 0
    # The clear must fire BEFORE subprocess.run is invoked.
    assert run_calls == [("run", (True,))]


# --- Dynamic prompt-default rules -------------------------------------------
#
# Rule (per user request):
#   1. Codenav init prompt          -> default=No  (only shown when missing)
#   2. codegraph project init       -> default=No  (graph.json missing)
#   3. codegraph global/integration -> fresh init 뒤에는 Yes; 기존 graph의
#                                     누락 복구에서는 No
#   4. codegraph hook install       -> default=Yes (always)
#   5. final "Run <client>?"       -> default=Yes (always)
#
# Defaults are observable two ways: (a) the [Y/n]/[y/N] suffix written by
# confirm() and (b) what happens when the user submits an empty line.


def test_v2_codenav_init_prompt_defaults_to_no(monkeypatch, tmp_path):
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "missing")
    out = io.StringIO()
    answers = iter([""])  # bare Enter
    result = launcher._run_codenav_init_v2(
        project_root=tmp_path,
        stream=out,
        input_fn=lambda: next(answers),
    )
    assert result == "skipped"
    assert "[y/N]" in out.getvalue()


def test_v2_preflight_codegraph_integration_default_no_even_when_codenav_and_global_done(monkeypatch):
    """사용자 선호(2026-07-23): Codenav/global이 모두 done이어도 통합 프롬프트는
    여전히 No가 기본값 — 실수로 Enter를 쳐도 install이 실행되지 않는다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "claude")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch, integration="missing")  # global=installed

    integration_calls: list = []
    out = io.StringIO()
    answers = iter([""])  # bare Enter -> should decline (No default)
    launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: next(answers),
        codenav_state="managed",
        install_codegraph_integration=lambda root, client:
            integration_calls.append(client) or 0,
    )
    assert integration_calls == []
    assert "[y/N]" in out.getvalue()


def test_v2_preflight_codegraph_hook_prompt_defaults_to_yes(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "claude")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    _set_codegraph_env(monkeypatch, hook="missing")  # integration=installed

    hook_calls: list = []
    out = io.StringIO()
    answers = iter([""])  # bare Enter
    launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: next(answers),
        is_git_repo=lambda project_root: True,
        install_codegraph_hooks=lambda root: hook_calls.append(root) or 0,
    )
    assert len(hook_calls) == 1
    assert "[Y/n]" in out.getvalue()


# --- Future linked-worktree setup ------------------------------------------


def _init_worktree_setup_repo(root: Path) -> None:
    subprocess.run(
        ["git", "init", "-b", "main", str(root)],
        check=True,
        capture_output=True,
        text=True,
    )


def test_worktree_setup_prompt_defaults_to_no_and_changes_nothing(
    monkeypatch,
    tmp_path,
):
    """Changing the prompt default must silently install a project Git hook."""
    _init_worktree_setup_repo(tmp_path)
    (tmp_path / ".codenav").mkdir()
    (tmp_path / ".codenav" / "project.yml").write_text("project_name: sample\n")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    out = io.StringIO()

    launcher._run_worktree_setup_v2(
        tmp_path,
        stream=out,
        input_fn=lambda: "",
    )

    assert "[y/N]" in out.getvalue()
    assert worktree_setup_installed(tmp_path) is False


def test_worktree_setup_yes_installs_and_reports_selected_asset_scopes(
    monkeypatch,
    tmp_path,
):
    """Omitting a selected scope must make future worktrees incomplete."""
    _init_worktree_setup_repo(tmp_path)
    (tmp_path / ".env.local").write_text("ENV=test\n")
    (tmp_path / ".codenav").mkdir()
    (tmp_path / ".codenav" / "project.yml").write_text("project_name: sample\n")
    (tmp_path / "codegraph-out").mkdir()
    (tmp_path / "codegraph-out" / "graph.json").write_text("{}\n")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    out = io.StringIO()

    launcher._run_worktree_setup_v2(
        tmp_path,
        stream=out,
        input_fn=lambda: "y",
    )

    visible = _strip_ansi(out.getvalue())
    assert worktree_setup_installed(tmp_path) is True
    assert "worktree setup" in visible
    assert ".env.local" in visible
    assert "Codenav" in visible
    assert "Codegraph" in visible


def test_worktree_setup_skips_ineligible_and_already_installed_roots(
    monkeypatch,
    tmp_path,
):
    """Prompting outside one eligible primary checkout is unwanted mutation risk."""
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / ".codenav").mkdir()
    (plain / ".codenav" / "project.yml").write_text("project_name: plain\n")
    launcher._run_worktree_setup_v2(
        plain,
        stream=io.StringIO(),
        input_fn=lambda: pytest.fail("non-Git root must not prompt"),
    )

    primary = tmp_path / "primary"
    linked = tmp_path / "linked"
    _init_worktree_setup_repo(primary)
    subprocess.run(
        ["git", "-C", str(primary), "config", "user.name", "Dotsync Tests"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(primary), "config", "user.email", "dotsync@example.test"],
        check=True,
    )
    (primary / "tracked.txt").write_text("tracked\n")
    subprocess.run(["git", "-C", str(primary), "add", "tracked.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(primary), "commit", "-m", "initial"],
        check=True,
        capture_output=True,
    )
    (primary / ".codenav").mkdir()
    (primary / ".codenav" / "project.yml").write_text("project_name: sample\n")
    install_worktree_setup_hook(primary)
    launcher._run_worktree_setup_v2(
        primary,
        stream=io.StringIO(),
        input_fn=lambda: pytest.fail("installed setup must not prompt"),
    )
    subprocess.run(
        ["git", "-C", str(primary), "worktree", "add", "-b", "linked", str(linked)],
        check=True,
        capture_output=True,
    )
    launcher._run_worktree_setup_v2(
        linked,
        stream=io.StringIO(),
        input_fn=lambda: pytest.fail("linked worktree must not prompt"),
    )


def test_worktree_setup_is_inert_for_noninteractive_launch(monkeypatch, tmp_path):
    """Removing the interactive gate must mutate hooks in scripted launches."""
    _init_worktree_setup_repo(tmp_path)
    (tmp_path / ".codenav").mkdir()
    (tmp_path / ".codenav" / "project.yml").write_text("project_name: sample\n")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "0")

    launcher._run_worktree_setup_v2(
        tmp_path,
        stream=io.StringIO(),
        input_fn=lambda: pytest.fail("noninteractive launch must not prompt"),
    )

    assert worktree_setup_installed(tmp_path) is False


def test_main_runs_worktree_setup_after_preflight_before_session_choice(
    monkeypatch,
    tmp_path,
):
    """Moving setup before preflight must miss newly created opt-in markers."""
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setattr(launcher, "find_project_root", lambda cwd: tmp_path)
    monkeypatch.setattr(launcher, "find_real_binary", lambda client: "/usr/bin/true")
    monkeypatch.setattr(launcher, "_render_preflight_overview_v2", lambda: None)
    monkeypatch.setattr(launcher, "codenav_opted_in", lambda root: False)
    monkeypatch.setattr(launcher, "_run_codenav_init_v2", lambda **kwargs: "skipped")
    order: list[str] = []
    monkeypatch.setattr(
        launcher,
        "_run_preflight_v2",
        lambda **kwargs: order.append("preflight") or 0,
    )
    monkeypatch.setattr(
        launcher,
        "_run_worktree_setup_v2",
        lambda root: order.append("worktree"),
        raising=False,
    )
    monkeypatch.setattr(
        launcher,
        "_run_session_choice_v2",
        lambda: order.append("sessions") or "keep",
    )
    monkeypatch.setattr(launcher, "_launch_bare_child", lambda *args, **kwargs: 0)

    assert launcher._main_v2([]) == 0
    assert order == ["preflight", "worktree", "sessions"]


# --- External CLI resolution for prompt actions ------------------------------
#
# codenav/codegraph는 PATH에 없을 수 있다 (codenav는 uvx로만 돌고, codegraph는
# uv tool bin인 ~/.local/bin에 산다 — 둘 다 interactive PATH 밖). 프롬프트의
# Yes 액션은 bare `which` 대신 external_cli resolver가 돌려준 argv를 그대로
# 실행해야 한다. 그렇지 않으면 Yes가 조용히 exit 2로 끝난다.


def test_v2_codenav_init_success_shows_clean_row_not_raw_output(monkeypatch, tmp_path):
    """③: 생성 성공 시 codenav의 날 출력(언어 프롬프트/pydantic 경고)을 흘리지 않고
    깔끔한 한 줄 상태 행만 보여준다."""
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "missing")

    def fake_create(project_root):
        (project_root / ".codenav").mkdir(exist_ok=True)
        (project_root / ".codenav" / "project.yml").write_text("ok\n")
        return 0, (
            "UserWarning: Core Pydantic V1 ...\n"
            "Enable ruby (0.97%)? [y/N] Enable bash? [y/N]\n"
            "Generated project with languages {python} ...\n"
        )

    monkeypatch.setattr(launcher, "_codenav_project_create", fake_create, raising=False)
    monkeypatch.setattr(launcher, "codenav_server_command", lambda: ["/fake/codenav"])
    out = io.StringIO()
    answers = iter(["y"])
    result = launcher._run_codenav_init_v2(
        project_root=tmp_path,
        stream=out,
        input_fn=lambda: next(answers),
    )
    text = _strip_ansi(out.getvalue())
    assert result == "created"
    assert "project created" in text
    assert "Enable ruby" not in text  # raw codenav noise suppressed on success
    assert "Pydantic" not in text


def test_v2_codenav_init_failure_dumps_captured_output(monkeypatch, tmp_path):
    """③: 실패 시에는 캡처한 codenav 출력을 들여쓰기 덤프해 원인 추적을 돕는다."""
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "missing")
    monkeypatch.setattr(
        launcher, "_codenav_project_create",
        lambda project_root: (1, "codenav exploded: real traceback line\n"),
        raising=False,
    )
    monkeypatch.setattr(launcher, "codenav_server_command", lambda: ["/fake/codenav"])
    out = io.StringIO()
    answers = iter(["y"])
    result = launcher._run_codenav_init_v2(
        project_root=tmp_path,
        stream=out,
        input_fn=lambda: next(answers),
    )
    text = _strip_ansi(out.getvalue())
    assert result == "failed"
    assert "codenav exploded: real traceback line" in text  # dumped for diagnosis


def test_v2_main_keep_launches_bare_when_codenav_cli_missing(
    monkeypatch, tmp_path, capsys
):
    """project.yml이 있어도(managed) codenav CLI 자체를 못 찾으면 scoped server를
    띄울 수 없다 — traceback 대신 경고 한 줄을 남기고 bare child로 강등한다.
    keep을 선택하면 bare launch 전에도 정리는 실행하지 않는다."""
    (tmp_path / ".git").mkdir()
    (tmp_path / ".codenav").mkdir()
    (tmp_path / ".codenav" / "project.yml").write_text("project_name: test\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS", "managed")
    monkeypatch.delenv("CODENAV_AGENT_CLEAR_BEFORE_CHILD", raising=False)
    _set_codegraph_env(monkeypatch)

    snapshot = _inventory_snapshot(
        client="claude",
        total=1,
        to_delete=0,
        to_keep=1,
    )
    monkeypatch.setattr(launcher, "_render_preflight_overview_v2",
                        lambda *, stream=None: snapshot, raising=False)
    monkeypatch.setattr(launcher, "_run_codenav_cli_install_v2",
                        lambda **kw: "declined", raising=False)
    monkeypatch.setattr(launcher, "_run_preflight_v2",
                        lambda **kw: 0, raising=False)
    monkeypatch.setattr(launcher, "_run_worktree_setup_v2",
                        lambda root: None, raising=False)
    monkeypatch.setattr(launcher, "_run_session_choice_v2",
                        lambda **kw: "keep", raising=False)
    monkeypatch.setattr(launcher, "codenav_server_command",
                        lambda: None, raising=False)
    monkeypatch.setattr(launcher, "find_real_binary",
                        lambda client: "/usr/bin/true", raising=False)
    monkeypatch.setattr(launcher, "_start_mcp_with_spinner",
                        lambda **kw: pytest.fail("scoped server must not start"),
                        raising=False)
    monkeypatch.setattr(launcher, "ensure_server",
                        lambda *a, **k: pytest.fail("scoped server must not start"),
                        raising=False)

    run_calls = []

    class _Result:
        returncode = 0

    def fake_run(cmd, *a, **k):
        run_calls.append(cmd)
        return _Result()

    monkeypatch.setattr(launcher.subprocess, "run", fake_run)

    rc = launcher._main_v2([])
    assert rc == 0
    assert run_calls == [["/usr/bin/true"]]
    out = _strip_ansi(capsys.readouterr().out)
    assert "codenav CLI" in out


# --- CLI self-install prompts -------------------------------------------------
#
# codenav/codegraph CLI가 머신에 없으면 preflight 질문 단계에서 설치 여부를 묻고,
# Yes면 uv tool로 설치한다. 이미 해석되는 머신에서는 질문 자체가 나타나지 않아
# 기존 동작이 바뀌지 않는다 (no side effects).


def test_codenav_cli_install_phase_declines_without_installing(monkeypatch):
    monkeypatch.setattr(launcher, "codenav_server_command",
                        lambda: None, raising=False)
    out = io.StringIO()
    answers = iter(["n"])
    state = launcher._run_codenav_cli_install_v2(
        stream=out, input_fn=lambda: next(answers),
        install_fn=lambda: pytest.fail("must not install on decline"))
    assert state == "declined"


def test_codenav_cli_install_phase_warns_without_uv(monkeypatch):
    monkeypatch.setattr(launcher, "codenav_server_command",
                        lambda: None, raising=False)
    monkeypatch.setattr(launcher, "codenav_install_command",
                        lambda: None, raising=False)
    out = io.StringIO()
    state = launcher._run_codenav_cli_install_v2(
        stream=out, input_fn=lambda: pytest.fail("no prompt without uv"))
    assert state == "unavailable"
    assert "uv" in _strip_ansi(out.getvalue())


# --- CLI install output streaming ----------------------------------------------
#
# uv tool install의 패키지 벽 출력은 숨긴다: 설치 중에는 spinner 행 하나에
# 마지막 의미 있는 줄(패키지 1개)만 갱신해 보여주고, 실패했을 때만 캡처한
# 전체 출력을 들여쓰기 dump로 풀어 원인을 남긴다.


class _FakeInstallProc:
    def __init__(self, lines, returncode):
        self.stdout = iter(lines)
        self._returncode = returncode

    def wait(self):
        return self._returncode


def test_tool_install_streaming_hides_uv_output_on_success():
    lines = [
        "Resolved 74 packages in 20.57s\n",
        " + cffi==2.0.0\n",
        " + httpcore==1.0.9\n",
        "Installed 3 executables: codenav, codenav-agent, codenav-hooks\n",
    ]
    out = io.StringIO()
    rc = launcher._run_tool_install_streaming(
        ["/stub/uv", "tool", "install", "codenav-agent"],
        label="codenav cli",
        stream=out,
        popen_fn=lambda cmd, **kw: _FakeInstallProc(lines, 0),
        tick_interval=999.0,
    )
    assert rc == 0
    text = _strip_ansi(out.getvalue())
    # 성공하면 uv 출력은 dump되지 않는다 (들여쓰기 dump 라인이 없어야 한다).
    assert "    + cffi==2.0.0" not in text
    # 진행 행에는 줄이 도착할 때마다 마지막 값 하나가 spinner 옆에 갱신된다.
    assert "cffi==2.0.0" in text


def test_tool_install_streaming_dumps_output_on_failure():
    lines = [
        "Resolved 2 packages in 1.00s\n",
        "error: Request failed after 3 retries\n",
    ]
    out = io.StringIO()
    rc = launcher._run_tool_install_streaming(
        ["/stub/uv", "tool", "install", "codenav-agent"],
        label="codenav cli",
        stream=out,
        popen_fn=lambda cmd, **kw: _FakeInstallProc(lines, 2),
        tick_interval=999.0,
    )
    assert rc == 2
    text = _strip_ansi(out.getvalue())
    # 실패 시 캡처한 uv 출력이 들여쓰기 dump로 그대로 보존된다.
    assert "    error: Request failed after 3 retries" in text
    assert "    Resolved 2 packages in 1.00s" in text


def test_tool_install_streaming_handles_process_start_failure():
    def missing_executable(*args, **kwargs):
        raise FileNotFoundError("uv disappeared")

    out = io.StringIO()

    rc = launcher._run_tool_install_streaming(
        ["/gone/uv", "tool", "upgrade", "codegraphy"],
        label="codegraph cli",
        stream=out,
        popen_fn=missing_executable,
    )

    assert rc == 127
    assert "uv disappeared" in _strip_ansi(out.getvalue())


# --- install prompt wording -----------------------------------------------------
#
# 설치 제안 프롬프트는 "상태(없음) → 질문 → (명령어)" 순서로 읽힌다.
# 명령어가 문장 주어처럼 먼저 나오지 않는다.


def test_v2_codenav_init_installs_cli_before_project_create(monkeypatch, tmp_path):
    resolution = [None]
    order = []

    monkeypatch.setattr(launcher, "codenav_server_command", lambda: resolution[0])

    def fake_install(**kwargs):
        order.append("cli")
        resolution[0] = ["/fake/codenav"]
        return "installed"

    def fake_create(project_root):
        order.append("create")
        (project_root / ".codenav").mkdir()
        (project_root / ".codenav" / "project.yml").write_text("project_name: test\n")
        return 0, ""

    monkeypatch.setattr(launcher, "_run_codenav_cli_install_v2", fake_install)
    monkeypatch.setattr(launcher, "_codenav_project_create", fake_create)

    result = launcher._run_codenav_init_v2(
        project_root=tmp_path,
        stream=io.StringIO(),
        input_fn=lambda: "y",
    )

    assert result == "created"
    assert order == ["cli", "create"]


def test_v2_preflight_offers_codegraph_cli_install_before_actions(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_GLOBAL_STATUS", "missing")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_GRAPH_STATUS", "built")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_INTEGRATION_STATUS", "installed")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_HOOK_STATUS", "installed")

    resolution = [None]
    monkeypatch.setattr(launcher, "codegraph_command",
                        lambda: resolution[0], raising=False)

    def fake_cli_install():
        resolution[0] = ["codegraph"]
        return 0

    global_calls = []
    out = io.StringIO()
    answers = iter(["y", "y"])  # CLI 설치 → global skill 설치
    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: next(answers),
        install_codegraph_cli=fake_cli_install,
        install_codegraph_global=lambda client: global_calls.append(client) or 0,
    )
    assert rc == 0
    assert global_calls == ["codex"]
    text = _strip_ansi(out.getvalue())
    assert "uv tool install codegraphy" in text


def test_v2_preflight_codegraph_opt_out_runs_no_codegraph_actions(
    monkeypatch, tmp_path,
):
    """그래프가 없는 프로젝트의 기본 No는 Codegraph를 전혀 초기화하지 않는다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_CLI_STATUS", "missing")
    _set_codegraph_env(
        monkeypatch,
        global_="missing",
        graph="missing",
        integration="missing",
        hook="missing",
    )
    monkeypatch.setattr(
        launcher,
        "_run_codegraph_version_check_v2",
        lambda **kwargs: pytest.fail("must not check version without opt-in"),
        raising=False,
    )

    out = io.StringIO()
    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: "",
        install_codegraph_cli=lambda: pytest.fail("must not install cli"),
        install_codegraph_global=lambda client: pytest.fail("must not install skill"),
        install_codegraph_integration=lambda root, client: pytest.fail(
            "must not install integration"
        ),
        install_codegraph_hooks=lambda root: pytest.fail("must not install hooks"),
    )

    text = _strip_ansi(out.getvalue())
    assert rc == 0
    assert "Initialize Codegraph for this project?" in text
    assert "[y/N]" in text
    assert "Codegraph disabled for this project" in text
    assert not (tmp_path / "codegraph-out").exists()


def test_v2_preflight_checks_codegraph_version_for_opted_in_project(
    monkeypatch, tmp_path,
):
    """기존 graph.json opt-in 프로젝트만 최신 버전 확인을 실행한다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    _set_codegraph_env(monkeypatch)

    calls = []
    monkeypatch.setattr(
        launcher,
        "_run_codegraph_version_check_v2",
        lambda **kwargs: calls.append(kwargs),
        raising=False,
    )
    out = io.StringIO()

    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: pytest.fail("current version must not prompt"),
    )

    assert rc == 0
    assert len(calls) == 1
    assert calls[0]["stream"] is out


def test_v2_preflight_offers_refresh_after_codegraph_cli_upgrade(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    _set_codegraph_env(monkeypatch)
    monkeypatch.setattr(
        launcher,
        "_run_codegraph_version_check_v2",
        lambda **kwargs: "upgraded",
        raising=False,
    )
    monkeypatch.setattr(
        launcher, "_is_linked_worktree", lambda root: False, raising=False
    )
    refreshed = []
    out = io.StringIO()

    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: pytest.fail("upgrade consent already covers refresh"),
        install_codegraph_global=lambda client: refreshed.append("user skill") or 0,
        install_codegraph_integration=lambda root, client:
            refreshed.append("project integration") or 0,
        install_codegraph_hooks=lambda root: refreshed.append("hooks") or 0,
    )

    assert rc == 0
    assert refreshed == ["user skill", "project integration", "hooks"]
    text = _strip_ansi(out.getvalue())
    assert "user skill refreshed" in text
    assert "project integration refreshed" in text
    assert "hooks refreshed" in text


def test_v2_preflight_upgrade_keeps_linked_worktree_query_only(
    monkeypatch, tmp_path,
):
    """CLI 업그레이드 후에도 linked checkout의 프로젝트 파일은 갱신하지 않는다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    _set_codegraph_env(monkeypatch)
    monkeypatch.setattr(
        launcher,
        "_run_codegraph_version_check_v2",
        lambda **kwargs: "upgraded",
        raising=False,
    )
    monkeypatch.setattr(
        launcher, "_is_linked_worktree", lambda root: True, raising=False
    )
    refreshed = []
    out = io.StringIO()

    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: pytest.fail("upgrade consent already covers refresh"),
        install_codegraph_global=lambda client: refreshed.append("user skill") or 0,
        install_codegraph_integration=lambda root, client: pytest.fail(
            "linked worktree integration must remain query-only"
        ),
        install_codegraph_hooks=lambda root: pytest.fail(
            "linked worktree hooks must remain query-only"
        ),
    )

    assert rc == 0
    assert refreshed == ["user skill"]
    text = _strip_ansi(out.getvalue())
    assert "linked worktree remains query-only" in text
    assert "codegraph codex install; codegraph hook install" in text


def test_codegraph_version_check_offers_newer_release_with_default_no(monkeypatch):
    """새 버전은 현재/최신 버전을 보여주되 Enter만으로 설치하지 않는다."""
    monkeypatch.setattr(
        launcher, "_codegraph_installed_version", lambda: "0.9.44", raising=False
    )
    monkeypatch.setattr(
        launcher, "_codegraph_latest_version", lambda: "0.9.47", raising=False
    )
    monkeypatch.setattr(
        launcher,
        "_codegraph_cli_upgrade",
        lambda **kwargs: pytest.fail("default No must not upgrade"),
        raising=False,
    )
    out = io.StringIO()

    result = launcher._run_codegraph_version_check_v2(
        stream=out,
        input_fn=lambda: "",
    )

    text = _strip_ansi(out.getvalue())
    assert result == "declined"
    assert "Codegraph update available: 0.9.44 → 0.9.47" in text
    assert "Upgrade Codegraph now?" in text
    assert "installed Codegraph components will also be refreshed" in text
    assert "[y/N]" in text


def test_codegraph_version_check_reprobes_after_upgrade(monkeypatch):
    """업그레이드 성공은 CLI를 다시 읽어 새 버전이 확인되어야 한다."""
    installed_versions = iter(["0.9.44", "0.9.47"])
    monkeypatch.setattr(
        launcher,
        "_codegraph_installed_version",
        lambda: next(installed_versions),
        raising=False,
    )
    monkeypatch.setattr(
        launcher, "_codegraph_latest_version", lambda: "0.9.47", raising=False
    )
    monkeypatch.setattr(
        launcher, "_codegraph_cli_upgrade", lambda **kwargs: 0, raising=False
    )
    out = io.StringIO()

    result = launcher._run_codegraph_version_check_v2(
        stream=out,
        input_fn=lambda: "y",
    )

    assert result == "upgraded"
    assert "updated to 0.9.47" in _strip_ansi(out.getvalue())


def test_codegraph_version_check_warns_below_worktree_safe_minimum(monkeypatch):
    """0.9.14 미만은 최신 조회가 실패해도 worktree 안전성 경고를 남긴다."""
    monkeypatch.setattr(
        launcher, "_codegraph_installed_version", lambda: "0.9.13", raising=False
    )
    monkeypatch.setattr(
        launcher, "_codegraph_latest_version", lambda: None, raising=False
    )
    out = io.StringIO()

    launcher._run_codegraph_version_check_v2(
        stream=out,
        input_fn=lambda: pytest.fail("offline latest lookup must not prompt"),
    )

    text = _strip_ansi(out.getvalue())
    assert "0.9.13" in text
    assert "minimum 0.9.14" in text
    assert "linked-worktree-safe hooks" in text


def test_codegraph_version_check_does_not_prompt_without_uv(monkeypatch):
    monkeypatch.setattr(
        launcher, "_codegraph_installed_version", lambda: "0.9.44", raising=False
    )
    monkeypatch.setattr(
        launcher, "_codegraph_latest_version", lambda: "0.9.47", raising=False
    )
    monkeypatch.setattr(
        launcher, "codegraph_upgrade_command", lambda: None, raising=False
    )
    out = io.StringIO()

    result = launcher._run_codegraph_version_check_v2(
        stream=out,
        input_fn=lambda: pytest.fail("unavailable uv must not prompt"),
    )

    assert result == "unavailable"
    text = _strip_ansi(out.getvalue())
    assert "0.9.44 → 0.9.47" in text
    assert "uv not found" in text


def test_v2_preflight_codegraph_opt_in_builds_before_project_setup(
    monkeypatch, tmp_path,
):
    """Yes는 marker를 실제 생성한 뒤 integration과 hook을 설치한다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_CLI_STATUS", "installed")
    _set_codegraph_env(
        monkeypatch,
        global_="missing",
        graph="missing",
        integration="missing",
        hook="missing",
    )

    order = []

    def build_graph(project_root):
        order.append("build")
        out_dir = project_root / "codegraph-out"
        out_dir.mkdir()
        (out_dir / "graph.json").write_text('{"nodes": [], "links": []}\n')
        return 0, "Code graph updated.\n"

    monkeypatch.setattr(
        launcher, "_codegraph_graph_create", build_graph, raising=False
    )
    monkeypatch.setattr(
        launcher, "_is_linked_worktree", lambda root: False, raising=False
    )
    monkeypatch.setattr(
        launcher,
        "_run_codegraph_version_check_v2",
        lambda **kwargs: order.append("version") or "current",
        raising=False,
    )
    answers = iter(["y", "", "", ""])
    out = io.StringIO()
    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: next(answers),
        install_codegraph_global=lambda client: order.append("global") or 0,
        install_codegraph_integration=lambda root, client:
            order.append("integration") or 0,
        install_codegraph_hooks=lambda root: order.append("hook") or 0,
        is_git_repo=lambda root: True,
    )

    assert rc == 0
    assert order == ["version", "build", "global", "integration", "hook"]
    assert "codegraph-out/graph.json created" in _strip_ansi(out.getvalue())


def test_v2_preflight_codegraph_build_requires_real_marker(monkeypatch, tmp_path):
    """CLI exit 0만으로 성공 처리하지 않고 graph.json postcondition을 확인한다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_CLI_STATUS", "installed")
    _set_codegraph_env(monkeypatch, graph="missing", integration="missing")
    monkeypatch.setattr(
        launcher,
        "_codegraph_graph_create",
        lambda root: (0, "command exited without creating a graph\n"),
        raising=False,
    )
    monkeypatch.setattr(
        launcher, "_is_linked_worktree", lambda root: False, raising=False
    )

    out = io.StringIO()
    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: "y",
        install_codegraph_integration=lambda root, client: pytest.fail(
            "must not integrate without graph.json"
        ),
        install_codegraph_hooks=lambda root: pytest.fail(
            "must not install hooks without graph.json"
        ),
    )

    assert rc == 0
    assert "initial graph build failed" in _strip_ansi(out.getvalue())


def test_v2_preflight_codegraph_failed_build_removes_new_partial_marker(
    monkeypatch, tmp_path,
):
    """실패한 최초 build가 만든 graph.json을 다음 실행의 opt-in으로 남기지 않는다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_CLI_STATUS", "installed")
    _set_codegraph_env(monkeypatch, graph="missing")
    monkeypatch.setattr(
        launcher, "_is_linked_worktree", lambda root: False, raising=False
    )

    def fail_after_marker(project_root):
        graph_dir = project_root / "codegraph-out"
        graph_dir.mkdir()
        (graph_dir / "graph.json").write_text("partial\n")
        return 1, "build failed after partial output\n"

    monkeypatch.setattr(
        launcher, "_codegraph_graph_create", fail_after_marker, raising=False
    )

    out = io.StringIO()
    rc = launcher._run_preflight_v2(stream=out, input_fn=lambda: "y")

    assert rc == 0
    assert not (tmp_path / "codegraph-out" / "graph.json").exists()
    assert "initial graph build failed" in _strip_ansi(out.getvalue())


def test_v2_preflight_codegraph_does_not_initialize_in_linked_worktree(
    monkeypatch, tmp_path,
):
    """Canonical graph가 없으면 linked worktree에 독립 그래프를 만들지 않는다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    _set_codegraph_env(monkeypatch, graph="missing")
    monkeypatch.setattr(
        launcher, "_is_linked_worktree", lambda root: True, raising=False
    )
    monkeypatch.setattr(
        launcher,
        "_codegraph_graph_create",
        lambda root: pytest.fail("must not build in linked worktree"),
        raising=False,
    )
    monkeypatch.setattr(
        launcher,
        "_run_codegraph_version_check_v2",
        lambda **kwargs: pytest.fail("must not check version before primary opt-in"),
        raising=False,
    )

    out = io.StringIO()
    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: "y",
        install_codegraph_global=lambda client: pytest.fail("must not install skill"),
        install_codegraph_integration=lambda root, client: pytest.fail(
            "must not install integration"
        ),
        install_codegraph_hooks=lambda root: pytest.fail("must not install hooks"),
    )

    assert rc == 0
    assert "initialize Codegraph from the primary checkout" in _strip_ansi(
        out.getvalue()
    )


def test_v2_preflight_codegraph_linked_graph_skips_project_setup(
    monkeypatch, tmp_path,
):
    """복사된 graph가 있어도 linked worktree의 integration/hook은 건드리지 않는다."""
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    _set_codegraph_env(
        monkeypatch,
        global_="installed",
        graph="built",
        integration="missing",
        hook="missing",
    )
    monkeypatch.setattr(
        launcher, "_is_linked_worktree", lambda root: True, raising=False
    )

    out = io.StringIO()
    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: pytest.fail("linked project setup must not prompt"),
        install_codegraph_integration=lambda root, client: pytest.fail(
            "must not install integration in a linked worktree"
        ),
        install_codegraph_hooks=lambda root: pytest.fail(
            "must not install hooks in a linked worktree"
        ),
    )

    assert rc == 0
    text = _strip_ansi(out.getvalue())
    assert "linked worktree" in text
    assert "query-only" in text
    assert "primary checkout" in text


def test_codegraph_graph_create_reports_disappeared_cli(monkeypatch, tmp_path):
    """해석 뒤 executable이 사라져도 traceback 대신 build failure로 강등한다."""
    monkeypatch.setattr(launcher, "codegraph_command", lambda: ["/gone/codegraph"])

    def missing_executable(*args, **kwargs):
        raise FileNotFoundError("codegraph disappeared")

    monkeypatch.setattr(launcher.subprocess, "run", missing_executable)

    rc, output = launcher._codegraph_graph_create(tmp_path)

    assert rc == 127
    assert "codegraph disappeared" in output


def test_is_linked_worktree_returns_false_for_plain_directory_when_git_is_unavailable(
    monkeypatch, tmp_path,
):
    """git probe 자체를 실행할 수 없는 일반 디렉터리는 primary로 취급한다."""
    def missing_git(*args, **kwargs):
        raise FileNotFoundError("git unavailable")

    monkeypatch.setattr(launcher.subprocess, "run", missing_git)

    assert launcher._is_linked_worktree(tmp_path) is False


def test_is_linked_worktree_uses_git_file_fallback_when_git_is_unavailable(
    monkeypatch, tmp_path,
):
    """git probe가 실패해도 linked worktree의 .git 파일은 fail-safe로 막는다."""
    (tmp_path / ".git").write_text("gitdir: /repo/.git/worktrees/topic\n")

    def missing_git(*args, **kwargs):
        raise FileNotFoundError("git unavailable")

    monkeypatch.setattr(launcher.subprocess, "run", missing_git)

    assert launcher._is_linked_worktree(tmp_path) is True


def test_v2_preflight_skips_codegraph_actions_when_cli_declined(monkeypatch):
    monkeypatch.setenv("CODENAV_AGENT_CLIENT", "codex")
    monkeypatch.setenv("CODENAV_AGENT_PROJECT_ROOT", "/repo")
    monkeypatch.setenv("CODENAV_AGENT_INTERACTIVE", "1")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_GLOBAL_STATUS", "missing")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_GRAPH_STATUS", "missing")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_INTEGRATION_STATUS", "missing")
    monkeypatch.setenv("CODENAV_AGENT_PREFLIGHT_CODEGRAPH_HOOK_STATUS", "missing")
    monkeypatch.setattr(launcher, "codegraph_command",
                        lambda: None, raising=False)

    out = io.StringIO()
    answers = iter(["y", "n"])  # Codegraph opt-in → CLI 설치 거절
    rc = launcher._run_preflight_v2(
        stream=out,
        input_fn=lambda: next(answers),
        install_codegraph_global=lambda client: pytest.fail("must not run"),
        install_codegraph_integration=lambda root, client: pytest.fail("must not run"),
        install_codegraph_hooks=lambda root: pytest.fail("must not run"),
    )
    assert rc == 0
    assert "skipping codegraph setup" in _strip_ansi(out.getvalue())
