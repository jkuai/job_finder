"""Run all hard filters on a job for one profile and explain the outcome."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from finder import dream as dreams
from finder.catalog import catalog
from finder.filters.rules import (
    LocationInfo,
    classify_location,
    degree_problem,
    excluded_title_word,
    is_senior,
    job_types_of,
    tag_fields,
    term_status,
    work_style_problem,
)
from finder.models import Job

_DEADLINE = re.compile(
    r"(?:deadline|apply by|applications? (?:close|due)|closing date)[^.\n]{0,25}?"
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+(20\d\d)",
    re.I,
)
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


@dataclass
class FilterResult:
    passed: bool
    reason: str = ""
    fields: list[str] = field(default_factory=list)
    job_types: list[str] = field(default_factory=list)
    term: str = "n/a"
    term_detail: str = ""
    location: LocationInfo | None = None
    dream: str | None = None


def find_deadline(job: Job) -> str | None:
    if job.deadline:
        return job.deadline[:10]
    m = _DEADLINE.search(job.description[:8000])
    if not m:
        return None
    month = _MONTHS.index(m.group(1).lower()[:3]) + 1
    return f"{int(m.group(3)):04d}-{month:02d}-{int(m.group(2)):02d}"


def apply_filters(job: Job, profile: dict) -> FilterResult:
    cat = catalog()
    wanted_types = set(profile.get("job_types") or [])
    types = job_types_of(job)
    fields = tag_fields(job)
    loc = classify_location(job, profile.get("location", {}))
    res = FilterResult(False, fields=fields, job_types=sorted(types), location=loc)

    term = profile.get("term")
    if term and "internship" in types:
        res.term, res.term_detail = term_status(job, term["season"], int(term["year"]), int(term.get("start_month") or 5))

    weights = profile.get("fields") or {}
    edu = profile.get("education") or {}
    if not job.active:
        res.reason = "posting closed"
    elif wanted_types and not (types & wanted_types):
        res.reason = "job type: " + ", ".join(cat.job_types[t].label for t in sorted(types) if t in cat.job_types)
    elif not profile.get("allow_senior") and is_senior(job.title) and "internship" not in types:
        res.reason = "senior role"
    elif (w := excluded_title_word(job.title, profile.get("exclude_title_words"))):
        res.reason = f"title contains '{w}'"
    elif not fields:
        res.reason = "field not recognized"
    elif weights and not any(float(weights.get(f, 0)) > 0 for f in fields):
        res.reason = "field: " + ", ".join(cat.fields[f].label for f in fields)
    elif res.term == "wrong":
        res.reason = res.term_detail
    elif (d := degree_problem(job, edu.get("level") or "Bachelor's", edu.get("graduation_year"),
                              bool(types & {"internship", "new_grad"}))):
        res.reason = d
    elif loc.bucket == "Excluded":
        res.reason = "location: " + loc.detail
    elif loc.bucket == "Unknown" and not profile.get("location", {}).get("keep_unknown_location", True):
        res.reason = "location not stated"
    elif (w := work_style_problem(loc, profile.get("location", {}).get("work_styles"))):
        res.reason = w
    else:
        res.passed = True

    # Dream companies: shown even when they miss the settings, with the miss kept as a heads-up.
    res.dream = dreams.match(job.company, dreams.names(profile))
    if res.dream and not res.passed and job.active:
        type_miss = res.reason.startswith("job type") or res.reason == "senior role"
        if not type_miss or profile.get("dream_all_job_types"):
            res.passed = True
    return res
