# Local Dev Tooling

> **Scope.** This directory is internal-only development tooling that lives in
> this checkout for convenience. It is **unrelated to the `dotsync` CLI**: it
> ships nothing through the Homebrew formula, exposes no `dotsync` user-facing
> behavior, and shares no runtime code with `lib/dotsync/`. Treat it as a
> separate small project that just happens to be co-located.

## Two locations: dev (here) and runtime (stable)

Develop here, run from a stable directory. `make install-shim` mirrors the
launcher tree to a long-lived path before patching `~/.zshrc`. The
`CODENAV_AGENT_LAUNCHER` line in `~/.zshrc` points inside `$STABLE_DIR` — never
at this checkout — so moving or deleting this repo does **not** break the
installed `claude` / `codex` shim functions. `CODENAV_AGENT_PYTHON` points at a
durable system-managed interpreter (Homebrew/python.org, first choice
`/opt/homebrew/bin/python3.12`), **not** a generated venv: uv-managed
standalone pythons get garbage-collected and would leave `CODENAV_AGENT_PYTHON`
dangling (the v0.1.x uv-3.13 breakage). The launcher is stdlib-only, so any
3.12+ works.

| | Path | Purpose |
|---|---|---|
| Dev source | `local_dev/codenav_mcp_management/` (this dir) | Edit, test, iterate. |
| Runtime mirror | `~/Desktop/dotsync_config/agent_launcher/local_dev/codenav_mcp_management/` | What `~/.zshrc` actually executes. |
| Runtime interpreter | `/opt/homebrew/bin/python3.12` (auto-detected) | The stdlib-only Python that runs the launcher (`CODENAV_AGENT_PYTHON`). |

The mirror copies the source tree exactly (same `local_dev/codenav_mcp_management/`
layout) because `codenav_agent_launcher.py` resolves its package root via
`Path(__file__).resolve().parents[2]` and imports `local_dev.codenav_mcp_management.*`.
Preserving the depth keeps imports working without code changes.

Override the runtime location with `STABLE_DIR=...` if you want a different
stable home.

## External CLI prerequisites (codenav / codegraph)

The launcher shells out to two external CLIs. Neither is assumed to be on
PATH — `external_cli.py` resolves each one as **PATH → `~/.local/bin` (uv
tool bin)**, and the managed zshrc block prepends `$HOME/.local/bin` to PATH
so agent sessions see the same CLIs.

**Self-install prompts.** CLI가 해석되지 않으면 interactive preflight가 설치
여부를 직접 묻는다 (`uv tool install …`, default Yes) — codenav CLI는
Initialize 프롬프트 직전에 항상, codegraph CLI는 codegraph 행 중 하나라도
missing일 때 codegraph 질문들 직전에. 거절하면 아래의 degrade 동작이 그대로
적용되고(codegraph 질문들은 통째로 skip), `uv` 자체가 없으면 묻지 않고 경고
행만 남긴다. 설치가 도는 동안 uv의 패키지 벽 출력은 캡처해 숨기고 spinner
행 하나에 마지막 진행 줄(패키지 1개)만 갱신해 보여준다 — 캡처한 전체 출력은
설치가 실패했을 때만 들여쓰기로 풀어 남긴다. 디자인 문서:
`docs/cli-self-install-prompt-spec.md`.

| CLI | Install | Resolution rules |
|---|---|---|
| `codegraph` | `uv tool install codegraphy` | Direct binary only. **No uvx fallback**: codegraph writes its own absolute path into project hooks (`.codex/hooks.json` 등), so an ephemeral uvx cache path would rot there after `uv cache clean`. |
| `codenav` | `uv tool install --from "git+https://github.com/oraios/codenav" codenav-agent` | One-shot commands (`codenav project create`) fall back to `uvx --from git+…oraios/codenav` when no direct binary exists. The **long-running scoped server requires a direct binary** — uvx keeps the real server as a child process, so the registry would record the wrapper pid and same-scope orphan cleanup would kill its own server. |

When the codenav CLI is unresolvable the launcher degrades gracefully: the
Initialize prompt still works (uvx), and the scoped-server phase prints
`! codenav unavailable …` and launches the bare agent instead of crashing.

Codegraph preflight paths follow codegraphy 0.8.x behavior: the codex
user-level skill lives at `~/.codex/skills/codegraph` (claude:
`~/.claude/skills/codegraph`).

## Notification guard

launcher는 매 관리 launch 시작 시 알림 설정 불변식을 점검하고 드리프트를
자동 수리한다 (`notification_guard.py`, 설계: `docs/notification-guard-spec.md`).
알림 정책: **입력 필요·메인 작업 완료 시에만, 포커스 무관 항상** — 서브에이전트
완료 알림 금지, 벨(terminal bell) 계열 설정은 사용자 관리라 가드가 관여하지 않는다.
대상: codex `notify = []`·permission_request 훅 비활성(auto_review 및 legacy
guardian_subagent 자동 검토 구성)·**subagent_start/subagent_stop 훅 비활성(무조건 — 서브에이전트 완료 알림
금지의 실질 보장 장치, hooks.json이 없는 홈은 공허 충족으로 조용히 통과)**,
claude 알림 채널, orca 알림 토글(`enabled`·`agentTaskComplete` ON,
`suppressWhenFocused` OFF — 경고만). codex hooks 점검은 orca 관리 홈뿐 아니라
**user 홈(`~/.codex`)에도 적용**된다 — orca 07-23 업데이트 후 codex 패널이
user 홈으로 실행되고 `~/.codex/hooks.json`이 설치되기 때문.
정상이면 출력이 없고, 수리/경고 시에만 `notif guard` 행이 표시된다.
비대화식 호출(`codex exec` 등)과 orca **worktree 패널**(`bash -lc … exec codex`
형태로 zsh shim을 우회)은 launcher를 거치지 않으므로 가드 실행 시점 밖이다 —
가드는 interactive launch 때마다 전체 config를 수렴시켜 이를 보완한다.

## Codenav MCP Management

`codenav_mcp_management/` contains the local Codenav MCP launcher, zsh shim
generator, and scoped server lifecycle code used for Codex and Claude
development sessions.

The managed zsh flow is:

```text
~/.zshrc
  -> $STABLE_DIR/local_dev/codenav_mcp_management/codenav_agent_launcher.py
  -> $STABLE_DIR/local_dev/codenav_mcp_management/codenav_mcp/
  -> real codex or claude binary
```

Interactive no-argument `codex` / `claude` launches and session-management
commands (`codex resume|fork`, `claude -c|--continue|-r|--resume`) show a single
ANSI preflight box from the Python launcher: workspace, Codenav project status,
machine-wide Codenav MCP inventory, Codegraph status (4 rows: global / graph /
integration / hook), context, grouped agent memory inventory, and one grouped
global session inventory that contains its cleanup condition and candidate
counts. After setup prompts (including an optional Initialize/Skip prompt when
`.codenav/project.yml` is absent), the launcher collects independent memory and
session choices for Claude. Codex instead first shows a keep/reset choice and
performs a confirmed product-wide conversation-state reset without a
per-session preserve list. The launcher performs the selected product-scoped
actions and starts the scoped Codenav MCP server with inline progress rows below
the preflight box.
When the agent TUI exits, a summary box reports session duration, cleanup
result, MCP lifecycle, and any accumulated warnings.
Non-interactive commands (`codex exec`, `claude -p`, help/version) and Claude
calls that explicitly supply their own `--settings` bypass the launcher.

Pressing Ctrl+C at any pre-launch prompt cancels the whole launcher. The active
prompt is removed, the terminal state is restored, and the launcher prints one
row before returning exit code `130` without a Python traceback:

```text
  ! cancelled
```

### Startup memory and session choices

#### Codex

Interactive Codex launches have a two-stage combined reset flow and no
independent memory question. The first choice is default-safe:

```text
? Reset Codex sessions and memories before launch?
  ▶ Keep all sessions and memories (default)
    Delete all sessions, memories, and conversation traces
```

Keeping sessions and memories is an exact no-op and does not run the former
five-day Codex cleanup. Choosing the destructive option does not open a session
picker. It asks for one final confirmation:

```text
Permanently delete ALL Codex sessions, memories, history, logs, snapshots,
and currently running sessions? The Codex app will be restarted if it is open.
[y/N]
```

A confirmed reset deliberately has no preserve list. The launcher first stops
detected Codex CLI and app-server runtimes. If Codex Desktop is open, the
launcher temporarily closes it so cached state cannot recreate deleted traces,
then reopens it after verification.
Runtime discovery and identity-pinned termination repeat before and after
mutation. If any Codex runtime keeps respawning, the reset fails instead of
reporting a clean state.

The reset covers the default `~/.codex`, the active absolute `$CODEX_HOME`,
and Orca's managed runtime home at
`~/Library/Application Support/orca/codex-runtime-home/home`. It also honors
safe `sqlite_home`, `CODEX_SQLITE_HOME`, and `log_dir` locations from the user
config, every user profile, `/etc/codex/config.toml`, trusted project config
layers, current `-c` / `--config` overrides, and detected running Codex
invocations. `-C` / `--cd` and each running process working directory are used
when resolving relative paths. The preflight inventory still counts logical
sessions from rollout JSONL and `state_<n>.sqlite` so the result can report how
many existed, but deletion does not depend on selecting every ID.

After confirmation the launcher:

1. removes `sessions/` and `archived_sessions/` in every known Codex home;
2. removes complete SQLite conversation stores and their
   WAL/SHM/rollback-journal companions: `state_<n>.sqlite`,
   `goals_<n>.sqlite`, `memories_<n>.sqlite`, and `logs_<n>.sqlite`;
3. removes generated memory and history:
   `memories/`, `memories_extensions/`, and `history.jsonl`;
4. removes recognized logs, snapshots, visualizations, ambient suggestions,
   and chat-process state, plus the documented Codex Desktop logs under
   `~/Library/Logs/com.openai.codex/`; external configured log directories
   retain unrelated files;
5. surgically removes prompt history, drafts, queued follow-ups, unread thread
   IDs, permissions, and per-thread UI state from Desktop global-state files
   while preserving model, project, window, onboarding, and other app settings;
6. clears Desktop runtime tables from `sqlite/codex-dev.db`, preserves
   automation definitions and app-server feature enablement, then applies
   SQLite secure deletion, WAL checkpointing, and `VACUUM`; and
7. rescans every target and fails the reset if any old session row, rollout,
   memory, log, snapshot, or desktop thread row remains.

The launcher preserves `config.toml`, `auth.json`, plugins, skills, automation
definitions, feature enablement, and unrelated user files. A symlink in a
Codex-home or configured-root path fails closed; a final recognized reset
target that is itself a symlink is unlinked without following it. A recognized
file target with the wrong type is preserved and makes the reset fail. A failed
reset aborts the new Codex launch, so it cannot masquerade as a clean start.
This hard reset intentionally does not loop over the official per-session
[`codex delete --force <UUID>`](https://learn.chatgpt.com/docs/developer-commands?surface=cli#cli-codex-delete)
command: that command deletes one saved session, whereas this option is the
explicit product-wide reset requested by the user.

#### Claude

Claude keeps the existing two independent questions:

```text
? Delete Claude auto-memory before launch?
  ▶ Keep all memory (default)
    Delete all Claude auto-memory

? Delete Claude sessions before launch?
  ▶ No full deletion — automatic cleanup after 5 days (default)
    Delete all inactive sessions — running sessions are preserved
```

The Claude memory choice covers every direct
`$CLAUDE_CONFIG_DIR/projects/<project>/memory/` directory (or the equivalent
paths below `~/.claude/projects` when unset), plus the exact valid custom
directory configured by `autoMemoryDirectory`. Claude explicit session cleanup
continues to preserve active/open bundles.

Ctrl+C at any pre-launch prompt leaves state unchanged, does not launch a
child, prints the existing `! cancelled` row, and returns exit code `130`
without a traceback. Non-interactive bypass commands show no destructive
prompt and never opt into the combined Codex reset or full Claude deletion.

`codenav project create` (run on Initialize) is **captured, not streamed**: its
verbose language detection, the interactive language prompts auto-answered via
`yes ""`, the stale last-project "skipping" notice, and the Pydantic-on-3.14
`UserWarning` (silenced via `PYTHONWARNINGS=ignore`) would otherwise flood the
box UI. On success the launcher prints a single `codenav  project created` row;
on failure it dumps the captured output indented for diagnosis.

Codegraph hooks are git `post-commit`/`post-checkout` hooks, so the hook step
requires a git repo. When the project isn't one yet, the launcher swaps the
"Install codegraph hooks?" prompt for a one-line `git init` consent (default
Yes); accepting it runs `git init` and then installs the hooks, while declining
skips the hook step with a "needs a git repo — run `git init` first" note.

An early preflight step checks the **Node.js runtime** — it runs *before* the
codegraph section so the codegraph CLI being unavailable (which early-returns that
section) can't skip it; node and codegraph are independent concerns.
context7/playwright MCP servers run via `npx` and the claude-hud statusLine runs
via `node`; all fail at startup with `os error 2` when node is absent. The
launcher scans the active
client's configured commands — the claude statusLine, each enabled plugin's
`.mcp.json`, and `.claude.json` mcpServers for claude; `~/.codex/config.toml`'s
`[mcp_servers.*]` for codex — and classifies the need into two kinds
(`node_preflight.NodeNeed`):

- **generic** — an `npx`/`node` command that *any* node on PATH satisfies
  (npx-based MCP servers).
- **homebrew** — a command that hardcodes `/opt/homebrew/bin/node` (the
  claude-hud statusLine), which only a node at that *exact* path satisfies. A
  PATH node elsewhere (e.g. nvm) does not make the HUD work.

The two are resolved independently (`node_command` vs `homebrew_node_command`),
so a machine with nvm node but no homebrew node is still offered an install for
the HUD. Only when an *unmet* need exists does the step act, and — mirroring the
codenav/codegraph CLI prompts — it checks Homebrew is available *before* asking:
no brew, no prompt, just a "brew not found — install node manually" note.
Otherwise it offers a one-line `brew install node` consent (default Yes); brew
node lands at `/opt/homebrew/bin/node`, exactly where the statusLine looks.
Clients with no node-based plugin/MCP are never prompted. Detection lives in
`node_preflight.py`; node resolution/install argv in `external_cli.py`.

> **Known limitation (Apple Silicon assumption).** The homebrew need is checked
> at the literal `/opt/homebrew/bin/node` because that is what the claude-hud
> statusLine hardcodes. On Intel macs (`brew --prefix` = `/usr/local`) a
> `brew install node` lands elsewhere, so the homebrew need stays unmet and the
> HUD can't be fixed from here regardless — the same hardcode is claude-hud's,
> not ours. npx-based MCP (the generic need) still works on Intel via PATH.

The session row is computed in Python from one immutable inventory snapshot and
reused for cleanup; the zsh shim does not predict counts:

The machine-wide Codenav MCP row uses full user-facing names rather than process
table abbreviations:

```text
✓ codenav mcp  server processes[3] → managed servers[3] · orphaned servers[0] · leases[4] · stale leases[0]
```

| Context | Session scope | No explicit selection | Explicit deletion |
|---|---|---|---|
| `codex` | Logical sessions from rollout JSONL and read-only `state_<n>.sqlite` thread rows, including archived and state-only entries, across `~/.codex`, the active `$CODEX_HOME`, and Orca's managed Codex home. Linked descendants and copies count once for pre-reset reporting. | Exact no-op; no automatic five-day deletion. | One confirmed hard reset stops detected CLI/app-server runtimes, temporarily restarts an open Desktop app, and removes every known session, state, memory, history, log, snapshot, and desktop thread record. There is no per-session preserve list. Config, auth, plugins, skills, app preferences, and automation definitions remain. |
| `claude` | Top-level session JSONL files for every project under `$CLAUDE_CONFIG_DIR/projects` (or `~/.claude/projects` when unset). Subagent files are counted with their parent. | The child process receives the official execution-only setting `--settings '{"cleanupPeriodDays":5}'`; Claude Code performs its native startup sweep. | A fresh scan builds bounded bundles only for exact valid session UUIDs across the supported transcript, subagent/tool-result, file-history, session-env, tasks, and debug roots. It preserves bundles proven active by validated running-session markers or open files, revalidates the complete manifest, never follows symlinks, and never uses project purge. |

For Claude, the cutoff is strictly older than `5 * 24h`; a session exactly on
the cutoff is kept. The five-day rule applies only to Claude sessions and never
deletes auto-memory. Explicit Claude deletion removes only complete, unchanged
inactive UUID bundles; it leaves memory, settings, credentials, unrelated
project files, and Claude's session-marker files untouched. Session counts are
grouped by data type under one top-level row. Normal preflight rows read:

```text
· sessions    codex
              ├─ groups   58 total · 0 to delete · 58 to keep
              ├─ records  855 total · 0 to delete · 855 to keep
              └─ cleanup  full reset on confirmation · no automatic deletion
```

```text
· sessions    claude
              ├─ records  108 total · 75 to delete · 33 to keep
              └─ cleanup  inactive longer than 5 days · native Claude cleanup
```

Claude memory prompt/action rows are purple and all session/reset prompt/action
rows are yellow. The inventory tree keeps its existing detail palette: total
segments are pink, the cleanup condition is purple, delete segments are yellow,
keep segments and child labels are mint, and tree glyphs are gray. The final
summary reports `N sessions deleted · M conversation-state targets reset`
after a Codex reset, `native retention 5d . N eligible` for default Claude
retention, or `N sessions deleted · M running preserved` after explicit Claude
session deletion.
If explicit cleanup fails after mutation starts, its immediate yellow row keeps
fully deleted logical sessions separate from completed member/root operations
inside the incomplete session. It names up to three affected members or paths,
adds `+N more` for any remainder, prints the exact failure, and continues to
launch without claiming rollback. A strict inventory failure likewise shows up
to three concrete path/reason warnings plus a remainder count before launch.

## Workflow

```bash
cd local_dev
# Edit code under codenav_mcp_management/ ...
make install-shim
dotsync from   # ~/.zshrc 변경을 dotsync sync 폴더본에도 반영 (안 하면 다음 `dotsync to`가 옛 managed block을 되살린다)
exec zsh   # reload claude/codex shell functions
```

`install-shim` is the only command. It rsyncs the dev tree to `$STABLE_DIR` and
rewrites the managed block in `~/.zshrc` in one step, pointing
`CODENAV_AGENT_PYTHON` at a durable system-managed interpreter chosen by
`codenav_zsh_shim.py`'s `default_python_executable()` (Homebrew/python.org,
first choice `/opt/homebrew/bin/python3.12`). No venv is created — uv-managed
standalone pythons get pruned and would leave the path dangling. The launcher
is stdlib-only, so any Python 3.12+ works. Override the recorded interpreter
with `PYTHON_EXECUTABLE=/path/to/python3.12` if you need a specific one.

If you ever need to remove the managed block (e.g. retiring this tool), the
prior `~/.zshrc` is auto-backed up to `~/.zshrc.dotsync-codenav.bak` on every
install — restore that, or run the shim renderer with `--uninstall-zshrc`
directly:

```bash
python3 "$STABLE_DIR/local_dev/codenav_mcp_management/codenav_zsh_shim.py" \
  --uninstall-zshrc --rc-path ~/.zshrc
```

## Tests

Run the local dev tests with:

```bash
../.venv/bin/python3 -m pytest local_dev/tests -q
```

Run the public dotsync tests with:

```bash
../.venv/bin/python3 -m pytest tests -q
```

(Both invocations are run from the repo root; the relative paths above assume
you're inside `local_dev/`.)
