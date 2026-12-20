"""Loads catalog.yaml (fields, job types, countries, skills) and compiles its patterns once."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

import yaml

from finder.config import ROOT

CATALOG_PATH = ROOT / "catalog.yaml"


@dataclass
class FieldDef:
    id: str
    label: str
    icon: str
    title: list[re.Pattern]
    weak: list[re.Pattern]
    exclude_patterns: list[re.Pattern]
    exclude_fields: list[str]
    categories: set[str]
    search: list[str]


@dataclass
class JobTypeDef:
    id: str
    label: str
    title: list[re.Pattern]
    employment: list[re.Pattern]
    description: list[re.Pattern]
    uses_term: bool = False
    default_when_unmarked: bool = False


@dataclass
class CountryDef:
    name: str
    adzuna: str | None
    explicit: list[re.Pattern]       # country names and state/province patterns
    cities: list[str]
    city_patterns: list[re.Pattern] = field(default_factory=list)


@dataclass
class Catalog:
    fields: dict[str, FieldDef]
    job_types: dict[str, JobTypeDef]
    senior: list[re.Pattern]
    degrees: list[str]
    countries: dict[str, CountryDef]
    skills: dict[str, dict]
    program_keywords: list[str]
    raw: dict

    def field_label(self, fid: str) -> str:
        f = self.fields.get(fid)
        return f"{f.icon} {f.label}" if f else fid


def _c(patterns, flags=re.I) -> list[re.Pattern]:
    return [re.compile(p, flags) for p in (patterns or [])]


def _city_pattern(city: str) -> re.Pattern:
    # Short all-caps abbreviations (SF, LA, NYC) must match exactly; names match case-insensitively.
    if len(city) <= 3 and city.isupper():
        return re.compile(r"(?<![A-Za-z])" + re.escape(city) + r"(?![A-Za-z])")
    return re.compile(r"(?<![A-Za-z])" + re.escape(city) + r"(?![A-Za-z])", re.I)


@lru_cache(maxsize=1)
def catalog() -> Catalog:
    raw = yaml.safe_load(CATALOG_PATH.read_text())
    field_ids = set(raw["fields"])
    fields = {}
    for fid, f in raw["fields"].items():
        excl = f.get("exclude", []) or []
        fields[fid] = FieldDef(
            id=fid, label=f["label"], icon=f.get("icon", ""),
            title=_c(f.get("title")), weak=_c(f.get("weak")),
            exclude_patterns=_c([e for e in excl if e not in field_ids]),
            exclude_fields=[e for e in excl if e in field_ids],
            categories={c.lower() for c in f.get("categories", []) or []},
            search=f.get("search", []) or [],
        )
    job_types = {
        jid: JobTypeDef(
            id=jid, label=j["label"], title=_c(j.get("title")), employment=_c(j.get("employment")),
            description=_c(j.get("description")), uses_term=bool(j.get("uses_term")),
            default_when_unmarked=bool(j.get("default_when_unmarked")),
        )
        for jid, j in raw["job_types"].items()
    }
    countries = {}
    for name, c in raw["countries"].items():
        # Province/state codes like "BC" or ", WA" are case-sensitive; names are not.
        explicit = []
        for p in (c.get("aliases") or []) + (c.get("regions") or []):
            sensitive = bool(re.search(r"\\b[A-Z]{2,3}", p)) or p.startswith(",")
            explicit.append(re.compile(p, 0 if sensitive else re.I))
        cities = [str(x) for x in c.get("cities") or []]
        countries[name] = CountryDef(name, c.get("adzuna"), explicit, cities, [_city_pattern(x) for x in cities])
    return Catalog(
        fields=fields, job_types=job_types, senior=_c(raw["seniority"]["senior"]), degrees=raw["degrees"],
        countries=countries, skills=raw["skills"], program_keywords=raw.get("program_keywords", []), raw=raw,
    )


def all_cities() -> list[tuple[str, str]]:
    """[(city, country)] for the profile editor."""
    return [(city, c.name) for c in catalog().countries.values() for city in c.cities]
