import io

import pytest

from local_dev.codenav_mcp_management import ui
from local_dev.codenav_mcp_management.ui import confirm


def test_confirm_returns_true_for_yes_input():
    stream = io.StringIO()
    answers = iter(["y"])
    assert confirm("Run codex?", default=False,
                   stream=stream, input_fn=lambda: next(answers)) is True


def test_confirm_returns_false_for_no_input():
    stream = io.StringIO()
    answers = iter(["n"])
    assert confirm("Run codex?", default=True,
                   stream=stream, input_fn=lambda: next(answers)) is False


def test_confirm_returns_default_on_empty_input():
    stream = io.StringIO()
    assert confirm("Run codex?", default=True,
                   stream=stream, input_fn=lambda: "") is True
    assert confirm("Run codex?", default=False,
                   stream=stream, input_fn=lambda: "") is False


def test_confirm_uppercase_default_marker():
    stream = io.StringIO()
    confirm("Run codex?", default=True, stream=stream, input_fn=lambda: "")
    assert "[Y/n]" in stream.getvalue()
    stream2 = io.StringIO()
    confirm("Run codex?", default=False, stream=stream2, input_fn=lambda: "")
    assert "[y/N]" in stream2.getvalue()


def test_confirm_accepts_yes_no_words():
    stream = io.StringIO()
    answers_yes = iter(["yes"])
    answers_no = iter(["no"])
    assert confirm("?", default=False, stream=stream,
                   input_fn=lambda: next(answers_yes)) is True
    assert confirm("?", default=True, stream=stream,
                   input_fn=lambda: next(answers_no)) is False


def test_confirm_falls_back_to_line_mode_when_input_fn_supplied():
    # Even with input_fn=None style callers, providing input_fn explicitly
    # must keep the simple line prompt and never try to grab stdin in raw
    # mode -- the test environment has no controlling terminal.
    stream = io.StringIO()
    confirm("Run?", default=True, stream=stream, input_fn=lambda: "y")
    assert "[Y/n]" in stream.getvalue()
    # No huh-style ▶ marker should appear when not in arrow-select mode.
    assert "▶" not in stream.getvalue()


def test_arrow_prompt_ctrl_c_erases_block_and_restores_terminal(monkeypatch):
    stream = io.StringIO()
    old_attrs = ["old-terminal-state"]
    restored: list[tuple[object, ...]] = []

    monkeypatch.setattr(ui.termios, "tcgetattr", lambda fd: old_attrs)
    monkeypatch.setattr(ui.tty, "setcbreak", lambda fd: None)

    def interrupt_read(fd, size):
        raise KeyboardInterrupt

    monkeypatch.setattr(ui.os, "read", interrupt_read)
    monkeypatch.setattr(
        ui.termios,
        "tcsetattr",
        lambda *args: restored.append(args),
    )

    with pytest.raises(KeyboardInterrupt):
        ui._read_yes_no_arrow(
            "Run codex?",
            default=True,
            stream=stream,
            fd=7,
        )

    assert stream.getvalue().endswith("\x1b[3A\x1b[J")
    assert restored == [(7, ui.termios.TCSADRAIN, old_attrs)]
