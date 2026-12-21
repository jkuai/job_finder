"""Refreshes that run in the background of the web server.

A refresh takes minutes. Tied to the page, it stopped halfway whenever someone clicked a filter, closed the tab
or lost their connection, leaving postings saved but unscored. Here it runs in its own thread; the page only watches.
Refreshes take turns (pipeline.RUN_LOCK), so a second person's waits in line and says so.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass
class Task:
    pid: str
    fetch: bool
    dream: bool = False
    state: str = "waiting"          # waiting -> running -> done | failed
    lines: list[str] = field(default_factory=list)
    error: str = ""
    rescore_again: bool = False     # settings changed while this was running
    started: float = field(default_factory=time.time)

    @property
    def active(self) -> bool:
        return self.state in ("waiting", "running")

    def say(self, line: str) -> None:
        self.state = "running"
        self.lines.append(line)


_tasks: dict[str, Task] = {}
_lock = threading.Lock()


def get(pid: str) -> Task | None:
    return _tasks.get(pid)


def start(pid: str, fetch: bool, dream: bool = False) -> Task:
    """Start a refresh for one profile. If one is already going, it is re-scored once more at the end instead."""
    with _lock:
        task = _tasks.get(pid)
        if task and task.active:
            task.rescore_again = True
            task.dream = task.dream or dream
            return task
        task = _tasks[pid] = Task(pid, fetch, dream)
        threading.Thread(target=_work, args=(task,), name=f"refresh-{pid}", daemon=True).start()
        return task


def _work(task: Task) -> None:
    from finder import profiles
    from finder.pipeline import fetch_dream, run
    from finder.storage import db

    fetch = task.fetch
    try:
        while True:
            if task.dream:
                task.dream = False
                con = db.connect()
                try:
                    fetch_dream(con, profiles.load(task.pid), say=task.say)
                finally:
                    con.close()
            run(profile_ids=[task.pid], fetch=fetch, llm=fetch, say=task.say)
            with _lock:
                if not task.rescore_again:
                    task.state = "done"
                    return
                task.rescore_again, fetch = False, False
    except Exception as e:
        log.exception("Refresh failed for %s", task.pid)
        with _lock:
            task.error, task.state = f"{type(e).__name__}: {e}", "failed"
