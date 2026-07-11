"""UI primitives for the Codenav agent launcher TUI.

This module provides a single-responsibility split of the launcher's screen
concerns:

* State    -- BoxModel / Item dataclasses (this section)
* Renderer -- BoxModel -> ANSI text + in-place updates (later task)
* Progress -- spinner ticker thread (later task)
* Prompt   -- yes/no confirmation (later task)
"""
from __future__ import annotations

import os
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, TextIO

try:
    import termios
    import tty
    _RAW_TTY_AVAILABLE = True
except ImportError:  # pragma: no cover - non-Unix
    _RAW_TTY_AVAILABLE = False


PhaseKind = Literal["preflight", "codenav-init", "launch-prep", "summary"]
ItemStatus = Literal["pending", "spin", "done", "warn", "skip", "info"]


@dataclass
class Item:
    id: str
    label: str
    value: str
    status: ItemStatus = "pending"


@dataclass
class BoxModel:
    phase: PhaseKind
    title: str
    items: list[Item] = field(default_factory=list)

    def replace_item(self, new: Item) -> None:
        for index, existing in enumerate(self.items):
            if existing.id == new.id:
                self.items[index] = new
                return
        raise KeyError(f"unknown item id: {new.id}")


# Renderer implementation

SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
_BOX_WIDTH = 60

# Pre-rendered block banners for the known agent clients. Kept as raw string
# tuples so box rendering stays stdlib-only and deterministic.
_HEADER_ART: dict[str, tuple[str, ...]] = {
    "codex": (
        r"  ██████╗ ██████╗ ██████╗ ███████╗██╗  ██╗",
        r" ██╔════╝██╔═══██╗██╔══██╗██╔════╝╚██╗██╔╝",
        r" ██║     ██║   ██║██║  ██║█████╗   ╚███╔╝ ",
        r" ██║     ██║   ██║██║  ██║██╔══╝   ██╔██╗ ",
        r" ╚██████╗╚██████╔╝██████╔╝███████╗██╔╝ ██╗",
        r"  ╚═════╝ ╚═════╝ ╚═════╝ ╚══════╝╚═╝  ╚═╝",
    ),
    "claude": (
        r"  ██████╗██╗      █████╗ ██╗   ██╗██████╗ ███████╗",
        r" ██╔════╝██║     ██╔══██╗██║   ██║██╔══██╗██╔════╝",
        r" ██║     ██║     ███████║██║   ██║██║  ██║█████╗  ",
        r" ██║     ██║     ██╔══██║██║   ██║██║  ██║██╔══╝  ",
        r" ╚██████╗███████╗██║  ██║╚██████╔╝██████╔╝███████╗",
        r"  ╚═════╝╚══════╝╚═╝  ╚═╝ ╚═════╝ ╚═════╝ ╚══════╝",
    ),
}

# charmbracelet/huh dark theme (ThemeCharm). Truecolor escapes pinned to
# the exact hex values from huh/theme.go so the accents match the screenshots
# in the huh README rather than 256-colour approximations.
PINK = "38;2;247;128;226"  # #F780E2, huh fuchsia (cursor / button accent)
PURPLE = "38;2;117;113;249"  # #7571F9, huh indigo (title / focused tone)
MINT = "38;2;2;191;135"  # #02BF87, huh selected-option green (legible label)

# RGB endpoints for the cell-by-cell title gradient. Mid is the perceptual
# midpoint between huh fuchsia and indigo, used so the gradient never crosses
# through gray.
_PINK_RGB = (247, 128, 226)
_MID_RGB = (192, 105, 240)
_PURPLE_RGB = (117, 113, 249)

# Length of one full pink → mid → purple → mid → pink cycle, in cells. Picked
# slightly larger than the widest banner (~50 cells) so a single line shows
# roughly one and a quarter cycles.
_GRADIENT_PERIOD = 80


def _ansi(code: str, text: str) -> str:
    return f"\x1b[{code}m{text}\x1b[0m"


def style_spinner(frame: int) -> str:
    """Return the spinner glyph for ``frame`` styled with the purple accent."""
    glyph = SPINNER_FRAMES[frame % len(SPINNER_FRAMES)]
    return _ansi(PURPLE, glyph)


_COUNT_KEYWORDS = sorted(
    [
        "memory files reset",
        "sessions deleted",
    ],
    key=len,
    reverse=True,
)


def style_count(phrase: str) -> str:
    """Colorize digits (pink) and count keywords (purple) using the huh palette.

    Plain phrase in, ANSI-formatted phrase out. Unmatched substrings pass through.
    Used by the launcher summary cleanup row.
    """
    if not phrase:
        return phrase
    result = re.sub(r"\d+", lambda m: _ansi(PINK, m.group(0)), phrase)
    for kw in _COUNT_KEYWORDS:
        result = result.replace(kw, _ansi(PURPLE, kw))
    return result


def style_inventory_counts(phrase: str) -> str:
    if not phrase:
        return phrase
    result = re.sub(r"\d+ to delete", lambda m: _ansi("33", m.group(0)), phrase)
    result = re.sub(r"\d+ to reset", lambda m: _ansi("33", m.group(0)), result)
    result = re.sub(r"\d+ to keep", lambda m: _ansi(MINT, m.group(0)), result)
    result = re.sub(r"\d+(?= total)", lambda m: _ansi(PINK, m.group(0)), result)
    return result


def style_criteria(phrase: str) -> str:
    return _ansi("90", phrase) if phrase else phrase


def style_mcp_inventory(
    *,
    ps_servers: int,
    managed_servers: int,
    orphan_servers: int,
    leases: int,
    stale_leases: int,
) -> str:
    """Colorize the global Codenav MCP preflight inventory."""

    def normal(label: str, value: int, suffix: str = "") -> str:
        return f"{_ansi(PURPLE, label)}[{_ansi(PINK, str(value))}{suffix}]"

    def risk(label: str, value: int) -> str:
        if value > 0:
            return f"{_ansi('33', label)}[{_ansi('33', str(value))}]"
        return f"{_ansi('90', label)}[{_ansi('90', str(value))}]"

    return (
        f"{normal('ps', ps_servers, ' servers')} "
        f"{_ansi('90', '->')} "
        f"{_ansi(MINT, 'managed')}[{_ansi(PINK, str(managed_servers))} servers] . "
        f"{risk('orphan', orphan_servers)} . "
        f"{normal('leases', leases)} . "
        f"{risk('stale', stale_leases)}"
    )


def _marker_for(status: ItemStatus, *, spin_frame: int = 0) -> str:
    if status == "spin":
        frame = SPINNER_FRAMES[spin_frame % len(SPINNER_FRAMES)]
        return _ansi(PURPLE, frame)
    if status == "done":
        return _ansi(PINK, "✓")
    if status == "warn":
        return _ansi("33", "!")
    if status == "skip":
        return _ansi("90", "-")
    if status == "info":
        return _ansi("90", "·")
    return _ansi("90", "o")  # pending


def _lerp_rgb(
    a: tuple[int, int, int], b: tuple[int, int, int], t: float
) -> tuple[int, int, int]:
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def _gradient_color(pos: int) -> tuple[int, int, int]:
    """Pink → mid → purple → mid → pink, indexed by cell position."""
    p = (pos % _GRADIENT_PERIOD) / _GRADIENT_PERIOD
    if p < 0.25:
        return _lerp_rgb(_PINK_RGB, _MID_RGB, p / 0.25)
    if p < 0.5:
        return _lerp_rgb(_MID_RGB, _PURPLE_RGB, (p - 0.25) / 0.25)
    if p < 0.75:
        return _lerp_rgb(_PURPLE_RGB, _MID_RGB, (p - 0.5) / 0.25)
    return _lerp_rgb(_MID_RGB, _PINK_RGB, (p - 0.75) / 0.25)


def _gradient_line(line: str) -> str:
    """Paint one art line cell-by-cell with the static gradient.

    Whitespace is left uncolored so the box clip area stays visually clean,
    and consecutive cells of the same color collapse into a single escape to
    keep the rendered byte count low.
    """
    out: list[str] = []
    last: tuple[int, int, int] | None = None
    colored = False
    for i, ch in enumerate(line):
        if ch == " ":
            out.append(" ")
            continue
        color = _gradient_color(i)
        if color != last:
            out.append(f"\x1b[1;38;2;{color[0]};{color[1]};{color[2]}m")
            last = color
            colored = True
        out.append(ch)
    if colored:
        out.append("\x1b[0m")
    return "".join(out)


def render_inline_row(label: str, value: str, *, status: ItemStatus) -> str:
    """Render one BoxModel-style row as a standalone line (no surrounding box).

    Used by the launcher to surface post-install state changes below the
    preflight overview. Redrawing the full box would flash the banner art
    again and push the original overview out of view; an inline row keeps
    the chronological flow intact and matches the row format inside the
    box so the visual style stays consistent.
    """
    marker = _marker_for(status)
    label_text = _ansi(MINT, f"{label:<10}")
    return f"  {marker} {label_text}  {value}\n"


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")


def _visible_len(text: str) -> int:
    return len(_ANSI_ESCAPE_RE.sub("", text))


def _box_width_for(model: BoxModel) -> int:
    width = _BOX_WIDTH
    for item in model.items:
        row = f"  o {item.label:<10}  {item.value}"
        width = max(width, _visible_len(row) - 2)
    return width


def render_box(model: BoxModel, *, spin_frame: int = 0) -> str:
    box_width = _box_width_for(model)
    lines: list[str] = []
    # Double border (pink + purple) — outline-offset look from concept 02.
    lines.append("  " + _ansi(PINK, "─" * box_width))
    lines.append("  " + _ansi(PURPLE, "─" * box_width))
    art = _HEADER_ART.get(model.title)
    if art is not None:
        for art_line in art:
            lines.append("  " + _gradient_line(art_line))
        phase_label = _ansi(PINK, f"·  {model.phase}")
        pad = max(0, box_width - len(art[-1]) - len(model.phase) - 4)
        lines.append("  " + " " * (len(art[-1]) + pad) + phase_label)
    else:
        header = f"{model.title}  ·  {model.phase}"
        lines.append("  " + _ansi(f"1;{PINK}", header))
    for item in model.items:
        marker = _marker_for(item.status, spin_frame=spin_frame)
        label = _ansi(MINT, f"{item.label:<10}")
        lines.append(f"  {marker} {label}  {item.value}")
    lines.append("  " + _ansi(PURPLE, "─" * box_width))
    lines.append("  " + _ansi(PINK, "─" * box_width))
    return "\n".join(lines) + "\n"


class BoxRenderer:
    """Renders a BoxModel and updates it in-place on subsequent draws.

    Uses ANSI cursor-up and erase-below escape sequences to overwrite the
    previous box in-place. Thread-safe via internal lock.
    """

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stdout
        self._last_line_count = 0
        self._lock = threading.Lock()

    def draw(self, model: BoxModel, *, spin_frame: int = 0) -> None:
        """Draw the box, updating in-place if previously drawn."""
        text = render_box(model, spin_frame=spin_frame)
        line_count = text.count("\n")
        with self._lock:
            if self._last_line_count > 0:
                self._stream.write(f"\x1b[{self._last_line_count}A\x1b[J")
            self._stream.write(text)
            self._stream.flush()
            self._last_line_count = line_count

    def clear(self) -> None:
        """Clear the box by moving cursor up and erasing."""
        with self._lock:
            if self._last_line_count > 0:
                self._stream.write(f"\x1b[{self._last_line_count}A\x1b[J")
                self._stream.flush()
                self._last_line_count = 0


class SpinnerTicker:
    """Periodically calls ``on_tick`` from a daemon thread until stopped."""

    def __init__(
        self,
        *,
        on_tick: Callable[[int], None],
        interval: float = 0.1,
    ) -> None:
        self._on_tick = on_tick
        self._interval = interval
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=1.0)

    def _loop(self) -> None:
        frame = 0
        while not self._stop_event.wait(self._interval):
            frame += 1
            self._on_tick(frame)


# Prompt implementation


def _read_yes_no_arrow(
    question: str,
    *,
    default: bool,
    stream: TextIO,
    fd: int,
) -> bool:
    """huh-inspired arrow-key yes/no select.

    Renders two option lines, lets the user move the cursor with up/down
    arrows (or k/j), and confirms with Enter. Returns True for Yes.
    """
    options = ("Yes", "No")
    cursor = 0 if default else 1

    def render(initial: bool) -> None:
        if not initial:
            # Move cursor back to the start of the prompt block and erase.
            stream.write("\x1b[3A\x1b[J")
        stream.write(f"  \x1b[{PURPLE}m?\x1b[0m {question}\n")
        for index, label in enumerate(options):
            if index == cursor:
                stream.write(
                    f"    \x1b[{PURPLE}m▶\x1b[0m \x1b[{PURPLE}m{label}\x1b[0m\n"
                )
            else:
                stream.write(f"      \x1b[90m{label}\x1b[0m\n")
        stream.flush()

    render(initial=True)
    old_attrs = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while True:
            ch = os.read(fd, 1).decode(errors="replace")
            if ch == "\x1b":
                seq = os.read(fd, 2).decode(errors="replace")
                if seq == "[A" and cursor > 0:
                    cursor -= 1
                    render(initial=False)
                elif seq == "[B" and cursor < len(options) - 1:
                    cursor += 1
                    render(initial=False)
            elif ch in ("k", "K") and cursor > 0:
                cursor -= 1
                render(initial=False)
            elif ch in ("j", "J") and cursor < len(options) - 1:
                cursor += 1
                render(initial=False)
            elif ch in ("\r", "\n"):
                break
            elif ch in ("y", "Y"):
                cursor = 0
                break
            elif ch in ("n", "N"):
                cursor = 1
                break
            elif ch == "\x03":  # Ctrl+C
                raise KeyboardInterrupt
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)

    # Collapse the prompt block to a single confirmation line.
    stream.write("\x1b[3A\x1b[J")
    chosen = options[cursor]
    stream.write(
        f"  \x1b[{PURPLE}m?\x1b[0m {question} \x1b[{PURPLE}m{chosen}\x1b[0m\n"
    )
    stream.flush()
    return cursor == 0


def _read_choice_arrow(
    question: str,
    options: list[str],
    *,
    stream: TextIO,
    fd: int,
) -> str | None:
    """Render a small huh-style single-choice picker on a real TTY."""
    cursor = 0
    block_height = len(options) + 1

    def render(initial: bool) -> None:
        if not initial:
            stream.write(f"\x1b[{block_height}A\x1b[J")
        stream.write(f"  \x1b[{PURPLE}m?\x1b[0m {question}\n")
        for index, label in enumerate(options):
            if index == cursor:
                stream.write(
                    f"    \x1b[{PURPLE}m▶\x1b[0m "
                    f"\x1b[{PURPLE}m{label}\x1b[0m\n"
                )
            else:
                stream.write(f"      \x1b[90m{label}\x1b[0m\n")
        stream.flush()

    render(initial=True)
    old_attrs = termios.tcgetattr(fd)
    cancelled = False
    try:
        tty.setcbreak(fd)
        while True:
            ch = os.read(fd, 1).decode(errors="replace")
            if ch == "\x1b":
                seq = os.read(fd, 2).decode(errors="replace")
                if seq == "[A" and cursor > 0:
                    cursor -= 1
                    render(initial=False)
                elif seq == "[B" and cursor < len(options) - 1:
                    cursor += 1
                    render(initial=False)
            elif ch in ("k", "K") and cursor > 0:
                cursor -= 1
                render(initial=False)
            elif ch in ("j", "J") and cursor < len(options) - 1:
                cursor += 1
                render(initial=False)
            elif ch in ("\r", "\n"):
                break
            elif ch in ("q", "Q"):
                cancelled = True
                break
            elif ch == "\x03":
                raise KeyboardInterrupt
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)

    stream.write(f"\x1b[{block_height}A\x1b[J")
    if cancelled:
        stream.write(f"  \x1b[90m-\x1b[0m {question} cancelled\n")
        stream.flush()
        return None
    chosen = options[cursor]
    stream.write(
        f"  \x1b[{PURPLE}m?\x1b[0m {question} "
        f"\x1b[{PURPLE}m{chosen}\x1b[0m\n"
    )
    stream.flush()
    return chosen


def select_one(
    question: str,
    options: list[str],
    *,
    stream: TextIO | None = None,
    input_fn: Callable[[], str] | None = None,
) -> str | None:
    """Select one option, using arrows on a TTY and numbered input otherwise."""
    if not options:
        return None
    out = stream if stream is not None else sys.stdout

    if input_fn is None and _RAW_TTY_AVAILABLE:
        try:
            fd = sys.stdin.fileno()
        except (AttributeError, ValueError, OSError):
            fd = -1
        if fd >= 0 and os.isatty(fd):
            return _read_choice_arrow(question, options, stream=out, fd=fd)

    for index, option in enumerate(options, start=1):
        out.write(f"  {index}) {option}\n")
    out.write(f"  > {question} [1-{len(options)}, q cancel] ")
    out.flush()
    reader = input_fn if input_fn is not None else input
    reply = reader().strip()
    if not reply:
        return options[0]
    if reply.lower() in {"q", "quit", "cancel"}:
        return None
    if reply in options:
        return reply
    try:
        index = int(reply) - 1
    except ValueError:
        return None
    return options[index] if 0 <= index < len(options) else None


def confirm(
    question: str,
    *,
    default: bool,
    stream: TextIO | None = None,
    input_fn: Callable[[], str] | None = None,
) -> bool:
    """Prompt for a yes/no confirmation.

    When ``input_fn`` is left at its default and stdin is a TTY, render a
    huh-inspired arrow-key selector (Up/Down/k/j to move, Enter to confirm,
    y/n shortcuts also accepted). Otherwise fall back to a single-line
    text prompt that reads from ``input_fn`` (defaults to builtin input).

    Args:
        question: The prompt text.
        default: The default value if user presses Enter without input.
        stream: Output stream (defaults to sys.stdout).
        input_fn: Optional input function. Passing one forces line-input
            mode (used by tests and non-interactive callers).

    Returns:
        True if user answered yes, False otherwise.
    """
    out = stream if stream is not None else sys.stdout

    if input_fn is None and _RAW_TTY_AVAILABLE:
        try:
            fd = sys.stdin.fileno()
        except (AttributeError, ValueError, OSError):
            fd = -1
        if fd >= 0 and os.isatty(fd):
            return _read_yes_no_arrow(question, default=default, stream=out, fd=fd)

    reader = input_fn if input_fn is not None else input
    suffix = "[Y/n]" if default else "[y/N]"
    out.write(f"  > {question} {suffix} ")
    out.flush()
    reply = reader().strip().lower()
    if not reply:
        return default
    return reply in {"y", "yes"}
