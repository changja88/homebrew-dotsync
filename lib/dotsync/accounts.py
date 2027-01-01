"""Claude Code accounts: keep several logins and switch the one Claude uses.

Claude Code keeps one login per config folder: the tokens in a macOS
Keychain entry named after the folder, the account details in the folder's
`.claude.json`. `dotsync account login <name>` lets Claude Code log in with
`CLAUDE_CONFIG_DIR=~/.claude-accounts/<name>`, so every saved account has
its own Keychain entry. `dotsync account use <name>` then does what `/login`
does to the default folder: it puts that account's login in Claude's default
Keychain entry and its details in `~/.claude.json`. Running sessions pick the
new login up the same way they pick up a `/login`.

Claude refreshes tokens while in use and a used refresh token stops working,
so before switching away from a saved account, the latest login goes back
from the default entry to that account's own entry.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from datetime import datetime, timezone
from pathlib import Path

from dotsync import claude_usage
from dotsync.account_folders import AccountError, AccountFolders, UnsavedLoginError
from dotsync.apps.base import write_text_safely

DEFAULT_SERVICE = "Claude Code-credentials"
# `security find-generic-password` exit status for "no such item".
_ITEM_NOT_FOUND = 44
# The longest line `security -i` reads, newline included (macOS 27.2). It runs
# the first 4096 bytes of a longer line and fails on the rest as a command of
# its own. A login with MCP servers' OAuth tokens in it can be that long.
_STDIN_LINE_MAX = 4096
# How long a command waits for another account command to finish.
LOCK_WAIT_SECONDS = 60.0
# The Keychain may ask the person; a date on a screen is not worth waiting for.
LOGIN_READ_SECONDS = 5.0


def accounts_root() -> Path:
    return Path.home() / ".claude-accounts"


def _folders() -> AccountFolders:
    return AccountFolders(accounts_root(), "dotsync account")


def account_dir(name: str) -> Path:
    return _folders().path(name)


def service_for(folder: Path) -> str:
    """The Keychain entry Claude Code uses when CLAUDE_CONFIG_DIR is `folder`."""
    digest = hashlib.sha256(str(folder).encode()).hexdigest()[:8]
    return f"{DEFAULT_SERVICE}-{digest}"


def locked() -> AbstractContextManager[None]:
    """Hold ~/.claude-accounts/.lock, which every writer of ~/.claude.json takes."""
    return _folders().locked(LOCK_WAIT_SECONDS)


def saved_accounts() -> list[str]:
    return _folders().names()


def account_email(name: str) -> str | None:
    return _email(_oauth_account(accounts_root() / name / ".claude.json"))


def label(name: str) -> str:
    return _folders().label(name)


def rename(name: str, new_label: str) -> None:
    _folders().rename(name, new_label)


def seat_email() -> str | None:
    """Email of the login Claude uses now (the default config folder)."""
    return _email(_oauth_account(_seat_config()))


def is_logged_in(name: str) -> bool:
    return _has_secret(service_for(account_dir(name)))


def active_account() -> str | None:
    """The saved account whose login Claude uses now, or None when the login
    in use isn't saved (or there is none)."""
    seat = _oauth_account(_seat_config())
    uuid = seat.get("accountUuid") if seat else None
    if not uuid:
        return None
    for name in saved_accounts():
        saved = _oauth_account(accounts_root() / name / ".claude.json")
        if saved and saved.get("accountUuid") == uuid:
            return name
    return None


def account_info(name: str) -> dict:
    """What the dotsync app shows for one saved account."""
    logged_in = is_logged_in(name)
    return {
        "name": name,
        "label": label(name),
        "email": account_email(name) if logged_in else None,
        "logged_in": logged_in,
    }


def usage() -> dict:
    """Every saved account's usage, probed at the same time. The account in
    use is probed through Claude's default folder: its own folder holds an
    older copy of the login until the next switch hands the latest one back.
    Each login's expiry is read after the probes, which may refresh it."""
    claude = _claude_binary()
    names = saved_accounts()
    active = active_account()
    unsaved_email = seat_email() if active is None else None
    # A neutral folder: probes must not pick up the caller's project settings.
    neutral = accounts_root()
    neutral.mkdir(parents=True, exist_ok=True)

    def probe(config_dir: Path | None):
        return pool.submit(claude_usage.probe, claude, config_dir, cwd=neutral)

    with ThreadPoolExecutor(max_workers=len(names) + 1) as pool:
        jobs = {
            name: probe(None if name == active else account_dir(name))
            for name in names
            if name == active or is_logged_in(name)
        }
        seat_job = probe(None) if unsaved_email else None
    logged_out = {"status": "login_required", "five_hour": None, "seven_day": None}
    return {
        "fetched_at": _utc_now(),
        "active": active,
        "unsaved_seat": None if seat_job is None else {
            "email": unsaved_email,
            **seat_job.result(),
            "login_expires_at": _login_expiry(DEFAULT_SERVICE),
        },
        "accounts": [
            {
                "name": name,
                "label": label(name),
                "email": account_email(name),
                **(jobs[name].result() if name in jobs else logged_out),
                "login_expires_at": _login_expiry(
                    DEFAULT_SERVICE if name == active else service_for(account_dir(name))
                ),
            }
            for name in names
        ],
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _login_expiry(service: str) -> str | None:
    """When the login in `service` must be renewed in the browser, or None when
    that can't be read. Only this date leaves here, never the tokens beside it.
    Claude warns from the same field, three days before."""
    try:
        secret = _read_secret(service, timeout=LOGIN_READ_SECONDS)
        expires = json.loads(secret)["claudeAiOauth"]["refreshTokenExpiresAt"]
        if isinstance(expires, bool):
            return None
        moment = datetime.fromtimestamp(expires / 1000, timezone.utc)
    except (AccountError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError, OverflowError, OSError):
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def login(name: str) -> str:
    """Run `claude auth login` for `name`'s own folder — the browser decides
    which claude.ai account it saves. Returns that account's email. Logging
    in again to the account in use also gives Claude the new login. Logging
    in again with a different claude.ai account in the browser fails and
    leaves `name` as it was."""
    folder = account_dir(name)
    claude = _claude_binary()
    in_use = name == active_account()
    created = not folder.exists()
    before = None if created else _login_before(folder, in_use)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            [claude, "auth", "login"],
            env={**os.environ, "CLAUDE_CONFIG_DIR": str(folder)},
            # stdout is reserved for dotsync's own answer (`--json`).
            stdout=sys.stderr,
        )
    except KeyboardInterrupt:
        # Ctrl-C, or SIGTERM from the dotsync app's cancel button (see
        # cli.cmd_account). subprocess.run has already stopped the login.
        if created:
            shutil.rmtree(folder, ignore_errors=True)
        raise AccountError(f"login for {name} was cancelled", "cancelled") from None
    email = account_email(name)
    if result.returncode != 0 or email is None or not _has_secret(service_for(folder)):
        if created:
            shutil.rmtree(folder, ignore_errors=True)
        raise AccountError(f"`claude auth login` did not finish for {name}")
    if before is not None and _uuid(_oauth_account(folder / ".claude.json")) != _uuid(before[1]):
        _restore_login(folder, *before)
        expected = _email(before[1])
        raise AccountError(
            f"the browser approved {email}, not {expected} — {name} keeps its login; "
            f"sign the browser in to {expected} and try again",
            "wrong_account",
        )
    if in_use:
        _put_in_seat(_read_secret(service_for(folder)), _oauth_account(folder / ".claude.json"))
    return email


def use(name: str, *, allow_unsaved_overwrite: bool = False) -> bool:
    """Make Claude use `name`'s login. Returns False when it already does."""
    folder = _folders().existing(name)
    secret = _read_secret(service_for(folder))
    account = _oauth_account(folder / ".claude.json")
    if secret is None or account is None:
        raise AccountError(
            f"{name} is not logged in — run `dotsync account login {name}` first",
            "login_required",
        )
    current = active_account()
    if current == name:
        return False
    seat_secret = _read_secret(DEFAULT_SERVICE)
    if current is not None:
        # Hand the latest login back before overwriting it: the copy saved
        # at the last switch may hold a refresh token Claude already used.
        current_folder = account_dir(current)
        if seat_secret is not None:
            _write_secret(service_for(current_folder), seat_secret)
        _set_oauth_account(current_folder / ".claude.json", _oauth_account(_seat_config()))
    elif seat_secret is not None and not allow_unsaved_overwrite:
        raise UnsavedLoginError(seat_email())
    _put_in_seat(secret, account)
    return True


def _login_before(folder: Path, in_use: bool) -> tuple[str | None, dict] | None:
    """The login `folder` holds before it logs in again, or None when it
    holds no account. For the account in use that is the seat's copy, the
    newest one."""
    account = _oauth_account(_seat_config() if in_use else folder / ".claude.json")
    if _uuid(account) is None:
        return None
    return _read_secret(DEFAULT_SERVICE if in_use else service_for(folder)), account


def _restore_login(folder: Path, secret: str | None, account: dict) -> None:
    service = service_for(folder)
    if secret is None:
        _delete_secret(service)
    else:
        _write_secret(service, secret)
    _set_oauth_account(folder / ".claude.json", account)


def _put_in_seat(secret: str, account: dict) -> None:
    """Give Claude's default folder this login, as `/login` would."""
    _write_secret(DEFAULT_SERVICE, secret)
    _set_oauth_account(_seat_config(), account)


def remove(name: str) -> None:
    """Log `name` out and delete its folder."""
    folder = _folders().existing(name)
    if name == active_account():
        raise AccountError(
            f"{name} is the account in use — switch to another account first",
            "active_account",
        )
    result = subprocess.run(
        [_claude_binary(), "auth", "logout"],
        env={**os.environ, "CLAUDE_CONFIG_DIR": str(folder)},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise AccountError(f"`claude auth logout` failed for {name}: {result.stderr.strip()}")
    shutil.rmtree(folder)


def _seat_config() -> Path:
    return Path.home() / ".claude.json"


def _claude_binary() -> str:
    claude = shutil.which("claude")
    if claude is None:
        raise AccountError("claude is not installed (not found on PATH)", "claude_missing")
    return claude


def _uuid(account: dict | None) -> str | None:
    uuid = account.get("accountUuid") if account else None
    return uuid if isinstance(uuid, str) and uuid else None


def _email(account: dict | None) -> str | None:
    email = account.get("emailAddress") if account else None
    return email if isinstance(email, str) else None


def _oauth_account(config: Path) -> dict | None:
    try:
        doc = json.loads(config.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    account = doc.get("oauthAccount") if isinstance(doc, dict) else None
    return account if isinstance(account, dict) else None


def _set_oauth_account(config: Path, account: dict | None) -> None:
    if account is None:
        return
    created = not config.exists()
    try:
        doc = {} if created else json.loads(config.read_text())
    except json.JSONDecodeError as e:
        raise AccountError(f"{config} is not valid JSON: {e}") from e
    if not isinstance(doc, dict):
        raise AccountError(f"{config} is not a JSON object")
    doc["oauthAccount"] = account
    write_text_safely(config, json.dumps(doc, indent=2, ensure_ascii=False), config.name)
    if created:
        config.chmod(0o600)


def _security(*args: str, stdin: str | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["security", *args], input=stdin, capture_output=True, text=True, timeout=timeout)


def _has_secret(service: str) -> bool:
    result = _security("find-generic-password", "-s", service, "-a", getpass.getuser())
    if result.returncode not in (0, _ITEM_NOT_FOUND):
        raise AccountError(f"could not read the Keychain entry {service!r}: {result.stderr.strip()}")
    return result.returncode == 0


def _read_secret(service: str, *, timeout: float | None = None) -> str | None:
    result = _security("find-generic-password", "-s", service, "-a", getpass.getuser(), "-w", timeout=timeout)
    if result.returncode == _ITEM_NOT_FOUND:
        return None
    if result.returncode != 0:
        # Reading as "no login" here would let `use` overwrite a login
        # without handing it back first.
        raise AccountError(f"could not read the Keychain entry {service!r}: {result.stderr.strip()}")
    out = result.stdout
    return out[:-1] if out.endswith("\n") else out


def _delete_secret(service: str) -> None:
    result = _security("delete-generic-password", "-s", service, "-a", getpass.getuser())
    if result.returncode not in (0, _ITEM_NOT_FOUND):
        raise AccountError(
            f"could not remove the Keychain entry {service!r}: {result.stderr.strip()}"
        )


def _write_secret(service: str, secret: str) -> None:
    user, data = getpass.getuser(), secret.encode().hex()
    command = f'add-generic-password -U -a "{user}" -s "{service}" -X "{data}"\n'
    if len(command.encode()) <= _STDIN_LINE_MAX:
        # `security -i` reads the command from stdin, so the secret never
        # shows up in the process list the way a command-line argument would.
        _security("-i", stdin=command)
    else:
        # Too long for one line of `security -i`: it would keep only the
        # start. Claude Code passes such a login on the command line too.
        _security("add-generic-password", "-U", "-a", user, "-s", service, "-X", data)
    if _read_secret(service) != secret:
        raise AccountError(f"could not save the login in the Keychain entry {service!r}")
