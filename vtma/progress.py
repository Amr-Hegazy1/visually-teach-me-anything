"""Long jobs the user is waiting for (installs, downloads, a voice getting ready), with how far along they are.

Whoever does the work calls ``task.update(...)``; the web app shows every task as a bar with the time left. The time
left comes from the measured speed of the last half minute, and is left out until there is enough to measure.
"""

from __future__ import annotations

import time
from collections import deque

KEEP_DONE = 20      # seconds a finished task stays listed, so that a page polling now and then sees it end
KEEP_FAILED = 900

_tasks: dict[str, "Task"] = {}


class Task:
    def __init__(self, tid: str, title: str):
        self.id, self.title = tid, title
        self.stage = ""
        self.done: float | None = None
        self.total: float | None = None
        self.state = "running"  # running | done | failed
        self.error = ""
        self.started = time.time()
        self.ended: float | None = None
        self._samples: deque[tuple[float, float]] = deque()
        self._moved = self.started

    def update(self, stage: str | None = None, done: float | None = None, total: float | None = None) -> None:
        """``done`` and ``total`` are bytes. Leave them out for a step whose length is not known."""
        if stage is not None and stage != self.stage:
            self.stage, self.done, self.total = stage, None, None
            self._moved = time.time()
            self._samples.clear()
        if total:
            self.total = total
        if done is not None:
            now = time.time()
            if done > (self.done or 0):
                self._moved = now
            self.done = max(done, self.done or 0)  # a bar never moves backwards
            self._samples.append((now, self.done))
            while now - self._samples[0][0] > 30:
                self._samples.popleft()

    def finish(self, error: str = "") -> None:
        self.state, self.error, self.ended = ("failed" if error else "done"), error, time.time()

    def eta(self) -> float | None:
        if not self.total or self.done is None or len(self._samples) < 2:
            return None
        (t0, d0), (t1, d1) = self._samples[0], self._samples[-1]
        # Too short or too slow to tell: a guess of three days helps nobody.
        if t1 - t0 < 4 or d1 - d0 < self.total * 0.0005:
            return None
        return max(0.0, (self.total - d1) * (t1 - t0) / (d1 - d0))

    def public(self) -> dict:
        frac = min(1.0, self.done / self.total) if self.total and self.done is not None else None
        return {"id": self.id, "title": self.title, "stage": self.stage, "done": self.done, "total": self.total,
                "fraction": frac, "eta": self.eta() if self.state == "running" else None, "state": self.state,
                # nothing has come in for a while: most likely the network
                "stalled": bool(self.state == "running" and self.total and time.time() - self._moved > 20),
                "error": self.error, "started": self.started, "elapsed": round((self.ended or time.time()) - self.started, 1)}


def start(tid: str, title: str) -> Task:
    _tasks[tid] = Task(tid, title)
    return _tasks[tid]


def get(tid: str) -> Task | None:
    return _tasks.get(tid)


def running(tid: str) -> bool:
    return tid in _tasks and _tasks[tid].state == "running"


def current() -> list[dict]:
    now = time.time()
    for tid, t in list(_tasks.items()):
        if t.ended and now - t.ended > (KEEP_FAILED if t.state == "failed" else KEEP_DONE):
            del _tasks[tid]
    return [t.public() for t in _tasks.values()]
