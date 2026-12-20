"""Canadian Tech Internships 2027 (community-maintained markdown table on GitHub)."""
from __future__ import annotations

import re
from datetime import datetime

from finder.models import Job
from finder.sources.http import get_text

NAME = "canada_list"
URL = "https://raw.githubusercontent.com/negarprh/Canadian-Tech-Internships-{year}/main/README.md"
_LINK = re.compile(r"\]\((https?://[^)\s]+)\)")


def _split_row(line: str) -> list[str]:
    # Rows look like: | Company | Role | Location | [![Apply](badge)](url) | Dec 18, 2026 |
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    return cells


def parse(markdown: str) -> list[Job]:
    jobs: list[Job] = []
    company = ""
    header_seen = False
    for line in markdown.splitlines():
        if not line.startswith("|"):
            continue
        cells = _split_row(line)
        if cells and cells[0].lower() == "company":
            header_seen = True
            continue
        if not header_seen or set(line) <= set("|-: "):
            continue
        if len(cells) < 5:
            continue
        name, role, location, apply, date = cells[:5]
        name = re.sub(r"\*\*|\[|\]\([^)]*\)", "", name).strip()
        if name and name != "↳":
            company = name
        links = _LINK.findall(apply)
        closed = "closed" in apply.lower() or not links
        url = links[-1] if links else ""
        try:
            posted = datetime.strptime(date.strip(), "%b %d, %Y").date().isoformat()
        except ValueError:
            posted = None
        jobs.append(
            Job(
                source=NAME,
                company=company,
                title=role,
                url=url or f"canada-list://{company}/{role}",
                locations=[l.strip() for l in re.split(r"<br\s*/?>|;", location) if l.strip().strip(",")],
                posted=posted,
                active=not closed,
            )
        )
    return jobs


def fetch(year: int) -> list[Job]:
    return parse(get_text(URL.format(year=year), timeout=60))
