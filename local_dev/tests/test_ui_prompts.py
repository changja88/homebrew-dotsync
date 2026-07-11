import io

from local_dev.codenav_mcp_management.ui import confirm, select_one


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


def test_select_one_line_mode_accepts_one_based_choice():
    stream = io.StringIO()

    chosen = select_one(
        "Pick Claude profile",
        ["work", "personal"],
        stream=stream,
        input_fn=lambda: "2",
    )

    assert chosen == "personal"
    assert "1) work" in stream.getvalue()
    assert "2) personal" in stream.getvalue()


def test_select_one_line_mode_can_cancel():
    assert select_one(
        "Pick Claude profile",
        ["work", "personal"],
        stream=io.StringIO(),
        input_fn=lambda: "q",
    ) is None
