# Agent TUI Messages

The Python launcher renders a single ANSI box that updates in place across phases (preflight → codenav-init → launch-prep → agent → summary). When the agent TUI exits, a summary box reports session duration, cleanup result, MCP lifecycle, and any accumulated warnings.

## Preflight box

```
  ────────────────────────────────────────────────────────────
  codex  ·  preflight
  ────────────────────────────────────────────────────────────
  ✓ workspace   ~/Desktop/homebrew-dotsync
  ✓ codenav      managed by scoped launcher
  ✓ codegraph    initialized
  ✓ context     codex
  ✓ cleanup     0 to delete . 103 to keep
  ✓ memory      0 files to reset
  ────────────────────────────────────────────────────────────

  > Run codex? [Y/n]
```

When `.codenav/project.yml` is absent, the preflight marks Codenav as `warn` and a follow-up prompt appears:

```
  > Initialize Codenav for this project? [y/N]
```

When `codegraph` is on PATH but the project's git hooks haven't been installed,
the preflight marks the codegraph row as `warn` and an extra prompt appears
before the `Run` confirmation:

```
  > Install codegraph hooks for this project? [Y/n]
```

Accepting runs `codegraph hook install` from the project root and updates the
codegraph row to `initialized` in place; declining leaves the row as
`hooks not installed`.

## Launch-prep

After the preflight confirmation (and optional Codenav initialization), the box updates:

```
  ✓ cleanup     0 deleted . 0 memory files reset
  ✓ codenav      ready      . http://127.0.0.1:9000/mcp
```

The terminal is cleared just before the real agent TUI launches.

## Summary (after agent exits)

A new box is drawn to scroll-back:

```
  ────────────────────────────────────────────────────────────
  codex  ·  summary
  ────────────────────────────────────────────────────────────
  ✓ duration    2m 5s
  ✓ cleanup     0 deleted . 0 memory files reset
  ✓ codenav      server stopped
  ────────────────────────────────────────────────────────────
```

Sources: `local_dev/codenav_mcp_management/ui.py` (BoxModel, BoxRenderer, SpinnerTicker, confirm), `local_dev/codenav_mcp_management/codenav_agent_launcher.py` (`_main_v2`, `_run_preflight_v2`, `_run_codenav_init_v2`, `_run_launch_prep_v2`, `_start_mcp_with_spinner`, `_render_summary_v2`).
