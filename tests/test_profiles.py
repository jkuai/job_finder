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
