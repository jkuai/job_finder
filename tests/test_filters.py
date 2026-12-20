import copy

from finder.filters import apply_filters, find_deadline
from finder.filters.rules import (
    classify_location, countries_in, degree_problem, detect_workplace, is_senior, job_types_of, tag_fields, term_status,
)
from finder.models import Job
from finder.profiles import DEFAULTS

STUDENT = copy.deepcopy(DEFAULTS) | {
    "id": "t", "job_types": ["internship"], "term": {"season": "Summer", "year": 2027, "start_month": 5},
    "education": {"level": "Bachelor's", "graduation_year": 2028},
    "fields": {"software": 1.0, "data_ai": 1.0, "ux_design": 1.0},
}
STUDENT["location"] = {"countries": ["Canada"], "preferred_cities": ["Vancouver"], "work_styles": ["Onsite", "Hybrid", "Remote"],
                       "keep_unknown_location": True}

MARKETER = copy.deepcopy(DEFAULTS) | {
    "id": "m", "job_types": ["new_grad", "full_time"], "term": None,
    "education": {"level": "Bachelor's", "graduation_year": 2026}, "fields": {"marketing": 1.0, "sales": 0.5},
}
MARKETER["location"] = {"countries": ["United States"], "preferred_cities": ["New York"], "work_styles": ["Remote"],
                        "keep_unknown_location": True}


def job(title="Software Engineer Intern", locations=("Vancouver, BC, Canada",), **kw):
    return Job(source="test", company="Acme", title=title, url="https://x.test/1", locations=list(locations), **kw)


def test_job_types():
    assert job_types_of(job("Software Developer Co-op")) == {"internship"}
    assert job_types_of(job("Data Analyst", employment_type="Intern")) == {"internship"}
    assert job_types_of(job("Data Analyst", description="This internship runs for 4 months.")) == {"internship"}
    assert job_types_of(job("Marketing Coordinator")) == {"full_time"}
    assert job_types_of(job("Junior Brand Associate")) == {"new_grad", "full_time"}
    assert "part_time" in job_types_of(job("Part-time Social Media Assistant"))
    assert "contract" in job_types_of(job("Content Writer (Contract)"))
    assert is_senior("Senior Marketing Manager") and not is_senior("Marketing Coordinator")


def test_term():
    assert term_status(job("SWE Intern (Summer 2027)"), "Summer", 2027, 5)[0] == "confirmed"
    assert term_status(job(terms=["Summer 2027"]), "Summer", 2027, 5)[0] == "confirmed"
    assert term_status(job("SWE Co-op (Fall 2026)"), "Summer", 2027, 5)[0] == "wrong"
    assert term_status(job(terms=["Winter 2027"]), "Summer", 2027, 5)[0] == "wrong"
    assert term_status(job(), "Summer", 2027, 5)[0] == "unconfirmed"
    assert term_status(job(description="An 8-month co-op starting May 2027."), "Summer", 2027, 5)[0] == "confirmed"
    assert term_status(job("Co-op, Spring/Summer 2027"), "Summer", 2027, 5)[0] == "confirmed"
    assert term_status(job("Co-op (Fall 2027)"), "Fall", 2027, 9)[0] == "confirmed"


def test_fields():
    assert set(tag_fields(job("UX Engineer Intern"))) == {"ux_design", "software"}
    assert tag_fields(job("Product Design Intern")) == ["ux_design"]
    assert "data_ai" in tag_fields(job("Machine Learning Intern"))
    assert tag_fields(job("Digital Design Engineer Intern")) == ["hardware"]
    assert "software" not in tag_fields(job("ASIC Design Verification Intern"))
    assert "software" in tag_fields(job("Embedded Software Intern"))
    assert tag_fields(job("Product Management Intern")) == ["product_management"]
    assert "marketing" in tag_fields(job("Social Media Marketing Intern"))
    assert "marketing" not in tag_fields(job("Content Design Intern"))
    assert "finance" in tag_fields(job("Financial Analyst Co-op"))
    assert tag_fields(job("Geographic Information Systems Intern")) == []
    assert "graphic_design" in tag_fields(job("Graphic Design Intern"))
    assert tag_fields(job("Sales Development Representative")) == ["sales"]


def test_countries_and_location():
    assert countries_in("Vancouver, WA") == ["United States"]
    assert countries_in("Vancouver, BC") == ["Canada"]
    assert countries_in("Michigan") == ["United States"]
    assert countries_in("London, UK") == ["United Kingdom"]
    assert countries_in("Toronto") == ["Canada"]
    loc = STUDENT["location"]
    assert classify_location(job(), loc).bucket == "Preferred city"
    assert classify_location(job(locations=["Toronto, ON"]), loc).bucket == "Canada"
    assert classify_location(job(locations=["Remote in Canada"]), loc).bucket == "Remote"
    assert classify_location(job(locations=["Remote in USA"]), loc).bucket == "Excluded"
    assert classify_location(job(locations=["SF"]), loc).bucket == "Excluded"
    assert classify_location(job(locations=["New York, NY", "Toronto, ON"]), loc).bucket == "Canada"
    assert classify_location(job(locations=[]), loc).bucket == "Unknown"
    us = MARKETER["location"]
    assert classify_location(job(locations=["Remote - US"]), us).bucket == "Remote"
    assert classify_location(job(locations=["Brooklyn, New York, NY"]), us).bucket == "Preferred city"


def test_work_style():
    assert detect_workplace(job(workplace="hybrid")) == "Hybrid"
    assert detect_workplace(job(locations=["Remote - Canada"])) == "Remote"
    assert detect_workplace(job(description="This is a hybrid role, 3 days a week in office.")) == "Hybrid"
    assert detect_workplace(job()) == "Unknown"


def test_degree():
    assert degree_problem(job(degrees=["Master's", "PhD"]), "Bachelor's", 2028, True)
    assert degree_problem(job(degrees=["Master's", "PhD"]), "Master's", 2028, True) is None
    assert degree_problem(job(degrees=["Bachelor's", "Master's"]), "Bachelor's", 2028, True) is None
    assert degree_problem(job("PhD Research Intern"), "Bachelor's", 2028, True)
    assert degree_problem(job(description="Must be graduating in December 2026."), "Bachelor's", 2028, True)
    assert degree_problem(job(description="Graduating between 2027 and 2029."), "Bachelor's", 2028, True) is None


def test_apply_filters_student():
    assert apply_filters(job("Frontend Developer Intern (Summer 2027)"), STUDENT).passed
    assert "job type" in apply_filters(job("Software Engineer"), STUDENT).reason
    assert "field" in apply_filters(job("Marketing Intern"), STUDENT).reason
    assert not apply_filters(job(active=False), STUDENT).passed


def test_apply_filters_marketer():
    remote = ["Remote - United States"]
    assert apply_filters(job("Marketing Coordinator", locations=remote), MARKETER).passed
    assert apply_filters(job("Senior Marketing Manager", locations=remote), MARKETER).reason == "senior role"
    assert "job type" in apply_filters(job("Marketing Intern", locations=remote), MARKETER).reason
    assert apply_filters(job("Brand Associate", locations=["New York, NY"], workplace="onsite"), MARKETER).reason == "onsite role"
    assert apply_filters(job("Brand Associate", locations=["Austin, TX"]), MARKETER).reason == "not remote"


def test_deadline():
    assert find_deadline(job(description="Application deadline: January 15, 2027.")) == "2027-01-15"


def test_dream_companies():
    from finder.dream import match, parse_board

    dreamer = copy.deepcopy(STUDENT) | {"dream_companies": [{"name": "Figma", "board": None}]}
    us = job("Software Engineer Intern (Summer 2027)", locations=["San Francisco, CA"])
    us.company = "Figma"
    assert not apply_filters(us, STUDENT).passed
    res = apply_filters(us, dreamer)
    assert res.passed and res.dream == "Figma" and res.reason.startswith("location")
    full_time = job("Software Engineer", locations=["San Francisco, CA"])
    full_time.company = "Figma"
    assert not apply_filters(full_time, dreamer).passed                      # other job types stay hidden…
    assert apply_filters(full_time, dreamer | {"dream_all_job_types": True}).passed   # …unless asked for
    assert match("Meta Platforms", ["Meta"]) == "Meta" and match("Metabase", ["Meta"]) is None
    assert parse_board("https://jobs.lever.co/spotify/abc") == ("lever", "spotify")
    assert parse_board("greenhouse:figma") == ("greenhouse", "figma") and parse_board("nan") is None


def test_ranking_prefers_new_eligible_nearby():
    from datetime import date

    from finder.scoring.score import recency_points, score_job

    today = date(2026, 12, 19)
    base = dict(raw_sim=0.4, has_description=True, title="SWE Intern", text="SWE Intern python react",
                fields=["software"], term="confirmed", profile=STUDENT | {"skills": ["Python", "React"]}, today=today)
    new = score_job(**base, loc_bucket="Preferred city", posted="2026-12-18").total
    old = score_job(**base, loc_bucket="Preferred city", posted="2026-08-01").total
    far = score_job(**base, loc_bucket="Canada", posted="2026-12-18").total
    unconfirmed = score_job(**(base | {"term": "unconfirmed"}), loc_bucket="Preferred city", posted="2026-12-18").total
    expired = score_job(**base, loc_bucket="Preferred city", posted="2026-12-18", deadline="2026-12-01").total
    assert new > old and new > far and new > unconfirmed > expired
    assert recency_points(0) == 15 and recency_points(33) == 7.5
