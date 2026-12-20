"""Adzuna job search API, Canada endpoint. Needs a free key: https://developer.adzuna.com/signup"""
from __future__ import annotations

import logging

from finder.config import env
from finder.models import Job, html_to_text
from finder.sources.http import get_json, pause

log = logging.getLogger(__name__)
NAME = "adzuna"
TYPE_WORDS = {"internship": "intern", "new_grad": "entry level", "full_time": "", "part_time": "part time", "contract": "contract"}


def queries_for(profile: dict) -> list[tuple[str, str]]:
    """(country code, search text) pairs for one profile: its top fields x its job types x its countries."""
    from finder.catalog import catalog

    cat = catalog()
    codes = [cat.countries[c].adzuna for c in profile.get("location", {}).get("countries", []) if c in cat.countries]
    codes = [c for c in codes if c] or ["ca"]
    weights = profile.get("fields") or {}
    fields = [f for f, w in sorted(weights.items(), key=lambda kv: -float(kv[1])) if float(w) > 0 and f in cat.fields][:4]
    types = [t for t in profile.get("job_types") or ["full_time"] if t in TYPE_WORDS][:2]
    out = []
    for code in codes[:3]:
        for f in fields:
            for term in cat.fields[f].search[:3]:
                for t in types:
                    out.append((code, f"{term} {TYPE_WORDS[t]}".strip()))
    return list(dict.fromkeys(out))[:40]


def parse(results: list[dict]) -> list[Job]:
    jobs = []
    for r in results:
        jobs.append(
            Job(
                source=NAME,
                company=(r.get("company") or {}).get("display_name", ""),
                title=html_to_text(r.get("title")),
                url=r.get("redirect_url", ""),
                locations=[(r.get("location") or {}).get("display_name", "")],
                description=html_to_text(r.get("description")),   # Adzuna only gives a ~500-character snippet
                posted=(r.get("created") or "")[:10] or None,
                employment_type=r.get("contract_time"),
            )
        )
    return jobs


def fetch(queries: list[tuple[str, str]]) -> list[Job]:
    app_id, app_key = env("ADZUNA_APP_ID"), env("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        log.info("adzuna skipped: no ADZUNA_APP_ID / ADZUNA_APP_KEY in .env")
        return []
    jobs: list[Job] = []
    for code, q in queries:
        try:
            data = get_json(
                f"https://api.adzuna.com/v1/api/jobs/{code}/search/1",
                params={"app_id": app_id, "app_key": app_key, "what": q, "results_per_page": 50,
                        "max_days_old": 120, "content-type": "application/json"},
            )
            jobs.extend(parse((data or {}).get("results", [])))
        except Exception as e:
            log.warning("adzuna %s query %r failed: %s", code, q, e)
        pause(0.5)
    return jobs
