"""Decides which sources to fetch for the current set of profiles.

To add a source: write a module whose fetch function returns list[Job], then add a step in plan().
"""
from __future__ import annotations

from typing import Callable

from finder import dream
from finder.models import Job
from finder.sources import adzuna, ats, canada_list, simplify

Step = tuple[str, Callable[[], list[Job]]]


def plan(settings: dict, companies: dict, profiles: list[dict]) -> list[Step]:
    on = settings.get("sources", {})
    types = {t for p in profiles for t in p.get("job_types") or []}
    countries = {c for p in profiles for c in p.get("location", {}).get("countries") or []}
    years = sorted({int(p["term"]["year"]) for p in profiles if p.get("term") and "internship" in (p.get("job_types") or [])})
    steps: list[Step] = []

    if on.get("simplify", True):
        for y in years:
            steps.append((f"simplify internships {y}", lambda y=y: simplify.fetch_internships(y)))
        if types & {"new_grad", "full_time"}:
            steps.append(("simplify new grad", simplify.fetch_new_grad))
    if on.get("canada_list", True) and "Canada" in countries:
        for y in years:
            steps.append((f"canada list {y}", lambda y=y: canada_list.fetch(y)))
    if any(on.get(k, True) for k in ("greenhouse", "lever", "ashby")):
        steps.append(("company boards", lambda: ats.fetch(settings, companies, types)))
    # Dream companies' own boards (skipping ones already in companies.yaml).
    listed = {(k, s) for k in ("greenhouse", "lever", "ashby") for s in companies.get(k, [])}
    boards = [b for p in profiles for b in dream.boards(p) if (b[0], b[1]) not in listed]
    if boards:
        every_type = any(p.get("dream_all_job_types") for p in profiles)
        steps.append(("dream company boards", lambda: ats.fetch_boards(boards, set() if every_type else types)))
    if on.get("adzuna", True):
        queries = list(dict.fromkeys(q for p in profiles for q in adzuna.queries_for(p)))
        if queries:
            steps.append(("adzuna", lambda: adzuna.fetch(queries)))
    return steps
