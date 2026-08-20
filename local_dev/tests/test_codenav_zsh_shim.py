from pathlib import Path
import os
import shlex
import subprocess
import sys
import pytest

from local_dev.codenav_mcp_management.codenav_zsh_shim import (
    default_python_executable,
    install_zshrc_shim,
    main,
    render_zsh_shim,
    uninstall_zshrc_shim,
)


def _guarded_codegraph_hook(marker: str) -> str:
    """A minimal installed hook carrying Codegraph's linked-worktree guard."""
    marker_end = marker.replace("-start", "-end")
    return f"""#!/bin/sh
{marker}
_GFY_GITDIR=$(cd "$(git rev-parse --git-dir 2>/dev/null)" 2>/dev/null && pwd)
_GFY_COMMONDIR=$(cd "$(git rev-parse --git-common-dir 2>/dev/null)" 2>/dev/null && pwd)
if [ -n "$_GFY_COMMONDIR" ] && [ "$_GFY_GITDIR" != "$_GFY_COMMONDIR" ]; then
  exit 0
fi
codegraph update . >/dev/null 2>&1
{marker_end}
"""


@pytest.mark.no_subprocess_block
@pytest.mark.parametrize("unsafe_kind", ["action-before-guard", "duplicate-block"])
def test_zsh_shim_codegraph_hook_guard_must_dominate_one_managed_block(
    tmp_path, unsafe_kind,
):
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(
        tmp_path
    )
    marker = "# codegraph-hook-start"
    marker_end = "# codegraph-hook-end"
    safe_block = _guarded_codegraph_hook(marker)
    if unsafe_kind == "action-before-guard":
        hook_text = safe_block.replace(
            f"{marker}\n", f"{marker}\ncodegraph update .\n", 1
        )
    else:
        hook_text = safe_block + safe_block
    hook_path = tmp_path / "post-commit"
    hook_path.write_text(hook_text)

    result = subprocess.run(
        [
            "zsh",
            "-fc",
            (
                f"source {shlex.quote(str(shim_path))}; "
                "_dotsync_agent_codegraph_hook_worktree_safe "
                f"{shlex.quote(str(hook_path))} "
                f"{shlex.quote(marker)} {shlex.quote(marker_end)}; "
                "print safe=$?"
            ),
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert "safe=1" in result.stdout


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
    assert text.count(
        'PYTHONDONTWRITEBYTECODE=1 "$CODENAV_AGENT_PYTHON" '
        '"$CODENAV_AGENT_LAUNCHER" "$@"'
    ) == 2
    assert "_dotsync_agent_codenav_project_available" in text
    assert '--effort xhigh' not in text


@pytest.mark.no_subprocess_block
def test_install_shim_removes_stale_runtime_bytecode(tmp_path):
    """배포 디렉터리는 실행 코드만 남기고 기존 Python cache를 제거한다."""
    repo_root = Path(__file__).resolve().parents[2]
    stable_dir = tmp_path / "agent_launcher"
    stale_cache = (
        stable_dir
        / "local_dev"
        / "codenav_mcp_management"
        / "__pycache__"
        / "stale.pyc"
    )
    stale_cache.parent.mkdir(parents=True)
    stale_cache.write_bytes(b"stale")
    zshrc = tmp_path / ".zshrc"
    zshrc.write_text("# existing\n")

    subprocess.run(
        [
            "make",
            "-C",
            str(repo_root / "local_dev"),
            "install-shim",
            f"STABLE_DIR={stable_dir}",
            f"ZSHRC={zshrc}",
            f"PYTHON={sys.executable}",
            f"PYTHON_EXECUTABLE={sys.executable}",
        ],
        check=True,
        text=True,
        capture_output=True,
    )

    assert not stale_cache.parent.exists()


def test_render_zsh_shim_defines_codegraph_split_helpers():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    # The four preflight rows must be checked individually, otherwise a
    # missing global skill or graph cannot surface. A single combined
    # probe was insufficient and showed false ✓ when run outside a project.
    assert "_dotsync_agent_codegraph_global_installed" in text
    assert "_dotsync_agent_codegraph_graph_built" in text
    assert "_dotsync_agent_codegraph_integration_installed" in text
    assert "_dotsync_agent_codegraph_hooks_installed" in text


@pytest.mark.no_subprocess_block
def test_zsh_shim_codegraph_integration_codex_returns_installed_when_hook_check_present(tmp_path):
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    (project / "AGENTS.md").write_text(
        "# AGENTS.md\n\n"
        "## codegraph\n\n"
        "This project has a codegraph knowledge graph at codegraph-out/.\n"
    )
    codex_dir = project / ".codex"
    codex_dir.mkdir()
    (codex_dir / "hooks.json").write_text(
        '{"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command",'
        '"command":"/Users/hyun/.local/bin/codegraph hook-check"}]}]}}\n'
    )

    result = subprocess.run(
        [
            "zsh",
            "-fc",
            (
                f"source {shim_path}; "
                f"_dotsync_agent_codegraph_integration_installed {project} codex; "
                "print integration=$?"
            ),
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )
    assert "integration=0" in result.stdout


@pytest.mark.no_subprocess_block
def test_zsh_shim_codegraph_hooks_check_respects_core_hooks_path(tmp_path):
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)
    project = tmp_path / "project"
    hooks_dir = project / ".githooks"
    project.mkdir()
    subprocess.run(["git", "-C", str(project), "init"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(project), "config", "core.hooksPath", ".githooks"],
        check=True,
        capture_output=True,
    )
    hooks_dir.mkdir(parents=True)
    (hooks_dir / "post-commit").write_text(
        _guarded_codegraph_hook("# codegraph-hook-start")
    )
    (hooks_dir / "post-checkout").write_text(
        _guarded_codegraph_hook("# codegraph-checkout-hook-start")
    )

    result = subprocess.run(
        [
            "zsh",
            "-fc",
            (
                f"source {shim_path}; "
                f"_dotsync_agent_codegraph_hooks_installed {project}; "
                "print hooks=$?"
            ),
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert "hooks=0" in result.stdout


@pytest.mark.no_subprocess_block
def test_zsh_shim_codegraph_hooks_rejects_legacy_worktree_unsafe_hooks(tmp_path):
    """Codegraph 블록 밖의 git-dir 비교는 구형 훅을 안전하게 만들지 않는다."""
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "-C", str(project), "init"], check=True, capture_output=True)
    hooks_dir = project / ".git" / "hooks"
    (hooks_dir / "post-commit").write_text(
        "#!/bin/sh\n"
        "git rev-parse --git-dir >/dev/null\n"
        "git rev-parse --git-common-dir >/dev/null\n"
        "# codegraph-hook-start\necho rebuild\n# codegraph-hook-end\n"
    )
    (hooks_dir / "post-checkout").write_text(
        "#!/bin/sh\n"
        "git rev-parse --git-dir >/dev/null\n"
        "git rev-parse --git-common-dir >/dev/null\n"
        "# codegraph-checkout-hook-start\necho rebuild\n"
        "# codegraph-checkout-hook-end\n"
    )

    result = subprocess.run(
        [
            "zsh",
            "-fc",
            (
                f"source {shim_path}; "
                f"_dotsync_agent_codegraph_hooks_installed {project}; "
                "print hooks=$?"
            ),
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert "hooks=1" in result.stdout


@pytest.mark.no_subprocess_block
def test_zsh_shim_codegraph_hooks_rejects_non_guard_git_probes_inside_marker(
    tmp_path,
):
    """git-dir/common-dir 조회만 있고 비교·탈출이 없으면 guarded hook이 아니다."""
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "-C", str(project), "init"], check=True, capture_output=True)
    hooks_dir = project / ".git" / "hooks"
    for name, marker in (
        ("post-commit", "codegraph-hook"),
        ("post-checkout", "codegraph-checkout-hook"),
    ):
        (hooks_dir / name).write_text(
            "#!/bin/sh\n"
            f"# {marker}-start\n"
            "git rev-parse --git-dir >/dev/null\n"
            "git rev-parse --git-common-dir >/dev/null\n"
            "echo rebuild\n"
            f"# {marker}-end\n"
        )

    result = subprocess.run(
        [
            "zsh",
            "-fc",
            (
                f"source {shim_path}; "
                f"_dotsync_agent_codegraph_hooks_installed {project}; "
                "print hooks=$?"
            ),
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert "hooks=1" in result.stdout


@pytest.mark.no_subprocess_block
def test_zsh_shim_codegraph_hooks_check_resolves_linked_worktree_common_dir(
    tmp_path,
):
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(
        tmp_path
    )
    repository = tmp_path / "repository"
    worktree = tmp_path / "worktree"
    repository.mkdir()
    subprocess.run(
        ["git", "-C", str(repository), "init"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "-c",
            "user.name=Test User",
            "-c",
            "user.email=test@example.com",
            "commit",
            "--allow-empty",
            "-m",
            "initial",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "worktree",
            "add",
            "--detach",
            str(worktree),
        ],
        check=True,
        capture_output=True,
    )
    hooks_dir = repository / ".git" / "hooks"
    (hooks_dir / "post-commit").write_text(
        _guarded_codegraph_hook("# codegraph-hook-start")
    )
    (hooks_dir / "post-checkout").write_text(
        _guarded_codegraph_hook("# codegraph-checkout-hook-start")
    )

    result = subprocess.run(
        [
            "zsh",
            "-fc",
            (
                f"source {shim_path}; "
                f"_dotsync_agent_codegraph_hooks_installed {worktree}; "
                "print hooks=$?"
            ),
        ],
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
        check=True,
    )

    assert "hooks=0" in result.stdout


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


def test_default_python_executable_prefers_python_312_when_current_is_too_old(monkeypatch, tmp_path):
    python312 = tmp_path / "python3.12"
    python312.write_text("")
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.sys.version_info", (3, 9, 6))
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.PYTHON_CANDIDATES", (python312,))

    assert default_python_executable() == python312


def test_default_python_executable_prefers_stable_candidate_over_ephemeral_venv(monkeypatch, tmp_path):
    # `make install-shim` may run this generator under an ephemeral uv/venv
    # python (3.12+) that uv can later garbage-collect, which leaves
    # CODENAV_AGENT_PYTHON dangling (the v0.1.x uv-3.13 breakage). A durable
    # homebrew/framework candidate must win over the running interpreter even
    # when that interpreter is new enough to run the launcher itself.
    stable = tmp_path / "python3.12"
    stable.write_text("")
    ephemeral_venv = tmp_path / ".venv" / "bin" / "python3"
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.sys.version_info", (3, 13, 1))
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.sys.executable", str(ephemeral_venv))
    monkeypatch.setattr("local_dev.codenav_mcp_management.codenav_zsh_shim.PYTHON_CANDIDATES", (stable,))

    assert default_python_executable() == stable


def test_zsh_shim_cli_install_honors_explicit_python_executable(monkeypatch, tmp_path):
    # Auto-detection would record the interpreter currently running the
    # generator; an explicit --python-executable must override it so the shim
    # can point at a self-contained venv instead of whichever python ran make.
    monkeypatch.setattr(
        "local_dev.codenav_mcp_management.codenav_zsh_shim.sys.executable",
        "/Users/me/Desktop/homebrew-dotsync/.venv/bin/python3",
    )
    rc = tmp_path / ".zshrc"
    rc.write_text("# existing\n")

    chosen = "/Users/me/Desktop/dotsync_config/agent_launcher/.venv/bin/python3"
    assert main(["--install-zshrc", "--rc-path", str(rc), "--python-executable", chosen]) == 0

    text = rc.read_text()
    assert f'CODENAV_AGENT_PYTHON="{chosen}"' in text
    assert "/homebrew-dotsync/.venv/bin/python3" not in text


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
def test_zsh_shim_project_root_prefers_nested_worktree_boundary(tmp_path):
    parent = tmp_path / "parent"
    nested = parent / "worktrees" / "feature"
    child = nested / "src"
    (parent / ".codenav").mkdir(parents=True)
    (parent / ".codenav" / "project.yml").write_text("project_name: parent\n")
    nested.mkdir(parents=True)
    (nested / ".git").write_text("gitdir: /tmp/fake\n")
    child.mkdir()
    shim_path, *_ = _write_zsh_fixture(tmp_path)

    result = subprocess.run(
        [
            "zsh",
            "-df",
            "-c",
            'source "$1"; cd "$2"; _dotsync_agent_project_root "$PWD"',
            "zsh",
            str(shim_path),
            str(child),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout.strip() == str(nested)


@pytest.mark.no_subprocess_block
def test_zsh_shim_should_manage_tty_session_commands_only(tmp_path):
    shim_path, _real_codex, _real_claude, _launcher = _write_zsh_fixture(tmp_path)
    result = subprocess.run(
        [
            "zsh",
            "-fc",
            (
                f"source {shim_path}; "
                "_dotsync_agent_should_manage_launch 1 codex; print managed_empty=$?; "
                "_dotsync_agent_should_manage_launch 1 codex exec; print managed_args=$?; "
                "_dotsync_agent_should_manage_launch 0 codex; print managed_notty=$?"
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


def test_uninstall_zshrc_shim_removes_managed_block_and_writes_backup(tmp_path):
    rc_path = tmp_path / ".zshrc"
    rc_path.write_text(
        "before\n"
        "# >>> dotsync codenav agent launcher >>>\n"
        "managed body\n"
        "# <<< dotsync codenav agent launcher <<<\n"
        "after\n"
    )

    backup_path = uninstall_zshrc_shim(rc_path=rc_path)

    text = rc_path.read_text()
    # The managed block is gone; surrounding lines untouched.
    assert "managed body" not in text
    assert "dotsync codenav agent launcher" not in text
    assert "before\n" in text
    assert "after\n" in text
    # Backup uses the same convention as install.
    assert backup_path == tmp_path / ".zshrc.dotsync-codenav.bak"
    backup_text = backup_path.read_text()
    assert "managed body" in backup_text
    assert "dotsync codenav agent launcher" in backup_text


def test_uninstall_zshrc_shim_idempotent_when_block_absent(tmp_path):
    rc_path = tmp_path / ".zshrc"
    original = "alias ll='ls -lah'\nexport FOO=bar\n"
    rc_path.write_text(original)

    backup_path = uninstall_zshrc_shim(rc_path=rc_path)

    # Idempotent: file content unchanged, no error raised, backup still written
    # so the operation always leaves a recoverable snapshot.
    assert rc_path.read_text() == original
    assert backup_path.read_text() == original


def test_render_zsh_shim_packs_preflight_status_env_vars():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )
    assert "CODENAV_AGENT_PREFLIGHT_CODENAV_STATUS" in text
    # The launcher reads four split codegraph statuses; the old combined
    # CODENAV_AGENT_PREFLIGHT_CODEGRAPH_STATUS is no longer consumed and must
    # not be exported (otherwise reviewers will assume it still drives UI).
    assert "CODENAV_AGENT_PREFLIGHT_CODEGRAPH_GLOBAL_STATUS" in text
    assert "CODENAV_AGENT_PREFLIGHT_CODEGRAPH_GRAPH_STATUS" in text
    assert "CODENAV_AGENT_PREFLIGHT_CODEGRAPH_INTEGRATION_STATUS" in text
    assert "CODENAV_AGENT_PREFLIGHT_CODEGRAPH_HOOK_STATUS" in text
    assert "CODENAV_AGENT_PREFLIGHT_CODEGRAPH_STATUS=" not in text


def test_render_zsh_shim_no_longer_exports_cleanup_prediction_env():
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )

    assert "CODENAV_AGENT_PREFLIGHT_CLEANUP_VALUE" not in text
    assert "CODENAV_AGENT_PREFLIGHT_MEMORY_VALUE" not in text
    assert "jq -e" not in text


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


@pytest.mark.no_subprocess_block
@pytest.mark.parametrize(
    "client,args",
    [
        ("codex", ""),
        ("codex", "resume"),
        ("codex", "fork"),
        ("claude", ""),
        ("claude", "-c"),
        ("claude", "--continue"),
        ("claude", "-r session-id"),
        ("claude", "--resume session-id"),
    ],
)
def test_zsh_matcher_accepts_session_managing_interactive_commands(
    tmp_path, client, args
):
    shim_path, *_ = _write_zsh_fixture(tmp_path)
    result = subprocess.run(
        [
            "zsh",
            "-fc",
            f"source {shlex.quote(str(shim_path))}; "
            f"_dotsync_agent_should_manage_launch 1 {client} {args}",
        ],
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0


@pytest.mark.no_subprocess_block
@pytest.mark.parametrize(
    "interactive,client,args",
    [
        ("0", "codex", ""),
        ("1", "codex", "exec"),
        ("1", "codex", "--version"),
        ("1", "claude", "-p prompt"),
        ("1", "claude", "--help"),
        ("1", "claude", "-r session-id --settings /tmp/custom.json"),
        ("1", "claude", "--resume session-id --settings={}"),
    ],
)
def test_zsh_matcher_bypasses_non_session_or_user_settings_commands(
    tmp_path, interactive, client, args
):
    shim_path, *_ = _write_zsh_fixture(tmp_path)
    result = subprocess.run(
        [
            "zsh",
            "-fc",
            f"source {shlex.quote(str(shim_path))}; "
            f"_dotsync_agent_should_manage_launch {interactive} {client} {args}",
        ],
        text=True,
        capture_output=True,
    )

    assert result.returncode != 0


def test_render_zsh_shim_puts_uv_tool_bin_on_path():
    """codenav/codegraph CLI는 uv tool bin(~/.local/bin)에 산다. 기본 PATH에 없는
    머신에서도 launcher와 그 아래 agent 세션이 같은 CLI를 보도록 managed block이
    PATH를 보강한다."""
    text = render_zsh_shim(
        launcher_path=Path("/repo/local_dev/codenav_mcp_management/codenav_agent_launcher.py"),
        python_executable=Path("/repo/.venv/bin/python3"),
        codex_binary=Path("/opt/homebrew/bin/codex"),
        claude_binary=Path("/opt/homebrew/bin/claude"),
    )
    assert 'export PATH="$HOME/.local/bin:$PATH"' in text
