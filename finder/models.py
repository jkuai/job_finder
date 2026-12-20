"""The normalized job posting every source produces."""
from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode


@dataclass
class Job:
    source: str
    company: str
    title: str
    url: str
    locations: list[str] = field(default_factory=list)
    description: str = ""
    posted: str | None = None          # ISO date
    deadline: str | None = None        # ISO date
    terms: list[str] = field(default_factory=list)   # e.g. ["Summer 2027"] when the source states it
    employment_type: str | None = None # e.g. "Intern" from the ATS
    workplace: str | None = None       # Remote / Hybrid / Onsite when the source states it
    degrees: list[str] = field(default_factory=list)
    category: str | None = None        # source's own category label, if any
    active: bool = True

    def __post_init__(self) -> None:
        self.company = clean_text(self.company)
        self.title = clean_text(self.title)
        self.url = clean_url(self.url)
        self.locations = list(dict.fromkeys(clean_text(l) for l in self.locations if l and clean_text(l)))

    @property
    def id(self) -> str:
        return hashlib.sha1(self.url.encode()).hexdigest()[:16]

    @property
    def location(self) -> str:
        return "; ".join(self.locations)


_TRACKING = {"utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "ref", "source", "gh_src", "lever-source"}


def clean_url(url: str) -> str:
    url = (url or "").strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in _TRACKING])
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), query, ""))


def clean_text(text: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(text or "")).strip()


_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</?(p|div|br|li|ul|ol|h[1-6]|tr)[^>]*>", re.I)


def html_to_text(raw: str | None) -> str:
    """Good-enough HTML to text for job descriptions (Greenhouse double-escapes its HTML)."""
    if not raw:
        return ""
    text = html.unescape(html.unescape(raw))
    text = _BLOCK.sub("\n", text)
    text = _TAG.sub(" ", text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()
