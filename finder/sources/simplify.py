"""SimplifyJobs Summer 2027 internship list (community-maintained, public on GitHub).

The repo publishes the README table's data as JSON, which is easier and sturdier than parsing markdown.
"""
from __future__ import annotations

from datetime import datetime, timezone

from finder.models import Job
from finder.sources.http import get_json

NAME = "simplify"
INTERN_URL = "https://raw.githubusercontent.com/SimplifyJobs/Summer{year}-Internships/dev/.github/scripts/listings.json"
NEWGRAD_URL = "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"


def parse(items: list[dict], min_posted: float = 0, year: int | None = None) -> list[Job]:
    jobs = []
    for it in items:
        if not it.get("is_visible", True):
            continue
        posted = it.get("date_posted") or 0
        terms = [t for t in it.get("terms", []) if t]
        if posted < min_posted and not (year and any(str(year) in t for t in terms)):
            continue
        jobs.append(
            Job(
                source=NAME,
                company=it.get("company_name", ""),
                title=it.get("title", ""),
                url=it.get("url", ""),
                locations=it.get("locations", []),
                posted=datetime.fromtimestamp(posted, timezone.utc).date().isoformat() if posted else None,
                terms=terms,
                degrees=it.get("degrees") or [],
                category=it.get("category"),
                active=bool(it.get("active", True)),
            )
        )
    return jobs


def fetch_internships(year: int) -> list[Job]:
    """The Summer <year> internship list. Postings from before May of the previous year are for an earlier summer."""
    data = get_json(INTERN_URL.format(year=year), timeout=90) or []
    return parse(data, datetime(year - 1, 5, 1, tzinfo=timezone.utc).timestamp(), year)


def fetch_new_grad() -> list[Job]:
    """New-grad / entry-level tech roles posted in the last ~8 months."""
    data = get_json(NEWGRAD_URL, timeout=90) or []
    cutoff = datetime.now(timezone.utc).timestamp() - 240 * 86400
    return parse(data, cutoff)
