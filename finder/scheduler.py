"""Scheduled refresh inside the web server, for hosting without a separate cron job.

Set REFRESH_EVERY_HOURS (e.g. 12). The app starts one background thread that refreshes postings and
re-scores every profile whenever the last refresh is older than that.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)
CHECK_EVERY_SECONDS = 600


def _due(hours: float) -> bool:
    from finder.storage import db

    con = db.connect()
    try:
        last = db.get_meta(con, "last_fetch_started")
    finally:
        con.close()
    if not last:
        return True
    try:
        when = datetime.fromisoformat(last)
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - when >= timedelta(hours=hours)


def _loop(hours: float) -> None:
    from finder import profiles
    from finder.pipeline import run

    while True:
        try:
            if profiles.list_profiles() and _due(hours):
                log.info("Scheduled refresh starting")
                run(fetch=True, llm=True, say=log.info)
                log.info("Scheduled refresh done")
        except Exception:
            log.exception("Scheduled refresh failed")
        time.sleep(CHECK_EVERY_SECONDS)


def start(hours: float) -> threading.Thread | None:
    if hours <= 0:
        return None
    t = threading.Thread(target=_loop, args=(hours,), name="scheduled-refresh", daemon=True)
    t.start()
    return t
