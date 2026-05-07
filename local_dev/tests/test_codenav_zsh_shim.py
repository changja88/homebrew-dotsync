from pathlib import Path
import os
import subprocess
import pytest

from local_dev.codenav_mcp_management.codenav_zsh_shim import (
    default_python_executable,
    install_zshrc_shim,
    main,
    render_zsh_shim,
)


def test_render_zsh_shim_defines_codex_and_claude_functions():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    assert 'CODENAV_AGENT_LAUNCHER="/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"' in text
    assert 'CODENAV_AGENT_PYTHON="/repo/.venv/bin/python3"' in text
    assert "codex() {" in text
    assert "claude() {" in text
    assert "CODENAV_AGENT_CLIENT=codex" in text
    assert "CODENAV_AGENT_QUIET=1" in text
    assert 'CODENAV_AGENT_INTERACTIVE="$interactive"' in text
    assert "CODENAV_REAL_CODEX=/opt/homebrew/bin/codex" in text
    assert "CODENAV_AGENT_CLIENT=claude" in text
    assert "CODENAV_REAL_CLAUDE=/opt/homebrew/bin/claude" in text
    assert '"$CODENAV_AGENT_PYTHON" "$CODENAV_AGENT_LAUNCHER" "$@"' in text
    assert "_dotsync_agent_codenav_project_available" in text
    assert '--effort xhigh' not in text


def test_render_zsh_shim_includes_codegraph_status_guidance():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    assert "_dotsync_agent_codegraph_available" in text
    assert "command -v codegraph" in text
    assert "codegraph" in text


def test_render_zsh_shim_marks_codegraph_hook_missing_for_project():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    # Status detection must include a project-scoped hook probe so the
    # preflight row reflects per-project state rather than mere PATH
    # presence of the codegraph binary. The hook check inspects the
    # codegraph-installed git hooks rather than the graph.json artifact.
    assert "_dotsync_agent_codegraph_hooks_installed" in text
    assert ".git/hooks/post-commit" in text
    assert ".git/hooks/post-checkout" in text
    assert "codegraph-hook-start" in text
    assert "codegraph-checkout-hook-start" in text
    assert 'codegraph_status="hook-missing"' in text


def test_render_zsh_shim_runs_codegraph_hooks_check_against_project_root():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    # The probe must accept the resolved project root (not $PWD) so that the
    # status reflects the same scope used elsewhere in the preflight.
    assert '_dotsync_agent_codegraph_hooks_installed "$project_root"' in text


def test_render_zsh_shim_defers_clear_to_launcher_after_codex_cleanup():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    codex_body = text.split("\ncodex() {", 1)[1]

    assert "printf '\\e[3J\\e[H\\e[2J'" not in codex_body
    assert 'CODENAV_AGENT_CLEAR_BEFORE_CHILD="$interactive"' in codex_body
    assert 'CODENAV_AGENT_CLEAR_BEFORE_CHILD="$interactive"' in codex_body
    assert codex_body.index('CODENAV_AGENT_CLEAR_BEFORE_CHILD="$interactive"') < codex_body.index('"$CODENAV_AGENT_PYTHON" "$CODENAV_AGENT_LAUNCHER" "$@"')


def test_render_zsh_shim_defers_clear_to_launcher_after_claude_cleanup():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    claude_body = text.split("\nclaude() {", 1)[1].split("\ncodex() {", 1)[0]

    assert "printf '\\e[3J\\e[H\\e[2J'" not in claude_body
    assert 'CODENAV_AGENT_CLEAR_BEFORE_CHILD="$interactive"' in claude_body
    assert claude_body.index('CODENAV_AGENT_CLEAR_BEFORE_CHILD="$interactive"') < claude_body.index('"$CODENAV_AGENT_PYTHON" "$CODENAV_AGENT_LAUNCHER" "$@"')


def test_render_zsh_shim_does_not_depend_on_path_wrapper_installation():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    assert "~/.local/bin" not in text
    assert "install_codenav_agent_wrappers" not in text
    assert "CODENAV_MCP_SUPERVISOR_DIR" not in text
    assert "_acquire_codenav_mcp_instance" not in text
    assert "_configure_codex_codenav_mcp" not in text
    assert "_configure_claude_codenav_mcp" not in text


def test_render_zsh_shim_marks_missing_codenav_project_in_preflight():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    # The shim detects codenav availability and sets CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS
    # to "managed" or "missing" — the text representation is handled by the Python launcher.
    assert "CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS" in text
    assert 'codenav_status="managed"' in text
    assert 'codenav_status="missing"' in text


def test_zsh_shim_cli_prints_installed_launcher_snippet(monkeypatch, capsys):
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.shutil.which", lambda name: f"/opt/homebrew/bin/{name}")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.sys.executable", "/opt/homebrew/bin/python3.12")

    assert main([]) == 0

    output = capsys.readouterr().out
    assert 'CODENAV_AGENT_LAUNCHER="' in output
    assert "local_dev/codenav_mcp_management/codenav_agent_launcher.py" in output
    assert 'CODENAV_AGENT_PYTHON="/opt/homebrew/bin/python3.12"' in output
    assert "CODENAV_REAL_CODEX=/opt/homebrew/bin/codex" in output
    assert "CODENAV_REAL_CLAUDE=/opt/homebrew/bin/claude" in output


def test_default_python_executable_prefers_python_312_when_current_is_too_old(monkeypatch, tmp_path):
    python312 = tmp_path / "python3.12"
    python312.write_text("")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.sys.version_info", (3, 9, 6))
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.PYTHON_CANDIDATES", (python312,))

    assert default_python_executable() == python312


@pytest.mark.no_subprocess_block
def test_zsh_shim_passes_argument_commands_directly_to_real_binary(tmp_path):
    shim_path, real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)
    result = subprocess.run(
        [
            "zsh",
            "-fc",
            f"source {shim_path}; codex --help",
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert result.stdout == f"REAL {real_codex} --help\n"


@pytest.mark.no_subprocess_block
def test_zsh_shim_does_not_cleanup_without_interactive_confirmation(tmp_path):
    shim_path, real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)
    codex_home = tmp_path / ".codex"
    memory_file = codex_home / "memories" / "note.md"
    memory_file.parent.mkdir(parents=True)
    memory_file.write_text("keep")

    result = subprocess.run(
        [
            "zsh",
            "-fc",
            f"source {shim_path}; codex",
        ],
        env={**os.environ, "HOME": str(tmp_path), "CODEX_HOME": str(codex_home)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert result.stdout == f"REAL {real_codex}\n"
    assert memory_file.exists()


@pytest.mark.no_subprocess_block
def test_zsh_shim_passes_project_root_to_launcher(tmp_path):
    project = tmp_path / "project"
    nested = project / "src"
    nested.mkdir(parents=True)
    (project / ".codenav").mkdir()
    (project / ".codenav" / "project.yml").write_text("name: project\n")
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)

    result = subprocess.run(
        [
            "zsh",
            "-fc",
            f"cd {nested}; source {shim_path}; print root=$(_dotsync_agent_project_root \"$PWD\")",
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert f"root={project}" in result.stdout
    assert 'CODENAV_AGENT_PROJECT_ROOT="$project_root"' in shim_path.read_text()


@pytest.mark.no_subprocess_block
def test_zsh_shim_should_manage_only_tty_no_arg_agent_starts(tmp_path):
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)
    result = subprocess.run(
        [
            "zsh",
            "-fc",
            (
                f"source {shim_path}; "
                "_dotsync_agent_should_manage_launch 1 0; print managed_empty=$?; "
                "_dotsync_agent_should_manage_launch 1 1; print managed_args=$?; "
                "_dotsync_agent_should_manage_launch 0 0; print managed_notty=$?"
            ),
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert "managed_empty=0" in result.stdout
    assert "managed_args=1" in result.stdout
    assert "managed_notty=1" in result.stdout


def test_install_zshrc_shim_replaces_managed_block(tmp_path):
    rc_path = tmp_path / ".zshrc"
    rc_path.write_text(
        "before\n"
        "# >>> dotsync codenav agent launcher >>>\n"
        "old\n"
        "# <<< dotsync codenav agent launcher <<<\n"
        "after\n"
    )

    install_zshrc_shim(
        rc_path=rc_path,
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    text = rc_path.read_text()
    assert "before\n" in text
    assert "after\n" in text
    assert "\nold\n" not in text
    assert (tmp_path / ".zshrc.dotsync-codenav.bak").read_text().startswith("before\n")


def test_zsh_shim_cli_installs_into_selected_rc_path(monkeypatch, tmp_path, capsys):
    rc_path = tmp_path / ".zshrc"
    rc_path.write_text("existing\n")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.shutil.which", lambda name: f"/opt/homebrew/bin/{name}")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.sys.executable", "/opt/homebrew/bin/python3.12")

    assert main(["--install-zshrc", "--rc-path", str(rc_path)]) == 0

    output = capsys.readouterr().out
    assert f"installed Codenav zsh shim into {rc_path}" in output
    assert "CODENAV_AGENT_LAUNCHER" in rc_path.read_text()


def test_render_zsh_shim_packs_preflight_env_vars():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )
    assert "CODENAV_AGENT_PREFLIGHT_CLEANUP_VALUE" in text
    assert "CODENAV_AGENT_PREFLIGHT_MEMORY_VALUE" in text
    assert "CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS" in text
    assert "CODENAV_AGENT_PREFLIGHT_CODEGRAPH_STATUS" in text


def test_render_zsh_shim_no_longer_references_gum():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )
    assert "gum" not in text
    assert "_dotsync_agent_preflight" not in text
    assert "_dotsync_agent_cleanup_claude" not in text


def _write_zsh_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    real_codex = tmp_path / "real-codex"
    real_claude = tmp_path / "real-claude"
    launcher = tmp_path / "launcher.py"
    python = tmp_path / "python"

    real_codex.write_text("#!/bin/sh\nprintf 'REAL %s' \"$0\"\nfor arg in \"$@\"; do printf ' %s' \"$arg\"; done\nprintf '\\n'\n")
    real_claude.write_text("#!/bin/sh\nprintf 'REAL %s' \"$0\"\nfor arg in \"$@\"; do printf ' %s' \"$arg\"; done\nprintf '\\n'\n")
    launcher.write_text("#!/bin/sh\nprintf 'LAUNCHER PROJECT=%s REAL_CODEX=%s REAL_CLAUDE=%s ARGS=%s\\n' \"$CODENAV_AGENT_PROJECT_ROOT\" \"$CODENAV_REAL_CODEX\" \"$CODENAV_REAL_CLAUDE\" \"$*\"\n")
    python.write_text("#!/bin/sh\nscript=\"$1\"\nshift\nexec \"$script\" \"$@\"\n")
    for path in (real_codex, real_claude, launcher, python):
        path.chmod(0o755)

    shim = render_zsh_shim(
        launcher_path=launcher,
        python_executable=python,
        codex_binary=real_codex,
        claude_binary=real_claude,
    )
    shim_path = tmp_path / "shim.zsh"
    shim_path.write_text(shim)
    return shim_path, real_codex, real_claude, launcher
