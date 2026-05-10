import pytest

from local_dev.codenav_mcp_management.codenav_mcp.paths import (
    Scope,
    find_project_root,
    codenav_context_for,
    state_dir_for,
)


def test_find_project_root_uses_git_root(tmp_path):
    repo = tmp_path / "repo"
    nested = repo / "a" / "b"
    nested.mkdir(parents=True)
    (repo / ".git").mkdir()

    assert find_project_root(nested) == repo.resolve()


def test_find_project_root_prefers_codenav_project_root(tmp_path):
    repo = tmp_path / "repo"
    nested = repo / "a" / "b"
    nested.mkdir(parents=True)
    (repo / ".codenav").mkdir()
    (repo / ".codenav" / "project.yml").write_text("name: repo\n")

    assert find_project_root(nested) == repo.resolve()


def test_find_project_root_uses_common_project_markers(tmp_path):
    repo = tmp_path / "repo"
    nested = repo / "a" / "b"
    nested.mkdir(parents=True)
    (repo / "pyproject.toml").write_text("[project]\n")

    assert find_project_root(nested) == repo.resolve()


def test_find_project_root_falls_back_to_cwd(tmp_path):
    assert find_project_root(tmp_path) == tmp_path.resolve()


def test_scope_key_separates_client_type(tmp_path):
    root = tmp_path.resolve()

    assert Scope(root, "codex").key != Scope(root, "claude").key


def test_state_dir_lives_under_project_codenav_dir(tmp_path):
    scope = Scope(tmp_path.resolve(), "codex")

    assert state_dir_for(scope) == tmp_path.resolve() / ".codenav" / "dotsync-mcp" / "codex"


def test_codenav_context_maps_clients_to_codenav_contexts():
    assert codenav_context_for("codex") == "codex"
    assert codenav_context_for("claude") == "claude-code"


def test_codenav_context_rejects_unknown_client_type():
    with pytest.raises(ValueError, match="unsupported client type"):
        codenav_context_for("unknown")
