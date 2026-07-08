from pathlib import Path

from local_dev.codenav_mcp_management import external_cli


def _which_map(mapping):
    return lambda name: mapping.get(name)


def _make_tool(home: Path, name: str) -> Path:
    tool = home / ".local" / "bin" / name
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    return tool


def test_codegraph_command_prefers_path_hit(tmp_path):
    cmd = external_cli.codegraph_command(
        which=_which_map({"codegraph": "/somewhere/codegraph"}), home=tmp_path
    )
    assert cmd == ["/somewhere/codegraph"]


def test_codegraph_command_falls_back_to_uv_tool_bin(tmp_path):
    tool = _make_tool(tmp_path, "codegraph")
    cmd = external_cli.codegraph_command(which=_which_map({}), home=tmp_path)
    assert cmd == [str(tool)]


def test_codegraph_command_ignores_non_executable_tool_bin(tmp_path):
    tool = tmp_path / ".local" / "bin" / "codegraph"
    tool.parent.mkdir(parents=True)
    tool.write_text("")
    tool.chmod(0o644)
    assert external_cli.codegraph_command(which=_which_map({}), home=tmp_path) is None


def test_codegraph_command_has_no_uvx_fallback(tmp_path):
    # codegraph writes its own absolute path into project hooks
    # (.codex/hooks.json); an ephemeral uvx cache path would rot there.
    cmd = external_cli.codegraph_command(
        which=_which_map({"uvx": "/opt/homebrew/bin/uvx"}), home=tmp_path
    )
    assert cmd is None


def test_codenav_oneshot_prefers_direct_binary_over_uvx(tmp_path):
    tool = _make_tool(tmp_path, "codenav")
    cmd = external_cli.codenav_oneshot_command(
        which=_which_map({"uvx": "/opt/homebrew/bin/uvx"}), home=tmp_path
    )
    assert cmd == [str(tool)]


def test_codenav_oneshot_falls_back_to_uvx(tmp_path):
    cmd = external_cli.codenav_oneshot_command(
        which=_which_map({"uvx": "/opt/homebrew/bin/uvx"}), home=tmp_path
    )
    assert cmd == [
        "/opt/homebrew/bin/uvx",
        "--from",
        external_cli.CODENAV_UVX_SPEC,
        "codenav",
    ]


def test_codenav_oneshot_returns_none_without_any_runner(tmp_path):
    assert external_cli.codenav_oneshot_command(which=_which_map({}), home=tmp_path) is None


def test_codenav_server_command_uses_direct_binary(tmp_path):
    tool = _make_tool(tmp_path, "codenav")
    cmd = external_cli.codenav_server_command(which=_which_map({}), home=tmp_path)
    assert cmd == [str(tool)]


def test_codenav_server_command_never_uses_uvx(tmp_path):
    # uvx keeps the real server as a child process, so the registry would
    # record the wrapper pid and same-scope orphan cleanup would terminate
    # its own server's child.
    cmd = external_cli.codenav_server_command(
        which=_which_map({"uvx": "/opt/homebrew/bin/uvx"}), home=tmp_path
    )
    assert cmd is None


def test_codenav_install_command_uses_uv_tool():
    cmd = external_cli.codenav_install_command(
        which=_which_map({"uv": "/opt/homebrew/bin/uv"})
    )
    assert cmd == [
        "/opt/homebrew/bin/uv",
        "tool",
        "install",
        "--from",
        external_cli.CODENAV_UVX_SPEC,
        "codenav-agent",
    ]


def test_codegraph_install_command_uses_uv_tool():
    cmd = external_cli.codegraph_install_command(
        which=_which_map({"uv": "/opt/homebrew/bin/uv"})
    )
    assert cmd == ["/opt/homebrew/bin/uv", "tool", "install", "codegraphy"]


def test_install_commands_require_uv():
    assert external_cli.codenav_install_command(which=_which_map({})) is None
    assert external_cli.codegraph_install_command(which=_which_map({})) is None


def test_node_command_prefers_path_hit():
    cmd = external_cli.node_command(which=_which_map({"node": "/usr/bin/node"}))
    assert cmd == ["/usr/bin/node"]


def test_node_command_falls_back_to_homebrew_node(tmp_path):
    brew_node = tmp_path / "node"
    brew_node.write_text("#!/bin/sh\n")
    brew_node.chmod(0o755)
    cmd = external_cli.node_command(which=_which_map({}), brew_node=brew_node)
    assert cmd == [str(brew_node)]


def test_node_command_ignores_non_executable_homebrew_node(tmp_path):
    brew_node = tmp_path / "node"
    brew_node.write_text("")
    brew_node.chmod(0o644)
    assert external_cli.node_command(which=_which_map({}), brew_node=brew_node) is None


def test_node_command_returns_none_when_absent(tmp_path):
    assert (
        external_cli.node_command(which=_which_map({}), brew_node=tmp_path / "nope")
        is None
    )


def test_homebrew_node_command_resolves_executable(tmp_path):
    brew_node = tmp_path / "node"
    brew_node.write_text("#!/bin/sh\n")
    brew_node.chmod(0o755)
    assert external_cli.homebrew_node_command(brew_node=brew_node) == [str(brew_node)]


def test_homebrew_node_command_none_when_missing(tmp_path):
    assert external_cli.homebrew_node_command(brew_node=tmp_path / "nope") is None


def test_node_command_path_hit_does_not_imply_homebrew(tmp_path):
    # node on PATH (e.g. nvm) satisfies node_command, but the homebrew-specific
    # resolver still reports missing — the basis for the statusLine F2 fix.
    assert external_cli.node_command(which=_which_map({"node": "/Users/x/.nvm/node"})) == [
        "/Users/x/.nvm/node"
    ]
    assert external_cli.homebrew_node_command(brew_node=tmp_path / "nope") is None


def test_node_install_command_uses_brew():
    cmd = external_cli.node_install_command(
        which=_which_map({"brew": "/opt/homebrew/bin/brew"})
    )
    assert cmd == ["/opt/homebrew/bin/brew", "install", "node"]


def test_node_install_command_requires_brew():
    assert external_cli.node_install_command(which=_which_map({})) is None


def test_dotsync_command_prefers_path_hit(tmp_path):
    cmd = external_cli.dotsync_command(
        which=_which_map({"dotsync": "/opt/homebrew/bin/dotsync"}), home=tmp_path
    )
    assert cmd == ["/opt/homebrew/bin/dotsync"]


def test_dotsync_command_falls_back_to_uv_tool_bin(tmp_path):
    tool = _make_tool(tmp_path, "dotsync")
    cmd = external_cli.dotsync_command(which=_which_map({}), home=tmp_path)
    assert cmd == [str(tool)]


def test_dotsync_command_none_when_absent(tmp_path):
    assert external_cli.dotsync_command(which=_which_map({}), home=tmp_path) is None
