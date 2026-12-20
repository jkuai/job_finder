"""Ranking score, 0-100: how good a match is AND how worth applying to right now.

  semantic     0-35  resume vs. posting similarity (local embeddings)
  skills       0-15  how many of your skills the posting mentions
  field        0-10  your weight for the posting's field, +2 for roles spanning two of your fields
  recency      0-15  newest postings first: full marks for the last 3 days, half every 30 days after
  location     0-10  preferred city > remote > elsewhere in your countries > location not stated
  eligibility  0-10  term confirmed, no requirement you miss, deadline not passed
  extras       0-5   your background keywords, structured early-career program
  feedback     -10..+10  similarity to jobs you marked Interested/Applied vs. Not a fit
  dream        +10  one of your dream companies
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date

import numpy as np

from finder.catalog import catalog
from finder.skills import aliases_for, matched_skills

# Raw similarity (mean of the best resume-chunk/job-chunk pairs) is mapped linearly from LOW..HIGH to 0..1.
SIM_LOW, SIM_HIGH = 0.20, 0.52
SIM_LOW_TITLE_ONLY, SIM_HIGH_TITLE_ONLY = 0.15, 0.45

RECENCY_FULL_DAYS = 3        # posted this recently -> full 15 points
RECENCY_HALF_LIFE = 30       # then the points halve every 30 days
RECENCY_UNKNOWN = 4          # no posting date

LOCATION_POINTS = {"Preferred city": 10, "Remote": 8, "Unknown": 3, "Excluded": 0}   # any allowed country: 6


@dataclass
class Parts:
    semantic: float = 0
    skills: float = 0
    field: float = 0
    recency: float = 0
    location: float = 0
    eligibility: float = 0
    extras: float = 0
    feedback: float = 0
    dream: float = 0
    matched_skills: list | None = None
    raw_similarity: float = 0
    limited_info: bool = False
    age_days: int | None = None
    eligibility_notes: list | None = None

    @property
    def total(self) -> float:
        return float(np.clip(
            self.semantic + self.skills + self.field + self.recency + self.location + self.eligibility
            + self.extras + self.feedback + self.dream, 0, 100))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["total"] = round(self.total, 1)
        return d


def similarity(resume_vecs: np.ndarray, job_vecs: np.ndarray, top_k: int = 6) -> float:
    sims = resume_vecs @ job_vecs.T
    flat = np.sort(sims.ravel())[::-1]
    return float(flat[: min(top_k, flat.size)].mean())


def age_in_days(posted: str | None, today: date | None = None) -> int | None:
    try:
        d = date.fromisoformat(str(posted)[:10])
    except (TypeError, ValueError):
        return None
    return max(0, ((today or date.today()) - d).days)


def recency_points(age: int | None) -> float:
    if age is None:
        return float(RECENCY_UNKNOWN)
    if age <= RECENCY_FULL_DAYS:
        return 15.0
    return round(15 * 0.5 ** ((age - RECENCY_FULL_DAYS) / RECENCY_HALF_LIFE), 1)


def score_job(
    *,
    raw_sim: float,
    has_description: bool,
    title: str,
    text: str,
    fields: list[str],
    loc_bucket: str,
    term: str,
    profile: dict,
    feedback: float = 0.0,
    dream: bool = False,
    posted: str | None = None,
    deadline: str | None = None,
    filter_note: str = "",
    today: date | None = None,
) -> Parts:
    today = today or date.today()
    p = Parts(raw_similarity=round(raw_sim, 4), limited_info=not has_description)

    # --- how well it fits you (60)
    lo, hi = (SIM_LOW, SIM_HIGH) if has_description else (SIM_LOW_TITLE_ONLY, SIM_HIGH_TITLE_ONLY)
    p.semantic = round(35 * float(np.clip((raw_sim - lo) / (hi - lo), 0, 1)), 1)

    skills = matched_skills(text, aliases_for(profile.get("skills") or [], profile.get("custom_skills")))
    p.matched_skills = skills
    if has_description:
        p.skills = round(15 * min(1.0, len(skills) / 6), 1)
    else:
        # No description to read: neutral base, plus credit for skills named in the title.
        p.skills = round(min(15.0, 5 + 3 * len(skills)), 1)

    weights = profile.get("fields", {})
    w = max((float(weights.get(f, 0)) for f in fields), default=0)
    mine = [f for f in fields if float(weights.get(f, 0)) > 0]
    combo = len(mine) >= 2 and profile.get("bonus", {}).get("combo_roles", True)
    p.field = round(min(10.0, 8 * w + (2 if combo else 0)), 1)

    # --- how new it is (15)
    p.age_days = age_in_days(posted, today)
    p.recency = recency_points(p.age_days)

    # --- where it is (10)
    p.location = float(LOCATION_POINTS.get(loc_bucket, 6))

    # --- whether you can apply (10)
    notes, elig = [], 10.0
    wants_term = profile.get("term") and "internship" in (profile.get("job_types") or [])
    if wants_term and term == "unconfirmed":
        elig -= 3
        notes.append("term not stated")
    if filter_note:                       # a dream-company posting that misses one of your settings
        elig -= 6
        notes.append(filter_note)
    if deadline and str(deadline)[:10] < today.isoformat():
        elig = 0
        notes.append(f"deadline passed ({str(deadline)[:10]})")
    p.eligibility = max(0.0, elig)
    p.eligibility_notes = notes

    # --- extras (5)
    low = text.lower()
    extras = 0
    if any(str(k).lower() in low for k in profile.get("bonus", {}).get("background_keywords") or []):
        extras += 3
    if any(k.lower() in low for k in catalog().program_keywords):
        extras += 2
    p.extras = float(min(5, extras))

    p.feedback = round(float(np.clip(feedback, -10, 10)), 1)
    p.dream = 10.0 if dream else 0.0
    return p
