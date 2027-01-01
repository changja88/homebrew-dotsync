"""Ask Codex how much of a ChatGPT login's 5-hour and weekly limits is used.

`codex app-server` answers `account/rateLimits/read` without starting a
conversation, so a probe costs no tokens. It answers for the login of its
CODEX_HOME, refreshing that login first when it is about to expire.

Recorded with Codex 0.180.0 (2027-01-01): the server stops as soon as its
stdin closes, answered or not, so the probe keeps it open until the answers
are in. A home with no login, or with one OpenAI no longer accepts, answers
`account/read` with a null account.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import IO

TIMEOUT_SECONDS = 30
# For Codex to end by itself: stopped while it saves a refreshed login, it
# would lose that login.
EXIT_SECONDS = 5
_ACCOUNT, _LIMITS = 1, 2
_REQUESTS = "".join(
    json.dumps(message) + "\n"
    for message in (
        {
            "id": 0,
            "method": "initialize",
            "params": {"clientInfo": {"name": "dotsync", "version": "0"}},
        },
        {"method": "initialized"},
        {"id": _ACCOUNT, "method": "account/read", "params": {"refreshToken": False}},
        {
            "id": _LIMITS,
            "method": "account/rateLimits/read",
            "params": {"excludeResetCreditDetails": True},
        },
    )
)
# Codex names a limit by its length. Plans differ in which ones they have, and
# in which comes first: one with no 5-hour limit has the week as its "primary".
_WINDOWS = {300: "five_hour", 10080: "seven_day"}
# A login given in the environment would answer instead of the home's own.
_LOGIN_VARIABLES = ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN")
_ERROR_MAX = 200


def environment(home: Path) -> dict[str, str]:
    """This process's environment for a Codex that uses `home`'s login."""
    env = {k: v for k, v in os.environ.items() if k not in _LOGIN_VARIABLES}
    env["CODEX_HOME"] = str(home)
    return env


def probe(codex: str, home: Path, *, cwd: Path) -> dict:
    """Usage of the login in the Codex home `home`. Codex runs in `cwd`, so
    the caller's project settings stay out of the probe."""
    try:
        process = subprocess.Popen(
            [codex, "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
            env=environment(home),
            cwd=cwd,
        )
    except OSError as e:
        return _error(f"could not run codex: {e}")
    timed_out = threading.Event()

    def stop() -> None:
        timed_out.set()
        process.terminate()
        _end(process)

    timer = threading.Timer(TIMEOUT_SECONDS, stop)
    timer.start()
    try:
        answers = _ask(process.stdin, process.stdout)
    finally:
        timer.cancel()
        _end(process)
        process.stdout.close()
    result = read(answers)
    if result is not None:
        return result
    return _error("timeout" if timed_out.is_set() else "no answer from codex")


def _end(process: subprocess.Popen) -> None:
    try:
        process.wait(EXIT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _ask(stdin: IO[str], stdout: IO[str]) -> dict[int, dict]:
    """The answers by request id, up to the one that settles the result."""
    answers: dict[int, dict] = {}
    try:
        stdin.write(_REQUESTS)
        stdin.flush()
        for line in stdout:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict) and "method" not in message:
                answers[message.get("id")] = message
                if read(answers) is not None:
                    break
    except BrokenPipeError:
        pass  # Codex is gone; what it answered before counts.
    finally:
        try:
            stdin.close()
        except BrokenPipeError:
            pass
    return answers


def read(answers: dict[int, dict]) -> dict | None:
    """What the answers so far say, or None while they settle nothing: a
    failed usage read needs the account's answer to tell a lost login from
    another failure."""
    limits = answers.get(_LIMITS)
    if limits is None:
        return None
    result = limits.get("result")
    if isinstance(result, dict):
        return _usage(result.get("rateLimits"))
    account = answers.get(_ACCOUNT)
    if account is None:
        return None
    known = account.get("result")
    if isinstance(known, dict) and known.get("account") is None:
        return {"status": "login_required", "five_hour": None, "seven_day": None}
    error = limits.get("error")
    message = error.get("message") if isinstance(error, dict) else None
    return _error(" ".join(str(message or "codex refused the usage request").split())[:_ERROR_MAX])


def _usage(limits) -> dict:
    windows: dict[str, dict | None] = {"five_hour": None, "seven_day": None}
    for key in ("primary", "secondary"):
        raw = limits.get(key) if isinstance(limits, dict) else None
        if not isinstance(raw, dict):
            continue
        slot = _WINDOWS.get(raw.get("windowDurationMins"))
        used = raw.get("usedPercent")
        if slot is None or not isinstance(used, (int, float)) or isinstance(used, bool):
            continue
        windows[slot] = {
            "percent": min(100, max(0, round(used))),
            "resets_at": _utc(raw.get("resetsAt")),
        }
    if not any(windows.values()):
        return _error("usage not available")
    return {"status": "ok", **windows}


def _utc(seconds) -> str | None:
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
        return None
    try:
        moment = datetime.fromtimestamp(seconds, timezone.utc)
    except (OverflowError, ValueError, OSError):
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _error(reason: str) -> dict:
    return {"status": "error", "error": reason, "five_hour": None, "seven_day": None}
