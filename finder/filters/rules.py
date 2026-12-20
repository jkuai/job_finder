"""Hard filters and tagging, driven by catalog.yaml and the person's profile.

Every check returns plain values so it is easy to test and to show *why* a job was hidden.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from finder.catalog import catalog
from finder.models import Job

# ---------------------------------------------------------------- job type and seniority

def job_types_of(job: Job) -> set[str]:
    """Which job types a posting is: internship, new_grad, full_time, part_time, contract (can be several)."""
    cat = catalog()
    title, emp, desc = job.title or "", job.employment_type or "", (job.description or "")[:4000]
    types = set()
    for jt in cat.job_types.values():
        if any(p.search(title) for p in jt.title) or (emp and any(p.search(emp) for p in jt.employment)):
            types.add(jt.id)
    if not types & {"internship", "part_time", "contract"}:
        for jt in cat.job_types.values():
            if jt.description and any(p.search(desc) for p in jt.description):
                types.add(jt.id)
    if not types & {"internship", "part_time", "contract"}:
        types |= {jt.id for jt in cat.job_types.values() if jt.default_when_unmarked}
    if "internship" in types:
        types -= {"full_time", "new_grad"}
    return types


def looks_like_type(title: str, employment_type: str | None, wanted: set[str]) -> bool:
    """Cheap pre-check used by sources so we only store postings someone might want."""
    if not wanted:
        return True
    return bool(job_types_of(Job(source="", company="", title=title, url="", employment_type=employment_type)) & wanted)


def is_senior(title: str) -> bool:
    return any(p.search(title or "") for p in catalog().senior)


def excluded_title_word(title: str, words: list[str]) -> str | None:
    low = (title or "").lower()
    for w in words or []:
        if re.search(r"(?<![a-z])" + re.escape(str(w).lower()) + r"(?![a-z])", low):
            return str(w)
    return None

# ---------------------------------------------------------------- term

_TERM = re.compile(r"\b(winter|spring|summer|fall|autumn)\s*(?:of\s*)?'?(20)?(2[4-9])\b|\b(20)?(2[4-9])\s*(winter|spring|summer|fall|autumn)\b", re.I)
_MONTH_START = re.compile(
    r"\b(?:start(?:ing|s)?|begin(?:ning|s)?|commenc\w*)\b[^.\n]{0,40}?\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(20\d\d)\b",
    re.I,
)
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def mentioned_terms(text: str) -> set[str]:
    """{'summer 2027', 'fall 2026', ...} found in free text."""
    found = set()
    for m in _TERM.finditer(text or ""):
        if m.group(1):
            season, yy = m.group(1).lower(), m.group(3)
        else:
            season, yy = m.group(6).lower(), m.group(5)
        season = "fall" if season == "autumn" else season
        found.add(f"{season} 20{yy}")
    return found


def term_status(job: Job, season: str, year: int, start_month: int) -> tuple[str, str]:
    """Return (status, detail). status is 'confirmed', 'unconfirmed' or 'wrong'."""
    want = f"{season.lower()} {year}"
    stated = {t.strip().lower() for t in job.terms if t and t.strip().upper() != "N/A"}
    text_terms = mentioned_terms(f"{job.title}\n{job.description[:6000]}")
    terms = stated | text_terms
    if want in terms:
        return "confirmed", want.title()
    for m in _MONTH_START.finditer(job.description[:6000]):
        month = _MONTHS.index(m.group(1).lower()[:3]) + 1
        if int(m.group(2)) == year and abs(month - start_month) <= 1:
            return "confirmed", f"starts {m.group(1).title()} {m.group(2)}"
    if stated:
        return "wrong", "term: " + ", ".join(sorted(t.title() for t in stated))
    if text_terms:
        return "wrong", "term: " + ", ".join(sorted(t.title() for t in text_terms))
    return "unconfirmed", "term not stated"

# ---------------------------------------------------------------- field

def tag_fields(job: Job) -> list[str]:
    """Catalog field ids this posting belongs to (several possible). Empty = no field recognized."""
    cat = catalog()
    title = job.title or ""
    says_software = re.search(r"software", title, re.I)

    def blocked(f) -> bool:
        if any(p.search(title) for p in f.exclude_patterns):
            return True
        for other in f.exclude_fields:
            if any(p.search(title) for p in cat.fields[other].title) and not says_software:
                return True
        return False

    hits = [f.id for f in cat.fields.values() if any(p.search(title) for p in f.title) and not blocked(f)]
    if not hits:
        hits = [f.id for f in cat.fields.values() if any(p.search(title) for p in f.weak) and not blocked(f)]
    if not hits and job.category:
        hits = [f.id for f in cat.fields.values() if job.category.lower() in f.categories and not blocked(f)]
    return hits

# ---------------------------------------------------------------- location and work style

_REMOTE = re.compile(r"\bremote\b|\banywhere\b|worldwide|\bglobal\b|work from home|\bwfh\b|distributed", re.I)
_REGIONS = {
    "north america": ["Canada", "United States"],
    "namer": ["Canada", "United States"],
    "americas": ["Canada", "United States"],
    "europe": ["United Kingdom", "Germany", "France", "Netherlands", "Ireland"],
    "emea": ["United Kingdom", "Germany", "France", "Netherlands", "Ireland"],
    "apac": ["Australia", "India", "Singapore"],
}
_OTHER_COUNTRIES = re.compile(
    r"\b(mexico|brazil|argentina|chile|colombia|peru|spain|portugal|italy|switzerland|austria|belgium|denmark|sweden|norway|finland|poland|"
    r"czech\w*|hungary|romania|bulgaria|greece|turkey|israel|uae|united arab emirates|saudi arabia|qatar|egypt|nigeria|kenya|south africa|"
    r"china|hong kong|taiwan|japan|south korea|korea|vietnam|thailand|malaysia|indonesia|philippines|pakistan|bangladesh|sri lanka|"
    r"new zealand|estonia|latvia|lithuania|ukraine|serbia|croatia|slovakia|slovenia|luxembourg|iceland|tokyo|shanghai|beijing|seoul|"
    r"tel aviv|dubai|madrid|barcelona|lisbon|milan|rome|zurich|stockholm|copenhagen|oslo|helsinki|warsaw|prague|vienna|brussels|"
    r"mexico city|são paulo|sao paulo|buenos aires|bogota|bogotá)\b",
    re.I,
)


def countries_in(loc: str) -> list[str]:
    """Countries a location string refers to. State/province codes win over city names (Vancouver, WA is the US)."""
    cat = catalog()
    found = [c.name for c in cat.countries.values() if any(p.search(loc) for p in c.explicit)]
    if found:
        return found
    for c in cat.countries.values():
        if any(p.search(loc) for p in c.city_patterns):
            return [c.name]
    if _OTHER_COUNTRIES.search(loc):
        return ["Other: " + _OTHER_COUNTRIES.search(loc).group(0).title()]
    return []


def detect_workplace(job: Job) -> str:
    """Remote / Hybrid / Onsite / Unknown, from the source's own field, the location, or the description."""
    stated = (job.workplace or "").strip().lower().replace("-", "")
    if stated in ("remote", "hybrid", "onsite", "on site", "inoffice"):
        return {"remote": "Remote", "hybrid": "Hybrid"}.get(stated, "Onsite")
    text = " ".join(job.locations) + " " + (job.title or "")
    if re.search(r"\bhybrid\b", text, re.I):
        return "Hybrid"
    if _REMOTE.search(text):
        return "Remote"
    desc = (job.description or "")[:6000]
    if re.search(r"\bhybrid (role|position|work|schedule|model|environment)|\b\d (days?|x) (a|per) week in (the )?office", desc, re.I):
        return "Hybrid"
    if re.search(r"\b(fully|100%) remote\b|\bthis (is a )?remote (role|position)|\bremote[- ]first\b", desc, re.I):
        return "Remote"
    if re.search(r"\b(on-?site|in[- ]office|in[- ]person) (role|position|5 days)|\bmust (work|be) (on-?site|in the office)", desc, re.I):
        return "Onsite"
    return "Unknown"


@dataclass
class LocationInfo:
    bucket: str               # "Preferred city", a country name, "Remote", "Unknown", "Excluded"
    workplace: str            # Remote / Hybrid / Onsite / Unknown
    detail: str = ""
    countries: list[str] = field(default_factory=list)


def classify_location(job: Job, prefs: dict) -> LocationInfo:
    allowed = set(prefs.get("countries") or [])
    styles = set(prefs.get("work_styles") or ["Onsite", "Hybrid", "Remote"])
    preferred = [str(c) for c in prefs.get("preferred_cities") or []]
    workplace = detect_workplace(job)
    locs = job.locations or []

    onsite_locs = [l for l in locs if not _REMOTE.search(l)]
    remote_locs = [l for l in locs if _REMOTE.search(l)]
    seen: list[str] = []

    for l in onsite_locs:
        cs = countries_in(l)
        seen += cs
        if allowed and not (set(cs) & allowed):
            continue
        if not allowed and not cs:
            continue
        if any(re.search(r"(?<![A-Za-z])" + re.escape(p) + r"(?![A-Za-z])", l, re.I) for p in preferred):
            return LocationInfo("Preferred city", workplace, l, cs)
    for l in onsite_locs:
        cs = countries_in(l)
        if cs and (not allowed or set(cs) & allowed):
            return LocationInfo(cs[0] if not allowed else next(c for c in cs if c in allowed), workplace, l, cs)

    if "Remote" in styles:
        for l in remote_locs or ([" ".join(locs)] if workplace == "Remote" else []):
            region = countries_in(l)
            for key, members in _REGIONS.items():
                if key in l.lower():
                    region += members
            if not region or not allowed or set(region) & allowed:
                return LocationInfo("Remote", "Remote", l.strip() or "remote", region)
        if workplace == "Remote" and not locs:
            return LocationInfo("Remote", "Remote", "remote, region not stated")

    if not locs:
        return LocationInfo("Unknown", workplace, "location not stated")
    if seen or remote_locs:
        where = ", ".join(dict.fromkeys(c.replace("Other: ", "") for c in seen)) or "a region you didn't pick"
        return LocationInfo("Excluded", workplace, ("remote in " if remote_locs and not seen else "") + where, seen)
    return LocationInfo("Unknown", workplace, "unrecognized place: " + locs[0])


def work_style_problem(loc: LocationInfo, styles: list[str]) -> str | None:
    styles = set(styles or ["Onsite", "Hybrid", "Remote"])
    if loc.workplace in ("Onsite", "Hybrid", "Remote") and loc.workplace not in styles:
        return f"{loc.workplace.lower()} role"
    if styles == {"Remote"} and loc.bucket != "Remote" and loc.workplace != "Remote":
        return "not remote"
    return None

# ---------------------------------------------------------------- degree / graduation

_GRAD = re.compile(r"graduat\w*[^.\n]{0,60}?\b(20\d\d)\b(?:[^.\n]{0,40}?\b(20\d\d)\b)?", re.I)
_TITLE_DEGREE = [("PhD", r"\b(phd|ph\.d|doctoral)\b"), ("Master's", r"\b(master'?s|msc|mba|m\.s\.)\b")]


def degree_problem(job: Job, level: str, grad_year: int | None, early_career: bool) -> str | None:
    order = catalog().degrees
    rank = order.index(level) if level in order else order.index("Bachelor's")
    if job.degrees:
        ranks = [order.index(d) for d in job.degrees if d in order]
        if ranks and min(ranks) > rank:
            return "needs " + " or ".join(job.degrees)
    for name, pat in _TITLE_DEGREE:
        if re.search(pat, job.title or "", re.I) and order.index(name) > rank:
            return f"for {name} students"
    if early_career and grad_year:
        for m in _GRAD.finditer(job.description[:6000]):
            years = [int(y) for y in m.groups() if y]
            if years and max(years) < grad_year - 1:
                return f"needs graduation by {max(years)}"
    return None
