from datetime import date
from pathlib import Path

from finder import profiles
from finder.sources import adzuna

FIXTURE = Path(__file__).parent / "fixtures" / "sample_marketing_resume.txt"


def test_suggest_from_marketing_resume():
    p = profiles.suggest_from_resume(FIXTURE.read_text(), today=date(2026, 12, 19))
    assert "marketing" in p["fields"]
    assert {"Social media", "Canva", "SEO/SEM", "Email/CRM tools"} <= set(p["skills"])
    assert p["education"] == {"level": "Bachelor's", "graduation_year": 2028}
    assert p["job_types"] == ["internship"] and p["term"]["year"] == 2027
    assert p["location"]["countries"] == ["Canada"] and p["location"]["preferred_cities"] == ["Toronto"]


def test_graduate_gets_full_time():
    text = "Alex Kim\nChicago, IL\nEducation\nUniversity of Illinois, B.S. Finance, 2024\nSkills\nExcel, financial modeling, Bloomberg"
    p = profiles.suggest_from_resume(text, today=date(2026, 12, 19))
    assert p["job_types"] == ["new_grad", "full_time"] and p["term"] is None
    assert "finance" in p["fields"] and p["location"]["countries"] == ["United States"]


def test_profile_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles, "PROFILES_DIR", tmp_path)
    p = profiles.create("Test Person", "resume.txt", FIXTURE.read_bytes())
    assert p["id"] == "test-person" and profiles.list_profiles() == ["test-person"]
    assert profiles.load("test-person")["skills"] == p["skills"]
    assert profiles.create("Test Person", "resume.txt", FIXTURE.read_bytes())["id"] == "test-person-2"
    profiles.delete("test-person")
    assert profiles.list_profiles() == ["test-person-2"]


def test_adzuna_queries_follow_profile():
    p = profiles.suggest_from_resume(FIXTURE.read_text(), today=date(2026, 12, 19))
    qs = adzuna.queries_for(p)
    assert ("ca", "marketing intern") in qs and all(code == "ca" for code, _ in qs)


def test_profiles_are_private_to_their_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles, "PROFILES_DIR", tmp_path)
    a = profiles.create("Ann", "r.txt", FIXTURE.read_bytes(), owner="Ann@Example.com")
    b = profiles.create("Ben", "r.txt", FIXTURE.read_bytes(), owner="ben@example.com")
    assert profiles.list_profiles(owner="ann@example.com") == [a["id"]]
    assert profiles.list_profiles(owner="ben@example.com") == [b["id"]]
    assert profiles.list_profiles(owner="eve@example.com") == []
    assert profiles.owned_by(a["id"], "ann@example.com") and not profiles.owned_by(a["id"], "ben@example.com")
    assert sorted(profiles.list_profiles()) == sorted([a["id"], b["id"]])      # local mode sees all


def test_allowlist():
    from finder.ui.auth import is_allowed

    allow = {"friend@gmail.com", "@ubc.ca"}
    assert is_allowed("Friend@Gmail.com", allow) and is_allowed("me@student.ubc.ca", allow) is False
    assert is_allowed("me@ubc.ca", allow) and not is_allowed("stranger@gmail.com", allow) and not is_allowed(None, allow)


def test_write_secrets(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("ws", Path(__file__).parents[1] / "scripts" / "write_secrets.py")
    ws = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ws)
    monkeypatch.setattr(ws, "OUT", tmp_path / "secrets.toml")
    for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "AUTH_COOKIE_SECRET", "AUTH_REDIRECT_URI",
              "RAILWAY_PUBLIC_DOMAIN", "RAILWAY_ENVIRONMENT_ID", "FINDER_HOSTED"):
        monkeypatch.delenv(k, raising=False)
    assert ws.main() == 0 and not ws.OUT.exists()                     # not configured -> no login, no file
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", 'se"cret')
    monkeypatch.setenv("AUTH_COOKIE_SECRET", "x" * 64)
    monkeypatch.setenv("RAILWAY_PUBLIC_DOMAIN", "jobs.up.railway.app")
    assert ws.main() == 0
    import tomllib

    auth = tomllib.loads(ws.OUT.read_text())["auth"]
    assert auth["redirect_uri"] == "https://jobs.up.railway.app/oauth2callback" and auth["client_secret"] == 'se"cret'
    monkeypatch.setenv("AUTH_COOKIE_SECRET", "short")
    assert ws.main() == 0 and not ws.OUT.exists()                       # hosted + weak secret -> starts locked
    monkeypatch.delenv("RAILWAY_PUBLIC_DOMAIN")
    monkeypatch.setenv("AUTH_REDIRECT_URI", "http://localhost:8501/oauth2callback")
    assert ws.main() == 1                                               # local + weak secret -> refuse to start


class _User(dict):
    @property
    def is_logged_in(self):
        return bool(self)


def _app(monkeypatch, *, user=None, configured=False):
    """Run the real app page with a stand-in for the Google session."""
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from finder.ui import auth

    monkeypatch.setattr(auth, "auth_configured", lambda: configured)
    monkeypatch.setattr(st, "user", _User(user or {}))
    monkeypatch.setenv("FINDER_HOSTED", "1")
    monkeypatch.setenv("REFRESH_EVERY_HOURS", "0")
    monkeypatch.setenv("ALLOWED_EMAILS", "ann@example.com")
    at = AppTest.from_file(str(Path(__file__).parents[1] / "finder" / "ui" / "app.py"), default_timeout=60).run()
    assert not at.exception
    return at


def test_hosted_page_is_private(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles, "PROFILES_DIR", tmp_path)
    profiles.create("Ann", "r.txt", FIXTURE.read_bytes(), owner="ann@example.com")
    profiles.create("Ben", "r.txt", FIXTURE.read_bytes(), owner="ben@example.com")
    profiles.create("Nobody", "r.txt", FIXTURE.read_bytes())            # made while sign-in was off

    at = _app(monkeypatch)                                              # hosted, sign-in not set up
    assert "locked" in at.error[0].value and not at.selectbox and not at.button
    at = _app(monkeypatch, configured=True)                             # signed out
    assert [b.label for b in at.button] == ["Sign in with Google"] and not at.selectbox
    at = _app(monkeypatch, configured=True, user={"email": "eve@example.com", "email_verified": True})
    assert "invite list" in at.error[0].value and not at.selectbox
    at = _app(monkeypatch, configured=True, user={"email": "Ann@example.com", "email_verified": True})
    assert at.sidebar.selectbox[0].options == ["Ann", "➕ New profile"]
    assert "Log out" in [b.label for b in at.button]
