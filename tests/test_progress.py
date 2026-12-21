import io
import sys

from src import progress as progress_module
from src.progress import Progress, Step

STEPS = [Step("a", "First", 1), Step("b", "Second", 3), Step("c", "Third", 1)]


class FakeTerminal(io.StringIO):
    def isatty(self):
        return True


def test_silent_until_started(capsys):
    p = Progress()
    p.begin("a")
    p.update(1, 2)
    p.skip("b", "nope")
    p.stop()
    assert capsys.readouterr().out == ""


def test_plain_mode_prints_step_lines_without_a_bar():
    out = io.StringIO()
    p = Progress()
    p.start(STEPS, stream=out)
    p.begin("a")
    p.skip("b", "not needed")
    p.begin("c", label="Third, renamed")
    p.update(1, 2, "half")
    p.stop()
    lines = out.getvalue().splitlines()
    assert lines[0].startswith("[1/3] First… done (")
    assert lines[1] == "[2/3] Second… skipped (not needed)"
    assert lines[2].startswith("[3/3] Third, renamed… done (")
    assert "[=" not in out.getvalue() and "\r" not in out.getvalue()


def test_unknown_keys_are_ignored():
    out = io.StringIO()
    p = Progress()
    p.start(STEPS, stream=out)
    p.begin("letter")
    p.stop()
    assert out.getvalue() == ""


def test_live_bar_fills_by_weight(monkeypatch):
    monkeypatch.setattr(progress_module, "REFRESH_SECONDS", 60)  # keep the redraw thread quiet
    out = FakeTerminal()
    p = Progress()
    p.start(STEPS, stream=out)
    try:
        p.begin("a")
        p.begin("b")
        p.update(1, 3, "1/3")
        bar = p._bar_text()
        # 1 (step a) + 3 * 1/3 (step b) = 2 of 5 total weight
        assert " 40%" in bar and "Second (1/3)" in bar
        assert bar.startswith("[" + "=" * 12 + ">")
    finally:
        p.stop()
    # bar wiped on stop, leaving the last step's done line as the final output
    assert out.getvalue().split("\r\x1b[2K")[-1].startswith("[2/3] Second… done (")


def test_live_mode_clears_the_bar_before_printed_warnings(monkeypatch):
    monkeypatch.setattr(progress_module, "REFRESH_SECONDS", 60)
    out = FakeTerminal()
    monkeypatch.setattr(sys, "stdout", out)
    p = Progress()
    p.start(STEPS)
    try:
        p.begin("a")
        print("warning: something")
    finally:
        p.stop()
    assert sys.stdout is out
    text = out.getvalue()
    # bar drawn, wiped, then the warning on its own clean line, then the bar comes back
    before, after = text.split("warning: something\n")
    assert before.endswith("\r\x1b[2K") and "[" in before
    assert after.startswith("\r\x1b[2K[")
    assert "[1/3] First… done (" in after
