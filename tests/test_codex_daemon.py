import shutil
import tempfile
from pathlib import Path

import pytest

from tests.codex_account_fixtures import FakeDaemon, auth_text
from dotsync import codex_daemon
from dotsync.codex_daemon import Account, DaemonError

ALICE = Account("user-alice", "workspace-alice")
BOB = Account("user-bob", "workspace-bob")


@pytest.fixture
def codex_home():
    # pytest's own folders are too deep for a socket's 104 bytes.
    home = Path(tempfile.mkdtemp(prefix="ds", dir="/tmp"))
    (home / "auth.json").write_text(auth_text("alice", "a1"))
    yield home
    shutil.rmtree(home)


@pytest.fixture
def start(codex_home):
    running = []

    def start(threads=None) -> FakeDaemon:
        running.append(FakeDaemon(codex_home, threads))
        return running[-1]

    yield start
    for daemon in running:
        daemon.stop()


def test_no_server_is_none(codex_home):
    assert codex_daemon.connect(codex_home) is None


def test_a_socket_left_by_a_server_that_ended_is_none(codex_home):
    FakeDaemon(codex_home).stop()
    assert codex_daemon.connect(codex_home) is None


def test_it_says_whose_login_it_uses(codex_home, start):
    start()
    with codex_daemon.connect(codex_home) as daemon:
        assert daemon.account() == ALICE


def test_it_counts_the_conversations_at_work_over_every_page(codex_home, start):
    start({"t1": "idle", "t2": "active", "t3": "idle", "t4": "systemError", "t5": "active"})
    with codex_daemon.connect(codex_home) as daemon:
        assert daemon.answering() == 2


def test_a_replaced_login_is_followed_only_when_asked(codex_home, start):
    start()
    with codex_daemon.connect(codex_home) as daemon:
        (codex_home / "auth.json").write_text(auth_text("bob", "b1"))
        assert daemon.account() == ALICE
        assert daemon.follow_login(BOB) is True
        assert daemon.account() == BOB


def test_a_server_that_keeps_its_login_is_noticed(codex_home, start, monkeypatch):
    monkeypatch.setattr(codex_daemon, "SWITCH_SECONDS", 0.3)
    start().reads_again = False
    (codex_home / "auth.json").write_text(auth_text("bob", "b1"))
    with codex_daemon.connect(codex_home) as daemon:
        assert daemon.follow_login(BOB) is False


def test_a_server_that_does_not_answer_is_an_error(codex_home, start, monkeypatch):
    monkeypatch.setattr(codex_daemon, "ANSWER_SECONDS", 0.3)
    start().silent = True
    with pytest.raises(DaemonError):
        codex_daemon.connect(codex_home)


def test_a_linked_socket_is_found(codex_home, start):
    # Codex keeps the real socket under /private/tmp and links to it.
    start()
    folder = codex_home / ("deep" * 20) / "app-server-control"
    folder.mkdir(parents=True)
    (folder / "app-server-control.sock").symlink_to(
        codex_home / "app-server-control" / "app-server-control.sock"
    )
    with codex_daemon.connect(folder.parent) as daemon:
        assert daemon.account() == ALICE
