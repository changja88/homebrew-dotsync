import json
import re
import stat
import subprocess
import threading
from pathlib import Path

import pytest

from dotsync import account_folders, accounts
from dotsync.accounts import AccountError, UnsavedLoginError

SEAT = "Claude Code-credentials"
ALICE = {"accountUuid": "uuid-a", "emailAddress": "alice@example.com"}
BOB = {"accountUuid": "uuid-b", "emailAddress": "bob@example.com"}
UNSAVED = {"accountUuid": "uuid-u", "emailAddress": "unsaved@example.com"}


def _seat(home: Path, cli, account: dict, secret: str) -> None:
    """Put a login in Claude's default slot, as `/login` would."""
    cli.keychain[SEAT] = secret
    doc = {"numStartups": 3, "oauthAccount": account, "projects": {"/w": {"x": 1}}}
    path = home / ".claude.json"
    path.write_text(json.dumps(doc, indent=2))
    path.chmod(0o600)


def _saved(home: Path, cli, name: str, account: dict, secret: str) -> Path:
    """An account saved earlier with `dotsync account login`."""
    folder = home / ".claude-accounts" / name
    folder.mkdir(parents=True)
    (folder / ".claude.json").write_text(json.dumps({"oauthAccount": account}, indent=2))
    cli.keychain[cli.service_for(folder)] = secret
    return folder


def _doc(path: Path) -> dict:
    return json.loads(path.read_text())


def test_service_for_matches_claude_codes_keychain_name():
    # Observed on a real machine: Claude Code keys the Keychain entry of a
    # CLAUDE_CONFIG_DIR by the first 8 hex digits of the path's SHA-256.
    folder = Path("/Users/hyun/.claude-accounts/changja00")
    assert accounts.service_for(folder) == "Claude Code-credentials-44411801"


@pytest.mark.parametrize("name", ["alice", "changja00", "a.b-c_d"])
def test_validate_name_accepts_simple_names(name):
    assert account_folders.validate_name(name) == name


@pytest.mark.parametrize("name", ["", "a/b", ".", "..", "a b", ".hidden", "default"])
def test_validate_name_rejects_unsafe_or_reserved_names(name):
    with pytest.raises(AccountError):
        account_folders.validate_name(name)


def test_saved_accounts_lists_account_folders_sorted(fake_home):
    root = fake_home / ".claude-accounts"
    (root / "bob").mkdir(parents=True)
    (root / "alice").mkdir()
    (root / ".tmp").mkdir()
    (root / "notes.txt").write_text("x")
    assert accounts.saved_accounts() == ["alice", "bob"]


def test_saved_accounts_is_empty_without_the_accounts_folder(fake_home):
    assert accounts.saved_accounts() == []


def test_login_saves_the_browser_account_in_its_own_folder(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _seat(fake_home, cli, ALICE, "seat-secret")
    cli.browser = {"oauthAccount": BOB, "secret": "bob-secret"}

    email = accounts.login("bob")

    folder = fake_home / ".claude-accounts" / "bob"
    assert email == "bob@example.com"
    assert cli.keychain[cli.service_for(folder)] == "bob-secret"
    assert _doc(folder / ".claude.json")["oauthAccount"] == BOB
    assert cli.keychain[SEAT] == "seat-secret"
    assert _doc(fake_home / ".claude.json")["oauthAccount"] == ALICE


def test_login_raises_when_claude_login_fails(fake_home, fake_accounts_cli):
    fake_accounts_cli.login_fails = True
    with pytest.raises(AccountError, match="login"):
        accounts.login("bob")


def test_login_again_for_the_account_in_use_also_puts_it_in_the_seat(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    folder = _saved(fake_home, cli, "alice", ALICE, "a1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.browser = {"oauthAccount": ALICE, "secret": "a3-secret"}

    accounts.login("alice")

    assert cli.keychain[cli.service_for(folder)] == "a3-secret"
    assert cli.keychain[SEAT] == "a3-secret"
    seat_doc = _doc(fake_home / ".claude.json")
    assert seat_doc["oauthAccount"] == ALICE
    assert seat_doc["numStartups"] == 3
    assert accounts.active_account() == "alice"
    # Not "a3" alone: a Keychain name ends in 8 hex digits of the folder's
    # path, and a fresh tmp path's could hold it.
    assert "a3-secret" not in cli.argv_text()


def test_login_again_for_another_account_leaves_the_seat_alone(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    bob = _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.browser = {"oauthAccount": BOB, "secret": "b2"}

    accounts.login("bob")

    assert cli.keychain[cli.service_for(bob)] == "b2"
    assert cli.keychain[SEAT] == "a2"


def test_failed_login_again_for_the_account_in_use_keeps_everything(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    folder = _saved(fake_home, cli, "alice", ALICE, "a1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.login_fails = True

    with pytest.raises(AccountError):
        accounts.login("alice")

    assert folder.is_dir()
    assert cli.keychain[cli.service_for(folder)] == "a1"
    assert cli.keychain[SEAT] == "a2"


def test_login_raises_when_claude_is_not_installed(fake_home, fake_accounts_cli, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(AccountError, match="claude"):
        accounts.login("bob")


def test_active_account_is_the_saved_account_in_the_seat(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, BOB, "b2")
    assert accounts.active_account() == "bob"


def test_active_account_is_none_for_an_unsaved_login(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _seat(fake_home, cli, UNSAVED, "u1")
    assert accounts.active_account() is None


def test_use_puts_the_saved_login_in_the_seat(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a2")

    assert accounts.use("bob") is True

    assert cli.keychain[SEAT] == "b1"
    seat_doc = _doc(fake_home / ".claude.json")
    assert seat_doc["oauthAccount"] == BOB
    assert seat_doc["numStartups"] == 3 and seat_doc["projects"] == {"/w": {"x": 1}}
    assert accounts.active_account() == "bob"


def test_use_returns_the_latest_seat_login_to_its_account(fake_home, fake_accounts_cli):
    # Claude refreshes tokens while in use, and a used refresh token stops
    # working — so the seat's current secret, not the stale saved copy, must
    # go back to the account that was in use.
    cli = fake_accounts_cli
    alice = _saved(fake_home, cli, "alice", ALICE, "a1-stale")
    _saved(fake_home, cli, "bob", BOB, "b1")
    refreshed = dict(ALICE, organizationRole="admin")
    _seat(fake_home, cli, refreshed, "a2-latest")

    accounts.use("bob")

    assert cli.keychain[cli.service_for(alice)] == "a2-latest"
    assert _doc(alice / ".claude.json")["oauthAccount"] == refreshed


def test_use_refuses_to_overwrite_an_unsaved_login(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, UNSAVED, "u1")

    with pytest.raises(UnsavedLoginError) as err:
        accounts.use("bob")

    assert err.value.email == "unsaved@example.com"
    assert cli.keychain[SEAT] == "u1"
    assert _doc(fake_home / ".claude.json")["oauthAccount"] == UNSAVED


def test_use_overwrites_an_unsaved_login_when_allowed(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, UNSAVED, "u1")

    accounts.use("bob", allow_unsaved_overwrite=True)

    assert cli.keychain[SEAT] == "b1"


def test_use_fills_an_empty_seat(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")

    accounts.use("bob")

    assert cli.keychain[SEAT] == "b1"
    assert _doc(fake_home / ".claude.json")["oauthAccount"] == BOB


def test_use_of_the_account_in_use_changes_nothing(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, BOB, "b2")

    assert accounts.use("bob") is False
    assert cli.keychain[SEAT] == "b2"
    assert cli.stdin == []


def test_use_requires_a_logged_in_account(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    (fake_home / ".claude-accounts" / "bob").mkdir(parents=True)
    _seat(fake_home, cli, ALICE, "a1")
    with pytest.raises(AccountError, match="dotsync account login bob"):
        accounts.use("bob")
    assert cli.keychain[SEAT] == "a1"


def test_use_passes_secrets_on_stdin_not_the_command_line(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1-secret")
    _seat(fake_home, cli, ALICE, "a2-secret")

    accounts.use("bob")

    assert "b1-secret" not in cli.argv_text() and "a2-secret" not in cli.argv_text()
    assert "b1-secret".encode().hex() not in cli.argv_text()
    assert any("b1-secret".encode().hex() in s for s in cli.stdin)


# Claude Code keeps MCP servers' OAuth tokens in the same Keychain entry; with
# three of them a real login was 2216 bytes, more than one line of
# `security -i` holds once hex-encoded.
LONG_LOGIN = "x" * 2216


def test_use_hands_back_a_login_too_long_for_one_stdin_line(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    alice = _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, LONG_LOGIN)

    accounts.use("bob")

    assert cli.keychain[cli.service_for(alice)] == LONG_LOGIN
    assert cli.keychain[SEAT] == "b1"


def test_use_puts_a_login_too_long_for_one_stdin_line_in_the_seat(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, LONG_LOGIN)
    _seat(fake_home, cli, ALICE, "a2")

    accounts.use("bob")

    assert cli.keychain[SEAT] == LONG_LOGIN


def test_a_login_that_fits_one_stdin_line_stays_off_the_command_line(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    frame = f'add-generic-password -U -a "{cli.USER}" -s "{SEAT}" -X ""\n'
    longest = "b" * ((cli.STDIN_LINE_MAX - len(frame)) // 2)
    _saved(fake_home, cli, "bob", BOB, longest)

    accounts.use("bob")

    assert cli.keychain[SEAT] == longest
    assert longest.encode().hex() not in cli.argv_text()


def test_use_fails_loudly_when_the_keychain_write_does_not_stick(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")
    cli.ignore_writes = True
    with pytest.raises(AccountError, match="Keychain"):
        accounts.use("bob")
    assert not (fake_home / ".claude.json").exists()


def test_use_keeps_the_claude_json_format_and_permissions(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, dict(ALICE, displayName="앨리스"), "a1")
    _saved(fake_home, cli, "alice", ALICE, "a0")

    accounts.use("bob")

    path = fake_home / ".claude.json"
    text = path.read_text()
    assert text.startswith('{\n  "') and not text.endswith("\n")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    alice_doc = (fake_home / ".claude-accounts" / "alice" / ".claude.json").read_text()
    assert "앨리스" in alice_doc


def test_remove_logs_out_and_deletes_the_folder(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    bob = _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a1")

    accounts.remove("bob")

    assert not bob.exists()
    assert cli.service_for(bob) not in cli.keychain
    assert cli.keychain[SEAT] == "a1"


def test_remove_refuses_the_account_in_use(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    bob = _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, BOB, "b2")
    with pytest.raises(AccountError, match="in use"):
        accounts.remove("bob")
    assert bob.exists()


def test_remove_of_an_unknown_account_raises(fake_home, fake_accounts_cli):
    with pytest.raises(AccountError, match="no saved account"):
        accounts.remove("ghost")


def test_account_email_reads_the_saved_account(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a1")
    assert accounts.account_email("bob") == "bob@example.com"
    assert accounts.seat_email() == "alice@example.com"
    assert accounts.is_logged_in("bob") is True
    assert accounts.account_email("ghost") is None


def _code(call) -> str:
    with pytest.raises(AccountError) as e:
        call()
    return e.value.code


def test_account_errors_default_to_failed():
    assert AccountError("x").code == "failed"


def test_invalid_name_has_its_code():
    assert _code(lambda: account_folders.validate_name("a/b")) == "invalid_name"


def test_missing_claude_has_its_code(fake_home, fake_accounts_cli, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert _code(lambda: accounts.login("bob")) == "claude_missing"


def test_use_of_an_unknown_account_is_not_found(fake_home, fake_accounts_cli):
    assert _code(lambda: accounts.use("ghost")) == "not_found"


def test_use_of_a_logged_out_account_needs_login(fake_home, fake_accounts_cli):
    (fake_home / ".claude-accounts" / "bob").mkdir(parents=True)
    assert _code(lambda: accounts.use("bob")) == "login_required"


def test_unsaved_login_has_its_code(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, UNSAVED, "u1")
    assert _code(lambda: accounts.use("bob")) == "unsaved_login"


def test_remove_errors_have_codes(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _seat(fake_home, cli, ALICE, "a2")
    assert _code(lambda: accounts.remove("ghost")) == "not_found"
    assert _code(lambda: accounts.remove("alice")) == "active_account"


def test_locked_gives_up_with_busy_while_another_command_holds_it(fake_home, monkeypatch):
    monkeypatch.setattr(accounts, "LOCK_WAIT_SECONDS", 0.2)
    with accounts.locked():
        with pytest.raises(AccountError) as e:
            with accounts.locked():
                pass
    assert e.value.code == "busy"


def test_locked_is_free_again_after_a_command(fake_home):
    with accounts.locked():
        pass
    with accounts.locked():
        pass


def test_the_lock_file_is_not_an_account(fake_home):
    with accounts.locked():
        pass
    assert (fake_home / ".claude-accounts" / ".lock").exists()
    assert accounts.saved_accounts() == []


def test_label_defaults_to_the_account_name(fake_home, fake_accounts_cli):
    _saved(fake_home, fake_accounts_cli, "bob", BOB, "b1")
    assert accounts.label("bob") == "bob"


def test_rename_sets_the_label_and_keeps_the_folder_and_login(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    folder = _saved(fake_home, cli, "bob", BOB, "b1")

    accounts.rename("bob", "  밥 업무용  ")

    assert accounts.label("bob") == "밥 업무용"
    assert "밥 업무용" in (folder / ".dotsync-account.json").read_text(encoding="utf-8")
    assert accounts.saved_accounts() == ["bob"]
    assert cli.keychain[cli.service_for(folder)] == "b1"
    assert _doc(folder / ".claude.json")["oauthAccount"] == BOB


def test_rename_accepts_forty_characters(fake_home, fake_accounts_cli):
    _saved(fake_home, fake_accounts_cli, "bob", BOB, "b1")
    accounts.rename("bob", "x" * 40)
    assert accounts.label("bob") == "x" * 40


@pytest.mark.parametrize("text", ["", "   ", "x" * 41])
def test_rename_rejects_blank_or_long_labels(fake_home, fake_accounts_cli, text):
    _saved(fake_home, fake_accounts_cli, "bob", BOB, "b1")
    assert _code(lambda: accounts.rename("bob", text)) == "invalid_label"
    assert accounts.label("bob") == "bob"


def test_rename_of_an_unknown_account_is_not_found(fake_home, fake_accounts_cli):
    assert _code(lambda: accounts.rename("ghost", "x")) == "not_found"


def test_label_ignores_a_corrupt_label_file(fake_home, fake_accounts_cli):
    folder = _saved(fake_home, fake_accounts_cli, "bob", BOB, "b1")
    (folder / ".dotsync-account.json").write_text("{")
    assert accounts.label("bob") == "bob"


def test_cancelled_login_removes_the_new_folder(fake_home, fake_accounts_cli):
    fake_accounts_cli.login_interrupted = True
    assert _code(lambda: accounts.login("bob")) == "cancelled"
    assert not (fake_home / ".claude-accounts" / "bob").exists()


def test_cancelled_login_again_keeps_the_saved_login(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    folder = _saved(fake_home, cli, "bob", BOB, "b1")
    cli.login_interrupted = True

    assert _code(lambda: accounts.login("bob")) == "cancelled"

    assert folder.is_dir()
    assert cli.keychain[cli.service_for(folder)] == "b1"


FIVE = (31, "2026-10-04T15:39:00+00:00")
WEEK = (15, "2026-10-09T05:59:00+00:00")


def test_usage_probes_the_account_in_use_through_the_seat(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", (12, "2026-10-04T13:00:00+00:00"), (64, "2026-10-05T20:00:00+00:00"))

    report = accounts.usage()

    assert sorted(cli.probes) == ["bob", "seat"]
    assert report["active"] == "alice"
    assert report["unsaved_seat"] is None
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", report["fetched_at"])
    alice, bob = report["accounts"]
    assert alice == {
        "name": "alice", "label": "alice", "email": "alice@example.com", "status": "ok",
        "five_hour": {"percent": 31, "resets_at": "2026-10-04T15:39:00Z"},
        "seven_day": {"percent": 15, "resets_at": "2026-10-09T05:59:00Z"},
        "login_expires_at": None,
    }
    assert bob["seven_day"]["percent"] == 64


def _login(expires, **others) -> str:
    """A login as Claude keeps it in the Keychain."""
    return json.dumps({"claudeAiOauth": {
        "accessToken": "access-secret", "refreshToken": "refresh-secret",
        "refreshTokenExpiresAt": expires, **others,
    }})


NOV_3 = 1793696400000  # 2026-11-03T09:00:00Z
NOV_9 = 1794214800000  # 2026-11-09T09:00:00Z


def test_usage_says_when_each_login_expires_from_where_it_lives(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, _login(NOV_9))  # a copy older than the seat's
    _saved(fake_home, cli, "bob", BOB, _login(NOV_9))
    _seat(fake_home, cli, ALICE, _login(NOV_3))
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", FIVE, WEEK)

    alice, bob = accounts.usage()["accounts"]

    assert alice["login_expires_at"] == "2026-11-03T09:00:00Z"
    assert bob["login_expires_at"] == "2026-11-09T09:00:00Z"


def test_usage_reads_the_expiry_after_the_probes_which_may_refresh_the_login(fake_home, fake_accounts_cli, monkeypatch):
    cli = fake_accounts_cli
    folder = _saved(fake_home, cli, "bob", BOB, _login(NOV_3))
    _seat(fake_home, cli, ALICE, "a2")

    def refreshing_probe(_claude, _config, *, cwd):
        cli.keychain[cli.service_for(folder)] = _login(NOV_9)
        return {"status": "ok", "five_hour": None, "seven_day": None}

    monkeypatch.setattr(accounts.claude_usage, "probe", refreshing_probe)

    assert accounts.usage()["accounts"][0]["login_expires_at"] == "2026-11-09T09:00:00Z"


def test_usage_gives_an_unsaved_login_its_expiry(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _seat(fake_home, cli, UNSAVED, _login(NOV_3))
    cli.reply_usage("seat", FIVE, WEEK)

    assert accounts.usage()["unsaved_seat"]["login_expires_at"] == "2026-11-03T09:00:00Z"


@pytest.mark.parametrize("stored", [
    "not json",
    "[1, 2]",
    json.dumps({"claudeAiOauth": None}),
    json.dumps({"claudeAiOauth": {"refreshToken": "refresh-secret"}}),
    _login("2026-11-03"),
    _login(True),
    _login(1e30),
])
def test_usage_says_nothing_about_a_login_without_a_readable_expiry(fake_home, fake_accounts_cli, stored):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, stored)
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", FIVE, WEEK)

    assert accounts.usage()["accounts"][0]["login_expires_at"] is None


def test_usage_keeps_answering_when_the_keychain_cannot_be_read(fake_home, fake_accounts_cli, monkeypatch):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, _login(NOV_3))
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", FIVE, WEEK)

    def locked(service, **_):
        raise AccountError(f"could not read the Keychain entry {service!r}")

    monkeypatch.setattr(accounts, "_read_secret", locked)

    bob = accounts.usage()["accounts"][0]
    assert bob["status"] == "ok" and bob["login_expires_at"] is None


def test_usage_does_not_wait_for_a_keychain_prompt_nobody_answers(fake_home, fake_accounts_cli, monkeypatch):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, _login(NOV_3))
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", FIVE, WEEK)
    real = accounts._security

    def prompting(*args, stdin=None, timeout=None):
        if "-w" not in args:
            return real(*args, stdin=stdin)
        assert timeout == accounts.LOGIN_READ_SECONDS
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(accounts, "_security", prompting)

    bob = accounts.usage()["accounts"][0]
    assert bob["status"] == "ok" and bob["login_expires_at"] is None


def test_usage_reports_the_date_and_nothing_else_of_a_login(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, _login(NOV_3))
    _seat(fake_home, cli, ALICE, _login(NOV_9))
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", FIVE, WEEK)

    text = json.dumps(accounts.usage())

    assert "secret" not in text
    assert "secret" not in cli.argv_text()


def test_usage_does_not_probe_a_logged_out_account(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    (fake_home / ".claude-accounts" / "bob").mkdir(parents=True)
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)

    report = accounts.usage()

    assert cli.probes == ["seat"]
    assert report["accounts"][1] == {
        "name": "bob", "label": "bob", "email": None, "status": "login_required",
        "five_hour": None, "seven_day": None, "login_expires_at": None,
    }


def test_usage_reports_an_unsaved_login_in_use(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, UNSAVED, "u1")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", FIVE, WEEK)

    report = accounts.usage()

    assert report["active"] is None
    assert report["unsaved_seat"]["email"] == "unsaved@example.com"
    assert report["unsaved_seat"]["status"] == "ok"
    assert report["unsaved_seat"]["five_hour"]["percent"] == 31


def test_usage_keeps_going_when_one_probe_fails(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1")
    _saved(fake_home, cli, "carol", {"accountUuid": "uuid-c", "emailAddress": "c@example.com"}, "c1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_timeout("bob")
    cli.reply_raw("carol", 'noise\n' + cli.usage_answer(FIVE, WEEK))

    report = accounts.usage()

    statuses = {a["name"]: a["status"] for a in report["accounts"]}
    assert statuses == {"alice": "ok", "bob": "error", "carol": "ok"}
    assert report["accounts"][1]["error"] == "timeout"


def test_usage_with_a_corrupt_claude_json_still_answers(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    folder = _saved(fake_home, cli, "bob", BOB, "b1")
    (folder / ".claude.json").write_text("{")
    cli.reply_not_logged_in("bob")

    report = accounts.usage()

    assert report["accounts"] == [{
        "name": "bob", "label": "bob", "email": None, "status": "login_required",
        "five_hour": None, "seven_day": None, "login_expires_at": None,
    }]


def test_usage_without_accounts_or_login_is_empty(fake_home, fake_accounts_cli):
    report = accounts.usage()
    assert (report["active"], report["unsaved_seat"], report["accounts"]) == (None, None, [])
    assert fake_accounts_cli.probes == []


def test_usage_runs_the_probes_at_the_same_time(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", FIVE, WEEK)
    both_running = threading.Barrier(2)
    cli.probe_hook = lambda key: both_running.wait(timeout=2)

    report = accounts.usage()  # one-at-a-time probes would break the barrier

    assert [a["status"] for a in report["accounts"]] == ["ok", "ok"]


def test_usage_needs_claude(fake_home, fake_accounts_cli, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert _code(accounts.usage) == "claude_missing"


def test_usage_keeps_going_when_claude_cannot_start_for_one_account(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_raise("bob", OSError(35, "Resource temporarily unavailable"))

    report = accounts.usage()

    assert [a["status"] for a in report["accounts"]] == ["ok", "error"]


def test_usage_probes_run_outside_the_callers_project(fake_home, fake_accounts_cli, monkeypatch):
    cli = fake_accounts_cli
    project = fake_home / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    _saved(fake_home, cli, "alice", ALICE, "a1")
    _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.reply_usage("seat", FIVE, WEEK)
    cli.reply_usage("bob", FIVE, WEEK)

    accounts.usage()

    root = fake_home / ".claude-accounts"
    assert cli.probe_cwds == {"seat": root, "bob": root}


def test_login_again_with_another_browser_account_keeps_the_account_in_use(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    folder = _saved(fake_home, cli, "alice", ALICE, "a1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.browser = {"oauthAccount": BOB, "secret": "b9"}

    with pytest.raises(AccountError, match="bob@example.com.*alice@example.com") as e:
        accounts.login("alice")

    assert e.value.code == "wrong_account"
    assert cli.keychain[SEAT] == "a2"
    assert _doc(fake_home / ".claude.json")["oauthAccount"] == ALICE
    assert cli.keychain[cli.service_for(folder)] == "a2"
    assert _doc(folder / ".claude.json")["oauthAccount"] == ALICE
    assert accounts.active_account() == "alice"


def test_login_again_with_another_browser_account_keeps_a_saved_login(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    folder = _saved(fake_home, cli, "bob", BOB, "b1")
    _seat(fake_home, cli, ALICE, "a2")
    cli.browser = {"oauthAccount": UNSAVED, "secret": "u9"}

    assert _code(lambda: accounts.login("bob")) == "wrong_account"

    assert cli.keychain[cli.service_for(folder)] == "b1"
    assert _doc(folder / ".claude.json")["oauthAccount"] == BOB
    assert cli.keychain[SEAT] == "a2"


def test_login_again_with_another_browser_account_for_a_lost_login_saves_nothing(fake_home, fake_accounts_cli):
    cli = fake_accounts_cli
    folder = fake_home / ".claude-accounts" / "bob"
    folder.mkdir(parents=True)
    (folder / ".claude.json").write_text(json.dumps({"oauthAccount": BOB}))
    cli.browser = {"oauthAccount": UNSAVED, "secret": "u9"}

    assert _code(lambda: accounts.login("bob")) == "wrong_account"

    assert cli.service_for(folder) not in cli.keychain
    assert _doc(folder / ".claude.json")["oauthAccount"] == BOB
    assert not accounts.is_logged_in("bob")
    assert "u9" not in cli.argv_text()
