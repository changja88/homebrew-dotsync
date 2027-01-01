"""Stand-ins for Codex as `dotsync codex-account` meets it: auth.json files,
the `codex login`/`codex logout` commands, and the server behind open windows."""

import base64
import hashlib
import json
import socket
import struct
import subprocess
import sys
import threading
from pathlib import Path


def auth_text(user: str, secret: str, *, account: str | None = None, email: str | None = None) -> str:
    """An auth.json shaped like Codex 0.180.0's, with `secret` as its refresh token."""

    def part(value: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    account = account or f"workspace-{user}"
    claims = {
        "email": email or f"{user}@example.com",
        "https://api.openai.com/auth": {
            "chatgpt_account_id": account, "chatgpt_user_id": f"user-{user}",
        },
    }
    token = f"{part({'alg': 'none'})}.{part(claims)}.c2ln"
    return json.dumps({
        "auth_mode": "chatgpt",
        "OPENAI_API_KEY": None,
        "tokens": {"id_token": token, "access_token": token, "refresh_token": secret, "account_id": account},
        "last_refresh": "2027-01-01T00:00:00Z",
    }, indent=2)


def secret_in(path: Path) -> str:
    return json.loads(path.read_text())["tokens"]["refresh_token"]


class FakeCodexLogin:
    """`codex login` and `codex logout`. `browser` is the auth.json text the
    browser's approval leaves, or None when the login does not finish."""

    def __init__(self) -> None:
        self.browser: str | None = None
        self.interrupted = False
        self.logout_fails = False
        self.calls: list[tuple[list[str], str]] = []

    def __call__(self, cmd, *, env=None, stdout=None, **_kwargs):
        home = Path(env["CODEX_HOME"])
        self.calls.append((list(cmd[1:]), home.name))
        assert "file" in (home / "config.toml").read_text()
        if cmd[1:] == ["login"]:
            (stdout or sys.stdout).write("Starting local login server\n")
            if self.interrupted:
                raise KeyboardInterrupt
            if self.browser is None:
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
            (home / "auth.json").write_text(self.browser)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[1:] == ["logout"]:
            if self.logout_fails:
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="offline")
            (home / "auth.json").unlink()
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"unexpected command: {cmd!r}")


class FakeDaemon:
    """The Codex server on its real socket path, as 0.180.0 behaved on
    2027-01-01: it keeps the login it started with until `app/list` with
    forceRefetch makes it read auth.json again."""

    def __init__(self, codex_home: Path, threads: dict[str, str] | None = None) -> None:
        self.home = codex_home
        self.threads = threads or {}
        self.reads_again = True  # False: an update took the side effect away
        self.silent = False
        self.page_size = 2
        self.methods: list[str] = []
        self.account = self._account_on_disk()
        path = codex_home / "app-server-control" / "app-server-control.sock"
        path.parent.mkdir(parents=True)
        self._listener = socket.socket(socket.AF_UNIX)
        self._path = str(path)
        self._stopping = False
        self._listener.bind(self._path)
        self._listener.listen()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        # A connection ends the accept() it waits in; closing alone does not.
        self._stopping = True
        with socket.socket(socket.AF_UNIX) as last:
            last.connect(self._path)
        self._thread.join(5)
        self._listener.close()

    def _account_on_disk(self) -> tuple[str, str] | None:
        try:
            tokens = json.loads((self.home / "auth.json").read_text())["tokens"]
        except FileNotFoundError:
            return None
        payload = tokens["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return claims["https://api.openai.com/auth"]["chatgpt_user_id"], tokens["account_id"]

    def _serve(self) -> None:
        while True:
            connection, _ = self._listener.accept()
            if self._stopping:
                connection.close()
                return
            with connection, connection.makefile("rb") as stream:
                try:
                    self._talk(connection, stream)
                except (OSError, struct.error, ValueError):
                    pass

    def _talk(self, connection, stream) -> None:
        headers = {}
        assert stream.readline().startswith(b"GET / HTTP/1.1")
        while (line := stream.readline()) != b"\r\n":
            name, _, value = line.decode().partition(":")
            headers[name.lower()] = value.strip()
        accept = base64.b64encode(hashlib.sha1(
            (headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()
        ).digest()).decode()
        connection.sendall(
            "HTTP/1.1 101 Switching Protocols\r\nconnection: Upgrade\r\nupgrade: websocket\r\n"
            f"sec-websocket-accept: {accept}\r\n\r\n".encode()
        )
        while True:
            head = stream.read(2)
            if len(head) < 2:
                return
            assert head[1] & 0x80, "a client's frames are masked"
            size = head[1] & 0x7F
            if size == 126:
                size = struct.unpack(">H", stream.read(2))[0]
            mask = stream.read(4)
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(stream.read(size)))
            if head[0] & 0x0F == 1:
                self._answer(connection, json.loads(data))

    def _answer(self, connection, message: dict) -> None:
        method = message["method"]
        self.methods.append(method)
        if "id" not in message or self.silent:
            return
        params = message.get("params") or {}
        error = None
        result: dict = {}
        if method == "account/read" and self.account is not None:
            user, account = self.account
            result = {"account": {"type": "chatgpt"}, "userId": user,
                      "workspaceRouting": {"chatgptAccountId": account}}
        elif method == "account/read":
            result = {"account": None, "userId": None, "workspaceRouting": None}
        elif method == "thread/loaded/list":
            ids = sorted(self.threads)
            start = int(params.get("cursor") or 0)
            end = start + self.page_size
            result = {"data": ids[start:end], "nextCursor": str(end) if end < len(ids) else None}
        elif method == "thread/read":
            result = {"thread": {"id": params["threadId"], "status": {"type": self.threads[params["threadId"]]}}}
        elif method == "app/list":
            assert params == {"forceRefetch": True}
            if self.reads_again:
                self.account = self._account_on_disk()
            # What it answered in the real test, after it had read the login.
            error = {"code": -32603, "message": "failed to list apps: Failed to send request"}
        # A notification, a ping and a split message on the way, as RFC 6455 allows.
        self._frame(connection, 1, json.dumps({"method": "account/updated", "params": {}}).encode())
        reply = {"id": message["id"], **({"error": error} if error else {"result": result})}
        data = json.dumps(reply).encode()
        half = len(data) // 2
        self._frame(connection, 1, data[:half], final=False)
        self._frame(connection, 9, b"ping")
        self._frame(connection, 0, data[half:])

    @staticmethod
    def _frame(connection, opcode: int, data: bytes, *, final: bool = True) -> None:
        size = bytes([len(data)]) if len(data) < 126 else bytes([126]) + struct.pack(">H", len(data))
        connection.sendall(bytes([(0x80 if final else 0) | opcode]) + size + data)

