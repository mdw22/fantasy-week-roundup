"""Terminal progress for a report run: a step line per finished stage, plus a live bar.

    [1/8] Connecting to ESPN… done (2.1s)
    [2/8] Loading box scores… done (14.0s)
    [=========>                    ]  35%  ⠹ Crunching standings  0:24

The bar fills as stages finish, each stage taking the share of the bar its `weight` gives it, and
moves within a stage when the stage reports sub-steps (`update`). Single slow calls (an ESPN or
nflverse download, the PDF render) can't report progress, so during those the spinner and the
clock keep ticking instead: if the clock moves but the bar doesn't, that step is still waiting.

Stays silent until `start()` is called, so tests and library use print nothing. When stdout isn't
a terminal (piped to a file, CI), only the plain step lines are printed: no bar.
"""

from __future__ import annotations

import shutil
import sys
import threading
import time
from dataclasses import dataclass

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
BAR_WIDTH = 30
REFRESH_SECONDS = 0.1


@dataclass
class Step:
    key: str
    label: str
    weight: float


class _Stream:
    """Stands in for sys.stdout / sys.stderr while the bar is up: anything printed (a warning, the
    final "Report written" line) wipes the bar first, then the bar is redrawn below it."""

    def __init__(self, progress: Progress, real):
        self._progress = progress
        self._real = real

    def write(self, text: str) -> int:
        return self._progress._write(self._real, text)

    def flush(self) -> None:
        self._real.flush()

    def isatty(self) -> bool:
        return self._real.isatty()

    def __getattr__(self, name):
        return getattr(self._real, name)


class Progress:
    def __init__(self):
        self._steps: list[Step] = []
        self._active = False
        self._live = False  # drawing the bar (a terminal), vs plain step lines only
        self._lock = threading.RLock()
        self._current: int | None = None
        self._step_started = 0.0
        self._run_started = 0.0
        self._fraction = 0.0  # progress within the current step, 0..1
        self._detail = ""
        self._label = ""
        self._done_weight = 0.0
        self._bar_drawn = False
        self._line_open = False  # something printed a partial line: don't draw over it
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._out = None
        self._saved_streams = None

    # --- lifecycle -------------------------------------------------------------------------

    def start(self, steps: list[Step], stream=None) -> None:
        out = stream or sys.stdout
        with self._lock:
            self._steps = steps
            self._active = True
            self._live = out.isatty()
            self._out = out
            self._current = None
            self._done_weight = 0.0
            self._run_started = time.monotonic()
        if self._live:
            self._saved_streams = (sys.stdout, sys.stderr)
            sys.stdout = _Stream(self, sys.stdout)
            sys.stderr = _Stream(self, sys.stderr)
            self._stop.clear()
            self._thread = threading.Thread(target=self._refresh_loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Finish the open step and take the bar down. Safe to call twice, or after a crash."""
        if not self._active:
            return
        self._end_current()
        self._stop.set()
        if self._thread:
            self._thread.join()
            self._thread = None
        with self._lock:
            self._clear_bar()
            self._active = False
        if self._saved_streams:
            sys.stdout, sys.stderr = self._saved_streams
            self._saved_streams = None

    # --- steps -----------------------------------------------------------------------------

    def begin(self, key: str, label: str | None = None) -> None:
        """Finish the open step (printing its done line) and start `key`. Unknown keys are ignored,
        so callers can mark stages that only some commands plan for."""
        if not self._active:
            return
        index = self._index(key)
        if index is None:
            return
        self._end_current()
        with self._lock:
            self._current = index
            self._label = label or self._steps[index].label
            self._fraction = 0.0
            self._detail = ""
            self._step_started = time.monotonic()
            self._draw()

    def skip(self, key: str, reason: str) -> None:
        if not self._active:
            return
        index = self._index(key)
        if index is None:
            return
        self._end_current()
        with self._lock:
            self._done_weight += self._steps[index].weight
            self._print_line(f"{self._prefix(index)} {self._steps[index].label}… skipped ({reason})", redraw=False)

    def update(self, done: int, total: int, detail: str = "") -> None:
        """Progress within the open step, e.g. update(9, 14, "week 9/14")."""
        if not self._active or self._current is None or total <= 0:
            return
        with self._lock:
            self._fraction = min(max(done / total, 0.0), 1.0)
            self._detail = detail
            self._draw()

    # --- internals -------------------------------------------------------------------------

    def _index(self, key: str) -> int | None:
        return next((i for i, step in enumerate(self._steps) if step.key == key), None)

    def _prefix(self, index: int) -> str:
        return f"[{index + 1}/{len(self._steps)}]"

    def _end_current(self) -> None:
        with self._lock:
            if self._current is None:
                return
            index, self._current = self._current, None
            elapsed = time.monotonic() - self._step_started
            self._done_weight += self._steps[index].weight
            self._fraction = 0.0
            # no redraw here: the next begin() (or stop()) draws, so no label-less frame flashes
            self._print_line(f"{self._prefix(index)} {self._label}… done ({elapsed:.1f}s)", redraw=False)

    def _print_line(self, text: str, redraw: bool = True) -> None:
        self._clear_bar()
        self._out.write(text + "\n")
        self._out.flush()
        if redraw:
            self._draw()

    def _write(self, real, text: str) -> int:
        with self._lock:
            if text:
                self._clear_bar()
            written = real.write(text)
            real.flush()
            if text:
                self._line_open = not text.endswith("\n")
                self._draw()
            return written

    def _clear_bar(self) -> None:
        if self._bar_drawn:
            self._out.write("\r\x1b[2K")
            self._out.flush()
            self._bar_drawn = False

    def _bar_text(self) -> str:
        total = sum(step.weight for step in self._steps) or 1.0
        weight = self._done_weight
        if self._current is not None:
            weight += self._steps[self._current].weight * self._fraction
        share = min(weight / total, 1.0)
        filled = int(share * BAR_WIDTH)
        bar = "=" * filled + (">" if filled < BAR_WIDTH else "") + " " * (BAR_WIDTH - filled - 1)
        clock = int(time.monotonic() - self._run_started)
        spin = SPINNER[int(time.monotonic() / REFRESH_SECONDS) % len(SPINNER)]
        label = self._label if self._current is not None else ""
        detail = f" ({self._detail})" if self._detail and self._current is not None else ""
        text = f"[{bar}] {share:4.0%}  {spin} {label}{detail}  {clock // 60}:{clock % 60:02d}"
        width = shutil.get_terminal_size((80, 20)).columns - 1
        return text[:width]

    def _draw(self) -> None:
        if not (self._active and self._live) or self._line_open or self._current is None:
            return
        self._out.write("\r\x1b[2K" + self._bar_text())
        self._out.flush()
        self._bar_drawn = True

    def _refresh_loop(self) -> None:
        while not self._stop.wait(REFRESH_SECONDS):
            with self._lock:
                self._draw()


progress = Progress()
