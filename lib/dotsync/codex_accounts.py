"""Codex (ChatGPT) accounts: keep several logins and switch the one Codex uses.

Codex keeps its login in `auth.json` in its home. `dotsync codex-account login
<name>` lets Codex log in with `CODEX_HOME=~/.codex-accounts/<name>`, so every
saved account has a home, and an auth.json, of its own. `use <name>` puts that
file in the place of `~/.codex/auth.json` and has the server behind the open
Codex windows read it (codex_daemon), so their conversations go on with the
new account.

Codex refreshes tokens while in use and a used refresh token stops working, so
the login in use goes back to its own account first. dotsync never talks to
OpenAI itself: Codex logs in, refreshes, logs out and reads the usage.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from dotsync import codex_daemon, codex_usage, locks
from dotsync.account_folders import AccountError, AccountFolders, UnsavedLoginError
from dotsync.cli_json import now_iso
from dotsync.sessions import procs, roots
from dotsync.sessions.codex_blockers import CHATGPT_MAIN_SUFFIX

AUTH_FILE = "auth.json"
# An account's home is only ever asked for its login and usage.
_HOME_CONFIG = 'cli_auth_credentials_store = "file"\n\n[analytics]\nenabled = false\n'
# How long a command waits for another account command to finish.
LOCK_WAIT_SECONDS = 60.0
# How long Codex itself waits for its login file's lock.
AUTH_LOCK_SECONDS = 5.0
_CLAIMS = "https://api.openai.com/auth"


@dataclass(frozen=True)
class Login:
    """An auth.json that holds a ChatGPT login. `text` is the file as Codex
    wrote it: dotsync moves it whole, and never prints it."""

    text: str
    account: codex_daemon.Account
    email: str | None

    def __repr__(self) -> str:
        return f"Login({self.email!r})"


def _folders() -> AccountFolders:
    return AccountFolders(Path.home() / ".codex-accounts", "dotsync codex-account")


def locked() -> AbstractContextManager[None]:
    """Hold ~/.codex-accounts/.lock, as every account command does."""
    return _folders().locked(LOCK_WAIT_SECONDS)


def account_info(name: str) -> dict:
    """What the dotsync app shows for one saved account."""
    login = _login_of(name)
    return {
        "name": name,
        "label": _folders().label(name),
        "email": login.email if login else None,
        "logged_in": login is not None,
    }


def rename(name: str, new_label: str) -> None:
    _folders().rename(name, new_label)


def usage() -> dict:
    """Every saved account's usage, probed at the same time. The account in
    use is probed through Codex's own home: its folder holds an older copy of
    the login until the next switch hands the latest one back."""
    codex = _codex_binary()
    folders = _folders()
    names = folders.names()
    seat = _read_login(_seat_file())
    active = _name_of(seat)
    homes = {
        name: roots.codex_home() if name == active else folders.path(name)
        for name in names
        if name == active or _login_of(name) is not None
    }
    unsaved = active is None and _seat_file().exists()

    def probe(home: Path):
        # From a neutral folder: no project's settings reach the probe.
        return pool.submit(codex_usage.probe, codex, home, cwd=folders.root)

    # The Codex cleanup runs only while nothing uses Codex's home.
    with (
        locks.tool_lock("codex", shared=True),
        ThreadPoolExecutor(max_workers=len(names) + 1) as pool,
    ):
        jobs = {name: probe(home) for name, home in homes.items()}
        seat_job = probe(roots.codex_home()) if unsaved else None
    logged_out = {"status": "login_required", "five_hour": None, "seven_day": None}
    return {
        "fetched_at": now_iso(),
        "active": active,
        "unsaved_seat": None if seat_job is None else {
            "email": seat.email if seat else None,
            **seat_job.result(),
        },
        "accounts": [
            {
                "name": name,
                "label": folders.label(name),
                "email": login.email if (login := _login_of(name)) else None,
                **(jobs[name].result() if name in jobs else logged_out),
            }
            for name in names
        ],
    }


def save(name: str) -> None:
    """Keep the login Codex uses now as account `name`, without the browser."""
    _require_login_file()
    folders = _folders()
    if folders.path(name).exists():
        raise AccountError(f"there is already an account named {name}", "name_taken")
    seat = _read_login(_seat_file())
    if seat is None:
        raise AccountError("Codex is not logged in with ChatGPT", "login_required")
    _refuse_saved_twice(seat, name)
    _write_login(_make_home(name) / AUTH_FILE, seat.text)


def login(name: str) -> None:
    """Run `codex login` in `name`'s own home — the browser decides which
    ChatGPT account it saves. A new name given an account that is already
    saved, or a saved one given another account, fails and leaves everything
    as it was. Logging in again to the account in use also gives Codex the
    new login."""
    codex = _codex_binary()
    folder = _folders().path(name)
    created = not folder.exists()
    before = None if created else _login_of(name)
    _make_home(name)
    try:
        _run_login(codex, name, folder)
        new = _login_of(name)
        if new is None:
            raise AccountError(f"`codex login` did not save a ChatGPT login for {name}")
        if before is not None and new.account != before.account:
            raise AccountError(
                f"the browser approved {new.email}, not {before.email} — {name} keeps its login; "
                f"sign the browser in to {before.email} and try again",
                "wrong_account",
            )
        _refuse_saved_twice(new, name)
    except BaseException:
        # Not logged out: OpenAI might end that account's other logins too.
        if created:
            shutil.rmtree(folder, ignore_errors=True)
        elif before is not None:
            _write_login(folder / AUTH_FILE, before.text)
        else:
            (folder / AUTH_FILE).unlink(missing_ok=True)
        raise
    with _login_file_locked():
        seat = _read_login(_seat_file())
        if seat is not None and seat.account == new.account:
            # The same account, so open windows take it when theirs expires.
            _write_login(_seat_file(), new.text)


def _run_login(codex: str, name: str, folder: Path) -> None:
    try:
        result = subprocess.run(
            [codex, "login"],
            env=codex_usage.environment(folder),
            stdin=subprocess.DEVNULL,
            # stdout is reserved for dotsync's own answer (`--json`).
            stdout=sys.stderr,
        )
    except KeyboardInterrupt:
        # SIGTERM from the dotsync app's cancel button (see cli._run_account).
        # subprocess.run has already stopped the login.
        raise AccountError(f"login for {name} was cancelled", "cancelled") from None
    if result.returncode != 0:
        raise AccountError(f"`codex login` did not finish for {name}")


def use(name: str, *, allow_unsaved_overwrite: bool = False) -> list[str]:
    """Make Codex use `name`'s login, in the windows already open too. Returns
    what may still use the login before: "daemon", the server behind the open
    windows, when it did not confirm the new one, and "chatgpt", the ChatGPT
    app, which reads the login only when it starts."""
    _require_login_file()
    folder = _folders().existing(name)
    wanted = _login_of(name)
    if wanted is None:
        raise AccountError(
            f"{name} is not logged in — run `dotsync codex-account login {name}` first",
            "login_required",
        )
    with locks.tool_lock("codex", shared=True):
        try:
            with codex_daemon.connect(roots.codex_home()) or contextlib.nullcontext() as daemon:
                follows = daemon is None or daemon.account() == wanted.account
                if not follows and (busy := daemon.answering()):
                    raise AccountError(
                        f"Codex is answering in {busy} conversation(s) — a switch now would cut "
                        "them off; try again when they are done",
                        "codex_busy",
                    )
                changed = _put_in_seat(name, folder, allow_unsaved_overwrite)
                if not follows:
                    follows = _follow(daemon, wanted)
        except codex_daemon.DaemonError as e:
            raise AccountError(
                f"could not ask the running Codex what it is doing: {e}", "codex_unreachable"
            ) from e
    left = [] if follows else ["daemon"]
    return left + (["chatgpt"] if changed and _chatgpt_is_open() else [])


def _follow(daemon: codex_daemon.Daemon, wanted: Login) -> bool:
    """The login is in place by now, so a server that fails here is one that
    did not confirm it, not a switch that failed."""
    try:
        return daemon.follow_login(wanted.account)
    except codex_daemon.DaemonError:
        return False


def _put_in_seat(name: str, folder: Path, allow_unsaved_overwrite: bool) -> bool:
    """Put `name`'s login where Codex reads it, after handing the one there
    back to its own account. False when it is there already. Under Codex's own
    lock, so a token it refreshes meanwhile is not lost."""
    seat_file = _seat_file()
    with _login_file_locked():
        seat = _read_login(seat_file)
        current = _name_of(seat)
        if current == name:
            return False
        if current is not None:
            _write_login(_folders().path(current) / AUTH_FILE, seat.text)
        elif seat_file.exists() and not allow_unsaved_overwrite:
            raise UnsavedLoginError(seat.email if seat else None, tool="Codex")
        _write_login(seat_file, _read_login(folder / AUTH_FILE).text)
    return True


def remove(name: str) -> None:
    """Log `name` out and delete its folder."""
    folder = _folders().existing(name)
    if name == _name_of(_read_login(_seat_file())):
        raise AccountError(
            f"{name} is the account in use — switch to another account first",
            "active_account",
        )
    if _login_of(name) is not None:
        result = subprocess.run(
            [_codex_binary(), "logout"],
            env=codex_usage.environment(folder),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise AccountError(f"`codex logout` failed for {name}: {result.stderr.strip()}")
    shutil.rmtree(folder)


def _make_home(name: str) -> Path:
    """`name`'s Codex home, private: unlike Claude Code's, its login is a file."""
    folder = _folders().path(name)
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    (folder / "config.toml").write_text(_HOME_CONFIG, encoding="utf-8")
    return folder


def _codex_binary() -> str:
    codex = shutil.which("codex")
    if codex is None:
        raise AccountError("codex is not installed (not found on PATH)", "codex_missing")
    return codex


def _seat_file() -> Path:
    """Where Codex reads its login. Codex follows a link there too."""
    return Path(os.path.realpath(roots.codex_home() / AUTH_FILE))


def _require_login_file() -> None:
    """Refuse when Codex is set to keep its login elsewhere than in a file:
    replacing auth.json would then change nothing."""
    try:
        config = tomllib.loads((roots.codex_home() / "config.toml").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except ValueError as e:
        raise AccountError(f"Codex's config.toml can't be read: {e}") from e
    store = config.get("cli_auth_credentials_store", "file")
    if store != "file":
        raise AccountError(
            f"Codex keeps its login in {store!r} (cli_auth_credentials_store), not in a file",
            "unsupported_store",
        )


def _login_of(name: str) -> Login | None:
    return _read_login(_folders().path(name) / AUTH_FILE)


def _name_of(login: Login | None) -> str | None:
    """The saved account `login` belongs to, if any."""
    if login is None:
        return None
    for name in _folders().names():
        saved = _login_of(name)
        if saved is not None and saved.account == login.account:
            return name
    return None


def _refuse_saved_twice(login: Login, name: str) -> None:
    for other in _folders().names():
        saved = _login_of(other) if other != name else None
        if saved is not None and saved.account == login.account:
            raise AccountError(
                f"{login.email or 'this account'} is already saved as {other}", "already_saved"
            )


def _read_login(path: Path) -> Login | None:
    """The ChatGPT login in `path`; None without one (no file, an API key)."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        tokens = json.loads(text)["tokens"]
        payload = tokens["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        owner = claims[_CLAIMS]
        account = codex_daemon.Account(
            owner.get("chatgpt_user_id") or owner["user_id"], tokens["account_id"]
        )
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None
    if not (isinstance(account.user_id, str) and isinstance(account.account_id, str)):
        return None
    email = claims.get("email")
    return Login(text, account, email if isinstance(email, str) else None)


def _write_login(path: Path, text: str) -> None:
    """Replace the login in `path` at once, readable only by its owner."""
    handle, temporary = tempfile.mkstemp(prefix=".auth-", dir=path.parent)  # mode 0600
    try:
        with open(handle, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


@contextlib.contextmanager
def _login_file_locked() -> Iterator[None]:
    """Hold the locks Codex takes to change its login, in its order."""
    home = roots.codex_home()
    home.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + AUTH_LOCK_SECONDS
    with contextlib.ExitStack() as stack:
        for path in (home / "auth.lock", _seat_file().with_suffix(".json.lock")):
            handle = stack.enter_context(
                open(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+")
            )
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise AccountError("Codex is changing its login — try again shortly", "busy") from None
                    time.sleep(0.05)
        yield


def _chatgpt_is_open() -> bool:
    try:
        return any(p.comm.endswith(CHATGPT_MAIN_SUFFIX) for p in procs.ps_table().values())
    except procs.ToolFailure:
        return True  # unknown: better one reminder too many
