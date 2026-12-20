"""Public job-board APIs of Greenhouse, Lever and Ashby (all designed for public, automated reads).

Each `fetch_*` returns only intern/co-op-looking postings, to keep the database small.
`enrich()` fetches the full description for a list-sourced job whose URL is on one of these boards.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from finder.filters.rules import looks_like_type
from finder.models import Job, html_to_text
from finder.sources.http import get_json, pause

log = logging.getLogger(__name__)

# ------------------------------------------------------------------ Greenhouse

def _gh_job(slug: str, j: dict, company: str | None = None) -> Job:
    locs = [(j.get("location") or {}).get("name", "")]
    locs += [o.get("location") or o.get("name") for o in j.get("offices", []) if o.get("location") or o.get("name")]
    return Job(
        source="greenhouse",
        company=company or j.get("company_name") or slug,
        title=j.get("title", ""),
        url=j.get("absolute_url", ""),
        locations=list(dict.fromkeys(l for l in locs if l)),
        description=html_to_text(j.get("content")),
        posted=(j.get("first_published") or j.get("updated_at") or "")[:10] or None,
        deadline=(j.get("application_deadline") or None),
    )


def fetch_greenhouse(slug: str, wanted: set[str]) -> list[Job]:
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "true"})
    if not data:
        log.warning("greenhouse board not found: %s", slug)
        return []
    return [_gh_job(slug, j) for j in data.get("jobs", []) if looks_like_type(j.get("title", ""), None, wanted)]

# ------------------------------------------------------------------ Lever

def _lever_job(slug: str, j: dict) -> Job:
    cats = j.get("categories") or {}
    locs = cats.get("allLocations") or [cats.get("location")]
    parts = [j.get("descriptionPlain") or html_to_text(j.get("description"))]
    for lst in j.get("lists", []) or []:
        parts.append(lst.get("text", ""))
        parts.append(html_to_text(lst.get("content")))
    parts.append(j.get("additionalPlain") or "")
    created = j.get("createdAt")
    return Job(
        source="lever",
        company=slug,
        title=j.get("text", ""),
        url=j.get("hostedUrl", ""),
        locations=[l for l in locs if l],
        description="\n".join(p for p in parts if p),
        posted=datetime.fromtimestamp(created / 1000, timezone.utc).date().isoformat() if created else None,
        employment_type=cats.get("commitment"),
        workplace={"remote": "Remote", "hybrid": "Hybrid", "onsite": "Onsite"}.get(j.get("workplaceType", ""), None),
    )


def fetch_lever(slug: str, wanted: set[str]) -> list[Job]:
    data = get_json(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"})
    if not isinstance(data, list):
        log.warning("lever board not found: %s", slug)
        return []
    return [
        _lever_job(slug, j) for j in data
        if looks_like_type(j.get("text", ""), (j.get("categories") or {}).get("commitment"), wanted)
    ]

# ------------------------------------------------------------------ Ashby

_ashby_cache: dict[str, list[dict]] = {}


def _ashby_board(slug: str) -> list[dict]:
    if slug not in _ashby_cache:
        data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", params={"includeCompensation": "false"})
        _ashby_cache[slug] = (data or {}).get("jobs", []) if data else []
        if data is None:
            log.warning("ashby board not found: %s", slug)
    return _ashby_cache[slug]


def _ashby_job(slug: str, j: dict) -> Job:
    locs = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations", []) or []]
    workplace = j.get("workplaceType") or ("Remote" if j.get("isRemote") else None)
    return Job(
        source="ashby",
        company=slug,
        title=j.get("title", ""),
        url=j.get("jobUrl", ""),
        locations=[l for l in locs if l],
        description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
        posted=(j.get("publishedAt") or "")[:10] or None,
        employment_type=j.get("employmentType"),
        workplace=workplace,
    )


def fetch_ashby(slug: str, wanted: set[str]) -> list[Job]:
    return [
        _ashby_job(slug, j) for j in _ashby_board(slug)
        if j.get("isListed", True) and looks_like_type(j.get("title", ""), j.get("employmentType"), wanted)
    ]

# ------------------------------------------------------------------ all boards

FETCHERS = {"greenhouse": None, "lever": None, "ashby": None}   # filled in below


def fetch_boards(boards: list[tuple[str, str, str]], wanted: set[str]) -> list[Job]:
    """Specific boards [(kind, slug, display name)], e.g. dream companies. wanted=set() keeps every job type."""
    jobs: list[Job] = []
    for kind, slug, name in dict.fromkeys(boards):
        try:
            found = FETCHERS[kind](slug, wanted)
        except Exception as e:
            log.warning("%s/%s failed: %s", kind, slug, e)
            continue
        for j in found:
            if j.company.islower() or j.company == slug:
                j.company = name
        jobs.extend(found)
        pause()
    return jobs


def fetch(settings: dict, companies: dict, wanted: set[str]) -> list[Job]:
    """Every company board, keeping only postings of the job types some profile wants."""
    jobs: list[Job] = []
    sources = settings.get("sources", {})
    plan = [("greenhouse", fetch_greenhouse), ("lever", fetch_lever), ("ashby", fetch_ashby)]
    for kind, fn in plan:
        if not sources.get(kind, True):
            continue
        for slug in companies.get(kind, []):
            try:
                found = fn(slug, wanted)
                names = companies.get("names", {})
                for j in found:
                    if j.company.islower() or j.company == slug:
                        j.company = names.get(slug, slug.replace("-", " ").title())
                jobs.extend(found)
            except Exception as e:  # one broken board must not stop the run
                log.warning("%s/%s failed: %s", kind, slug, e)
            pause()
    return jobs

# ------------------------------------------------------------------ enrichment

_GH_URL = re.compile(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)")
_GH_FOR = re.compile(r"greenhouse\.io/embed/job_app\?.*for=([\w-]+).*token=(\d+)")
_LEVER_URL = re.compile(r"jobs\.lever\.co/([\w.-]+)/([0-9a-f-]{36})")
_ASHBY_URL = re.compile(r"jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]{36})")


def can_enrich(url: str) -> bool:
    return bool(_GH_URL.search(url) or _GH_FOR.search(url) or _LEVER_URL.search(url) or _ASHBY_URL.search(url))


def enrich(url: str) -> dict | None:
    """Return {'description', 'deadline', 'workplace', 'employment_type'} for a board URL, or None."""
    if m := (_GH_URL.search(url) or _GH_FOR.search(url)):
        j = get_json(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}")
        if j:
            return {"description": html_to_text(j.get("content")), "deadline": j.get("application_deadline")}
    elif m := _LEVER_URL.search(url):
        j = get_json(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}")
        if isinstance(j, dict) and j.get("text"):
            lj = _lever_job(m.group(1), j)
            return {"description": lj.description, "workplace": lj.workplace, "employment_type": lj.employment_type}
    elif m := _ASHBY_URL.search(url):
        from urllib.parse import unquote
        slug = unquote(m.group(1))
        for j in _ashby_board(slug):
            if j.get("id") == m.group(2):
                aj = _ashby_job(slug, j)
                return {"description": aj.description, "workplace": aj.workplace, "employment_type": aj.employment_type}
    return None


FETCHERS.update(greenhouse=fetch_greenhouse, lever=fetch_lever, ashby=fetch_ashby)
