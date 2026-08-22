# dotsync

A CLI that consolidates your macOS app configs into **one folder of your choice**, with two-way sync · macOS 앱 설정을 **사용자가 지정한 한 폴더**에서 관리하는 양방향 sync CLI

> **macOS only · Python 3.12+**

---

## English

### Purpose

dotsync consolidates your macOS app configs (Claude Code, Codex CLI, Herdr, Ghostty, BetterTouchTool, zsh) into **one folder of your choice** and keeps it in two-way sync with the apps. That folder can be anywhere — a fresh directory like `~/my-configs`, or a folder you already track in git or sync via iCloud Drive. Tool (dotsync) and data (the folder) are separated, so setting up a new Mac is just a matter of bringing the folder along.

### Install

#### Menu-bar app target (not published yet)

The final one-command app install will be:

```bash
brew install --cask changja88/dotsync/dotsync-app
```

**Release status:** the signed and notarized Cask is not public yet, so the command
above is the target install command, not a currently available package. Until a
real universal archive passes signing, notarization, Gatekeeper, and checksum
verification, install the supported Formula instead:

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

#### What the app provides

The macOS 13+ app uses the installed Formula as its backend dependency. It provides
the approved compact menu-bar popover and a full management window for accounts,
usage, Config Sync, and settings.

- Add two or more isolated Codex subscription accounts. Every account starts with
  an explicit fresh official-CLI login in a DotSync-owned `CODEX_HOME`; usage is
  read through the official `codex app-server` interface. Login and Refresh are
  explicit actions—opening or closing either window never refreshes a provider.
- Claude account and usage actions are policy-disabled. DotSync does not fall back
  to private OAuth endpoints, browser cookies, or private provider HTTP APIs.
- Account metadata, managed Codex credentials, and cached usage live under
  `~/Library/Application Support/DotSync/`. Account and usage operations never
  write `~/.claude`, `~/.claude.json`, or the default `~/.codex` profile. The app
  is not affiliated with Anthropic or OpenAI.
- Config Sync remains a separate, explicit feature. Backup previews local-to-folder
  changes. Apply shows a destructive overwrite warning, previews folder-to-local
  changes, requires confirmation, and backs up local files before writing them.
  This confirmed config-sync behavior is the intentional exception to the
  provider-profile no-write rule; account screens never invoke Apply.
- Closing the management window leaves the menu-bar app running. Quit is an
  explicit menu action. Installation does not launch the app automatically, and
  version 1 has no launch-at-login or automatic provider refresh.

If the app cannot start its backend, verify the Formula installation without
creating app state or contacting a provider:

```bash
dotsync ui --check
```

Developers may create an unsigned local artifact with `make build-app`; it is not a
public Cask or release archive.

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
#     [x] herdr               installed
#     [x] ghostty             installed
#     [x] bettertouchtool     installed · 2 presets
#     [x] zsh                 installed
#
# ✔ tracked: claude · codex · herdr · ghostty · bettertouchtool · zsh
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

**The configuration-sync CLI creates no state outside the sync folder you chose.** Its settings live in `<sync folder>/dotsync.toml`, and backups accumulate in `<sync folder>/.backups/`. The single setup exception—opt-in by design—is the one-line `export DOTSYNC_DIR="…"` that `init` writes into your shell rc (see below); pass `--no-shell-init` to disable. A confirmed `apply` is the separate run-time exception that backs up and writes selected local app configs. The account/usage app data described above lives only under Application Support.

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

The preview annotates each file-copy entry with line counts (`+added −removed`) — binary files show a size summary instead (e.g. `binary · 50B → 200B`). JSON/TOML files additionally list their changed top-level keys (e.g. `+113 −1 · model, hooks`), and directories list the changed file names.

Type `d` at the confirmation prompt to inspect the full diff before
applying (capped at 200 lines per file; `y`/`n` behave as before):

    ? Apply these changes to the sync folder? [y/N/d] › d

`dotsync status` shows the same per-file summaries under any app that
differs.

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

**Herdr sync tracks only `~/.config/herdr/config.toml`.** Session and runtime state such as `session*.json`, plugin registry state, logs, sockets, and lock files are intentionally excluded. Existing dotsync users can enable Herdr with `dotsync apps` (or include `herdr` when replacing the list with `dotsync config apps ...`); existing tracked-app selections are never changed automatically.

**BetterTouchTool must be running** for `backup` / `apply` / `status` — dotsync drives BTT via `osascript`. If BTT isn't running, `status` reports `unknown` and `backup` / `apply` raise an error. Preset names are treated as literal BTT names; empty names, path separators, quotes, and control characters are rejected before any AppleScript is generated.

#### 4. Check sync state (per-file sha256 diff)

Status lines use color + glyph; for 'dirty' rows, the direction hint shows which side is newer.

```bash
$ dotsync status
▸ status                              ~/dotsync_config

  ✓ zsh              clean
  ✓ codex            clean
  ⚠ ghostty          dirty  local-newer — config.ghostty
    ⚠ update         config.ghostty  — +2 −1
  ✗ claude           missing
  · bettertouchtool  unknown — BTT not running
```

Each dirty app gets an indented change-summary line per differing file,
the same annotation shown in `backup`/`apply` previews.

Legend:

- `✓ clean` — local and stored bytes match (sha256 equal)
- `⚠ dirty` — differ; direction is `local-newer`, `folder-newer`, or `diverged` (mix of both)
- `✗ missing` — at least one side is absent
- `· unknown` — couldn't determine (e.g., BTT not running)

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

Supported apps: `claude`, `codex`, `herdr`, `ghostty`, `bettertouchtool`, `zsh`

### Adding a new app

See `docs/adding-an-app.md`. A simple file-based app is one module + one line in `apps/__init__.py`'s `APP_CLASSES`. Complex apps (external processes, custom CLI options) extend in place by overriding `App` hooks.

Help: `dotsync --help`, `dotsync <command> --help`. All output respects `NO_COLOR=1`.

---

## 한국어

### 목적

dotsync는 macOS의 앱 설정(Claude Code, Codex CLI, Herdr, Ghostty, BetterTouchTool, zsh)을 **사용자가 지정한 단일 폴더**에 모아서 양방향으로 동기화한다. 그 폴더는 어디든 OK — 새 폴더(`~/my-configs`)일 수도 있고, 이미 git이나 iCloud Drive로 관리 중인 폴더일 수도 있다. 도구(dotsync)와 데이터(폴더)를 분리해서, 새 Mac 셋업도 폴더만 옮겨오면 끝난다.

### 설치

#### 메뉴 막대 앱 목표 (아직 미공개)

최종 원커맨드 앱 설치 명령은 다음과 같다.

```bash
brew install --cask changja88/dotsync/dotsync-app
```

**릴리스 상태:** 서명·공증된 Cask는 아직 공개되지 않았다. 따라서 위 명령은
최종 목표 설치 명령이며 현재 받을 수 있는 패키지가 아니다. 실제 universal
archive가 서명, 공증, Gatekeeper, checksum 검증을 통과하기 전까지는 현재 지원되는
Formula를 설치한다.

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

#### 앱이 제공하는 기능

macOS 13+ 앱은 설치된 Formula를 backend dependency로 사용한다. 승인된 compact
menu-bar popover와 계정, 사용량, Config Sync, 설정을 다루는 전체 관리 창을 제공한다.

- 두 개 이상의 격리된 Codex 정액제 계정을 추가할 수 있다. 각 계정은 DotSync가
  소유한 `CODEX_HOME`에서 공식 CLI로 새 로그인을 명시적으로 시작하며, 사용량은
  공식 `codex app-server` 인터페이스로 읽는다. 로그인과 Refresh는 명시적 동작이고,
  창을 열거나 닫는 것만으로 provider refresh가 실행되지 않는다.
- Claude 계정·사용량 동작은 정책상 비활성화돼 있다. private OAuth endpoint,
  browser cookie, private provider HTTP API로 우회하지 않는다.
- 계정 metadata, 관리 Codex credential, 사용량 cache는
  `~/Library/Application Support/DotSync/` 아래에만 둔다. 계정·사용량 동작은
  `~/.claude`, `~/.claude.json`, 기본 `~/.codex` profile을 쓰지 않는다. 이 앱은
  Anthropic 또는 OpenAI와 제휴한 제품이 아니다.
- Config Sync는 별도의 명시적 기능이다. Backup은 로컬→폴더 변경을 preview하고,
  Apply는 로컬 설정 덮어쓰기 경고와 폴더→로컬 변경 preview를 보여준 뒤 확인을
  요구하며 쓰기 전에 로컬 파일을 백업한다. 이 확인된 config-sync 동작만
  provider-profile no-write 규칙의 의도된 예외이고, 계정 화면은 Apply를 호출하지
  않는다.
- 관리 창을 닫아도 menu-bar 앱은 계속 실행된다. Quit은 명시적 메뉴 동작이다.
  설치 후 앱을 자동으로 실행하지 않으며, 버전 1에는 launch-at-login과 자동
  provider refresh가 없다.

앱이 backend를 시작하지 못할 때는 app state를 만들거나 provider에 접속하지 않는
Formula 설치 진단을 실행한다.

```bash
dotsync ui --check
```

개발자는 `make build-app`으로 unsigned 로컬 artifact를 만들 수 있지만, 이것은 공개
Cask나 release archive가 아니다.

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
#     [x] herdr               installed
#     [x] ghostty             installed
#     [x] bettertouchtool     installed · 2 presets
#     [x] zsh                 installed
#
# ✔ tracked: claude · codex · herdr · ghostty · bettertouchtool · zsh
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

**설정 동기화 CLI는 사용자가 지정한 sync 폴더 밖에 자체 상태를 만들지 않는다.** 설정은 `<sync 폴더>/dotsync.toml`에 저장되고, 백업도 `<sync 폴더>/.backups/`에 쌓인다. 설정 단계의 유일한 예외는 설계상 opt-in인 `init`의 셸 rc 한 줄 `export DOTSYNC_DIR="…"`이다(아래 참고). `--no-shell-init`으로 끌 수 있다. 실행 시에는 확인된 `apply`만 선택한 로컬 앱 설정을 백업하고 쓰는 별도 예외다. 위 계정·사용량 앱 데이터는 Application Support 아래에만 둔다.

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

프리뷰는 파일 복사 항목마다 `+추가 −삭제` 줄 수 요약을 보여준다 — 바이너리 파일은 대신 크기 요약을 보여준다(예: `binary · 50B → 200B`). JSON/TOML은 여기에 바뀐 최상위 키 이름이 덧붙고(예: `+113 −1 · model, hooks`), 디렉토리는 바뀐 파일 이름 목록을 보여준다.

확인 프롬프트에서 `d`를 입력하면 적용 전에 전체 diff를 볼 수 있다
(파일당 최대 200줄, `y`/`n`은 그대로 진행/중단):

    ? Apply these changes to the sync folder? [y/N/d] › d

`dotsync status`도 차이가 있는 앱 아래에 같은 요약을 표시한다.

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

**Herdr sync는 `~/.config/herdr/config.toml`만 추적한다.** `session*.json`, plugin registry state, log, socket, lock 파일 같은 session/runtime 상태는 의도적으로 제외한다. 기존 dotsync 사용자는 `dotsync apps`에서 Herdr를 켜거나 `dotsync config apps ...`로 목록을 교체할 때 `herdr`를 포함하면 된다. 기존 추적 앱 선택은 자동으로 바꾸지 않는다.

**BetterTouchTool 은 실행 중이어야 한다.** `backup` / `apply` / `status` 모두 `osascript` 으로 BTT 를 제어하기 때문. BTT 가 꺼져 있으면 `status` 는 `unknown`, `backup` / `apply` 는 에러로 멈춘다. preset 이름은 BTT 이름 그대로 취급되며, 빈 이름, 경로 구분자, 따옴표, 제어문자는 AppleScript 생성 전에 거부된다.

#### 4. 동기화 상태 확인 (파일별 sha256 비교)

상태 라인은 색·심볼로 한눈에 구분되며, 'dirty'면 어느 쪽이 더 최신인지(direction)도 함께 표시됩니다.

```bash
$ dotsync status
▸ status                              ~/dotsync_config

  ✓ zsh              clean
  ✓ codex            clean
  ⚠ ghostty          dirty  local-newer — config.ghostty
    ⚠ update         config.ghostty  — +2 −1
  ✗ claude           missing
  · bettertouchtool  unknown — BTT not running
```

dirty 상태인 앱마다 파일별 변경 요약이 들여쓰기된 줄로 붙는다.
`backup`/`apply` 프리뷰와 같은 요약이다.

범례:

- `✓ clean` — local 과 stored 의 sha256 일치
- `⚠ dirty` — 다름; direction 은 `local-newer`, `folder-newer`, `diverged` (양쪽 섞임) 중 하나
- `✗ missing` — 한쪽이라도 파일이 없음
- `· unknown` — 비교 불가 (예: BTT 미실행)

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

지원 앱: `claude`, `codex`, `herdr`, `ghostty`, `bettertouchtool`, `zsh`

### 새 앱 추가

`docs/adding-an-app.md` 참고. 단순 파일 기반 앱은 모듈 1개 + `apps/__init__.py`에 한 줄로 끝난다. 복잡한 앱(외부 프로세스, 자체 CLI 옵션)은 base의 hook을 override해서 같은 자리에서 확장한다.

도움말: `dotsync --help`, `dotsync <command> --help`. 모든 출력은 `NO_COLOR=1` 을 존중한다.

---

## License

MIT
