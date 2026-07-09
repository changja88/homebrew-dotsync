# dotsync

A CLI that consolidates your macOS app configs into **one folder of your choice**, with two-way sync · macOS 앱 설정을 **사용자가 지정한 한 폴더**에서 관리하는 양방향 sync CLI

> **macOS only · Python 3.12+**

---

## English

### Purpose

dotsync consolidates your macOS app configs (Claude Code, Codex CLI, Ghostty, BetterTouchTool, zsh) into **one folder of your choice** and keeps it in two-way sync with the apps. That folder can be anywhere — a fresh directory like `~/my-configs`, or a folder you already track in git or sync via iCloud Drive. Tool (dotsync) and data (the folder) are separated, so setting up a new Mac is just a matter of bringing the folder along.

### Install

```bash
brew install changja88/dotsync/dotsync
dotsync welcome     # prints the welcome banner with quickstart hints
dotsync             # bare command also prints the welcome banner
dotsync --version   # print installed version
```

If Python 3.12 or 3.13 already exists at a canonical path
(`/opt/homebrew/bin/python3.{12,13}`, `/usr/local/bin/python3.{12,13}`,
or `/Library/Frameworks/Python.framework/Versions/3.{12,13}/...`),
dotsync reuses it — no duplicate install. Otherwise Homebrew pulls in
`python@3.12` as a dependency.

> Note: Pythons installed via pyenv / uv are at non-canonical paths and
> won't be auto-detected — Homebrew will still install its own
> `python@3.12`. Functionality is unaffected, but the duplicate install
> is not avoided.

> Always start with **`dotsync init`** — it picks the sync folder. After that, `backup` / `apply` work from anywhere.

### Usage

#### 1. One-time setup — pick a sync folder and the apps to track

`dotsync init` is a two-step wizard.

**Step 1 — Sync folder.** Type the folder path. Bare Enter accepts the default `~/Desktop/dotsync_config`.

**Step 2 — Pick apps to track.** An arrow-key picker opens immediately. Apps installed on this machine come pre-checked (`installed` hint); the rest start unchecked (`not installed`). Toggle with the keys, Enter to confirm.

```bash
dotsync init
# ▶ Step 1 — Sync folder
# ? sync folder (absolute path) [/Users/you/Desktop/dotsync_config] › ⏎
# ✔ folder ready → /Users/you/Desktop/dotsync_config
#
# ▶ Step 2 — Pick apps to track
#   Pick apps to track   ↑/↓ move · space toggle · enter submit
#
#   ▸ [x] claude              installed
#     [x] codex               installed
#     [x] ghostty             installed
#     [x] bettertouchtool     installed · 2 presets
#     [x] zsh                 installed
#
# ✔ tracked: claude · codex · ghostty · bettertouchtool · zsh
# ✔ BetterTouchTool presets = Master_bt, Mini_bt   (auto-detected)
# ✔ config saved → /Users/you/Desktop/dotsync_config/dotsync.toml
```

Row colors flag misconfigured states at a glance:

- `[x] + installed` → default (healthy)
- `[x] + not installed` → red dim ("cleanup candidate")
- `[ ] + installed` → yellow dim ("add candidate")
- `[ ] + not installed` → dim

**BetterTouchTool presets are auto-discovered and all tracked.** dotsync reads BTT's internal SQLite store and writes every registered preset name into `bettertouchtool_presets` (e.g. `["Master_bt", "Mini_bt"]`). No per-preset prompt. `--yes` mode skips discovery in favor of a deterministic default (`["Master_bt"]`) — useful for CI.

Non-interactive (scripts / new-machine bootstrap):

```bash
# Both --dir and --apps can be omitted:
#   --dir defaults to ~/Desktop/dotsync_config
#   --apps defaults to all auto-detected apps
dotsync init --yes

# Or specify explicitly (BTT presets are comma-separated)
dotsync init --dir ~/my-configs --apps claude,zsh --btt-presets Master_bt,Mini_bt --yes

# Fully silent — no welcome banner, no post-init hints (for first-boot scripts)
dotsync init --yes --quiet --no-hints

# Skip the shell-rc auto-write (e.g. you manage rc files via your dotfiles repo)
dotsync init --yes --no-shell-init
```

**dotsync creates no files or directories anywhere on your machine outside the sync folder you chose.** All settings live in `<sync folder>/dotsync.toml`, and backups accumulate in `<sync folder>/.backups/`. The single exception — opt-in by design — is the one-line `export DOTSYNC_DIR="…"` that `init` writes into your shell rc (see below); pass `--no-shell-init` to disable.

#### How does dotsync find the sync folder?

Either of these works:

1. The `DOTSYNC_DIR` environment variable holds an absolute path. `init` automatically appends this line to your shell rc (`~/.zshrc` for zsh, `~/.bash_profile` for bash) on your behalf — interactive mode asks first, `--yes` writes silently. Re-running `init` with a different `--dir` updates the line in place; identical lines are left untouched. Skip the auto-write with `--no-shell-init`. Resulting line:
   ```bash
   export DOTSYNC_DIR="/Users/you/my-configs"
   ```
2. Or, run `dotsync` from inside the sync folder (or any subdirectory) — it walks upward looking for `dotsync.toml` (git-style).

#### Restoring on a new machine

If the folder already contains a `dotsync.toml`, `init` adopts it as-is. Passing `--apps` or `--btt-presets` overrides this and rewrites the file with the new values.

```bash
git clone git@github.com:you/my-configs.git ~/my-configs
export DOTSYNC_DIR="$HOME/my-configs"   # once (add to your shell rc)
dotsync init --dir ~/my-configs --yes   # reuses existing dotsync.toml as-is
dotsync apply --all
```

#### 2. Local app configs → folder (take a snapshot)

`dotsync backup` previews the sync-folder changes before copying anything. Press `y`
or type `yes` to apply the plan. Use `--dry-run` to preview only, or `--yes`
for automation.

```bash
dotsync backup --all --dry-run  # preview folder changes only
dotsync backup --all            # interactive (asks y/N)
dotsync backup --all --yes      # automation (no prompt)
```

The summary separates apps that changed (`✓ changed`) from apps that were
already in sync (`· unchanged`).

```
╭──────────────────────────────────────────────────────────────────╮
│ dotsync backup                                                     │
│ 5 apps  →  /Users/you/Desktop/dotsync_config                     │
╰──────────────────────────────────────────────────────────────────╯
... (per-app sections) ...
╭──────────────────────────────────────────────────────────────────╮
│ ✓ changed    ghostty · bettertouchtool                           │
│ · unchanged  claude · codex · zsh                                │
│ 5 ok  ·  0 warn  ·  0 error  ·  2.3s                             │
╰──────────────────────────────────────────────────────────────────╯
```

Then commit the folder to git or let iCloud sync it — that's your backup.

#### 3. Folder → local apps (restore on another machine)

`dotsync apply` previews local-machine changes before overwriting your local configs.
Press `y` or type `yes` to apply the plan. Use `--dry-run` to preview only,
or `--yes` for automation. Local files are backed up before overwrite, and
the backup session path is printed at run time.

```bash
dotsync apply --all --dry-run     # preview only
dotsync apply --all                # interactive (asks y/N)
dotsync apply --all --yes          # automation (no prompt)
```

The summary box separates apps that actually changed (`✓ changed`) from apps that were already in sync (`· unchanged`).

```
╭──────────────────────────────────────────────────────────────────╮
│ ✓ changed    ghostty · bettertouchtool                           │
│ · unchanged  claude · codex · zsh                                │
│ 5 ok  ·  0 warn  ·  0 error  ·  3.1s                             │
╰──────────────────────────────────────────────────────────────────╯
```

Each `apply` snapshots the about-to-be-overwritten local files into `<sync folder>/.backups/<YYYYMMDD_HHMMSS>/<app>/` (lives inside your sync folder; add `.backups/` to `.gitignore` if you don't want it tracked). Only the 10 most recent sessions are kept — tune via `backup_keep` in `dotsync.toml`.

**Claude restoration goes beyond file copy.** dotsync replays the recorded marketplaces (`claude plugin marketplace add`) and runs `claude plugin install --scope user` for every plugin in `installed_plugins.json`, then re-applies the `enabledPlugins` map so disabled plugins stay disabled. If the `claude` CLI isn't installed, plugin replay is skipped (logged as a warning) and the file copy still succeeds. dotsync also mirrors your user-level global rules — `~/.claude/CLAUDE.md` and the `commands/`, `agents/`, `skills/`, `output-styles/` directories — so personal slash commands, subagents, and skills follow you across machines.

dotsync also excludes dynamic local Codenav MCP entries from Claude's `mcpServers` sync. Other MCP servers are still synced normally.

**Codex sync mirrors user-authored global settings.** dotsync copies `~/.codex/config.toml`, optional instruction/config files (`AGENTS.md`, `AGENTS.override.md`, `hooks.json`, `requirements.toml`, `plugins.toml`), and the user-managed `rules/` and `skills/` directories. `dotsync backup codex` converges the sync folder to the current local managed set: if one of those optional files or managed directories is absent locally, the stored copy is removed from the sync folder. It skips generated or sensitive state such as `auth.json`, history, sessions, logs, sqlite state, caches, system skills, plugin caches, memories, and vendor imports; `skills/.system` is intentionally not synced.

`plugins.toml` is a dotsync restore manifest, not a Codex-owned config file. On `dotsync apply codex`, dotsync first copies the file, then best-effort runs `codex plugin marketplace add`, validates configured marketplaces with `codex plugin marketplace list --json`, refreshes only those marketplaces with `codex plugin marketplace upgrade <name>`, and installs missing plugins with `codex plugin add <plugin@marketplace> --json`. If marketplace add fails, or the marketplace is still not listed afterward, plugins from that marketplace are skipped and reported as warnings. Example:

```toml
plugins = ["sample@debug", "superpowers@openai-curated"]

[[marketplaces]]
name = "debug"
source = "owner/repo"
ref = "main"
sparse = [".agents/plugins", "extras/plugins"]
```

Use multiple `sparse` entries when needed; dotsync passes them as repeated `--sparse PATH` flags, matching `codex plugin marketplace add --help`.

Schema:

- `plugins` is required and must be a list of `plugin@marketplace` selectors.
- `marketplaces` is optional and must be an array of tables.
- Each marketplace requires `name` and `source`.
- Each marketplace may include `ref` and `sparse`.
- Unknown keys are treated as invalid so typos do not silently disable restore.

If `plugins.toml` is invalid, `dotsync apply codex --dry-run` shows an unknown `plugins restore` entry with the validation error. A real `dotsync apply codex` still copies files but skips plugin restore and reports a warning.

dotsync intentionally excludes dynamic local Codenav MCP URLs from Codex config sync. Codenav ports are per-project runtime state, so a copied `127.0.0.1:<port>` URL is treated as machine-local state rather than user-authored config.

**BetterTouchTool must be running** for `backup` / `apply` / `status` — dotsync drives BTT via `osascript`. If BTT isn't running, `status` reports `unknown` and `backup` / `apply` raise an error. Preset names are treated as literal BTT names; empty names, path separators, quotes, and control characters are rejected before any AppleScript is generated.

#### 4. Check sync state (per-file sha256 diff)

Status lines use color + glyph; for 'dirty' rows, the direction hint shows which side is newer.

```bash
$ dotsync status
▸ status                              ~/dotsync_config

  ✓ zsh              clean
  ✓ codex            clean
  ⚠ ghostty          dirty   local-newer  — config
  ✗ claude           missing
  · bettertouchtool  unknown — BTT not running
```

Legend:

- `✓ clean` — local and stored bytes match (sha256 equal)
- `⚠ dirty` — differ; direction is `local-newer`, `folder-newer`, or `diverged` (mix of both)
- `✗ missing` — at least one side is absent
- `· unknown` — couldn't determine (e.g., BTT not running)

#### 5. Switch Claude accounts (auth-token switching)

Use several Claude logins with one shared local config — only the auth credential is swapped. Accounts are stored **only in the macOS Keychain** (no plaintext on disk), so they do **not** travel with the sync folder — each machine keeps its own. Independent of `init`/`backup`/`apply`; works without a sync folder.

```bash
# save the account you're logged in as right now, under a name
dotsync claude account add work

# ...to add another account: either log into it first then `add`, or let
# dotsync run the browser login for you and save the result:
dotsync claude account login            # opens the browser login, then saves (name optional)
dotsync claude account login personal   # ...or pass an explicit name

dotsync claude account list          # ● marks the active one, with plan
dotsync claude account current       # which account is live right now
dotsync claude account use work      # switch (asks to confirm; --yes to skip)
dotsync claude account use           # no name → interactive picker (current pre-selected)
dotsync claude account undo          # revert the last switch
dotsync claude account remove work   # forget a saved account

# per-tab identity (run different accounts in different terminal tabs at once)
dotsync claude account token set work   # paste a `claude setup-token` value (hidden prompt)
dotsync claude account env work         # print that token to stdout (for scripts/launcher)
```

**Per-tab identity (optional).** The switching above is *machine-global* — one live account at a time. To run **different accounts in different terminal tabs simultaneously**, save each account's long-lived subscription token (`CLAUDE_CODE_OAUTH_TOKEN`, from `claude setup-token`) and inject it per process:

```bash
# once per account: log into claude.ai AS THAT ACCOUNT in your browser, then
claude setup-token                      # prints an sk-ant-oat01-... token (1-year, subscription)
dotsync claude account token set work   # paste it under the matching name (input hidden)

# then, per tab:
export CLAUDE_CODE_OAUTH_TOKEN="$(dotsync claude account env work)"; claude
```

- This is a **subscription** token (`sk-ant-oat01-…`), not a metered API key — usage counts against your Pro/Max plan. To keep it that way, unset `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` in that shell (they outrank it) and avoid `claude -p` (print mode can bill as API).
- `setup-token` binds to whichever account is signed in to claude.ai in your browser; dotsync trusts the name you pass (it can't verify which account an opaque token belongs to). Tokens are stored in the Keychain only.
- The token is long-lived but if it expires mid-session that tab must be relaunched (there's no in-process refresh).

- Switching swaps the Keychain OAuth token **and** the on-disk identity in `~/.claude.json` (`oauthAccount`/`userID`) together — the design-tool auth (`designOauth`) is left untouched.
- The credential being replaced is auto-snapshotted first, so a switch is always undoable (`undo`) even if the current login was never saved.
- `add` saves your current login; `login` runs `claude auth login` for you then saves the result (its name is optional — omitted, it's derived from the account's email). `login` never logs you out (a logout can revoke a saved account's tokens), and both `add` and `login` refuse to register an account that's already saved under another name — each Claude account is stored once.
- **Start a new Claude Code session** to pick up the switched account.
- These accounts live in the Keychain, not the sync folder — `dotsync backup`/`apply` never touch them, and a new machine starts with zero saved accounts.

#### Change the folder or app list later

`dotsync apps` opens the same picker as init's Step 2. Toggling BTT on re-runs preset discovery and writes the result back to config — no separate command needed.

```bash
dotsync apps                              # picker to change the tracked apps (Enter = keep current)
dotsync config show                       # print current config
dotsync config dir ~/another-folder       # change sync folder
dotsync config apps claude,zsh            # replace the tracked-apps list (for automation)
dotsync config btt-presets MyPreset,Other # replace BTT preset list (comma-separated)
```

`dotsync config show` includes app-specific options such as BTT presets. If you set `backup_dir` manually in `dotsync.toml`, it must resolve inside the sync folder; absolute or relative paths that escape the sync folder, including symlink escapes, are rejected. Symlinks inside managed app config are also rejected instead of followed, so previews and syncs do not read or write through linked paths.

> Newly-saved `dotsync.toml` files write BTT options under an `[options.bettertouchtool]` sub-table (the legacy `bettertouchtool_presets = [...]` form is still read for backward compatibility).

Picker keys:

- `↑` / `↓` — move
- `space` — toggle the current row
- `enter` — confirm
- `q` / `esc` / `ctrl+c` — cancel (no config change)

In non-TTY environments (CI, piped stdin) it automatically falls back to
sequential per-app y/n prompts.

Supported apps: `claude`, `codex`, `ghostty`, `bettertouchtool`, `zsh`

### Adding a new app

See `docs/adding-an-app.md`. A simple file-based app is one module + one line in `apps/__init__.py`'s `APP_CLASSES`. Complex apps (external processes, custom CLI options) extend in place by overriding `App` hooks.

Help: `dotsync --help`, `dotsync <command> --help`. All output respects `NO_COLOR=1`.

---

## 한국어

### 목적

dotsync는 macOS의 앱 설정(Claude Code, Codex CLI, Ghostty, BetterTouchTool, zsh)을 **사용자가 지정한 단일 폴더**에 모아서 양방향으로 동기화한다. 그 폴더는 어디든 OK — 새 폴더(`~/my-configs`)일 수도 있고, 이미 git이나 iCloud Drive로 관리 중인 폴더일 수도 있다. 도구(dotsync)와 데이터(폴더)를 분리해서, 새 Mac 셋업도 폴더만 옮겨오면 끝난다.

### 설치

```bash
brew install changja88/dotsync/dotsync
dotsync welcome     # ASCII 환영 배너와 첫 시작 안내 출력
dotsync             # 인자 없이 실행해도 배너 출력
dotsync --version   # 설치된 버전 확인
```

Python 3.12 또는 3.13 이 canonical 경로 (`/opt/homebrew/bin/python3.{12,13}`,
`/usr/local/bin/python3.{12,13}`, `/Library/Frameworks/Python.framework/Versions/3.{12,13}/...`)
에 이미 있으면 그것을 그대로 재사용한다 — 중복 설치하지 않는다. 없을 때만 brew 가
`python@3.12` 를 함께 설치한다.

> 참고: pyenv / uv 처럼 비-canonical 경로에 깔린 Python 은 자동 감지되지 않아
> brew 가 자기 `python@3.12` 를 설치한다. 동작은 정상이지만 중복 설치는 발생.

> 첫 단계는 항상 **`dotsync init`** — sync 폴더를 정한다. 그 다음 `backup` / `apply`가 동작한다.

### 사용법

#### 1. 처음 한 번 — sync 폴더 정하고 추적할 앱 고르기

`dotsync init` 은 두 단계 wizard 다.

**Step 1 — Sync folder.** 폴더 경로를 입력한다. 그냥 Enter면 default `~/Desktop/dotsync_config` 를 사용한다.

**Step 2 — Pick apps to track.** 화살표 키 picker 가 곧바로 뜬다. 이 머신에 설치된 앱들은 미리 체크돼 있고(`installed` 표시), 미설치 앱은 비어 있다(`not installed`). 키로 토글한 뒤 Enter 로 확정.

```bash
dotsync init
# ▶ Step 1 — Sync folder
# ? sync folder (absolute path) [/Users/you/Desktop/dotsync_config] › ⏎
# ✔ folder ready → /Users/you/Desktop/dotsync_config
#
# ▶ Step 2 — Pick apps to track
#   Pick apps to track   ↑/↓ move · space toggle · enter submit
#
#   ▸ [x] claude              installed
#     [x] codex               installed
#     [x] ghostty             installed
#     [x] bettertouchtool     installed · 2 presets
#     [x] zsh                 installed
#
# ✔ tracked: claude · codex · ghostty · bettertouchtool · zsh
# ✔ BetterTouchTool presets = Master_bt, Mini_bt   (auto-detected)
# ✔ config saved → /Users/you/Desktop/dotsync_config/dotsync.toml
```

picker 의 색상은 행 상태를 한눈에 보여준다.

- `[x] + installed` → 정상 (기본 색)
- `[x] + not installed` → 빨강 dim ("정리 후보")
- `[ ] + installed` → 노랑 dim ("추가 후보")
- `[ ] + not installed` → 그냥 dim

**BetterTouchTool 의 preset 은 자동으로 모두 추적된다.** dotsync 가 BTT 내부 SQLite 를 읽어 등록된 preset 이름을 모두 가져와 `bettertouchtool_presets` 에 넣는다 (예: `["Master_bt", "Mini_bt"]`). 사용자가 따로 고를 일은 없다. `--yes` 모드는 deterministic 한 결정을 위해 자동 감지를 건너뛰고 default(`["Master_bt"]`)를 쓴다.

비대화형(스크립트/새 머신 셋업용):

```bash
# --dir 생략 시 default ~/Desktop/dotsync_config 사용
# --apps 생략 시 자동 감지된 전체를 추적
dotsync init --yes

# 명시적으로 지정도 가능 (BTT presets 는 콤마 구분)
dotsync init --dir ~/my-configs --apps claude,zsh --btt-presets Master_bt,Mini_bt --yes

# 완전 무음 — welcome 배너와 post-init 힌트 모두 끔 (셋업 스크립트용)
dotsync init --yes --quiet --no-hints

# 셸 rc 자동 쓰기를 끄고 싶을 때 (rc 파일을 dotfiles 리포로 직접 관리하는 경우 등)
dotsync init --yes --no-shell-init
```

**dotsync는 사용자가 지정한 sync 폴더 외에는 컴퓨터 어디에도 파일/디렉토리를 만들지 않는다.** 모든 설정은 `<sync 폴더>/dotsync.toml`에만 저장되고, 백업도 `<sync 폴더>/.backups/`에 쌓인다. 단 하나의 예외는 — 설계상 opt-in으로 — `init`이 셸 rc에 추가하는 `export DOTSYNC_DIR="…"` 한 줄이다 (아래 참고). `--no-shell-init`으로 끌 수 있다.

#### dotsync는 sync 폴더를 어떻게 찾나?

두 가지 중 하나면 된다.

1. 환경변수 `DOTSYNC_DIR`이 절대경로로 설정돼 있으면 그것을 사용한다. `init`이 사용자 셸 rc(zsh 면 `~/.zshrc`, bash 면 `~/.bash_profile`)에 이 한 줄을 자동으로 추가해 준다 — 대화형 모드에서는 한 번 물어보고, `--yes`면 묻지 않고 바로 쓴다. 다른 `--dir`로 다시 `init` 하면 기존 라인이 새 경로로 갱신되고, 동일하면 그대로 둔다. 자동 쓰기를 끄려면 `--no-shell-init`. 결과 라인:
   ```bash
   export DOTSYNC_DIR="/Users/you/my-configs"
   ```
2. 또는 sync 폴더 안(또는 그 하위 어디)에서 dotsync 명령을 실행하면 자동으로 `dotsync.toml`을 위로 거슬러 올라가며 찾는다 (git 방식).

#### 새 머신에서 복원할 때

폴더에 이미 `dotsync.toml`이 있으면 dotsync는 그걸 그대로 채택한다. 단, `--apps` 나 `--btt-presets` 를 함께 주면 채택을 건너뛰고 새 값으로 파일을 덮어쓴다.

```bash
git clone git@github.com:you/my-configs.git ~/my-configs
export DOTSYNC_DIR="$HOME/my-configs"   # 한 번만 (.zshrc 등에 추가)
dotsync init --dir ~/my-configs --yes   # 폴더 안 dotsync.toml 그대로 사용
dotsync apply --all
```

#### 2. 로컬 앱 설정 → 폴더 (스냅샷 뜨기)

`dotsync backup`은 sync folder에 생길 변경 사항을 먼저 보여준 뒤 복사한다.
적용하려면 `y` 또는 `yes`를 입력한다. 미리보기만 하려면 `--dry-run`,
자동화에서는 `--yes`를 사용한다.

```bash
dotsync backup --all --dry-run  # sync folder 변경사항만 preview
dotsync backup --all            # interactive (y/N 확인)
dotsync backup --all --yes      # automation (prompt 없음)
```

summary box는 실제로 변경된 앱(`✓ changed`)과 이미 같은 상태였던 앱
(`· unchanged`)을 분리해서 보여준다.

```
╭──────────────────────────────────────────────────────────────────╮
│ dotsync backup                                                     │
│ 5 apps  →  /Users/you/Desktop/dotsync_config                     │
╰──────────────────────────────────────────────────────────────────╯
... (per-app sections) ...
╭──────────────────────────────────────────────────────────────────╮
│ ✓ changed    ghostty · bettertouchtool                           │
│ · unchanged  claude · codex · zsh                                │
│ 5 ok  ·  0 warn  ·  0 error  ·  2.3s                             │
╰──────────────────────────────────────────────────────────────────╯
```

이후 그 폴더를 git에 커밋하거나 iCloud로 동기화해두면 백업이 된다.

#### 3. 폴더 → 로컬 앱 (다른 머신에서 복원하기)

`dotsync apply`는 로컬 설정을 덮어쓰기 전에 local-machine 변경 사항을 먼저
보여준다. 적용하려면 `y` 또는 `yes`를 입력한다. 미리보기만 하려면
`--dry-run`, 자동화에서는 `--yes`를 사용한다. 로컬 파일은 덮어쓰기 전에
백업되고, 백업 세션 경로는 실행 중에 출력된다.

```bash
dotsync apply --all --dry-run     # preview only
dotsync apply --all                # interactive (y/N 확인)
dotsync apply --all --yes          # automation (no prompt)
```

`apply` 의 summary box 는 실제로 변경된 앱(`✓ changed`)과 이미 같은 상태였던 앱(`· unchanged`)을 분리해서 보여준다.

```
╭──────────────────────────────────────────────────────────────────╮
│ ✓ changed    ghostty · bettertouchtool                           │
│ · unchanged  claude · codex · zsh                                │
│ 5 ok  ·  0 warn  ·  0 error  ·  3.1s                             │
╰──────────────────────────────────────────────────────────────────╯
```

`apply` 직전 로컬 파일은 `<sync 폴더>/.backups/<YYYYMMDD_HHMMSS>/<app>/`에 자동 백업된다 (사용자 폴더 안에만 쌓이므로 git에 올리고 싶지 않으면 `.gitignore`에 `.backups/` 추가). 백업은 최근 10세션만 유지되며, `dotsync.toml` 의 `backup_keep` 으로 조절한다.

**Claude 복원은 파일 복사 이상이다.** dotsync 가 기록된 marketplace 들을 다시 등록하고 (`claude plugin marketplace add`), `installed_plugins.json` 에 적힌 모든 plugin 을 `claude plugin install --scope user` 로 재설치한 뒤, `enabledPlugins` 맵에 따라 비활성 상태였던 plugin 은 다시 disable 한다. `claude` CLI 가 설치돼 있지 않으면 plugin 복원만 skip되고 (warning 으로 노출) 파일 복사는 정상 진행된다. 사용자 레벨 글로벌 룰 — `~/.claude/CLAUDE.md` 와 `commands/`, `agents/`, `skills/`, `output-styles/` 디렉토리 — 도 mirror 되므로, 개인 슬래시 커맨드·서브에이전트·스킬이 머신 간에 따라온다.

dotsync 는 Claude 의 `mcpServers` sync 에서도 동적 로컬 Codenav MCP 항목을 제외한다. 다른 MCP 서버 설정은 계속 정상적으로 sync 된다.

**Codex sync 는 사용자가 작성한 글로벌 설정을 mirror 한다.** dotsync 는 `~/.codex/config.toml`, 선택적 instruction/config 파일(`AGENTS.md`, `AGENTS.override.md`, `hooks.json`, `requirements.toml`, `plugins.toml`), 그리고 사용자가 관리하는 `rules/`, `skills/` 디렉토리를 복사한다. `dotsync backup codex` 는 sync 폴더를 현재 로컬의 관리 대상 상태로 수렴시킨다. 즉, 위 선택 파일이나 관리 디렉토리가 로컬에 없으면 sync 폴더의 저장본도 삭제된다. `auth.json`, history, sessions, logs, sqlite state, caches, system skills, plugin cache, memories, vendor imports 같은 생성/민감 상태는 복사하지 않고, `skills/.system` 은 의도적으로 동기화하지 않는다.

`plugins.toml` 은 Codex 가 직접 소유한 설정 파일이 아니라 dotsync 복원용 manifest 다. `dotsync apply codex` 때 dotsync 는 먼저 파일을 복사하고, 이후 best-effort 로 `codex plugin marketplace add` 를 실행한 뒤 `codex plugin marketplace list --json` 으로 marketplace 이름을 검증한다. 검증된 marketplace 만 `codex plugin marketplace upgrade <name>` 으로 갱신하고, 아직 설치되지 않은 plugin 은 `codex plugin add <plugin@marketplace> --json` 으로 설치한다. marketplace add 가 실패하거나, add 이후에도 marketplace list 에 보이지 않으면 그 marketplace 의 plugin 설치는 건너뛰고 warning 으로 보고한다. 예:

```toml
plugins = ["sample@debug", "superpowers@openai-curated"]

[[marketplaces]]
name = "debug"
source = "owner/repo"
ref = "main"
sparse = [".agents/plugins", "extras/plugins"]
```

`sparse` 값은 여러 개를 둘 수 있으며, dotsync 는 `codex plugin marketplace add --help` 의 설명대로 반복 `--sparse PATH` 플래그로 전달한다.

Schema:

- `plugins` 는 필수이며 `plugin@marketplace` selector 리스트여야 한다.
- `marketplaces` 는 선택이며 table array 여야 한다.
- 각 marketplace 는 `name`, `source` 가 필수다.
- 각 marketplace 는 선택적으로 `ref`, `sparse` 를 가질 수 있다.
- 알 수 없는 key 는 invalid 로 처리해서 오타가 복원을 조용히 비활성화하지 않게 한다.

`plugins.toml` 이 invalid 이면 `dotsync apply codex --dry-run` 은 validation error 가 포함된 unknown `plugins restore` 항목을 보여준다. 실제 `dotsync apply codex` 는 파일 복사는 계속 수행하지만 plugin restore 는 skip 하고 warning 으로 보고한다.

dotsync 는 Codex 설정을 sync 할 때 동적 로컬 Codenav MCP URL 을 의도적으로 제외한다. Codenav 포트는 프로젝트별 runtime state 이므로, 복사된 `127.0.0.1:<port>` URL 은 사용자가 작성한 설정이 아니라 머신 로컬 상태로 취급한다.

**BetterTouchTool 은 실행 중이어야 한다.** `backup` / `apply` / `status` 모두 `osascript` 으로 BTT 를 제어하기 때문. BTT 가 꺼져 있으면 `status` 는 `unknown`, `backup` / `apply` 는 에러로 멈춘다. preset 이름은 BTT 이름 그대로 취급되며, 빈 이름, 경로 구분자, 따옴표, 제어문자는 AppleScript 생성 전에 거부된다.

#### 4. 동기화 상태 확인 (파일별 sha256 비교)

상태 라인은 색·심볼로 한눈에 구분되며, 'dirty'면 어느 쪽이 더 최신인지(direction)도 함께 표시됩니다.

```bash
$ dotsync status
▸ status                              ~/dotsync_config

  ✓ zsh              clean
  ✓ codex            clean
  ⚠ ghostty          dirty   local-newer  — config
  ✗ claude           missing
  · bettertouchtool  unknown — BTT not running
```

범례:

- `✓ clean` — local 과 stored 의 sha256 일치
- `⚠ dirty` — 다름; direction 은 `local-newer`, `folder-newer`, `diverged` (양쪽 섞임) 중 하나
- `✗ missing` — 한쪽이라도 파일이 없음
- `· unknown` — 비교 불가 (예: BTT 미실행)

#### 5. Claude 계정 전환 (인증 토큰 교체)

로컬 설정 하나를 공유하면서 여러 Claude 로그인을 오간다 — 인증 자격증명만 교체된다. 계정은 **macOS Keychain에만** 저장되며(평문 디스크 저장 없음), 그래서 sync 폴더를 따라 이동하지 않는다 — 머신마다 따로 관리한다. `init`/`backup`/`apply`와 무관하고 sync 폴더 없이도 동작한다.

```bash
# 지금 로그인돼 있는 계정을 이름 붙여 저장
dotsync claude account add work

# ...다른 계정 추가: 먼저 로그인 후 `add`, 또는 dotsync가 브라우저 로그인을
# 대신 실행하고 그 결과를 저장:
dotsync claude account login            # 브라우저 로그인 실행 후 저장 (이름 생략 시 이메일에서 자동)
dotsync claude account login personal   # ...또는 이름을 직접 지정

dotsync claude account list          # ● 가 활성 계정, 옆에 요금제
dotsync claude account current       # 지금 live 계정
dotsync claude account use work      # 전환 (확인 프롬프트; --yes 로 생략)
dotsync claude account use           # 이름 생략 → 대화형 picker (현재 계정 기본 선택)
dotsync claude account undo          # 직전 전환 되돌리기
dotsync claude account remove work   # 저장된 계정 삭제

# 탭별 정체성 (여러 터미널 탭에서 서로 다른 계정 동시 사용)
dotsync claude account token set work   # `claude setup-token` 값을 붙여넣기(가려진 입력)
dotsync claude account env work         # 그 토큰을 stdout에 출력(스크립트/launcher용)
```

**탭별 정체성 (선택).** 위 전환은 *머신 전역* — 한 번에 한 계정만 live다. **여러 터미널 탭에서 서로 다른 계정을 동시에** 쓰려면, 계정마다 장수명 구독 토큰(`CLAUDE_CODE_OAUTH_TOKEN`, `claude setup-token` 산출)을 저장해 프로세스별로 주입한다:

```bash
# 계정마다 한 번: 브라우저에서 claude.ai를 그 계정으로 로그인한 뒤
claude setup-token                      # sk-ant-oat01-... 토큰 출력(1년, 구독)
dotsync claude account token set work   # 해당 이름으로 붙여넣기(입력 가려짐)

# 이후 탭마다:
export CLAUDE_CODE_OAUTH_TOKEN="$(dotsync claude account env work)"; claude
```

- 이건 **구독** 토큰(`sk-ant-oat01-…`)이지 종량제 API 키가 아니다 — 사용량이 Pro/Max 플랜에서 차감된다. 그러려면 그 셸에서 `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN`을 해제하고(이들이 우선순위상 이김) `claude -p`(print 모드는 API로 과금될 수 있음)를 피한다.
- `setup-token`은 브라우저에 로그인된 claude.ai 계정에 묶인다. dotsync는 전달한 이름을 신뢰한다(불투명 토큰이 어느 계정 것인지 검증 불가). 토큰은 Keychain에만 저장된다.
- 토큰은 장수명이지만 세션 중 만료되면 그 탭은 재실행해야 한다(in-process 갱신 없음).

- 전환은 Keychain OAuth 토큰**과** `~/.claude.json` 의 온디스크 정체성(`oauthAccount`/`userID`)을 함께 교체한다 — 디자인 툴 인증(`designOauth`)은 건드리지 않는다.
- 교체되는 자격증명은 먼저 자동 스냅샷되므로, 현재 로그인을 저장하지 않았어도 전환은 항상 되돌릴 수 있다(`undo`).
- `add`는 현재 로그인을 저장하고, `login`은 `claude auth login`을 대신 실행한 뒤 그 결과를 저장한다(이름은 생략 가능 — 생략하면 계정 이메일에서 자동 유도). `login`은 로그아웃을 하지 않으며(로그아웃은 저장된 계정의 토큰을 revoke할 수 있음), `add`와 `login` 모두 이미 저장된 계정을 다른 이름으로 중복 등록하지 않는다(각 Claude 계정은 한 번만 저장).
- 전환을 반영하려면 **Claude Code 세션을 새로 시작**한다.
- 이 계정들은 sync 폴더가 아니라 Keychain 에 있다 — `dotsync backup`/`apply` 는 이들을 건드리지 않고, 새 머신은 저장된 계정 0개로 시작한다.

#### 폴더/앱 목록을 나중에 바꾸고 싶으면

`dotsync apps` 가 init Step 2 와 똑같은 picker 를 띄운다. BTT 를 새로 토글하면 등록된 preset 들이 자동 재검색돼 config 에 반영된다.

```bash
dotsync apps                              # picker 로 추적 앱 변경 (Enter = 그대로)
dotsync config show                       # 현재 설정 보기
dotsync config dir ~/another-folder       # sync 폴더 변경
dotsync config apps claude,zsh            # 추적 앱 일괄 교체 (자동화용)
dotsync config btt-presets MyPreset,Other # BTT preset 목록 일괄 교체 (콤마 구분)
```

`dotsync config show` 는 BTT preset 같은 앱별 옵션도 함께 보여준다. `dotsync.toml` 에서 `backup_dir` 를 직접 지정한다면 반드시 sync 폴더 내부로 resolve 되어야 한다. 절대/상대 경로가 sync 폴더 밖으로 나가거나 symlink 를 통해 밖으로 빠지면 거부된다. 관리 대상 앱 설정 내부의 symlink 도 따라가지 않고 거부하므로 preview 와 sync 가 linked path 를 읽거나 쓰지 않는다.

> 새로 저장되는 `dotsync.toml`은 BTT 옵션을 `[options.bettertouchtool]` 서브 테이블로 적는다 (기존 `bettertouchtool_presets = [...]` 형식도 호환을 위해 계속 읽힌다).

picker 키 안내:

- `↑` / `↓` — 항목 이동
- `space` — 현재 항목 체크 토글
- `enter` — 확정
- `q` / `esc` / `ctrl+c` — 취소 (설정 변경 없음)

CI나 파이프 같은 비-TTY 환경에서는 자동으로 앱별 y/n 프롬프트로 fallback 한다.

지원 앱: `claude`, `codex`, `ghostty`, `bettertouchtool`, `zsh`

### 새 앱 추가

`docs/adding-an-app.md` 참고. 단순 파일 기반 앱은 모듈 1개 + `apps/__init__.py`에 한 줄로 끝난다. 복잡한 앱(외부 프로세스, 자체 CLI 옵션)은 base의 hook을 override해서 같은 자리에서 확장한다.

도움말: `dotsync --help`, `dotsync <command> --help`. 모든 출력은 `NO_COLOR=1` 을 존중한다.

---

## License

MIT
