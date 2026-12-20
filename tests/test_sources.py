"""Source adapters parse sample payloads shaped like the real APIs (no network)."""
from finder.models import clean_url, html_to_text
from finder.pipeline import norm_company, norm_title
from finder.skills import aliases_for, matched_skills
from finder.sources import adzuna, ats, canada_list, simplify


def test_simplify_parse():
    items = [
        {"company_name": "Acme", "title": "SWE Intern", "url": "https://a.test/j?utm_source=Simplify&ref=Simplify",
         "locations": ["Toronto, ON, Canada"], "terms": ["Summer 2027"], "active": True, "is_visible": True,
         "date_posted": 1790000000, "degrees": ["Bachelor's"], "category": "Software"},
        {"company_name": "Old", "title": "Intern", "url": "https://b.test", "terms": ["N/A"], "date_posted": 1600000000},
        {"company_name": "Hidden", "title": "Intern", "url": "https://c.test", "is_visible": False, "date_posted": 1790000000},
    ]
    jobs = simplify.parse(items, min_posted=1780000000, year=2027)
    assert len(jobs) == 1
    assert jobs[0].url == "https://a.test/j" and jobs[0].terms == ["Summer 2027"]


def test_canada_list_parse():
    md = """
| Company | Role | Location | Apply | Date Posted |
|--------|------|----------|:-----:|--------------|
| **Clio** | Software Co-op (Summer 2027) | Vancouver, BC | [![Apply](https://img.shields.io/x)](https://jobs.test/1) | Dec 17, 2026 |
| ↳ | Data Co-op | Toronto, ON | Closed🔒 | Dec 16, 2026 |
"""
    jobs = canada_list.parse(md)
    assert [j.company for j in jobs] == ["Clio", "Clio"]
    assert jobs[0].url == "https://jobs.test/1" and jobs[0].active and jobs[0].posted == "2026-12-17"
    assert not jobs[1].active


def test_greenhouse_job():
    j = ats._gh_job("acme", {"title": "UX Intern", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1",
                             "location": {"name": "Vancouver"}, "content": "&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;",
                             "first_published": "2026-10-01T00:00:00-04:00", "company_name": "Acme"})
    assert j.description == "Hello & welcome" and j.posted == "2026-10-01" and j.locations == ["Vancouver"]


def test_lever_and_ashby_jobs():
    lj = ats._lever_job("acme", {"text": "Dev Co-op", "hostedUrl": "https://jobs.lever.co/acme/x",
                                 "categories": {"location": "Vancouver", "commitment": "Co-op"},
                                 "descriptionPlain": "About", "lists": [{"text": "You", "content": "<li>React</li>"}],
                                 "createdAt": 1790000000000, "workplaceType": "hybrid"})
    assert lj.employment_type == "Co-op" and lj.workplace == "Hybrid" and "React" in lj.description
    aj = ats._ashby_job("acme", {"title": "ML Intern", "jobUrl": "https://jobs.ashbyhq.com/acme/1", "location": "Toronto",
                                 "secondaryLocations": [{"location": "Vancouver"}], "employmentType": "Intern",
                                 "descriptionPlain": "Text", "publishedAt": "2026-11-01T00:00:00Z"})
    assert aj.locations == ["Toronto", "Vancouver"] and aj.posted == "2026-11-01"


def test_enrich_url_detection():
    assert ats.can_enrich("https://job-boards.greenhouse.io/figma/jobs/5551234")
    assert ats.can_enrich("https://jobs.lever.co/acme/0a1b2c3d-0000-1111-2222-333344445555")
    assert ats.can_enrich("https://jobs.ashbyhq.com/cohere/0a1b2c3d-0000-1111-2222-333344445555")
    assert not ats.can_enrich("https://acme.wd1.myworkdayjobs.com/x")


def test_adzuna_parse():
    jobs = adzuna.parse([{"title": "<strong>UX</strong> Intern", "company": {"display_name": "Acme"},
                          "location": {"display_name": "Vancouver, British Columbia"}, "redirect_url": "https://adz.test/1",
                          "description": "Snippet", "created": "2026-12-01T00:00:00Z"}])
    assert jobs[0].title == "UX Intern" and jobs[0].posted == "2026-12-01"


def test_helpers():
    assert clean_url("https://a.test/x/?utm_source=y&id=3") == "https://a.test/x?id=3"
    assert html_to_text("<p>a</p><p>b</p>") == "a\n\nb"
    assert norm_company("Neo Financial Inc.") == norm_company("neofinancial")
    assert norm_title("Software Engineer Intern (Summer 2027)") == norm_title("Software Engineer Intern - Summer 2027")
    skills = aliases_for(["React", "C/C++", "Python"])
    assert matched_skills("Experience with React and C++; R&D team", skills) == ["React", "C/C++"]
    assert matched_skills("C-suite stakeholders", skills) == []


def test_custom_skill_aliases():
    skills = aliases_for(["Social media", "Pottery"], {"Pottery": ["ceramics"]})
    assert matched_skills("Love TikTok and ceramics", skills) == ["Social media", "Pottery"]
