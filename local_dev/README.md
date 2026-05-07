# Local Dev Tooling

This directory contains local-only development tooling for this checkout. It is
not part of the public dotsync Homebrew package.

## Codenav MCP Management

`local_dev/codenav_mcp_management/` contains the local Codenav MCP launcher,
zsh shim generator, and scoped server lifecycle code used for Codex and Claude
development sessions.

The managed zsh flow is:

```text
~/.zshrc
  -> local_dev/codenav_mcp_management/codenav_agent_launcher.py
  -> local_dev/codenav_mcp_management/codenav_mcp/
  -> real codex or claude binary
```

Generate the local zsh snippet from this checkout:

```bash
python3 local_dev/codenav_mcp_management/codenav_zsh_shim.py
```

Apply the generated snippet to the managed block in `~/.zshrc`:

```bash
make local-codenav-shim
```

Interactive no-argument `codex` / `claude` launches show the existing
preflight first, including cleanup and memory reset counts. If `gum` is
installed, the preflight uses `gum style`, `gum log`, and `gum confirm` for a
decision-first terminal flow. If `gum` is missing, the shim prints
`install: brew install gum` and falls back to the existing text preflight. If
the project root does not have `.codenav/project.yml`, the preflight marks
Codenav as `project config missing`; after the user confirms the preflight, the
shim asks whether to run `codenav project create <project-root>`. Declining that
prompt launches the real agent binary without Codenav project config. When
project creation runs, additional Codenav language prompts receive the default
answer so optional language servers are not enabled accidentally.

The preflight also reports whether `codegraph` is installed. This is guidance
only: the shim does not install Codegraph, run Codegraph, or create
`codegraph-out/`. When you want a project graph, run `/codegraph .` from inside
Codex or Claude. Large corpora should be handled by Codegraph's own detection
flow rather than by the launcher.

After project setup, the shim runs the agent cleanup step and then delegates to
the Python launcher. The launcher prints Codenav MCP progress rows while it
starts or reuses the scoped server, then clears the preflight output immediately
before starting the real Codex or Claude TUI. When the agent TUI exits, the
launcher prints a shutdown progress row before releasing the scoped Codenav MCP
lease and stopping the server when no sessions remain.

After moving this repository or this directory, update the managed block in
`~/.zshrc` or regenerate it.

## Tests

Run the local dev tests with:

```bash
.venv/bin/python3 -m pytest local_dev/tests -q
```

Run the public dotsync tests with:

```bash
.venv/bin/python3 -m pytest tests -q
```
