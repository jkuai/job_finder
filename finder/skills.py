"""Skill matching shared by resume auto-fill and scoring."""
from __future__ import annotations

import re

from finder.catalog import catalog

_cache: dict[str, re.Pattern] = {}


def _pattern(alias: str) -> re.Pattern:
    if alias not in _cache:
        if len(alias) <= 2:
            # Short aliases (C, R, JS) only count in capitals, and not as part of "R&D" or "C-suite".
            _cache[alias] = re.compile(r"(?<![\w+#&/-])" + re.escape(alias.upper()) + r"(?![\w+#&-])")
        else:
            _cache[alias] = re.compile(r"(?<![\w])" + re.escape(alias) + r"(?![\w])", re.I)
    return _cache[alias]


def aliases_for(skill_names: list[str], custom: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    """Skill name -> aliases. Catalog skills use the catalog's aliases; anything else matches its own name."""
    known = catalog().skills
    out = {}
    for name in skill_names:
        if custom and name in custom:
            out[name] = [str(a) for a in custom[name]]
        elif name in known:
            out[name] = [str(a) for a in known[name]["aliases"]]
        else:
            out[name] = [name.lower()]
    return out


def matched_skills(text: str, skills: dict[str, list[str]]) -> list[str]:
    return [name for name, aliases in skills.items() if any(_pattern(a).search(text) for a in aliases)]


def detect_skills(text: str) -> list[str]:
    """Catalog skills that appear in a resume."""
    all_skills = {name: [str(a) for a in s["aliases"]] for name, s in catalog().skills.items()}
    return matched_skills(text, all_skills)
