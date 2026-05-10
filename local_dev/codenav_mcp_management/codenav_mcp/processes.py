"""Discover Codenav MCP server processes for scope reconciliation."""
from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from local_dev.codenav_mcp_management.codenav_mcp.paths import Scope, codenav_context_for


@dataclass(frozen=True, slots=True)
class CodenavMcpProcess:
    """A parsed `codenav start-mcp-server` process."""

    pid: int
    project_root: Path
    context: str
    command: str


def list_codenav_mcp_processes() -> list[CodenavMcpProcess]:
    """Return parseable Codenav MCP server processes."""

    try:
        proc = subprocess.run(
            ["ps", "-axo", "pid=,command="],
            check=False,
            text=True,
            capture_output=True,
        )
    except OSError:
        return []
    if proc.returncode != 0:
        return []
    processes: list[CodenavMcpProcess] = []
    for line in proc.stdout.splitlines():
        pid_text, _, command = line.strip().partition(" ")
        if not pid_text.isdigit() or not command:
            continue
        parsed = parse_codenav_mcp_process(int(pid_text), command)
        if parsed is not None:
            processes.append(parsed)
    return processes


def parse_codenav_mcp_process(pid: int, command: str) -> CodenavMcpProcess | None:
    """Parse one process command line, failing closed when scope is unclear."""

    try:
        argv = shlex.split(command)
    except ValueError:
        return None
    if not _is_codenav_start_mcp_server(argv):
        return None
    project = _option_value(argv, "--project")
    context = _option_value(argv, "--context")
    if not project or not context:
        return None
    return CodenavMcpProcess(
        pid=pid,
        project_root=Path(project).resolve(),
        context=context,
        command=command,
    )


def process_matches_scope(process: CodenavMcpProcess, scope: Scope) -> bool:
    """Return true when a parsed process belongs to a launcher scope."""

    return (
        process.project_root == scope.project_root
        and process.context == codenav_context_for(scope.client_type)
    )


def _is_codenav_start_mcp_server(argv: list[str]) -> bool:
    for index, value in enumerate(argv[:-1]):
        if Path(value).name == "codenav" and argv[index + 1] == "start-mcp-server":
            return True
    return False


def _option_value(argv: list[str], option: str) -> str | None:
    prefix = option + "="
    for index, value in enumerate(argv):
        if value == option:
            if index + 1 >= len(argv):
                return None
            return argv[index + 1]
        if value.startswith(prefix):
            return value[len(prefix):]
    return None
