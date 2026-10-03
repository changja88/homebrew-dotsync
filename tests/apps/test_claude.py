import json
from pathlib import Path
from unittest.mock import patch
import pytest
from dotsync.apps.claude import ClaudeApp


def _plugin_entry(install_path: str, version: str = "1.0.0") -> dict:
    return {
        "scope": "user",
        "installPath": install_path,
        "version": version,
    }


def _make_local(
    home: Path,
    plugins: dict | None = None,
    marketplaces: dict | None = None,
    mcp: dict | None = None,
    settings: dict | None = None,
    plugin_configs: dict | None = None,
):
    cdir = home / ".claude"
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "settings.json").write_text(json.dumps(settings or {"theme": "dark"}))
    pdir = cdir / "plugins"
    pdir.mkdir(exist_ok=True)
    (pdir / "installed_plugins.json").write_text(
        json.dumps(plugins if plugins is not None else {"version": 2, "plugins": {}})
    )
    (pdir / "known_marketplaces.json").write_text(json.dumps(marketplaces or {}))
    (home / ".claude.json").write_text(json.dumps({"mcpServers": mcp or {}}))
    for name, cfg in (plugin_configs or {}).items():
        (pdir / name).mkdir(parents=True, exist_ok=True)
        (pdir / name / "config.json").write_text(json.dumps(cfg))


def _make_minimal_stored(target: Path) -> Path:
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "x"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    return cdir


def test_sync_from_copies_all_files(fake_home, tmp_path):
    _make_local(
        fake_home,
        plugins={
            "version": 2,
            "plugins": {"superpowers@official": [_plugin_entry("/p/sp/1.0.0")]},
        },
        marketplaces={
            "official": {"source": {"source": "github", "repo": "anthropics/sp"}}
        },
        mcp={"playwright": {"command": "npx"}},
        settings={"theme": "dark"},
        plugin_configs={"superpowers": {"foo": "bar"}},
    )
    target = tmp_path / "configs"
    target.mkdir()

    ClaudeApp().sync_from(target)

    cdir = target / "claude"
    assert json.loads((cdir / "settings.json").read_text())["theme"] == "dark"
    assert json.loads((cdir / "mcp-servers.json").read_text()) == {
        "playwright": {"command": "npx"}
    }
    ip = json.loads((cdir / "plugins" / "installed_plugins.json").read_text())
    assert ip["plugins"]["superpowers@official"][0]["installPath"] == "/p/sp/1.0.0"
    km = json.loads((cdir / "plugins" / "known_marketplaces.json").read_text())
    assert km["official"]["source"]["repo"] == "anthropics/sp"
    assert json.loads(
        (cdir / "plugins" / "superpowers" / "config.json").read_text()
    ) == {"foo": "bar"}


def test_sync_to_replaces_mcp_servers_in_claude_json(fake_home, tmp_path):
    """sync_to overwrites .claude.json's mcpServers wholesale — pre-existing
    entries that aren't in the stored mcp-servers.json are dropped."""
    _make_local(
        fake_home, mcp={"existing": {"command": "old"}}, settings={"theme": "old"}
    )
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "new"}))
    (cdir / "mcp-servers.json").write_text(json.dumps({"new-mcp": {"command": "x"}}))
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(json.dumps({}))
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    assert (
        json.loads((fake_home / ".claude" / "settings.json").read_text())["theme"]
        == "new"
    )
    cj = json.loads((fake_home / ".claude.json").read_text())
    assert cj["mcpServers"] == {"new-mcp": {"command": "x"}}
    # The pre-existing "existing" key MUST be gone — current behavior is replace, not merge.
    assert "existing" not in cj["mcpServers"]
    assert (
        json.loads((backup / "claude" / "settings.json").read_text())["theme"] == "old"
    )


def test_sync_to_invokes_plugin_restore_with_scope_user(fake_home, tmp_path):
    _make_local(fake_home)
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {
                    "superpowers@official": [_plugin_entry("/nonexistent/path")]
                },
            }
        )
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(
        json.dumps(
            {"official": {"source": {"source": "github", "repo": "anthropics/sp"}}}
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    cmds = [" ".join(c.args[0]) for c in run.call_args_list]
    assert any("marketplace add --scope user anthropics/sp" in c for c in cmds)
    assert any("plugin install --scope user superpowers@official" in c for c in cmds)


def test_sync_to_skips_install_when_installpath_exists(fake_home, tmp_path):
    _make_local(fake_home)
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (cdir / "mcp-servers.json").write_text("{}")
    existing = tmp_path / "cached_plugin"
    existing.mkdir()
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {"version": 2, "plugins": {"sp@official": [_plugin_entry(str(existing))]}}
        )
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(json.dumps({}))
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    cmds = [" ".join(c.args[0]) for c in run.call_args_list]
    assert not any("plugin install" in c for c in cmds)


def test_sync_to_disables_plugins_marked_false(fake_home, tmp_path):
    _make_local(fake_home)
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(
        json.dumps({"enabledPlugins": {"a@mp": True, "b@mp": False, "c@mp": False}})
    )
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(json.dumps({}))
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    cmds = [" ".join(c.args[0]) for c in run.call_args_list]
    disable_cmds = [c for c in cmds if "plugin disable" in c]
    assert any("b@mp" in c for c in disable_cmds)
    assert any("c@mp" in c for c in disable_cmds)
    assert not any("a@mp" in c for c in disable_cmds)


def test_sync_to_rejects_invalid_disabled_plugin_id_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "settings.json").write_text(
        json.dumps({"enabledPlugins": {"safe..name@official": False}})
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="plugin id"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert not (backup / "claude").exists()


def test_sync_to_directory_marketplace_uses_path(fake_home, tmp_path):
    _make_local(fake_home)
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(
        json.dumps(
            {
                "local-mp": {
                    "source": {
                        "source": "directory",
                        "path": "/Users/x/local-marketplace",
                    }
                }
            }
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    cmds = [" ".join(c.args[0]) for c in run.call_args_list]
    assert any(
        "marketplace add --scope user /Users/x/local-marketplace" in c for c in cmds
    )


def test_sync_to_missing_target_raises(fake_home, tmp_path):
    target = tmp_path / "configs"
    target.mkdir()
    backup = tmp_path / "backup"
    backup.mkdir()
    with pytest.raises(FileNotFoundError, match="claude/settings.json"):
        ClaudeApp().sync_to(target, backup)


def test_sync_to_missing_required_plugin_metadata_fails_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(fake_home, settings={"theme": "LOCAL"})
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "STORED"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(FileNotFoundError, match="installed_plugins.json"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert not (backup / "claude").exists()


def test_sync_to_corrupt_stored_mcp_fails_before_mutating_local(fake_home, tmp_path):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "STORED"}))
    (cdir / "mcp-servers.json").write_text("{not valid json")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="mcp-servers.json"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert json.loads((fake_home / ".claude.json").read_text()) == {
        "mcpServers": {"local": {"command": "old"}}
    }
    assert not (backup / "claude").exists()


def test_sync_to_corrupt_installed_plugins_fails_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "STORED"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text("{not valid json")
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="installed_plugins.json"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert json.loads((fake_home / ".claude.json").read_text()) == {
        "mcpServers": {"local": {"command": "old"}}
    }
    assert not (backup / "claude").exists()


def test_sync_to_corrupt_known_marketplaces_fails_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "STORED"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{not valid json")
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="known_marketplaces.json"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert json.loads((fake_home / ".claude.json").read_text()) == {
        "mcpServers": {"local": {"command": "old"}}
    }
    assert not (backup / "claude").exists()


@pytest.mark.parametrize(
    "relative_path, payload, expected",
    [
        ("settings.json", [], "settings.json"),
        ("plugins/installed_plugins.json", {"plugins": []}, "installed_plugins.json"),
        ("plugins/known_marketplaces.json", [], "known_marketplaces.json"),
        ("mcp-servers.json", [], "mcp-servers.json"),
    ],
)
def test_sync_to_invalid_stored_json_shape_fails_before_mutating_local(
    fake_home, tmp_path, relative_path, payload, expected
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = _make_minimal_stored(target)
    (cdir / relative_path).write_text(json.dumps(payload))
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match=expected):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert json.loads((fake_home / ".claude.json").read_text()) == {
        "mcpServers": {"local": {"command": "old"}}
    }
    assert not (backup / "claude").exists()


def test_sync_to_rejects_plugin_id_path_traversal_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = _make_minimal_stored(target)
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {"../../escape@official": [_plugin_entry("/tmp/escape")]},
            }
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="plugin id"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert not (backup / "claude").exists()
    assert not (tmp_path / "configs" / "escape").exists()


def test_sync_to_rejects_plugin_id_containing_dotdot_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = _make_minimal_stored(target)
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {"safe..name@official": [_plugin_entry("/tmp/plugin")]},
            }
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="plugin id"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert not (backup / "claude").exists()


def test_sync_to_invalid_plugin_entry_shape_fails_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = _make_minimal_stored(target)
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {"pilot@official": [1]},
            }
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="installed_plugins.json"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert json.loads((fake_home / ".claude.json").read_text()) == {
        "mcpServers": {"local": {"command": "old"}}
    }
    assert not (backup / "claude").exists()


def test_sync_to_invalid_plugin_install_path_type_fails_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = _make_minimal_stored(target)
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {"pilot@official": [{"installPath": 123}]},
            }
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="installPath"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert not (backup / "claude").exists()


def test_sync_to_invalid_marketplace_source_shape_fails_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = _make_minimal_stored(target)
    (cdir / "plugins" / "known_marketplaces.json").write_text(
        json.dumps(
            {
                "official": {"source": {"source": "github", "repo": 123}},
            }
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="known_marketplaces.json"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert not (backup / "claude").exists()


def test_sync_to_refuses_symlink_stored_app_root(fake_home, tmp_path):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    target.mkdir()
    outside = tmp_path / "outside"
    _make_minimal_stored(outside)
    (target / "claude").symlink_to(outside / "claude", target_is_directory=True)
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="symlink"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert not (backup / "claude").exists()


def test_sync_to_refuses_symlink_stored_global_md_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    outside = tmp_path / "outside-claude.md"
    outside.write_text("SECRET\n")
    (stored / "CLAUDE.md").symlink_to(outside)
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="symlink"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert outside.read_text() == "SECRET\n"
    assert not (backup / "claude").exists()


def test_sync_to_refuses_symlink_stored_plugin_config_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {"pilot@official": [_plugin_entry("/tmp/plugin")]},
            }
        )
    )
    outside = tmp_path / "outside-plugin-config.json"
    outside.write_text('{"secret": true}')
    (stored / "plugins" / "pilot").mkdir()
    (stored / "plugins" / "pilot" / "config.json").symlink_to(outside)
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="symlink"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert outside.read_text() == '{"secret": true}'
    assert not (backup / "claude").exists()


def test_sync_to_refuses_symlink_backup_app_root(fake_home, tmp_path):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    _make_minimal_stored(target)
    backup = tmp_path / "backup"
    backup.mkdir()
    outside = tmp_path / "outside-backup"
    outside.mkdir()
    (backup / "claude").symlink_to(outside, target_is_directory=True)

    with pytest.raises(RuntimeError, match="symlink"):
        ClaudeApp().sync_to(target, backup)

    assert not (outside / "plugins").exists()
    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }


def test_sync_from_invalid_local_installed_plugins_fails_before_mutating_stored(
    fake_home, tmp_path
):
    _make_local(
        fake_home,
        settings={"theme": "LOCAL"},
        plugins={
            "version": 2,
            "plugins": {"../../escape@official": [_plugin_entry("/tmp/escape")]},
        },
    )
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "settings.json").write_text(json.dumps({"theme": "STORED"}))

    with pytest.raises(RuntimeError, match="plugin id"):
        ClaudeApp().sync_from(target)

    assert json.loads((stored / "settings.json").read_text()) == {"theme": "STORED"}
    assert not (tmp_path / "configs" / "escape").exists()


def test_sync_from_refuses_symlink_stored_app_root(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "LOCAL"})
    target = tmp_path / "configs"
    target.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (target / "claude").symlink_to(outside, target_is_directory=True)

    with pytest.raises(RuntimeError, match="symlink"):
        ClaudeApp().sync_from(target)

    assert not (outside / "settings.json").exists()


def test_sync_from_refuses_symlink_stored_mcp_servers(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "LOCAL"})
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    outside = tmp_path / "outside-mcp.json"
    outside.write_text('{"secret": true}')
    (stored / "mcp-servers.json").unlink()
    (stored / "mcp-servers.json").symlink_to(outside)

    with pytest.raises(RuntimeError, match="symlink"):
        ClaudeApp().sync_from(target)

    assert outside.read_text() == '{"secret": true}'


def test_sync_to_required_stored_json_directory_fails_before_mutating_local(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "STORED"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").mkdir()
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(FileNotFoundError, match="installed_plugins.json"):
        ClaudeApp().sync_to(target, backup)

    assert json.loads((fake_home / ".claude" / "settings.json").read_text()) == {
        "theme": "LOCAL"
    }
    assert json.loads((fake_home / ".claude.json").read_text()) == {
        "mcpServers": {"local": {"command": "old"}}
    }
    assert not (backup / "claude").exists()


def test_status_clean(fake_home, tmp_path):
    _make_local(fake_home, settings={"x": 1}, mcp={"a": 1})
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"x": 1}))
    (cdir / "mcp-servers.json").write_text(json.dumps({"a": 1}))
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(json.dumps({}))

    s = ClaudeApp().status(target)
    assert s.state == "clean"


def test_sync_from_excludes_dynamic_codenav_from_claude_mcp(fake_home, tmp_path):
    _make_local(
        fake_home,
        mcp={
            "codenav": {"type": "http", "url": "http://127.0.0.1:9123/mcp"},
            "playwright": {"command": "npx"},
        },
        settings={"theme": "dark"},
    )
    target = tmp_path / "configs"
    target.mkdir()

    ClaudeApp().sync_from(target)

    stored = json.loads((target / "claude" / "mcp-servers.json").read_text())
    assert stored == {"playwright": {"command": "npx"}}


def test_sync_to_excludes_dynamic_codenav_from_claude_json(fake_home, tmp_path):
    _make_local(
        fake_home,
        mcp={"local": {"command": "old"}},
        settings={"theme": "old"},
    )
    cdir = tmp_path / "configs" / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        '{"version": 2, "plugins": {}}'
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    (cdir / "mcp-servers.json").write_text(
        json.dumps(
            {
                "codenav": {"type": "http", "url": "http://127.0.0.1:9123/mcp"},
                "playwright": {"command": "npx"},
            }
        )
    )

    with patch("dotsync.apps.claude.subprocess.run"):
        ClaudeApp().sync_to(tmp_path / "configs", tmp_path / "backup")

    local = json.loads((fake_home / ".claude.json").read_text())["mcpServers"]
    assert local == {"playwright": {"command": "npx"}}


def test_claude_status_ignores_dynamic_codenav_mcp_difference(fake_home, tmp_path):
    _make_local(
        fake_home,
        mcp={"codenav": {"type": "http", "url": "http://127.0.0.1:9123/mcp"}},
        settings={"theme": "dark"},
    )
    cdir = tmp_path / "configs" / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text('{"theme": "dark"}')
    (cdir / "plugins" / "installed_plugins.json").write_text(
        '{"version": 2, "plugins": {}}'
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    (cdir / "mcp-servers.json").write_text("{}")

    assert ClaudeApp().status(tmp_path / "configs").state == "clean"


def test_plan_from_marks_update_when_stored_has_only_stale_codenav_mcp(
    fake_home, tmp_path
):
    _make_local(
        fake_home,
        mcp={},
        settings={"theme": "dark"},
    )
    cdir = tmp_path / "configs" / "claude"
    cdir.mkdir(parents=True)
    (cdir / "mcp-servers.json").write_text(
        json.dumps({"codenav": {"type": "http", "url": "http://127.0.0.1:9123/mcp"}})
    )

    plan = ClaudeApp().plan_from(tmp_path / "configs")

    changes = {c.label: c for c in plan.changes}
    assert changes["mcp-servers.json"].kind == "update"
    # source is the full ~/.claude.json (may hold secrets), dest is the
    # extracted mcp-servers.json — structurally different, so a file diff
    # would be meaningless (and could leak secrets). d-key preview must
    # skip it.
    assert changes["mcp-servers.json"].diffable is False


def test_plan_to_marks_update_when_local_has_only_stale_codenav_mcp(fake_home, tmp_path):
    _make_local(
        fake_home,
        mcp={"codenav": {"type": "http", "url": "http://127.0.0.1:9123/mcp"}},
        settings={"theme": "dark"},
    )
    cdir = tmp_path / "configs" / "claude"
    cdir.mkdir(parents=True)
    (cdir / "mcp-servers.json").write_text("{}")

    plan = ClaudeApp().plan_to(tmp_path / "configs")

    changes = {c.label: c for c in plan.changes}
    assert changes["mcp-servers.json"].kind == "update"
    assert changes["mcp-servers.json"].diffable is False


def test_status_dirty_when_settings_differ(fake_home, tmp_path):
    _make_local(fake_home, settings={"x": "OLD"})
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"x": "NEW"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(json.dumps({}))

    s = ClaudeApp().status(target)
    assert s.state == "dirty"


def test_is_present_locally_true_when_claude_dir_exists(fake_home):
    (fake_home / ".claude").mkdir()
    (fake_home / ".claude" / "settings.json").write_text("{}")
    assert ClaudeApp.is_present_locally() is True


def test_is_present_locally_false_when_no_claude_dir(fake_home):
    assert ClaudeApp.is_present_locally() is False


def test_sync_to_tolerates_v1_plugin_entries_dict(fake_home, tmp_path):
    """Sync folders saved before the v2 schema may have plugins values that are
    dicts (single entry) rather than lists. sync_to must not crash, and must
    treat such plugins as 'no installPath provided' so the install path runs."""
    _make_local(fake_home)
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 1,
                "plugins": {
                    "legacy@official": {"installPath": "/p/legacy/1.0.0"}
                },  # v1: value is dict, not list
            }
        )
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(
        json.dumps(
            {"official": {"source": {"source": "github", "repo": "anthropics/sp"}}}
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)  # must not raise

    cmds = [" ".join(c.args[0]) for c in run.call_args_list]
    # marketplace add still happens; plugin install also runs because we
    # cannot read installPath out of a non-list value.
    assert any("marketplace add --scope user anthropics/sp" in c for c in cmds)
    assert any("plugin install --scope user legacy@official" in c for c in cmds)


def test_sync_to_corrupted_mcp_servers_json_raises_runtime_error(fake_home, tmp_path):
    """When mcp-servers.json is hand-corrupted, surface a friendly RuntimeError
    so cli.py:507's friendly handler catches it instead of a raw traceback."""
    _make_local(fake_home)
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (cdir / "mcp-servers.json").write_text("{not valid json")  # corrupted
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(json.dumps({}))
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="mcp-servers.json"):
        ClaudeApp().sync_to(target, backup)


def test_sync_to_treats_string_false_as_truthy_in_enabled_plugins(fake_home, tmp_path):
    """Today's contract: enabledPlugins values are interpreted as Python truthy.
    A literal string "false" (hand-edited) counts as enabled and is NOT disabled.
    Pin this so any future fix (proper bool check) is a deliberate change."""
    _make_local(fake_home)
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(
        json.dumps(
            {"enabledPlugins": {"truthy-str@mp": "false", "real-bool@mp": False}}
        )
    )
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(json.dumps({}))
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    cmds = [" ".join(c.args[0]) for c in run.call_args_list]
    disable_cmds = [c for c in cmds if "plugin disable" in c]
    # Real bool False → disabled. String "false" (truthy) → not disabled.
    assert any("real-bool@mp" in c for c in disable_cmds)
    assert not any("truthy-str@mp" in c for c in disable_cmds)


def test_sync_to_warns_instead_of_raising_when_claude_cli_missing(fake_home, tmp_path):
    """When `claude` is not in PATH, plugin restoration is skipped with a
    warning — settings.json copy must still complete."""
    _make_local(fake_home)
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "x"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {"sp@official": [_plugin_entry("/nope")]}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text(
        json.dumps(
            {"official": {"source": {"source": "github", "repo": "anthropics/sp"}}}
        )
    )
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch(
        "dotsync.apps.claude.subprocess.run", side_effect=FileNotFoundError("claude")
    ):
        app = ClaudeApp()
        app.sync_to(target, backup)  # must not raise

    assert (fake_home / ".claude" / "settings.json").read_text()  # got copied
    assert any("claude" in w.lower() for w in app.warnings)


def test_diff_tree_both_absent_returns_empty(tmp_path):
    app = ClaudeApp()
    added, removed, modified = app._diff_tree(tmp_path / "a", tmp_path / "b")
    assert added == set() and removed == set() and modified == set()


def test_diff_tree_only_stored_returns_all_added(tmp_path):
    stored = tmp_path / "stored"
    stored.mkdir()
    (stored / "foo.md").write_text("x")
    (stored / "sub").mkdir()
    (stored / "sub" / "bar.md").write_text("y")
    app = ClaudeApp()
    added, removed, modified = app._diff_tree(tmp_path / "local", stored)
    assert added == {Path("foo.md"), Path("sub/bar.md")}
    assert removed == set() and modified == set()


def test_diff_tree_only_local_returns_all_removed(tmp_path):
    local = tmp_path / "local"
    local.mkdir()
    (local / "foo.md").write_text("x")
    app = ClaudeApp()
    added, removed, modified = app._diff_tree(local, tmp_path / "stored")
    assert added == set() and removed == {Path("foo.md")} and modified == set()


def test_diff_tree_classifies_added_removed_modified(tmp_path):
    local = tmp_path / "local"
    local.mkdir()
    stored = tmp_path / "stored"
    stored.mkdir()
    (local / "same.md").write_text("same")
    (stored / "same.md").write_text("same")
    (local / "different.md").write_text("v1")
    (stored / "different.md").write_text("v2")
    (local / "only-local.md").write_text("local")
    (stored / "only-stored.md").write_text("stored")
    app = ClaudeApp()
    added, removed, modified = app._diff_tree(local, stored)
    assert added == {Path("only-stored.md")}
    assert removed == {Path("only-local.md")}
    assert modified == {Path("different.md")}


def test_mirror_tree_creates_dst_when_absent(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "foo.md").write_text("hello")
    dst = tmp_path / "dst"
    ClaudeApp()._mirror_tree(src, dst)
    assert (dst / "foo.md").read_text() == "hello"


def test_mirror_tree_overwrites_existing_files(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "foo.md").write_text("new")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "foo.md").write_text("old")
    ClaudeApp()._mirror_tree(src, dst)
    assert (dst / "foo.md").read_text() == "new"


def test_mirror_tree_deletes_dst_only_files(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.md").write_text("keep")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "keep.md").write_text("keep")
    (dst / "extra.md").write_text("extra")
    ClaudeApp()._mirror_tree(src, dst)
    assert (dst / "keep.md").exists()
    assert not (dst / "extra.md").exists()


def test_mirror_tree_handles_nested_subdirectories(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a").mkdir()
    (src / "a" / "b").mkdir()
    (src / "a" / "b" / "deep.md").write_text("deep")
    dst = tmp_path / "dst"
    ClaudeApp()._mirror_tree(src, dst)
    assert (dst / "a" / "b" / "deep.md").read_text() == "deep"


def test_mirror_tree_cleans_up_empty_subdirs(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.md").write_text("keep")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "keep.md").write_text("keep")
    (dst / "old_subdir").mkdir()
    (dst / "old_subdir" / "ghost.md").write_text("ghost")
    ClaudeApp()._mirror_tree(src, dst)
    assert not (dst / "old_subdir" / "ghost.md").exists()
    assert not (dst / "old_subdir").exists()


def test_mirror_tree_replaces_directory_with_file(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    dst = tmp_path / "dst"
    dst.mkdir()
    (src / "conflict.md").write_text("file\n")
    (dst / "conflict.md").mkdir()
    (dst / "conflict.md" / "old.md").write_text("old\n")

    ClaudeApp()._mirror_tree(src, dst)

    assert (dst / "conflict.md").is_file()
    assert (dst / "conflict.md").read_text() == "file\n"


def test_sync_from_skips_symlink_in_global_rule_directory_and_warns(
    fake_home, tmp_path
):
    _make_local(fake_home)
    outside = tmp_path / "secret.md"
    outside.write_text("secret\n")
    commands = fake_home / ".claude" / "commands"
    commands.mkdir()
    (commands / "leak.md").symlink_to(outside)
    (commands / "safe.md").write_text("safe\n")
    target = tmp_path / "configs"
    target.mkdir()

    app = ClaudeApp()
    app.sync_from(target)

    assert (target / "claude" / "commands" / "safe.md").read_text() == "safe\n"
    assert not (target / "claude" / "commands" / "leak.md").exists()
    assert not (target / "claude" / "commands" / "leak.md").is_symlink()
    assert app.warnings == ["commands/leak.md is a symlink; skipped"]


def test_sync_from_keeps_stored_files_behind_a_local_symlink(fake_home, tmp_path):
    _make_local(fake_home)
    canonical = tmp_path / "agents-skills" / "herdr"
    canonical.mkdir(parents=True)
    (canonical / "SKILL.md").write_text("canonical\n")
    skills = fake_home / ".claude" / "skills"
    skills.mkdir()
    (skills / "herdr").symlink_to(canonical, target_is_directory=True)
    target = tmp_path / "configs"
    stored_herdr = target / "claude" / "skills" / "herdr"
    stored_herdr.mkdir(parents=True)
    (stored_herdr / "SKILL.md").write_text("from another machine\n")

    ClaudeApp().sync_from(target)

    assert (stored_herdr / "SKILL.md").read_text() == "from another machine\n"
    assert (canonical / "SKILL.md").read_text() == "canonical\n"


def test_sync_from_copies_global_md(fake_home, tmp_path):
    _make_local(fake_home)
    (fake_home / ".claude" / "CLAUDE.md").write_text("global rules\n")
    target = tmp_path / "configs"
    target.mkdir()

    ClaudeApp().sync_from(target)

    assert (target / "claude" / "CLAUDE.md").read_text() == "global rules\n"


def test_sync_from_removes_stale_stored_global_md_when_local_absent(
    fake_home, tmp_path
):
    _make_local(fake_home)
    target = tmp_path / "configs"
    target.mkdir()
    (target / "claude").mkdir()
    (target / "claude" / "CLAUDE.md").write_text("preserved\n")

    ClaudeApp().sync_from(target)

    assert not (target / "claude" / "CLAUDE.md").exists()


def test_sync_from_refuses_broken_local_global_md_symlink_without_removing_stored(
    fake_home, tmp_path
):
    _make_local(fake_home)
    (fake_home / ".claude" / "CLAUDE.md").symlink_to(tmp_path / "missing-md")
    target = tmp_path / "configs"
    target.mkdir()
    (target / "claude").mkdir()
    (target / "claude" / "CLAUDE.md").write_text("preserved\n")

    with pytest.raises(RuntimeError, match="symlink"):
        ClaudeApp().sync_from(target)

    assert (target / "claude" / "CLAUDE.md").read_text() == "preserved\n"


def test_sync_to_keeps_local_symlink_and_never_writes_through_it(
    fake_home, tmp_path
):
    _make_local(fake_home)
    canonical = tmp_path / "agents-skills" / "herdr"
    canonical.mkdir(parents=True)
    (canonical / "SKILL.md").write_text("ORIGINAL\n")
    local_skills = fake_home / ".claude" / "skills"
    local_skills.mkdir()
    (local_skills / "herdr").symlink_to(canonical, target_is_directory=True)
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "skills" / "herdr").mkdir(parents=True)
    (stored / "skills" / "herdr" / "SKILL.md").write_text("NEW\n")
    (stored / "skills" / "other").mkdir()
    (stored / "skills" / "other" / "SKILL.md").write_text("OTHER\n")
    backup = tmp_path / "backup"
    backup.mkdir()

    app = ClaudeApp()
    app.sync_to(target, backup)

    assert (local_skills / "herdr").is_symlink()
    assert (canonical / "SKILL.md").read_text() == "ORIGINAL\n"
    assert (local_skills / "other" / "SKILL.md").read_text() == "OTHER\n"
    assert not (backup / "claude" / "skills" / "herdr").exists()
    assert app.warnings == ["skills/herdr is a symlink; skipped"]


def test_sync_to_restores_global_md_with_backup(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "old"})
    (fake_home / ".claude" / "CLAUDE.md").write_text("old rules\n")
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "new"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    (cdir / "CLAUDE.md").write_text("new rules\n")
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    assert (fake_home / ".claude" / "CLAUDE.md").read_text() == "new rules\n"
    assert (backup / "claude" / "CLAUDE.md").read_text() == "old rules\n"


def test_sync_to_skips_global_md_when_stored_absent(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    (fake_home / ".claude" / "CLAUDE.md").write_text("local only\n")
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "x"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    assert (fake_home / ".claude" / "CLAUDE.md").read_text() == "local only\n"


def test_status_clean_when_global_md_matches(fake_home, tmp_path):
    _make_local(fake_home)
    (fake_home / ".claude" / "CLAUDE.md").write_text("rules\n")
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "dark"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    (cdir / "CLAUDE.md").write_text("rules\n")

    status = ClaudeApp().status(target)

    assert status.state == "clean"


def test_status_reports_symlink_stored_root_without_reading_target(fake_home, tmp_path):
    _make_local(fake_home)
    target = tmp_path / "configs"
    target.mkdir()
    outside = tmp_path / "outside-claude"
    _make_minimal_stored(outside)
    (target / "claude").symlink_to(outside / "claude", target_is_directory=True)

    status = ClaudeApp().status(target)

    assert status.state == "unknown"
    assert "symlink" in status.details


def test_status_ignores_symlinked_local_global_rule_entry(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    cdir = fake_home / ".claude"
    (cdir / "commands").mkdir()
    outside = tmp_path / "outside-command.md"
    outside.write_text("SECRET\n")
    (cdir / "commands" / "leak.md").symlink_to(outside)
    (cdir / "commands" / "safe.md").write_text("safe\n")
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "commands").mkdir()
    (stored / "commands" / "safe.md").write_text("safe\n")

    status = ClaudeApp().status(target)

    assert status.state == "clean"


def test_status_dirty_when_global_md_differs(fake_home, tmp_path):
    _make_local(fake_home)
    (fake_home / ".claude" / "CLAUDE.md").write_text("local rules\n")
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "dark"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    (cdir / "CLAUDE.md").write_text("stored rules\n")

    status = ClaudeApp().status(target)

    assert status.state == "dirty"
    assert "CLAUDE.md" in status.details


def test_status_merges_base_dirty_with_global_md_diff(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "old"})
    (fake_home / ".claude" / "CLAUDE.md").write_text("local rules\n")
    target = tmp_path / "configs"
    cdir = target / "claude"
    (cdir / "plugins").mkdir(parents=True)
    (cdir / "settings.json").write_text(json.dumps({"theme": "new"}))
    (cdir / "mcp-servers.json").write_text("{}")
    (cdir / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    (cdir / "plugins" / "known_marketplaces.json").write_text("{}")
    (cdir / "CLAUDE.md").write_text("stored rules\n")

    status = ClaudeApp().status(target)

    assert status.state == "dirty"
    assert "settings.json" in status.details
    assert "CLAUDE.md" in status.details


def test_sync_from_mirrors_commands_directory(fake_home, tmp_path):
    _make_local(fake_home)
    cdir = fake_home / ".claude"
    (cdir / "commands").mkdir()
    (cdir / "commands" / "foo.md").write_text("foo\n")
    target = tmp_path / "configs"
    target.mkdir()
    (target / "claude").mkdir()
    (target / "claude" / "commands").mkdir()
    (target / "claude" / "commands" / "stale.md").write_text("stale\n")

    ClaudeApp().sync_from(target)

    assert (target / "claude" / "commands" / "foo.md").read_text() == "foo\n"
    assert not (target / "claude" / "commands" / "stale.md").exists()


def test_sync_from_removes_stale_stored_directory_when_local_absent(
    fake_home, tmp_path
):
    _make_local(fake_home)
    target = tmp_path / "configs"
    target.mkdir()
    (target / "claude").mkdir()
    (target / "claude" / "commands").mkdir()
    (target / "claude" / "commands" / "preserved.md").write_text("keep\n")

    ClaudeApp().sync_from(target)

    assert not (target / "claude" / "commands").exists()


def test_sync_from_refuses_broken_local_global_rule_symlink_without_removing_stored(
    fake_home, tmp_path
):
    _make_local(fake_home)
    (fake_home / ".claude" / "commands").symlink_to(tmp_path / "missing-commands")
    target = tmp_path / "configs"
    target.mkdir()
    (target / "claude").mkdir()
    (target / "claude" / "commands").mkdir()
    (target / "claude" / "commands" / "preserved.md").write_text("keep\n")

    with pytest.raises(RuntimeError, match="symlink"):
        ClaudeApp().sync_from(target)

    assert (target / "claude" / "commands" / "preserved.md").read_text() == "keep\n"


def test_sync_from_handles_all_global_rule_directories(fake_home, tmp_path):
    _make_local(fake_home)
    cdir = fake_home / ".claude"
    for name in ("commands", "agents", "skills", "output-styles"):
        (cdir / name).mkdir()
        (cdir / name / "item.md").write_text(name)
    target = tmp_path / "configs"
    target.mkdir()

    ClaudeApp().sync_from(target)

    for name in ("commands", "agents", "skills", "output-styles"):
        assert (target / "claude" / name / "item.md").read_text() == name


def test_sync_to_mirrors_directory_with_full_backup(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    cdir_local = fake_home / ".claude"
    (cdir_local / "commands").mkdir()
    (cdir_local / "commands" / "old.md").write_text("old\n")
    (cdir_local / "commands" / "shared.md").write_text("local\n")
    target = tmp_path / "configs"
    stored_cdir = _make_minimal_stored(target)
    (stored_cdir / "commands").mkdir()
    (stored_cdir / "commands" / "shared.md").write_text("stored\n")
    (stored_cdir / "commands" / "new.md").write_text("new\n")
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    assert (cdir_local / "commands" / "shared.md").read_text() == "stored\n"
    assert (cdir_local / "commands" / "new.md").read_text() == "new\n"
    assert not (cdir_local / "commands" / "old.md").exists()
    assert (backup / "claude" / "commands" / "old.md").read_text() == "old\n"
    assert (backup / "claude" / "commands" / "shared.md").read_text() == "local\n"


def test_sync_to_refuses_file_stored_global_rule_directory_before_backup(
    fake_home, tmp_path
):
    _make_local(
        fake_home, settings={"theme": "LOCAL"}, mcp={"local": {"command": "old"}}
    )
    cdir_local = fake_home / ".claude"
    (cdir_local / "commands").mkdir()
    (cdir_local / "commands" / "keep.md").write_text("keep\n")
    target = tmp_path / "configs"
    stored_cdir = _make_minimal_stored(target)
    (stored_cdir / "commands").write_text("not a directory")
    backup = tmp_path / "backup"
    backup.mkdir()

    with pytest.raises(RuntimeError, match="directory"):
        ClaudeApp().sync_to(target, backup)

    assert (cdir_local / "commands" / "keep.md").read_text() == "keep\n"
    assert not (backup / "claude" / "commands").exists()


def test_sync_to_skips_directory_when_stored_absent(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    cdir_local = fake_home / ".claude"
    (cdir_local / "commands").mkdir()
    (cdir_local / "commands" / "local-only.md").write_text("keep\n")
    target = tmp_path / "configs"
    _make_minimal_stored(target)
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    assert (cdir_local / "commands" / "local-only.md").read_text() == "keep\n"


def test_status_dirty_lists_files_when_few_changes(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    cdir = fake_home / ".claude"
    (cdir / "commands").mkdir()
    (cdir / "commands" / "foo.md").write_text("local\n")
    target = tmp_path / "configs"
    stored_cdir = _make_minimal_stored(target)
    (stored_cdir / "commands").mkdir()
    (stored_cdir / "commands" / "foo.md").write_text("stored\n")
    (stored_cdir / "commands" / "bar.md").write_text("new\n")

    status = ClaudeApp().status(target)

    assert status.state == "dirty"
    assert "commands/foo.md" in status.details
    assert "commands/bar.md" in status.details


def test_status_dirty_summarizes_when_many_changes(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    cdir = fake_home / ".claude"
    (cdir / "commands").mkdir()
    target = tmp_path / "configs"
    stored_cdir = _make_minimal_stored(target)
    (stored_cdir / "commands").mkdir()
    for i in range(10):
        (stored_cdir / "commands" / f"f{i}.md").write_text(str(i))

    status = ClaudeApp().status(target)

    assert status.state == "dirty"
    assert "commands/ (10 changed)" in status.details
    assert "commands/f0.md" not in status.details


def test_status_clean_when_global_directories_match(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    cdir = fake_home / ".claude"
    (cdir / "commands").mkdir()
    (cdir / "commands" / "foo.md").write_text("same\n")
    target = tmp_path / "configs"
    stored_cdir = _make_minimal_stored(target)
    (stored_cdir / "commands").mkdir()
    (stored_cdir / "commands" / "foo.md").write_text("same\n")

    status = ClaudeApp().status(target)

    assert status.state == "clean"


def test_claude_global_md_round_trip_does_not_change_local(fake_home, tmp_path):
    _make_local(fake_home)
    (fake_home / ".claude" / "CLAUDE.md").write_text("rules\n")
    target = tmp_path / "sync"
    target.mkdir()
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_from(target)
        ClaudeApp().sync_to(target, backup)

    assert (fake_home / ".claude" / "CLAUDE.md").read_text() == "rules\n"


def test_claude_commands_directory_round_trip_does_not_change_local(
    fake_home, tmp_path
):
    _make_local(fake_home)
    cdir = fake_home / ".claude"
    (cdir / "commands").mkdir()
    (cdir / "commands" / "foo.md").write_text("foo\n")
    (cdir / "commands" / "sub").mkdir()
    (cdir / "commands" / "sub" / "bar.md").write_text("bar\n")
    target = tmp_path / "sync"
    target.mkdir()
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_from(target)
        ClaudeApp().sync_to(target, backup)

    assert (cdir / "commands" / "foo.md").read_text() == "foo\n"
    assert (cdir / "commands" / "sub" / "bar.md").read_text() == "bar\n"


def test_claude_global_rules_round_trip_to_then_from_preserves_stored(
    fake_home, tmp_path
):
    _make_local(fake_home)
    target = tmp_path / "sync"
    target.mkdir()
    cdir_stored = _make_minimal_stored(target)
    (cdir_stored / "CLAUDE.md").write_text("stored rules\n")
    (cdir_stored / "agents").mkdir()
    (cdir_stored / "agents" / "reviewer.md").write_text("reviewer\n")
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)
        ClaudeApp().sync_from(target)

    assert (cdir_stored / "CLAUDE.md").read_text() == "stored rules\n"
    assert (cdir_stored / "agents" / "reviewer.md").read_text() == "reviewer\n"


def test_plan_from_reports_claude_mcp_servers_create(fake_home, tmp_path):
    cdir = fake_home / ".claude"
    plugins = cdir / "plugins"
    plugins.mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (plugins / "installed_plugins.json").write_text('{"plugins": {}}')
    (plugins / "known_marketplaces.json").write_text("{}")
    (fake_home / ".claude.json").write_text('{"mcpServers": {"codenav": {}}}')

    plan = ClaudeApp().plan_from(tmp_path / "sync")

    changes = {c.label: c for c in plan.changes}
    assert changes["mcp-servers.json"].kind == "create"
    assert changes["mcp-servers.json"].diffable is False


def test_plan_to_reports_unknown_for_corrupt_stored_mcp_when_local_json_missing(
    fake_home, tmp_path
):
    cdir = fake_home / ".claude"
    cdir.mkdir()
    stored = tmp_path / "sync" / "claude"
    (stored / "plugins").mkdir(parents=True)
    (stored / "settings.json").write_text("{}")
    (stored / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
    (stored / "plugins" / "known_marketplaces.json").write_text("{}")
    (stored / "mcp-servers.json").write_text("{not json")

    plan = ClaudeApp().plan_to(tmp_path / "sync")

    changes = {c.label: c for c in plan.changes}
    assert changes["mcp-servers.json"].kind == "unknown"
    assert "invalid" in changes["mcp-servers.json"].details


def test_plan_to_reports_unknown_for_invalid_stored_installed_plugins_shape(
    fake_home, tmp_path
):
    cdir = fake_home / ".claude"
    cdir.mkdir()
    stored = _make_minimal_stored(tmp_path / "sync")
    (stored / "plugins" / "installed_plugins.json").write_text('{"plugins": []}')

    plan = ClaudeApp().plan_to(tmp_path / "sync")

    changes = {c.label: c for c in plan.changes}
    assert changes["plugins config"].kind == "unknown"
    assert "installed_plugins.json" in changes["plugins config"].details


def test_plan_from_reports_unknown_for_invalid_local_plugin_id(fake_home, tmp_path):
    cdir = fake_home / ".claude"
    plugins = cdir / "plugins"
    plugins.mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (plugins / "installed_plugins.json").write_text(
        '{"plugins": {"../../escape@official": []}}'
    )
    (plugins / "known_marketplaces.json").write_text("{}")
    (fake_home / ".claude.json").write_text('{"mcpServers": {}}')

    plan = ClaudeApp().plan_from(tmp_path / "sync")

    changes = {c.label: c for c in plan.changes}
    assert changes["plugins config"].kind == "unknown"
    assert "plugin id" in changes["plugins config"].details


def test_plan_to_reports_mcp_update_when_local_claude_json_lacks_mcp_servers(
    fake_home, tmp_path
):
    cdir = fake_home / ".claude"
    cdir.mkdir()
    (fake_home / ".claude.json").write_text('{"other": true}')
    stored = tmp_path / "sync" / "claude"
    (stored / "plugins").mkdir(parents=True)
    (stored / "settings.json").write_text("{}")
    (stored / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
    (stored / "plugins" / "known_marketplaces.json").write_text("{}")
    (stored / "mcp-servers.json").write_text("{}")

    plan = ClaudeApp().plan_to(tmp_path / "sync")

    changes = {c.label: c for c in plan.changes}
    assert changes["mcp-servers.json"].kind == "update"


def test_plan_from_reports_unknown_for_corrupt_local_claude_json(fake_home, tmp_path):
    cdir = fake_home / ".claude"
    plugins = cdir / "plugins"
    plugins.mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (plugins / "installed_plugins.json").write_text('{"plugins": {}}')
    (plugins / "known_marketplaces.json").write_text("{}")
    (fake_home / ".claude.json").write_text("{not json")

    plan = ClaudeApp().plan_from(tmp_path / "sync")

    changes = {c.label: c for c in plan.changes}
    assert changes["mcp-servers.json"].kind == "unknown"
    assert "invalid" in changes["mcp-servers.json"].details


def test_plan_from_uses_local_installed_plugins_for_config_preview(fake_home, tmp_path):
    cdir = fake_home / ".claude"
    plugins = cdir / "plugins"
    plugins.mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (plugins / "installed_plugins.json").write_text(
        '{"plugins": {"pilot@official": [{"installPath": "/tmp/pilot"}]}}'
    )
    (plugins / "known_marketplaces.json").write_text("{}")
    (plugins / "pilot").mkdir()
    (plugins / "pilot" / "config.json").write_text('{"enabled": true}')
    (fake_home / ".claude.json").write_text('{"mcpServers": {}}')

    plan = ClaudeApp().plan_from(tmp_path / "sync")

    labels = {c.label: c.kind for c in plan.changes}
    assert labels["plugins/pilot/config.json"] == "create"


def test_plan_from_reports_empty_global_rule_directory_creation(fake_home, tmp_path):
    cdir = fake_home / ".claude"
    plugins = cdir / "plugins"
    plugins.mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (plugins / "installed_plugins.json").write_text('{"plugins": {}}')
    (plugins / "known_marketplaces.json").write_text("{}")
    (fake_home / ".claude.json").write_text('{"mcpServers": {}}')
    (cdir / "commands").mkdir()

    plan = ClaudeApp().plan_from(tmp_path / "sync")

    changes = {c.label: c for c in plan.changes}
    assert changes["commands/"].kind == "create"


def test_plan_from_reports_stale_stored_global_rule_removals(fake_home, tmp_path):
    cdir = fake_home / ".claude"
    plugins = cdir / "plugins"
    plugins.mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (plugins / "installed_plugins.json").write_text('{"plugins": {}}')
    (plugins / "known_marketplaces.json").write_text("{}")
    (fake_home / ".claude.json").write_text('{"mcpServers": {}}')
    stored = tmp_path / "sync" / "claude"
    (stored / "plugins").mkdir(parents=True)
    (stored / "settings.json").write_text("{}")
    (stored / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
    (stored / "plugins" / "known_marketplaces.json").write_text("{}")
    (stored / "mcp-servers.json").write_text("{}")
    (stored / "CLAUDE.md").write_text("stale")
    (stored / "commands").mkdir()
    (stored / "commands" / "stale.md").write_text("stale")

    plan = ClaudeApp().plan_from(tmp_path / "sync")

    changes = {c.label: c for c in plan.changes}
    assert changes["CLAUDE.md"].kind == "remove"
    assert changes["commands/"].kind == "remove"


def test_plan_from_reports_unknown_for_broken_local_global_rule_symlink(
    fake_home, tmp_path
):
    cdir = fake_home / ".claude"
    plugins = cdir / "plugins"
    plugins.mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (plugins / "installed_plugins.json").write_text('{"plugins": {}}')
    (plugins / "known_marketplaces.json").write_text("{}")
    (fake_home / ".claude.json").write_text('{"mcpServers": {}}')
    (cdir / "commands").symlink_to(tmp_path / "missing-commands")
    stored = tmp_path / "sync" / "claude"
    (stored / "plugins").mkdir(parents=True)
    (stored / "settings.json").write_text("{}")
    (stored / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
    (stored / "plugins" / "known_marketplaces.json").write_text("{}")
    (stored / "mcp-servers.json").write_text("{}")
    (stored / "commands").mkdir()
    (stored / "commands" / "stale.md").write_text("stale")

    plan = ClaudeApp().plan_from(tmp_path / "sync")

    commands = [c for c in plan.changes if c.label == "commands/"][0]
    assert commands.kind == "unknown"
    assert "symlink" in commands.details


def test_plan_to_reports_claude_global_rule_tree_update(fake_home, tmp_path):
    cdir = fake_home / ".claude"
    cdir.mkdir()
    local_commands = cdir / "commands"
    local_commands.mkdir()
    (local_commands / "old.md").write_text("old")
    stored = tmp_path / "sync" / "claude"
    (stored / "plugins").mkdir(parents=True)
    (stored / "settings.json").write_text("{}")
    (stored / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
    (stored / "plugins" / "known_marketplaces.json").write_text("{}")
    (stored / "mcp-servers.json").write_text("{}")
    (stored / "commands").mkdir()
    (stored / "commands" / "new.md").write_text("new")

    plan = ClaudeApp().plan_to(tmp_path / "sync")

    commands = [c for c in plan.changes if c.label == "commands/"][0]
    assert commands.kind == "update"
    assert "1 create" in commands.details
    assert "1 remove" in commands.details


def _make_plugin_runtime_metadata_fixture(fake_home: Path, tmp_path: Path) -> Path:
    cdir = fake_home / ".claude"
    plugins = cdir / "plugins"
    plugins.mkdir(parents=True)
    (cdir / "settings.json").write_text("{}")
    (fake_home / ".claude.json").write_text('{"mcpServers": {}}')
    (plugins / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {
                    "superpowers@official": [
                        {
                            "scope": "user",
                            "installPath": "/Users/new/.claude/plugins/cache/superpowers/2",
                            "version": "2",
                            "installedAt": "2026-06-25T00:00:00Z",
                            "lastUpdated": "2026-06-25T00:00:00Z",
                            "gitCommitSha": "new",
                        }
                    ]
                },
            }
        )
    )
    (plugins / "known_marketplaces.json").write_text(
        json.dumps(
            {
                "official": {
                    "source": {"source": "github", "repo": "anthropics/plugins"},
                    "installLocation": "/Users/new/.claude/plugins/marketplaces/official",
                    "lastUpdated": "2026-06-25T00:00:00Z",
                }
            }
        )
    )

    stored = tmp_path / "sync" / "claude"
    stored_plugins = stored / "plugins"
    stored_plugins.mkdir(parents=True)
    (stored / "settings.json").write_text("{}")
    (stored / "mcp-servers.json").write_text("{}")
    (stored_plugins / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {
                    "superpowers@official": [
                        {
                            "scope": "user",
                            "installPath": "/Users/old/.claude/plugins/cache/superpowers/1",
                            "version": "1",
                            "installedAt": "2026-06-10T00:00:00Z",
                            "lastUpdated": "2026-06-10T00:00:00Z",
                            "gitCommitSha": "old",
                        }
                    ]
                },
            }
        )
    )
    (stored_plugins / "known_marketplaces.json").write_text(
        json.dumps(
            {
                "official": {
                    "source": {"source": "github", "repo": "anthropics/plugins"},
                    "installLocation": "/Users/old/.claude/plugins/marketplaces/official",
                    "lastUpdated": "2026-06-10T00:00:00Z",
                }
            }
        )
    )
    return tmp_path / "sync"


def test_plan_to_ignores_claude_plugin_runtime_metadata(fake_home, tmp_path):
    sync_dir = _make_plugin_runtime_metadata_fixture(fake_home, tmp_path)

    plan = ClaudeApp().plan_to(sync_dir)

    changes = {c.label: c for c in plan.changes}
    assert changes["plugins/installed_plugins.json"].kind == "unchanged"
    assert changes["plugins/known_marketplaces.json"].kind == "unchanged"
    assert plan.has_changes is False


def test_plan_from_ignores_claude_plugin_runtime_metadata(fake_home, tmp_path):
    sync_dir = _make_plugin_runtime_metadata_fixture(fake_home, tmp_path)

    plan = ClaudeApp().plan_from(sync_dir)

    changes = {c.label: c for c in plan.changes}
    assert changes["plugins/installed_plugins.json"].kind == "unchanged"
    assert changes["plugins/known_marketplaces.json"].kind == "unchanged"
    assert plan.has_changes is False


def _make_claude_managed_skill_dirs(cdir: Path) -> None:
    (cdir / "skills" / "synced" / "acct_org" / "docx").mkdir(parents=True)
    (cdir / "skills" / "synced" / "acct_org" / "docx" / "SKILL.md").write_text(
        "# synced\n"
    )
    (cdir / "skills" / ".trash" / "1790-1-abc" / "old").mkdir(parents=True)
    (cdir / "skills" / ".trash" / "1790-1-abc" / "old" / "SKILL.md").write_text(
        "# trashed\n"
    )


def test_sync_from_excludes_claude_managed_skill_dirs(fake_home, tmp_path):
    _make_local(fake_home)
    cdir = fake_home / ".claude"
    (cdir / "skills" / "mine").mkdir(parents=True)
    (cdir / "skills" / "mine" / "SKILL.md").write_text("# mine\n")
    _make_claude_managed_skill_dirs(cdir)
    target = tmp_path / "configs"
    target.mkdir()

    ClaudeApp().sync_from(target)

    stored_skills = target / "claude" / "skills"
    assert (stored_skills / "mine" / "SKILL.md").read_text() == "# mine\n"
    assert not (stored_skills / "synced").exists()
    assert not (stored_skills / ".trash").exists()


def test_sync_to_preserves_local_claude_managed_skill_dirs(fake_home, tmp_path):
    _make_local(fake_home)
    cdir = fake_home / ".claude"
    _make_claude_managed_skill_dirs(cdir)
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "skills" / "mine").mkdir(parents=True)
    (stored / "skills" / "mine" / "SKILL.md").write_text("# mine\n")
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    skills = cdir / "skills"
    assert (skills / "mine" / "SKILL.md").read_text() == "# mine\n"
    assert (skills / "synced" / "acct_org" / "docx" / "SKILL.md").read_text() == (
        "# synced\n"
    )
    assert (skills / ".trash" / "1790-1-abc" / "old" / "SKILL.md").read_text() == (
        "# trashed\n"
    )


def test_status_ignores_claude_managed_skill_dirs(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    _make_claude_managed_skill_dirs(fake_home / ".claude")
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "skills").mkdir()

    assert ClaudeApp().status(target).state == "clean"


def test_plan_to_does_not_plan_removing_claude_managed_skill_dirs(
    fake_home, tmp_path
):
    cdir = fake_home / ".claude"
    cdir.mkdir()
    _make_claude_managed_skill_dirs(cdir)
    target = tmp_path / "sync"
    stored = _make_minimal_stored(target)
    (stored / "skills").mkdir()

    plan = ClaudeApp().plan_to(target)

    skills = [c for c in plan.changes if c.label == "skills/"][0]
    assert skills.kind == "unchanged"
    assert "remove" not in skills.details


def test_sync_to_keeps_local_skill_bak_file(fake_home, tmp_path):
    _make_local(fake_home)
    local_skill = fake_home / ".claude" / "skills" / "codegraph"
    local_skill.mkdir(parents=True)
    (local_skill / "SKILL.md").write_text("# old\n")
    (local_skill / "SKILL.md.bak").write_text("# older\n")
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "skills" / "codegraph").mkdir(parents=True)
    (stored / "skills" / "codegraph" / "SKILL.md").write_text("# new\n")
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        ClaudeApp().sync_to(target, backup)

    assert (local_skill / "SKILL.md").read_text() == "# new\n"
    assert (local_skill / "SKILL.md.bak").read_text() == "# older\n"


def test_status_clean_when_installed_plugins_differ_only_in_runtime_metadata(
    fake_home, tmp_path
):
    _make_local(
        fake_home,
        settings={"theme": "x"},
        plugins={
            "version": 2,
            "plugins": {"hud@market": [_plugin_entry("/local/cache/hud", "0.8.0")]},
        },
    )
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {
                    "hud@market": [_plugin_entry("/stored/cache/hud", "0.7.0")]
                },
            }
        )
    )

    assert ClaudeApp().status(target).state == "clean"


def test_status_clean_when_known_marketplaces_differ_only_in_runtime_metadata(
    fake_home, tmp_path
):
    source = {"source": "github", "repo": "owner/market"}
    _make_local(
        fake_home,
        settings={"theme": "x"},
        marketplaces={
            "market": {
                "source": source,
                "installLocation": "/local/marketplaces/market",
                "lastUpdated": "2026-10-01T00:00:00Z",
            }
        },
    )
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "plugins" / "known_marketplaces.json").write_text(
        json.dumps(
            {
                "market": {
                    "source": source,
                    "installLocation": "/stored/marketplaces/market",
                    "lastUpdated": "2026-09-01T00:00:00Z",
                }
            }
        )
    )

    assert ClaudeApp().status(target).state == "clean"


def test_status_dirty_when_installed_plugin_set_differs(fake_home, tmp_path):
    _make_local(
        fake_home,
        settings={"theme": "x"},
        plugins={
            "version": 2,
            "plugins": {"hud@market": [_plugin_entry("/local/cache/hud")]},
        },
    )
    target = tmp_path / "configs"
    _make_minimal_stored(target)

    status = ClaudeApp().status(target)

    assert status.state == "dirty"
    assert "installed_plugins.json" in status.details


def _claude_app_ignoring(tmp_path: Path, *names: str) -> ClaudeApp:
    from dotsync.config import Config

    cfg = Config(
        dir=tmp_path,
        apps=["claude"],
        app_options={"claude": {"skills_ignore": list(names)}},
    )
    return ClaudeApp.from_config(cfg)


def test_sync_to_leaves_configured_ignored_skill_alone(fake_home, tmp_path):
    _make_local(fake_home)
    local_skills = fake_home / ".claude" / "skills"
    (local_skills / "codegraph").mkdir(parents=True)
    (local_skills / "codegraph" / "SKILL.md").write_text("# v2\n")
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "skills" / "codegraph").mkdir(parents=True)
    (stored / "skills" / "codegraph" / "SKILL.md").write_text("# v1\n")
    (stored / "skills" / "mine").mkdir(parents=True)
    (stored / "skills" / "mine" / "SKILL.md").write_text("# mine\n")
    backup = tmp_path / "backup"
    backup.mkdir()

    with patch("dotsync.apps.claude.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""
        _claude_app_ignoring(tmp_path, "codegraph").sync_to(target, backup)

    assert (local_skills / "codegraph" / "SKILL.md").read_text() == "# v2\n"
    assert (local_skills / "mine" / "SKILL.md").read_text() == "# mine\n"


def test_sync_from_purges_configured_ignored_skill_from_folder(fake_home, tmp_path):
    _make_local(fake_home)
    local_skills = fake_home / ".claude" / "skills"
    (local_skills / "codegraph").mkdir(parents=True)
    (local_skills / "codegraph" / "SKILL.md").write_text("# v2\n")
    (local_skills / "mine").mkdir(parents=True)
    (local_skills / "mine" / "SKILL.md").write_text("# mine\n")
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "skills" / "codegraph").mkdir(parents=True)
    (stored / "skills" / "codegraph" / "SKILL.md").write_text("# v1\n")

    _claude_app_ignoring(tmp_path, "codegraph").sync_from(target)

    assert (stored / "skills" / "mine" / "SKILL.md").read_text() == "# mine\n"
    assert not (stored / "skills" / "codegraph").exists()
    assert (local_skills / "codegraph" / "SKILL.md").read_text() == "# v2\n"


def test_plan_from_reports_configured_ignored_skill_purge(fake_home, tmp_path):
    _make_local(fake_home)
    local_skills = fake_home / ".claude" / "skills"
    (local_skills / "codegraph").mkdir(parents=True)
    (local_skills / "codegraph" / "SKILL.md").write_text("# v2\n")
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "skills" / "codegraph").mkdir(parents=True)
    (stored / "skills" / "codegraph" / "SKILL.md").write_text("# v1\n")

    plan = _claude_app_ignoring(tmp_path, "codegraph").plan_from(target)

    skills = [c for c in plan.changes if c.label == "skills/"][0]
    assert skills.kind == "update"
    assert "purge ignored codegraph" in skills.details


def test_status_ignores_configured_ignored_skill(fake_home, tmp_path):
    _make_local(fake_home, settings={"theme": "x"})
    local_skills = fake_home / ".claude" / "skills"
    (local_skills / "codegraph").mkdir(parents=True)
    (local_skills / "codegraph" / "SKILL.md").write_text("# v2\n")
    target = tmp_path / "configs"
    stored = _make_minimal_stored(target)
    (stored / "skills" / "codegraph").mkdir(parents=True)
    (stored / "skills" / "codegraph" / "SKILL.md").write_text("# v1\n")

    status = _claude_app_ignoring(tmp_path, "codegraph").status(target)

    assert status.state == "clean"


@pytest.mark.parametrize("value", ["codegraph", ["a/b"], [""], [3]])
def test_from_config_rejects_invalid_skills_ignore(tmp_path, value):
    from dotsync.config import Config, ConfigError

    cfg = Config(
        dir=tmp_path,
        apps=["claude"],
        app_options={"claude": {"skills_ignore": value}},
    )

    with pytest.raises(ConfigError, match="skills_ignore"):
        ClaudeApp.from_config(cfg)
