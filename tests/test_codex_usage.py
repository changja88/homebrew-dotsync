import json
import sys
import time
from pathlib import Path

import pytest

from dotsync import codex_usage

WEEK_ONLY = {"primary": {"usedPercent": 72, "windowDurationMins": 10080, "resetsAt": 1799203651},
             "secondary": None}


def _codex(folder: Path, answers: str) -> str:
    """A `codex` that reads the probe's four requests, runs `answers` (Python,
    with `say(object)`), and then stays up until its stdin closes, as the real
    one does."""
    script = folder / "codex"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        "def say(o): print(json.dumps(o), flush=True)\n"
        "requests = [json.loads(sys.stdin.readline()) for _ in range(4)]\n"
        "ids = {r['method']: r.get('id') for r in requests}\n"
        "assert sys.argv[1:] == ['app-server'], sys.argv\n"
        f"{answers}\n"
        "sys.stdin.read()\n"
        "open(os.environ['CODEX_HOME'] + '/ended', 'w').close()\n"
    )
    script.chmod(0o755)
    return str(script)


def _limits(value: dict) -> str:
    return f"say({{'id': ids['account/rateLimits/read'], 'result': {{'rateLimits': {value!r}}}}})"


NO_ACCOUNT = "say({'id': ids['account/read'], 'result': {'account': None}})"
AN_ACCOUNT = "say({'id': ids['account/read'], 'result': {'account': {'type': 'chatgpt'}}})"
REFUSED = "say({'id': ids['account/rateLimits/read'], 'error': {'code': -32603, 'message': 'GET usage\\n failed'}})"


def test_a_plan_with_only_a_week_fills_the_week(tmp_path):
    # Recorded 2027-01-01 from two accounts: the week is the "primary" limit.
    codex = _codex(tmp_path, _limits(WEEK_ONLY))
    assert codex_usage.probe(codex, tmp_path, cwd=tmp_path) == {
        "status": "ok",
        "five_hour": None,
        "seven_day": {"percent": 72, "resets_at": "2027-01-06T02:47:31Z"},
    }


def test_limits_are_told_apart_by_length_not_by_place(tmp_path):
    codex = _codex(tmp_path, _limits({
        "primary": {"usedPercent": 34, "windowDurationMins": 10080, "resetsAt": None},
        "secondary": {"usedPercent": 12, "windowDurationMins": 300, "resetsAt": 1800000000},
    }))
    usage = codex_usage.probe(codex, tmp_path, cwd=tmp_path)
    assert usage["five_hour"] == {"percent": 12, "resets_at": "2027-01-15T08:00:00Z"}
    assert usage["seven_day"] == {"percent": 34, "resets_at": None}


def test_a_limit_of_another_length_is_not_shown_as_the_week(tmp_path):
    codex = _codex(tmp_path, _limits({"primary": {"usedPercent": 5, "windowDurationMins": 43200}}))
    usage = codex_usage.probe(codex, tmp_path, cwd=tmp_path)
    assert (usage["status"], usage["error"]) == ("error", "usage not available")


@pytest.mark.parametrize("answers", [f"{NO_ACCOUNT}\n{REFUSED}", f"{REFUSED}\n{NO_ACCOUNT}"])
def test_a_home_without_a_working_login_needs_one(tmp_path, answers):
    usage = codex_usage.probe(_codex(tmp_path, answers), tmp_path, cwd=tmp_path)
    assert usage == {"status": "login_required", "five_hour": None, "seven_day": None}


def test_another_failure_says_why_on_one_line(tmp_path):
    usage = codex_usage.probe(_codex(tmp_path, f"{AN_ACCOUNT}\n{REFUSED}"), tmp_path, cwd=tmp_path)
    assert (usage["status"], usage["error"]) == ("error", "GET usage failed")


def test_codex_ends_by_itself_after_the_answer(tmp_path):
    # Killed while it saves a refreshed login, Codex would lose that login.
    codex_usage.probe(_codex(tmp_path, _limits(WEEK_ONLY)), tmp_path, cwd=tmp_path)
    assert (tmp_path / "ended").exists()


def test_a_codex_that_says_nothing_times_out(tmp_path, monkeypatch):
    monkeypatch.setattr(codex_usage, "TIMEOUT_SECONDS", 0.5)
    started = time.monotonic()
    usage = codex_usage.probe(_codex(tmp_path, "time.sleep(60)"), tmp_path, cwd=tmp_path)
    assert (usage["status"], usage["error"]) == ("error", "timeout")
    assert time.monotonic() - started < 10


def test_a_codex_that_stops_at_once_gives_no_answer(tmp_path):
    usage = codex_usage.probe(_codex(tmp_path, "sys.exit(1)"), tmp_path, cwd=tmp_path)
    assert (usage["status"], usage["error"]) == ("error", "no answer from codex")


def test_a_codex_that_cannot_run_is_an_error(tmp_path):
    usage = codex_usage.probe(str(tmp_path / "missing"), tmp_path, cwd=tmp_path)
    assert usage["status"] == "error"


def test_the_probe_uses_the_homes_login_only(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-other")
    monkeypatch.setenv("CODEX_HOME", "/elsewhere")
    env = codex_usage.environment(tmp_path)
    assert env["CODEX_HOME"] == str(tmp_path)
    assert "OPENAI_API_KEY" not in env
    assert json.dumps(env)  # plain strings, as Popen needs
