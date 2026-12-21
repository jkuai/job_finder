"""Profiles: one per person. Each lives in data/profiles/<id>/ with profile.yaml and the resume file.

A new profile is pre-filled from the resume (skills, likely fields, education, city), then the person
adjusts it on the My profile tab.
"""
from __future__ import annotations

import copy
import re
import shutil
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

from finder.catalog import catalog
from finder.config import PROFILES_DIR
from finder.scoring.resume import SUPPORTED, resume_text
from finder.skills import detect_skills

DEFAULTS: dict = {
    "name": "",
    "owner": None,                      # signed-in email that owns this profile (hosted mode)
    "resume_file": None,
    "job_types": ["internship"],
    "allow_senior": False,
    "term": None,                       # {season, year, start_month} for internships; None = any term
    "education": {"level": "Bachelor's", "graduation_year": None},
    "fields": {},                       # field id -> weight 0..1
    "skills": [],
    "custom_skills": {},                # name -> [aliases]
    "location": {
        "countries": [],                # countries you can work in
        "preferred_cities": [],
        "work_styles": ["Onsite", "Hybrid", "Remote"],
        "keep_unknown_location": True,
    },
    "bonus": {"combo_roles": True, "background_keywords": []},
    "exclude_title_words": [],
    "dream_companies": [],              # [{name, board}] shown even when they miss the settings above
    "dream_all_job_types": False,       # also show dream-company roles of other job types / seniority
    "claude_summaries": True,
}

SEASONS = ["Winter", "Spring", "Summer", "Fall"]
WORK_STYLES = ["Onsite", "Hybrid", "Remote"]


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "profile"


def profile_dir(pid: str) -> Path:
    return PROFILES_DIR / pid


def list_profiles(owner: str | None = None) -> list[str]:
    """All profile ids, or only those owned by `owner` (an email) when given."""
    if not PROFILES_DIR.exists():
        return []
    ids = sorted(p.name for p in PROFILES_DIR.iterdir() if (p / "profile.yaml").exists())
    if owner is None:
        return ids
    return [pid for pid in ids if str(load(pid).get("owner") or "").lower() == owner.lower()]


def owned_by(pid: str, owner: str | None) -> bool:
    return owner is None or str(load(pid).get("owner") or "").lower() == owner.lower()


def load(pid: str) -> dict:
    data = yaml.safe_load((profile_dir(pid) / "profile.yaml").read_text()) or {}
    prof = _merge(DEFAULTS, data)
    prof["id"] = pid
    return prof


def save(prof: dict) -> None:
    pid = prof["id"]
    d = profile_dir(pid)
    d.mkdir(parents=True, exist_ok=True)
    data = {k: v for k, v in prof.items() if k != "id"}
    (d / "profile.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def resume_path(prof: dict) -> Path | None:
    f = prof.get("resume_file")
    return profile_dir(prof["id"]) / f if f else None


def store_resume(pid: str, filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError(f"Please upload a PDF, Word (.docx) or text resume, not {suffix or 'that file type'}.")
    d = profile_dir(pid)
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("resume.*"):
        old.unlink()
    name = f"resume{suffix}"
    (d / name).write_bytes(data)
    return name


def delete(pid: str) -> None:
    shutil.rmtree(profile_dir(pid), ignore_errors=True)

# ------------------------------------------------------------------ auto-fill from a resume

_DEGREE = [
    ("PhD", r"\b(ph\.?\s?d|doctor of philosophy|doctoral)\b"),
    ("Master's", r"\b(master'?s?|m\.?sc|m\.?a\.|mba|m\.?eng|m\.?s\.)\b"),
    ("Bachelor's", r"\b(bachelor'?s?|b\.?sc|b\.?a\.?|b\.?eng|b\.?comm?|bba|b\.?s\.|b\.?des|undergraduate)\b"),
    ("Diploma", r"\b(diploma|associate'?s degree|college)\b"),
]


def next_term(today: date | None = None) -> dict:
    today = today or date.today()
    year = today.year + (1 if today.month >= 4 else 0)
    return {"season": "Summer", "year": year, "start_month": 5}


def suggest_from_resume(text: str, today: date | None = None) -> dict:
    """A starting profile guessed from the resume. Everything can be changed afterwards."""
    today = today or date.today()
    cat = catalog()
    skills = detect_skills(text)

    votes: Counter = Counter()
    for s in skills:
        for f in cat.skills[s].get("fields", []):
            votes[f] += 1
    top = [f for f, n in votes.most_common(4) if n >= 2] or [f for f, _ in votes.most_common(2)]
    fields = {f: 1.0 for f in top[:3]}

    # Education: the degree line and the latest plausible year near the "Education" heading.
    edu = text
    m = re.search(r"education", text, re.I)
    if m:
        edu = text[m.start() : m.start() + 700]
    level = next((name for name, pat in _DEGREE if re.search(pat, edu, re.I)), "Bachelor's")
    years = [int(y) for y in re.findall(r"\b(20\d\d)\b", edu) if today.year - 1 <= int(y) <= today.year + 6]
    grad_year = max(years) if years else None
    student = bool(grad_year and grad_year > today.year) or bool(re.search(r"expected|candidate|present", edu, re.I))

    # Location: a known city in the header lines.
    head = "\n".join(text.splitlines()[:6])
    city, country = None, None
    for c in cat.countries.values():
        for name, pat in zip(c.cities, c.city_patterns):
            if pat.search(head):
                city, country = name, c.name
                break
        if city:
            break

    prof = copy.deepcopy(DEFAULTS)
    prof["skills"] = skills
    prof["fields"] = fields
    prof["education"] = {"level": level, "graduation_year": grad_year}
    if student:
        prof["job_types"] = ["internship"]
        prof["term"] = next_term(today)
    else:
        prof["job_types"] = ["new_grad", "full_time"]
        prof["term"] = None
    if country:
        prof["location"]["countries"] = [country]
        prof["location"]["preferred_cities"] = [city]
    return prof


def create(name: str, filename: str, data: bytes, owner: str | None = None) -> dict:
    """Make a new profile from an uploaded resume, pre-filled from its contents."""
    pid = base = slugify(name)
    n = 2
    while profile_dir(pid).exists():
        pid = f"{base}-{n}"
        n += 1
    fname = store_resume(pid, filename, data)
    text = resume_text(profile_dir(pid) / fname)
    prof = suggest_from_resume(text)
    prof.update({"id": pid, "name": name, "resume_file": fname, "owner": owner.lower() if owner else None})
    save(prof)
    return prof
