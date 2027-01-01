import fcntl
import json
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

import pytest

from tests.codex_account_fixtures import FakeCodexLogin, FakeDaemon, auth_text, secret_in
from dotsync import codex_accounts, codex_daemon, codex_usage
from dotsync.account_folders import AccountError
from dotsync.cli import main
from dotsync.sessions import procs

OK = {"status": "ok", "five_hour": None, "seven_day": {"percent": 72, "resets_at": None}}


@pytest.fixture
def home(monkeypatch):
    """A home short enough for the Codex server's socket, with Codex installed
    and the ChatGPT app closed."""
    folder = Path(tempfile.mkdtemp(prefix="ds", dir="/tmp"))
    (folder / ".codex").mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setattr(Path, "home", lambda: folder)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: f"/fake/bin/{name}" if name == "codex" else None)
    monkeypatch.setattr(procs, "ps_table", dict)
    yield folder
    shutil.rmtree(folder)


@pytest.fixture
def codex(monkeypatch, home):
    cli = FakeCodexLogin()
    monkeypatch.setattr(subprocess, "run", cli)
    return cli


@pytest.fixture
def probes(monkeypatch):
    """The homes probed; each answers OK."""
    homes: list[Path] = []

    def probe(codex, home, *, cwd):
        homes.append(home)
        return dict(OK)

    monkeypatch.setattr(codex_usage, "probe", probe)
    return homes


@pytest.fixture
def start(home):
    running = []

    def start(threads=None) -> FakeDaemon:
        running.append(FakeDaemon(home / ".codex", threads))
        return running[-1]

    yield start
    for daemon in running:
        daemon.stop()


def _seat(home: Path, user: str, secret: str, **more) -> Path:
    path = home / ".codex" / "auth.json"
    path.write_text(auth_text(user, secret, **more))
    return path


def _saved(home: Path, name: str, user: str, secret: str, **more) -> Path:
    folder = home / ".codex-accounts" / name
    folder.mkdir(parents=True)
    (folder / "config.toml").write_text('cli_auth_credentials_store = "file"\n')
    (folder / "auth.json").write_text(auth_text(user, secret, **more))
    return folder / "auth.json"


def _code(call) -> str:
    with pytest.raises(AccountError) as e:
        call()
    return e.value.code


# save

def test_save_keeps_the_login_in_use_without_a_browser(home, codex, probes):
    _seat(home, "alice", "a1")
    codex_accounts.save("work")

    saved = home / ".codex-accounts" / "work"
    assert secret_in(saved / "auth.json") == "a1"
    assert codex.calls == []
    assert stat.S_IMODE(saved.stat().st_mode) == 0o700
    assert stat.S_IMODE((saved / "auth.json").stat().st_mode) == 0o600
    assert codex_accounts.usage()["active"] == "work"


def test_save_without_a_chatgpt_login_is_refused(home):
    assert _code(lambda: codex_accounts.save("work")) == "login_required"
    (home / ".codex" / "auth.json").write_text('{"OPENAI_API_KEY": "sk-1", "tokens": null}')
    assert _code(lambda: codex_accounts.save("work")) == "login_required"
    assert not (home / ".codex-accounts" / "work").exists()


def test_save_never_replaces_or_repeats_an_account(home):
    _seat(home, "alice", "a2")
    kept = _saved(home, "work", "alice", "a1")
    assert _code(lambda: codex_accounts.save("work")) == "name_taken"
    assert _code(lambda: codex_accounts.save("again")) == "already_saved"
    assert secret_in(kept) == "a1"
    assert not (home / ".codex-accounts" / "again").exists()


# login

def test_login_saves_the_browsers_account_and_leaves_the_one_in_use(home, codex):
    seat = _seat(home, "alice", "a1")
    codex.browser = auth_text("bob", "b1")
    codex_accounts.login("bob")
    assert codex_accounts.account_info("bob") == {
        "name": "bob", "label": "bob", "email": "bob@example.com", "logged_in": True,
    }
    assert secret_in(seat) == "a1"


def test_login_with_an_account_already_saved_says_which(home, codex):
    # The browser goes straight on with the account it is signed in to.
    _saved(home, "work", "alice", "a1")
    codex.browser = auth_text("alice", "a2")
    with pytest.raises(AccountError, match="already saved as work") as e:
        codex_accounts.login("second")
    assert e.value.code == "already_saved"
    assert not (home / ".codex-accounts" / "second").exists()
    assert codex.calls == [(["login"], "second")]  # never logged out: see login()


@pytest.mark.parametrize("unfinished", ["cancelled", "failed"])
def test_an_unfinished_login_leaves_nothing_or_the_old_login(home, codex, unfinished):
    codex.interrupted = unfinished == "cancelled"
    assert _code(lambda: codex_accounts.login("bob")) == unfinished
    assert not (home / ".codex-accounts" / "bob").exists()
    kept = _saved(home, "work", "alice", "a1")
    assert _code(lambda: codex_accounts.login("work")) == unfinished
    assert secret_in(kept) == "a1"


def test_logging_in_again_with_another_account_keeps_the_login(home, codex):
    kept = _saved(home, "work", "alice", "a1")
    codex.browser = auth_text("bob", "b1")
    assert _code(lambda: codex_accounts.login("work")) == "wrong_account"
    assert secret_in(kept) == "a1"


def test_a_logged_out_account_given_a_saved_one_stays_logged_out(home, codex):
    _saved(home, "work", "alice", "a1")
    lost = _saved(home, "lost", "carol", "c1")
    lost.unlink()
    codex.browser = auth_text("alice", "a2")
    assert _code(lambda: codex_accounts.login("lost")) == "already_saved"
    assert codex_accounts.account_info("lost")["logged_in"] is False


def test_logging_in_again_to_the_account_in_use_gives_codex_the_new_login(home, codex):
    seat = _seat(home, "alice", "a2")
    _saved(home, "work", "alice", "a1")
    codex.browser = auth_text("alice", "a3")
    codex_accounts.login("work")
    assert secret_in(seat) == "a3"


# use

def test_use_switches_and_hands_the_latest_login_back(home):
    seat = _seat(home, "alice", "a2-refreshed")
    alice, bob = _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    assert codex_accounts.use("bob") == []
    assert (secret_in(seat), secret_in(alice), secret_in(bob)) == ("b1", "a2-refreshed", "b1")
    assert stat.S_IMODE(seat.stat().st_mode) == 0o600
    assert codex_accounts.use("alice") == []
    assert secret_in(seat) == "a2-refreshed"


def test_open_windows_follow_the_switch(home, start):
    _seat(home, "alice", "a1")
    _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    daemon = start({"t1": "idle", "t2": "idle", "t3": "systemError"})
    assert codex_accounts.use("bob") == []
    assert daemon.account == ("user-bob", "workspace-bob")


def test_a_switch_waits_for_answers_under_way(home, start):
    seat = _seat(home, "alice", "a1")
    _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    daemon = start({"t1": "idle", "t2": "idle", "t3": "active"})
    assert _code(lambda: codex_accounts.use("bob")) == "codex_busy"
    assert secret_in(seat) == "a1"
    assert "app/list" not in daemon.methods


def test_a_server_that_cannot_be_asked_stops_the_switch(home, start, monkeypatch):
    monkeypatch.setattr(codex_daemon, "ANSWER_SECONDS", 0.3)
    seat = _seat(home, "alice", "a1")
    _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    start().silent = True
    assert _code(lambda: codex_accounts.use("bob")) == "codex_unreachable"
    assert secret_in(seat) == "a1"


def test_a_server_that_keeps_the_old_login_is_reported_and_can_be_asked_again(home, start, monkeypatch):
    monkeypatch.setattr(codex_daemon, "SWITCH_SECONDS", 0.3)
    seat = _seat(home, "alice", "a1")
    _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    daemon = start()
    daemon.reads_again = False
    assert codex_accounts.use("bob") == ["daemon"]
    assert secret_in(seat) == "b1"
    daemon.reads_again = True
    assert codex_accounts.use("bob") == []
    assert daemon.account == ("user-bob", "workspace-bob")


def test_an_open_chatgpt_app_is_reported(home, monkeypatch):
    main_process = procs.Proc(1, 1, 0, "/Applications/ChatGPT.app/Contents/MacOS/ChatGPT")
    monkeypatch.setattr(procs, "ps_table", lambda: {1: main_process})
    _seat(home, "alice", "a1")
    _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    assert codex_accounts.use("bob") == ["chatgpt"]
    assert codex_accounts.use("bob") == []  # nothing changed


def test_an_unsaved_login_is_dropped_only_when_told(home):
    seat = _seat(home, "stranger", "s1")
    _saved(home, "bob", "bob", "b1")
    assert _code(lambda: codex_accounts.use("bob")) == "unsaved_login"
    assert secret_in(seat) == "s1"
    codex_accounts.use("bob", allow_unsaved_overwrite=True)
    assert secret_in(seat) == "b1"


def test_an_api_key_counts_as_an_unsaved_login(home):
    (home / ".codex" / "auth.json").write_text('{"OPENAI_API_KEY": "sk-1", "tokens": null}')
    _saved(home, "bob", "bob", "b1")
    assert _code(lambda: codex_accounts.use("bob")) == "unsaved_login"


def test_two_people_in_one_workspace_are_two_accounts(home):
    seat = _seat(home, "alice", "a2", account="team")
    alice, _ = _saved(home, "alice", "alice", "a1", account="team"), _saved(home, "bob", "bob", "b1", account="team")
    codex_accounts.use("bob")
    assert (secret_in(seat), secret_in(alice)) == ("b1", "a2")


def test_use_needs_a_saved_login_and_a_login_file(home):
    _saved(home, "bob", "bob", "b1").unlink()
    assert _code(lambda: codex_accounts.use("ghost")) == "not_found"
    assert _code(lambda: codex_accounts.use("bob")) == "login_required"
    (home / ".codex" / "config.toml").write_text('cli_auth_credentials_store = "keyring"\n')
    assert _code(lambda: codex_accounts.use("bob")) == "unsupported_store"


def test_use_waits_for_codexs_own_lock(home, monkeypatch):
    monkeypatch.setattr(codex_accounts, "AUTH_LOCK_SECONDS", 0.2)
    seat = _seat(home, "alice", "a1")
    _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    with open(home / ".codex" / "auth.json.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert _code(lambda: codex_accounts.use("bob")) == "busy"
    assert secret_in(seat) == "a1"


# remove

def test_remove_logs_out_and_deletes_the_folder(home, codex):
    _seat(home, "alice", "a1")
    _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    codex_accounts.remove("bob")
    assert codex.calls == [(["logout"], "bob")]
    assert not (home / ".codex-accounts" / "bob").exists()
    assert _code(lambda: codex_accounts.remove("alice")) == "active_account"


def test_a_failed_logout_keeps_the_account(home, codex):
    codex.logout_fails = True
    kept = _saved(home, "bob", "bob", "b1")
    assert _code(lambda: codex_accounts.remove("bob")) == "failed"
    assert kept.exists()


# usage

def test_usage_reads_the_account_in_use_through_codexs_own_home(home, probes):
    _seat(home, "alice", "a2")
    _saved(home, "alice", "alice", "a1"), _saved(home, "bob", "bob", "b1")
    _saved(home, "lost", "carol", "c1").unlink()
    codex_accounts.rename("bob", "밥")

    report = codex_accounts.usage()

    assert sorted(probes) == [home / ".codex", home / ".codex-accounts" / "bob"]
    assert (report["active"], report["unsaved_seat"]) == ("alice", None)
    assert [(a["name"], a["label"], a["email"], a["status"]) for a in report["accounts"]] == [
        ("alice", "alice", "alice@example.com", "ok"),
        ("bob", "밥", "bob@example.com", "ok"),
        ("lost", "lost", None, "login_required"),
    ]


def test_usage_shows_a_login_no_account_holds(home, probes):
    _seat(home, "stranger", "s1")
    report = codex_accounts.usage()
    assert report["active"] is None
    assert report["unsaved_seat"] == {"email": "stranger@example.com", **OK}


def test_usage_without_any_login_is_empty(home, probes):
    report = codex_accounts.usage()
    assert (report["active"], report["unsaved_seat"], report["accounts"], probes) == (None, None, [], [])


# the command

def _run(capsys, *args) -> tuple[int, dict, str]:
    status = main(["codex-account", *args, "--json"])
    captured = capsys.readouterr()
    return status, json.loads(captured.out), captured.err


def test_commands_answer_with_one_json_object_and_no_token(home, codex, probes, capsys):
    _seat(home, "alice", "a-secret")
    codex.browser = auth_text("bob", "b-secret")
    assert _run(capsys, "save", "work")[:2] == (
        0, {"name": "work", "label": "work", "email": "alice@example.com", "logged_in": True})
    status, out, err = _run(capsys, "login", "bob")
    assert (status, out["email"]) == (0, "bob@example.com")
    assert "Starting local login server" in err
    assert _run(capsys, "use", "bob")[1]["still_on_old"] == []
    assert _run(capsys, "rename", "bob", "밥")[1]["label"] == "밥"
    assert _run(capsys, "usage")[1]["active"] == "bob"
    assert _run(capsys, "remove", "work")[:2] == (0, {"removed": "work"})
    for args in (["usage"], ["use", "bob"]):
        main(["codex-account", *args, "--json"])
        assert "secret" not in "".join(capsys.readouterr())


def test_errors_carry_their_code_and_the_unsaved_email(home, capsys):
    _seat(home, "stranger", "s1")
    _saved(home, "bob", "bob", "b1")
    status, out, _ = _run(capsys, "use", "bob")
    assert (status, out["error"]["code"], out["error"]["email"]) == (1, "unsaved_login", "stranger@example.com")
    assert "Codex" in out["error"]["message"]


def test_usage_without_codex(home, monkeypatch, capsys):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    status, out, _ = _run(capsys, "usage")
    assert (status, out["error"]["code"]) == (1, "codex_missing")


def test_a_running_cleanup_is_busy(home, codex, probes, capsys, monkeypatch):
    from contextlib import contextmanager

    from dotsync import locks

    @contextmanager
    def taken(name, *, shared, wait=10.0):
        assert (name, shared) == ("codex", True)
        raise locks.LockBusy(name)
        yield

    monkeypatch.setattr(locks, "tool_lock", taken)
    status, out, _ = _run(capsys, "usage")
    assert (status, out["error"]["code"]) == (1, "busy")
