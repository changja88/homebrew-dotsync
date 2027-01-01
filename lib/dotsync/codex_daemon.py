"""The Codex server that open Codex windows share, and its login.

Interactive Codex windows are clients of one background server (`codex
app-server daemon`), which reads auth.json when it starts and keeps that
login: replacing the file changes nothing for open windows. Asked to fetch its
app list afresh, though, the server first reads auth.json again, whoever's
login it holds by then, and the next answer in every open window uses it
(tested with Codex 0.180.0 on 2027-01-01, two accounts, same conversation).
That is a side effect, not a documented way to switch, so the caller checks
which account the server reports afterwards.

An answer under way while the login changes is cut off, so nothing may be
answering then.

The server speaks JSON-RPC over a WebSocket on a Unix socket in the Codex
home; what little of RFC 6455 that takes is here (dotsync has no runtime
dependencies).
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import time
from dataclasses import dataclass
from pathlib import Path

# For each answer, and for connecting.
ANSWER_SECONDS = 5.0
# For the server to report the new account after it was asked to read it.
SWITCH_SECONDS = 10.0
_TEXT, _CLOSE, _PING, _PONG = 0x1, 0x8, 0x9, 0xA
_FINAL = 0x80
_MASKED = 0x80


class DaemonError(Exception):
    """The server is there but did not answer as expected."""


@dataclass(frozen=True)
class Account:
    user_id: str
    account_id: str


def connect(codex_home: Path) -> Daemon | None:
    """The running server of `codex_home`, or None when none runs."""
    path = codex_home / "app-server-control" / "app-server-control.sock"
    connection = socket.socket(socket.AF_UNIX)
    connection.settimeout(ANSWER_SECONDS)
    try:
        # Codex links to a short path: a socket's may have 104 bytes at most.
        connection.connect(os.path.realpath(path))
    except (FileNotFoundError, ConnectionRefusedError):
        connection.close()
        return None
    except OSError as e:
        connection.close()
        raise DaemonError(str(e)) from e
    daemon = Daemon(connection)
    try:
        daemon.open()
    except BaseException:
        daemon.close()
        raise
    return daemon


class Daemon:
    def __init__(self, connection: socket.socket) -> None:
        self._socket = connection
        self._stream = connection.makefile("rb")
        self._last_id = 0

    def __enter__(self) -> Daemon:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        self._stream.close()
        self._socket.close()

    def open(self) -> None:
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            "GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        try:
            self._socket.sendall(request.encode())
            status = self._stream.readline()
            while self._stream.readline() not in (b"\r\n", b""):
                pass
        except OSError as e:
            raise DaemonError(str(e)) from e
        if b" 101 " not in status:
            raise DaemonError("the Codex server refused the connection")
        self._ask("initialize", {"clientInfo": {"name": "dotsync", "version": "0"}})
        self._send({"method": "initialized"})

    def account(self) -> Account | None:
        """The ChatGPT account the server uses now; None when it has none or
        can't say (it asks OpenAI about the workspace first)."""
        answer = self._ask("account/read", {"refreshToken": False}, errors_as_none=True) or {}
        routing = answer.get("workspaceRouting")
        account_id = routing.get("chatgptAccountId") if isinstance(routing, dict) else None
        user_id = answer.get("userId")
        if not isinstance(user_id, str) or not isinstance(account_id, str):
            return None
        return Account(user_id, account_id)

    def answering(self) -> int:
        """How many open conversations are at work, sub-agents included."""
        threads: list[str] = []
        cursor = None
        while True:
            page = self._ask("thread/loaded/list", {"cursor": cursor})
            threads += page.get("data") or []
            cursor = page.get("nextCursor")
            if not cursor:
                break
        return sum(self._is_active(thread) for thread in threads)

    def _is_active(self, thread: str) -> bool:
        answer = self._ask("thread/read", {"threadId": thread})
        status = (answer.get("thread") or {}).get("status")
        if not isinstance(status, dict) or "type" not in status:
            raise DaemonError("the Codex server did not say what a conversation is doing")
        return status["type"] == "active"

    def follow_login(self, wanted: Account) -> bool:
        """Have the server read auth.json again; True once it reports
        `wanted`. The list it was asked for is not waited for: it can take
        long or fail, and the login is read before it."""
        self._request("app/list", {"forceRefetch": True})
        deadline = time.monotonic() + SWITCH_SECONDS
        while True:
            if self.account() == wanted:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.2)

    def _ask(self, method: str, params: dict, *, errors_as_none: bool = False) -> dict | None:
        wanted = self._request(method, params)
        deadline = time.monotonic() + ANSWER_SECONDS
        while time.monotonic() < deadline:
            message = self._receive()
            if "method" in message or message.get("id") != wanted:
                continue  # a notification, or the answer to an earlier request
            result = message.get("result")
            if isinstance(result, dict):
                return result
            if errors_as_none:
                return None
            raise DaemonError(f"the Codex server refused {method}")
        raise DaemonError(f"the Codex server did not answer {method}")

    def _request(self, method: str, params: dict) -> int:
        self._last_id += 1
        self._send({"id": self._last_id, "method": method, "params": params})
        return self._last_id

    def _send(self, message: dict) -> None:
        self._send_frame(_TEXT, json.dumps(message).encode())

    def _send_frame(self, opcode: int, data: bytes) -> None:
        """One whole frame, masked as a client's must be (RFC 6455, 5.3)."""
        size = len(data)
        if size < 126:
            length = bytes([_MASKED | size])
        elif size < 1 << 16:
            length = bytes([_MASKED | 126]) + struct.pack(">H", size)
        else:
            length = bytes([_MASKED | 127]) + struct.pack(">Q", size)
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
        try:
            self._socket.sendall(bytes([_FINAL | opcode]) + length + mask + masked)
        except OSError as e:
            raise DaemonError(str(e)) from e

    def _receive(self) -> dict:
        """The next message, its frames put together."""
        data = b""
        while True:
            head, size = self._read(2)
            size &= 0x7F
            if size == 126:
                size = struct.unpack(">H", self._read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(size)
            opcode = head & 0x0F
            if opcode == _CLOSE:
                raise DaemonError("the Codex server closed the connection")
            if opcode == _PING:
                self._send_frame(_PONG, payload)
            if opcode >= _CLOSE:
                continue  # a control frame, maybe between a message's frames
            data += payload
            if head & _FINAL:
                break
        try:
            message = json.loads(data)
        except ValueError as e:
            raise DaemonError("the Codex server sent something else than JSON") from e
        return message if isinstance(message, dict) else {}

    def _read(self, size: int) -> bytes:
        try:
            data = self._stream.read(size)
        except OSError as e:  # a timeout too
            raise DaemonError(str(e)) from e
        if len(data) < size:
            raise DaemonError("the Codex server closed the connection")
        return data
