"""The folders saved accounts live in, one per account under a root, and the
names, labels and lock that go with them. Both `dotsync account` (Claude Code)
and `dotsync codex-account` keep their accounts this way; what a login is, and
where it is kept, is each tool's own."""

from __future__ import annotations

import fcntl
import json
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from dotsync.apps.base import write_text_safely

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_RESERVED_NAMES = {"default"}
# The dotsync app's display name for an account lives in its folder.
_LABEL_FILE = ".dotsync-account.json"
LABEL_MAX = 40


class AccountError(RuntimeError):
    """An account command can't go ahead. The message says why; `code` names
    the reason for the dotsync app."""

    def __init__(self, message: str, code: str = "failed") -> None:
        super().__init__(message)
        self.code = code


class UnsavedLoginError(AccountError):
    """Switching would overwrite a login that no saved account holds."""

    def __init__(self, email: str | None, tool: str = "Claude") -> None:
        self.email = email
        super().__init__(
            f"the login {tool} uses now ({email or 'unknown account'}) is not "
            "saved in dotsync — switching would drop it",
            "unsaved_login",
        )


def validate_name(name: str) -> str:
    if not _NAME.fullmatch(name) or name in _RESERVED_NAMES:
        raise AccountError(
            f"invalid account name {name!r}: use letters, digits, '.', '_' or '-' "
            "(not starting with '.', and not 'default')",
            "invalid_name",
        )
    return name


@dataclass(frozen=True)
class AccountFolders:
    """`<root>/<name>` for each saved account. `command` is the dotsync
    command that adds one, for messages."""

    root: Path
    command: str

    def path(self, name: str) -> Path:
        return self.root / validate_name(name)

    def existing(self, name: str) -> Path:
        folder = self.path(name)
        if not folder.is_dir() or folder.is_symlink():
            raise AccountError(
                f"no saved account named {name} — add it with: {self.command} login {name}",
                "not_found",
            )
        return folder

    def names(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(
            p.name
            for p in self.root.iterdir()
            if p.is_dir() and not p.is_symlink() and _NAME.fullmatch(p.name)
        )

    def label(self, name: str) -> str:
        """The name the dotsync app shows; the account name until renamed."""
        try:
            doc = json.loads((self.path(name) / _LABEL_FILE).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return name
        value = doc.get("label") if isinstance(doc, dict) else None
        return value if isinstance(value, str) and value.strip() else name

    def rename(self, name: str, new_label: str) -> None:
        """Change the name shown for `name`. The folder — and so the login — stays."""
        folder = self.existing(name)
        text = new_label.strip()
        if not text or len(text) > LABEL_MAX:
            raise AccountError(f"a label needs 1–{LABEL_MAX} characters", "invalid_label")
        write_text_safely(
            folder / _LABEL_FILE,
            json.dumps({"label": text}, indent=2, ensure_ascii=False),
            _LABEL_FILE,
        )

    @contextmanager
    def locked(self, wait: float) -> Iterator[None]:
        """Hold <root>/.lock so only one command changes accounts at a time —
        the dotsync app and a terminal can both run them."""
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / ".lock", "w") as handle:
            deadline = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise AccountError(
                            "another dotsync account command is running — try again shortly",
                            "busy",
                        ) from None
                    time.sleep(0.1)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
