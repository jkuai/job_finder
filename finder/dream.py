"""Dream companies: postings from these companies are shown even when they miss your other settings.

Each profile keeps a list like [{"name": "Figma", "board": "greenhouse:figma"}]. `board` is optional;
when set, that company's public job board is fetched on every refresh.
"""
from __future__ import annotations

import re

from finder.sources.http import session

_BOARD_URL = [
    ("greenhouse", re.compile(r"greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)", re.I)),
    ("lever", re.compile(r"jobs\.lever\.co/([\w.-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([^/?#\s]+)", re.I)),
]
KINDS = ("greenhouse", "lever", "ashby")


def parse_board(text: str | None) -> tuple[str, str] | None:
    """'greenhouse:figma' or a careers-page link -> ('greenhouse', 'figma')."""
    text = str(text or "").strip()
    if not text or text.lower() in ("nan", "none"):
        return None
    if ":" in text and text.split(":", 1)[0].lower() in KINDS:
        kind, slug = text.split(":", 1)
        return kind.lower(), slug.strip()
    for kind, pat in _BOARD_URL:
        if m := pat.search(text):
            return kind, m.group(1)
    return None


def _slug_guesses(name: str) -> list[str]:
    low = name.lower().strip()
    words = re.findall(r"[a-z0-9]+", low)
    return list(dict.fromkeys(["".join(words), "-".join(words), words[0] if words else low]))


def probe(name: str) -> tuple[str, str] | None:
    """Look for a public Greenhouse / Lever / Ashby board under the obvious slugs for a company name."""
    s = session()
    for slug in _slug_guesses(name):
        try:
            r = s.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}", timeout=10)
            if r.status_code == 200:
                board_name = (r.json() or {}).get("name", "")
                if norm(board_name) == norm(name) or not board_name:
                    return "greenhouse", slug
            r = s.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json", "limit": 1}, timeout=10)
            if r.status_code == 200 and isinstance(r.json(), list):
                return "lever", slug
            r = s.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=10)
            if r.status_code == 200:
                return "ashby", slug
        except Exception:
            continue
    return None


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def names(profile: dict) -> list[str]:
    return [d["name"] for d in profile.get("dream_companies") or [] if d.get("name")]


def match(company: str, dream_names: list[str]) -> str | None:
    """The dream company this posting's company is, if any. Whole-word match: 'Meta' matches 'Meta Platforms', not 'Metabase'."""
    low = (company or "").lower()
    squashed = norm(company)
    for name in dream_names:
        n = name.lower().strip()
        if not n:
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", low) or norm(name) == squashed:
            return name
    return None


def boards(profile: dict) -> list[tuple[str, str, str]]:
    """[(kind, slug, display name)] for a profile's dream companies that have a known board."""
    out = []
    for d in profile.get("dream_companies") or []:
        if parsed := parse_board(d.get("board")):
            out.append((parsed[0], parsed[1], d.get("name") or parsed[1]))
    return out
