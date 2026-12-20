"""Optional Claude pass on the top matches: why it fits, what's missing, what to highlight.

Only your resume (with name, email, phone and links removed) and the job posting are sent, and only
to the Anthropic API. Off when no credentials exist: run `ant auth login`, or set ANTHROPIC_API_KEY in .env.
"""
from __future__ import annotations

import logging

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

SYSTEM = """You help a job seeker decide which postings to apply to.
You get their resume, what they are looking for, and one job posting. Judge fit honestly: say plainly when a role is a stretch.
Keep every field short and concrete, tied to specific resume items and posting requirements.
Write in plain, encouraging English addressed to the job seeker as "you"."""


class FitNote(BaseModel):
    fit_rating: int = Field(description="1 (poor fit) to 5 (excellent fit)")
    why_fits: str = Field(description="2-3 sentences on why this role fits or doesn't fit the job seeker")
    missing_skills: list[str] = Field(description="Up to 4 skills or requirements the posting asks for that the resume doesn't show")
    highlight: list[str] = Field(description="Up to 3 resume items to put first when applying to this role")


class ClaudeReviewer:
    def __init__(self, model: str, effort: str, resume_text: str, looking_for: str) -> None:
        import anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()   # picks up ANTHROPIC_API_KEY or an `ant auth login` profile
        self.model = model
        self.effort = effort
        # Stable prefix (instructions + resume) is cached, so each extra job only pays for the job text.
        self.system = [
            {"type": "text", "text": SYSTEM},
            {"type": "text", "text": f"<looking_for>\n{looking_for}\n</looking_for>\n<resume>\n{resume_text}\n</resume>",
             "cache_control": {"type": "ephemeral"}},
        ]

    def review(self, title: str, company: str, location: str, description: str) -> FitNote | None:
        posting = f"<posting>\nTitle: {title}\nCompany: {company}\nLocation: {location}\n\n{description[:12000] or '(no description available: judge from the title)'}\n</posting>"
        response = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort},
            output_format=FitNote,
            system=self.system,
            messages=[{"role": "user", "content": posting + "\n\nAssess this posting for me."}],
        )
        if response.stop_reason == "refusal":
            log.info("Claude declined to review %s / %s", company, title)
            return None
        return response.parsed_output


def looking_for(profile: dict) -> str:
    from finder.catalog import catalog

    cat = catalog()
    types = ", ".join(cat.job_types[t].label for t in profile.get("job_types") or [] if t in cat.job_types)
    fields = ", ".join(cat.fields[f].label for f, w in (profile.get("fields") or {}).items() if f in cat.fields and float(w) > 0)
    term = profile.get("term")
    where = ", ".join(profile.get("location", {}).get("preferred_cities") or profile.get("location", {}).get("countries") or [])
    parts = [f"Job types: {types or 'any'}", f"Fields: {fields or 'any'}"]
    if term:
        parts.append(f"Term: {term['season']} {term['year']}")
    if where:
        parts.append(f"Location: {where}")
    return "\n".join(parts)


def make_reviewer(profile: dict, settings: dict, resume_text: str) -> ClaudeReviewer | None:
    if not profile.get("claude_summaries", True):
        return None
    cfg = settings.get("llm", {})
    try:
        return ClaudeReviewer(cfg.get("model", "claude-opus-5-5"), cfg.get("effort", "medium"), resume_text, looking_for(profile))
    except Exception as e:
        log.info("Claude summaries off (%s)", e)
        return None
