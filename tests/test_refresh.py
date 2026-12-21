"""Refreshes run in the background, take turns, and never leave work half-saved."""
import threading
import time

import pytest

from finder import pipeline, refresh


@pytest.fixture
def fake_run(monkeypatch):
    """Replace the slow part of a refresh; keep the real lock that makes refreshes take turns."""
    monkeypatch.setattr(refresh, "_tasks", {})
    gate, calls = threading.Event(), []

    def _run(ids, fetch, llm, say):
        calls.append((ids[0], fetch))
        say("Working…")
        if ids[0] == "broken":
            raise RuntimeError("no network")
        gate.wait(5)

    monkeypatch.setattr(pipeline, "_run", _run)
    return gate, calls


def wait(cond):
    end = time.time() + 5
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.01)


def test_second_person_waits_in_line_then_runs(fake_run):
    gate, calls = fake_run
    a = refresh.start("ann", fetch=True)
    wait(lambda: a.state == "running")
    b = refresh.start("ben", fetch=True)
    time.sleep(0.05)
    assert b.state == "waiting" and b.active
    gate.set()
    wait(lambda: a.state == b.state == "done")
    assert calls == [("ann", True), ("ben", True)]


def test_change_during_refresh_rescores_once_more(fake_run):
    gate, calls = fake_run
    a = refresh.start("ann", fetch=True)
    wait(lambda: a.state == "running")
    assert refresh.start("ann", fetch=False) is a and refresh.start("ann", fetch=False) is a
    gate.set()
    wait(lambda: a.state == "done")
    assert calls == [("ann", True), ("ann", False)]


def test_failure_is_reported_and_does_not_block_others(fake_run):
    gate, _ = fake_run
    gate.set()
    a = refresh.start("broken", fetch=True)
    wait(lambda: a.state == "failed")
    assert "no network" in a.error
    b = refresh.start("ben", fetch=True)
    wait(lambda: b.state == "done")


def test_page_shows_unscored_postings_and_offers_to_score_them(tmp_path, monkeypatch):
    from pathlib import Path

    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from finder import profiles
    from finder.models import Job
    from finder.storage import db
    from finder.ui import auth

    st.cache_resource.clear()          # another test's page may have cached its own database connection
    con = db.connect(tmp_path / "jobs.db")
    monkeypatch.setattr(db, "connect", lambda *a: con)
    monkeypatch.setattr(profiles, "PROFILES_DIR", tmp_path / "profiles")
    monkeypatch.setattr(auth, "current_user", lambda: None)
    monkeypatch.setenv("REFRESH_EVERY_HOURS", "0")
    started = []
    monkeypatch.setattr(refresh, "start", lambda pid, fetch, dream=False: started.append((pid, fetch)))
    pid = profiles.create("Ann", "r.txt", b"Ann. Toronto. Marketing student, SEO, Canva.")["id"]
    for i, (deadline, score) in enumerate([("2027-01-31", None), (None, None), (None, 61.0)]):
        job = Job(source="t", company=f"Co{i}", title="Marketing Intern", url=f"https://x.test/{i}", locations=["Toronto, ON"], description="")
        db.upsert_job(con, job)
        con.execute("UPDATE jobs SET deadline=? WHERE id=?", (deadline, job.id))
        con.execute("INSERT INTO matches (profile_id, job_id, passed, fields, job_types, score) VALUES (?,?,1,'marketing','full_time',?)",
                    (pid, job.id, score))
    con.commit()
    at = AppTest.from_file(str(Path(__file__).parents[1] / "finder" / "ui" / "app.py"), default_timeout=60).run()
    assert not at.exception
    assert [m.value for m in at.metric] == ["61", "–", "–"]               # never a misleading 0, and listed last
    assert at.warning[0].value.startswith("2 postings haven't been scored")
    next(b for b in at.button if b.label == "Score them now").click().run()
    assert started == [(pid, False)]
    st.cache_resource.clear()
