import plistlib
import subprocess
import sys

from tests.tools import weekly_check
from tests.tools.yetracker_diff import NOT_CHECKED

SAY = "import sys; print(sys.argv[1]); sys.exit(int(sys.argv[2]))"


def _say(text, code):
    return [sys.executable, "-c", SAY, text, str(code)]


def test_every_check_runs_and_keeps_its_own_result(tmp_path):
    log = tmp_path / "check.log"
    codes = weekly_check.run({"good": _say("15 passed", 0), "bad": _say("1 failed", 1)}, log)
    assert codes == {"good": 0, "bad": 1}
    assert "15 passed" in log.read_text() and "1 failed" in log.read_text()


def test_a_check_that_hangs_is_stopped_and_counts_as_failed(tmp_path):
    hang = [sys.executable, "-c", "import time; time.sleep(60)"]
    assert weekly_check.run({"hang": hang}, tmp_path / "check.log", timeout=0.2) == {"hang": weekly_check.TIMED_OUT}


def test_the_message_names_what_failed_and_what_was_not_checked():
    assert weekly_check.summary({"accuracy": 0, "live": 0}) == "All good: accuracy, live"
    assert weekly_check.summary({"accuracy": 1, "live": 0, "yetracker": NOT_CHECKED}) == (
        "FAILED: accuracy. Not checked: yetracker. Good: live"
    )


def test_a_failure_and_only_a_failure_is_an_error_exit(monkeypatch, tmp_path):
    told = []
    monkeypatch.setattr(weekly_check, "LOG", tmp_path / "check.log")
    monkeypatch.setattr(weekly_check, "notify", told.append)
    for codes, wanted in [({"a": 0}, 0), ({"a": NOT_CHECKED}, 0), ({"a": 1}, 1)]:
        monkeypatch.setattr(weekly_check, "run", lambda checks, log, codes=codes: codes)
        assert weekly_check.main([]) == wanted
    assert len(told) == 3


def test_the_schedule_runs_this_checkout_once_a_week(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(weekly_check, "AGENT", tmp_path / "agents" / "check.plist")
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args))
    assert weekly_check.main(["--install"]) == 0
    job = plistlib.loads(weekly_check.AGENT.read_bytes())
    assert job["WorkingDirectory"] == str(weekly_check.ROOT)
    assert job["ProgramArguments"][1:] == ["run", "python", "-m", "tests.tools.weekly_check"]
    assert set(job["StartCalendarInterval"]) == {"Weekday", "Hour", "Minute"}
    assert [c[1] for c in calls] == ["bootout", "bootstrap"]
