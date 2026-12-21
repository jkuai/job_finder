"""Job finder web app: streamlit run finder/ui/app.py  (or: python -m finder ui)

Anyone using this computer can create a profile from their resume, set what they're looking for,
and get their own ranked matches and application tracker.
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from finder import profiles, refresh, scheduler  # noqa: E402
from finder.config import env  # noqa: E402
from finder.ui import auth  # noqa: E402
from finder.catalog import catalog  # noqa: E402
from finder.storage import db  # noqa: E402

st.set_page_config(page_title="Job finder", page_icon="🔎", layout="wide")
st.markdown(
    """<style>
    /* palette gradient as a thin bar under the top bar */
    [data-testid="stHeader"] { border-bottom: 6px solid; border-image:
        linear-gradient(90deg, #f4e8c1, #a0c1b9, #70a0af, #706993, #331e38) 1; }
    [data-testid="stMetricValue"] { color: #706993; }
    </style>""",
    unsafe_allow_html=True,
)
CAT = catalog()
NEW = "➕ New profile"


USER = auth.current_user()          # None when running locally without sign-in
if USER:                            # always visible, even with the sidebar closed
    who, out = st.columns([6, 1], vertical_alignment="center")
    who.caption(f"Signed in as {USER}")
    if out.button("Log out", key="logout", width="stretch"):
        st.logout()


@st.cache_resource
def background_refresh():
    return scheduler.start(float(env("REFRESH_EVERY_HOURS") or 0))


background_refresh()


@st.cache_resource
def connection():
    return db.connect()


con = connection()


def show_refresh(pid: str, unscored: int) -> None:
    """Progress of this profile's background refresh, or how the last one ended."""
    task = refresh.get(pid)
    if task and task.active:
        if task.state == "waiting":
            st.info("⏳ Your refresh is in line. Another one is running and yours starts right after it. You can leave this page.")
        else:
            st.info(f"🔄 Refreshing… {task.lines[-1].strip()}\n\nYou can keep using the page or close it; this carries on.")
        return
    if st.session_state.get("watching") == pid:      # it finished while this page was open: show the new results
        st.session_state.pop("watching")
        st.rerun(scope="app")
    if task and task.state == "failed":
        st.error(f"The last refresh failed: {task.error}")
    if unscored:
        st.warning(f"{unscored} postings haven't been scored yet, because a refresh stopped partway.")
        if st.button("Score them now", type="primary"):
            refresh.start(pid, fetch=False)
            st.rerun(scope="app")


# ------------------------------------------------------------------ choose a profile
ids = profiles.list_profiles(owner=USER)
names = {pid: (profiles.load(pid).get("name") or pid) for pid in ids}
with st.sidebar:
    st.header("Profile")
    options = ids + [NEW]
    default = st.session_state.get("pid") if st.session_state.get("pid") in options else (ids[0] if ids else NEW)
    choice = st.selectbox("Whose search?", options, index=options.index(default), format_func=lambda p: names.get(p, p))
    st.session_state["pid"] = choice

# ------------------------------------------------------------------ new profile
if choice == NEW:
    st.title("🔎 Job finder")
    st.write(
        "Upload a resume and the app suggests what to look for: skills, fields, job type and location. "
        "You can change all of it afterwards. "
        + ("Only you can see your profile and resume." if USER else "Everything stays on this computer.")
    )
    with st.form("new_profile"):
        name = st.text_input("Your name (or a nickname)")
        upload = st.file_uploader("Resume", type=["pdf", "docx", "txt", "md"])
        go = st.form_submit_button("Create my profile", type="primary")
    if go:
        if not name or not upload:
            st.error("Add a name and a resume.")
        else:
            try:
                prof = profiles.create(name, upload.name, upload.getvalue(), owner=USER)
            except Exception as e:
                st.error(f"Couldn't read that resume: {e}")
            else:
                st.session_state["pid"] = prof["id"]
                st.session_state["just_created"] = True
                st.rerun()
    st.stop()

pid = choice
if not profiles.owned_by(pid, USER):      # never show someone else's profile
    st.session_state.pop("pid", None)
    st.stop()
prof = profiles.load(pid)

# ------------------------------------------------------------------ data
def load() -> pd.DataFrame:
    df = pd.read_sql_query(
        """SELECT j.id, j.company, j.title, j.url, j.location, j.posted, j.deadline, j.first_seen, j.sources, j.description,
                  m.loc_bucket, m.work_style, m.term_status, m.term_detail, m.fields, m.job_types, m.score, m.score_parts,
                  m.llm_json, m.filter_reason, m.dream, s.status, s.notes, s.applied_at
           FROM matches m JOIN jobs j ON j.id = m.job_id
           LEFT JOIN status s ON s.job_id = j.id AND s.profile_id = m.profile_id
           WHERE m.profile_id = ? AND m.passed = 1 AND j.duplicate_of IS NULL AND j.active = 1""",
        con, params=(pid,),
    )
    return df


df = load()
last_run = db.get_meta(con, f"last_run:{pid}")

left, right = st.columns([3, 1])
left.title(f"🔎 {prof.get('name') or pid}'s matches")
types_txt = ", ".join(CAT.job_types[t].label for t in prof.get("job_types") or [] if t in CAT.job_types) or "any job type"
term = prof.get("term")
left.caption(
    f"{types_txt}{' · ' + term['season'] + ' ' + str(term['year']) if term and 'internship' in (prof.get('job_types') or []) else ''}"
    f" · {len(df)} matching postings · last refreshed "
    f"{last_run[:16].replace('T', ' ') + ' UTC' if last_run else 'never'}"
)
with right:
    if st.button("🔄 Refresh postings", use_container_width=True, help="Download new postings and re-score (a few minutes)"):
        refresh.start(pid, fetch=True)
        st.rerun()

task = refresh.get(pid)
busy = bool(task and task.active)
if busy:
    st.session_state["watching"] = pid
st.fragment(show_refresh, run_every=2 if busy else None)(pid, int(df["score"].isna().sum()))

if st.session_state.pop("just_created", False):
    st.success("Profile created from your resume. Check the **My profile** tab, adjust anything, then click **Refresh postings**.")

tab_matches, tab_apps, tab_add, tab_profile = st.tabs(["Matches", "My applications", "Add a posting", "My profile"])

# ------------------------------------------------------------------ filters (built from this profile)
my_fields = [f for f, w in (prof.get("fields") or {}).items() if f in CAT.fields and float(w) > 0]
with st.sidebar:
    st.header("Filters")
    f_fields = st.multiselect("Field", my_fields, default=my_fields, format_func=CAT.field_label) if my_fields else []
    my_types = [t for t in prof.get("job_types") or [] if t in CAT.job_types]
    f_types = st.multiselect("Job type", my_types, default=my_types, format_func=lambda t: CAT.job_types[t].label) if len(my_types) > 1 else my_types
    bucket_opts = sorted(df["loc_bucket"].fillna("Unknown").unique(), key=lambda b: (b != "Preferred city", b == "Unknown", b))
    f_buckets = st.multiselect("Location", bucket_opts, default=bucket_opts)
    style_opts = ["Onsite", "Hybrid", "Remote", "Unknown"]
    f_styles = st.multiselect("Work style", style_opts, default=style_opts)
    f_term = st.radio("Term", ["Any", f"Confirmed {term['season']} {term['year']} only"], index=0) if term and "internship" in my_types else "Any"
    f_min = st.slider("Minimum fit score", 0, 100, 0, step=5)
    f_deadline = st.selectbox("Deadline", ["Any", "Within 7 days", "Within 30 days", "Has a deadline"])
    f_dream = st.checkbox("⭐ Only dream companies") if prof.get("dream_companies") else False
    f_hide = st.multiselect("Hide my", ["Not a fit", "Applied", "Interested"], default=["Not a fit"])
    f_new = st.checkbox("Only new since last refresh")
    f_query = st.text_input("Search title / company / description")
    f_sort = st.selectbox("Sort by", ["Fit score", "Newest posted", "Deadline soonest"])

view = df.copy()
if f_fields:
    view = view[view["fields"].fillna("").map(lambda f: any(x in f.split(",") for x in f_fields)).astype(bool) | view["dream"].notna()]
if f_types:
    view = view[view["job_types"].fillna("").map(lambda t: any(x in t.split(",") for x in f_types)).astype(bool)]
if f_dream:
    view = view[view["dream"].notna()]
view = view[view["loc_bucket"].fillna("Unknown").isin(f_buckets) | view["dream"].notna()]
view = view[view["work_style"].fillna("Unknown").isin(f_styles) | view["dream"].notna()]
if f_term != "Any":
    view = view[view["term_status"] == "confirmed"]
if f_min:
    view = view[view["score"] >= f_min]
if f_hide:
    view = view[~view["status"].fillna("").isin(f_hide)]
if f_new and (started := db.get_meta(con, "last_fetch_started")):
    view = view[view["first_seen"] >= started]
today = date.today()
if f_deadline == "Within 7 days":
    view = view[view["deadline"].between(today.isoformat(), (today + timedelta(days=7)).isoformat())]
elif f_deadline == "Within 30 days":
    view = view[view["deadline"].between(today.isoformat(), (today + timedelta(days=30)).isoformat())]
elif f_deadline == "Has a deadline":
    view = view[view["deadline"].notna()]
if f_query:
    q = f_query.lower()
    view = view[
        view["title"].str.lower().str.contains(q, regex=False)
        | view["company"].str.lower().str.contains(q, regex=False)
        | view["description"].fillna("").str.lower().str.contains(q, regex=False)
    ]
view = {
    "Fit score": lambda v: v.sort_values(["score", "posted"], ascending=[False, False], na_position="last"),
    "Newest posted": lambda v: v.sort_values("posted", ascending=False, na_position="last"),
    "Deadline soonest": lambda v: v.sort_values("deadline", ascending=True, na_position="last"),
}[f_sort](view)

# ------------------------------------------------------------------ helpers
def badge_row(r) -> str:
    bits = ["⭐ Dream company"] if isinstance(r["dream"], str) else []
    bits += [" ".join(CAT.field_label(f) for f in (r["fields"] or "").split(",") if f)]
    bits.append(f"📍 {r['location'] or 'location not stated'}")
    if r["work_style"] and r["work_style"] != "Unknown":
        bits.append(r["work_style"])
    if r["term_status"] == "confirmed":
        bits.append(f"✅ {r['term_detail']}")
    elif r["term_status"] == "unconfirmed":
        bits.append("❔ term unconfirmed")
    if r["posted"]:
        from finder.scoring.score import age_in_days

        age = age_in_days(r["posted"])
        bits.append(("🆕 " if age is not None and age <= 7 else "") + f"posted {r['posted']}"
                    + (f" ({age}d ago)" if age is not None else ""))
    if r["deadline"]:
        bits.append(f"⏰ deadline {r['deadline'][:10]}")
    return " · ".join(b for b in bits if b)


def status_buttons(r, key_prefix: str) -> None:
    cols = st.columns(4)
    current = r["status"] if isinstance(r["status"], str) else None
    for col, label in zip(cols, db.STATUSES):
        if col.button(("● " if current == label else "") + label, key=f"{key_prefix}-{label}-{r['id']}", use_container_width=True):
            db.set_status(con, pid, r["id"], label)
            st.rerun()
    if current and cols[3].button("Clear", key=f"{key_prefix}-clear-{r['id']}", use_container_width=True):
        db.set_status(con, pid, r["id"], None)
        st.rerun()


def details(r) -> None:
    parts = json.loads(r["score_parts"] or "{}")
    note = json.loads(r["llm_json"]) if isinstance(r["llm_json"], str) and r["llm_json"] else None
    c1, c2 = st.columns([3, 2])
    with c1:
        if note:
            rating = int(note.get("fit_rating", 0))
            st.markdown(f"**Why it fits** ({'★' * rating}{'☆' * (5 - rating)})")
            st.write(note.get("why_fits", ""))
            if note.get("highlight"):
                st.markdown("**Put first on your application:** " + "; ".join(note["highlight"]))
            if note.get("missing_skills"):
                st.markdown("**Gaps to address:** " + ", ".join(note["missing_skills"]))
        else:
            st.caption("No Claude summary yet (only the top matches get one, and only when Claude credentials are set up).")
        if parts.get("matched_skills"):
            st.markdown("**Your skills it mentions:** " + ", ".join(parts["matched_skills"]))
        if parts.get("limited_info"):
            st.caption("ℹ️ Full description not available from this source, so the score is based on the title. Open the link to read it.")
        if r["filter_reason"]:
            why = "Shown because it's a dream company, but note" if isinstance(r["dream"], str) else "Heads-up"
            st.warning(f"{why}: {r['filter_reason']}")
    with c2:
        st.markdown("**Score breakdown**")
        age = parts.get("age_days")
        age_txt = "date unknown" if age is None else ("today" if age == 0 else f"{age} day{'s' if age != 1 else ''} ago")
        notes = parts.get("eligibility_notes") or []
        st.markdown(
            f"- Resume similarity: {parts.get('semantic', 0):.0f} / 35\n"
            f"- Skill overlap: {parts.get('skills', 0):.0f} / 15\n"
            f"- Field match: {parts.get('field', 0):.0f} / 10\n"
            f"- Posted {age_txt}: {parts.get('recency', 0):.0f} / 15\n"
            f"- Location ({r['loc_bucket'] or 'Unknown'}): {parts.get('location', 0):.0f} / 10\n"
            f"- Eligibility{' (' + '; '.join(notes) + ')' if notes else ''}: {parts.get('eligibility', 0):.0f} / 10\n"
            f"- Extras: {parts.get('extras', 0):.0f} / 5\n"
            + ("- Dream company: +10\n" if parts.get("dream") else "")
            + (f"- From your feedback: {parts.get('feedback', 0):+.0f}\n" if parts.get("feedback") else "")
        )
        st.caption(f"Found via: {r['sources']}")
    if isinstance(r["description"], str) and r["description"]:
        with st.expander("Full description"):
            st.text(r["description"][:8000])

# ------------------------------------------------------------------ Matches
with tab_matches:
    if df.empty:
        st.info("No matches yet. Check **My profile**, then click **Refresh postings** (top right).")
    st.caption(f"Showing {len(view)} of {len(df)}")
    PAGE = 25
    pages = max(1, -(-len(view) // PAGE))
    page = st.number_input("Page", 1, pages, 1) if pages > 1 else 1
    for _, r in view.iloc[(page - 1) * PAGE : page * PAGE].iterrows():
        r = r.astype(object).where(r.notna(), None)      # pandas turns missing text into NaN, which counts as true
        with st.container(border=True):
            a, b = st.columns([1, 9])
            a.metric("Fit", "–" if pd.isna(r["score"]) else f"{r['score']:.0f}", help="Not scored yet" if pd.isna(r["score"]) else None)
            status = f"  ·  **[{r['status']}]**" if isinstance(r["status"], str) else ""
            b.markdown(f"### [{r['title']}]({r['url']})\n**{r['company']}**{status}")
            b.caption(badge_row(r))
            with b.expander("Details"):
                details(r)
            with b:
                status_buttons(r, "m")

# ------------------------------------------------------------------ Applications
with tab_apps:
    apps = pd.read_sql_query(
        """SELECT j.id, s.status, j.company, j.title, s.applied_at, j.deadline, m.score, s.notes, j.url
           FROM status s JOIN jobs j ON j.id=s.job_id LEFT JOIN matches m ON m.job_id=j.id AND m.profile_id=s.profile_id
           WHERE s.profile_id=? AND s.status IN ('Interested','Applied')""",
        con, params=(pid,),
    )
    if apps.empty:
        st.info("Mark postings as **Interested** or **Applied** on the Matches tab and they'll show up here.")
    else:
        c1, c2 = st.columns(2)
        c1.metric("Applied", int((apps["status"] == "Applied").sum()))
        c2.metric("Interested (not applied yet)", int((apps["status"] == "Interested").sum()))
        apps["applied_at"] = apps["applied_at"].fillna("").str[:10]
        apps = apps.sort_values(["status", "applied_at"], ascending=[True, False])
        edited = st.data_editor(
            apps, hide_index=True, use_container_width=True,
            disabled=["id", "company", "title", "applied_at", "deadline", "score", "url"],
            column_config={
                "id": None,
                "status": st.column_config.SelectboxColumn("Status", options=list(db.STATUSES)),
                "url": st.column_config.LinkColumn("Link", display_text="open"),
                "score": st.column_config.NumberColumn("Fit", format="%.0f"),
                "notes": st.column_config.TextColumn("Notes", width="large"),
                "applied_at": "Applied on",
            },
            key=f"apps-{pid}",
        )
        changed = False
        for (_, old), (_, new) in zip(apps.iterrows(), edited.iterrows()):
            if new["status"] != old["status"]:
                db.set_status(con, pid, new["id"], new["status"])
                changed = True
            if (new["notes"] or "") != (old["notes"] or ""):
                db.set_notes(con, pid, new["id"], new["notes"] or "")
                changed = True
        if changed:
            st.rerun()

# ------------------------------------------------------------------ Add a posting
with tab_add:
    st.write(
        "Found a posting on LinkedIn, Indeed, Handshake or a school job board? Paste it here and it gets scored "
        "like everything else. (Those sites don't allow automated searching, so this is how to include them.)"
    )
    with st.form("add"):
        url = st.text_input("Posting URL *")
        c1, c2, c3 = st.columns(3)
        company = c1.text_input("Company *")
        title = c2.text_input("Job title *")
        location = c3.text_input("Location")
        description = st.text_area("Job description (paste the full text for the best score)", height=220)
        submitted = st.form_submit_button("Add and score")
    if submitted:
        if not (url and company and title):
            st.error("URL, company and title are required.")
        else:
            from finder.pipeline import add_manual

            with st.spinner("Scoring…"):
                jid = add_manual(con, pid, url, company, title, location, description)
            row = con.execute("SELECT score, filter_reason FROM matches WHERE profile_id=? AND job_id=?", (pid, jid)).fetchone()
            st.success(f"Added: fit score {row['score']:.0f}/100. It's now in your Matches list.")
            if row["filter_reason"]:
                st.warning(f"Note: it doesn't match your profile ({row['filter_reason']}), but it's kept because you added it.")

# ------------------------------------------------------------------ My profile
def csv(text: str) -> list[str]:
    return [x.strip() for x in (text or "").split(",") if x.strip()]


with tab_profile:
    st.subheader("What you're looking for")
    st.caption("Changes take effect when you click **Save**. New job types or countries need a **Refresh postings** afterwards.")

    with st.form("profile"):
        name = st.text_input("Name", prof.get("name") or "")

        st.markdown("**Job type and timing**")
        c1, c2 = st.columns(2)
        jt_ids = list(CAT.job_types)
        job_types = c1.multiselect("Job types", jt_ids, default=[t for t in prof.get("job_types") or [] if t in jt_ids],
                                   format_func=lambda t: CAT.job_types[t].label)
        allow_senior = c2.checkbox("Include senior / manager roles", bool(prof.get("allow_senior")),
                                   help="Off: titles with Senior, Lead, Manager, Director… are hidden (internships are never affected).")
        has_term = c2.checkbox("Internships/co-ops for a specific term only", bool(term),
                               help="Hides postings that name a different term. Postings with no term stay, marked 'term unconfirmed'.")
        t = term or profiles.next_term()
        c3, c4, c5 = st.columns(3)
        season = c3.selectbox("Term", profiles.SEASONS, index=profiles.SEASONS.index(t.get("season", "Summer")))
        year = c4.number_input("Year", 2024, 2040, int(t.get("year", today.year + 1)))
        start_month = c5.number_input("Usual start month", 1, 12, int(t.get("start_month") or 5))

        st.markdown("**Education**")
        c1, c2 = st.columns(2)
        edu = prof.get("education") or {}
        level = c1.selectbox("Highest degree (finished or in progress)", CAT.degrees,
                             index=CAT.degrees.index(edu.get("level")) if edu.get("level") in CAT.degrees else CAT.degrees.index("Bachelor's"))
        grad = c2.number_input("Graduation year (0 if not applicable)", 0, 2045, int(edu.get("graduation_year") or 0))

        st.markdown("**Fields**")
        field_ids = list(CAT.fields)
        chosen = st.multiselect("Fields you want", field_ids, default=[f for f in (prof.get("fields") or {}) if f in field_ids],
                                format_func=CAT.field_label)
        weights = {}
        if chosen:
            st.caption("How much you want each field (1 = top choice).")
            cols = st.columns(min(4, len(chosen)))
            for i, f in enumerate(chosen):
                weights[f] = cols[i % len(cols)].slider(CAT.field_label(f), 0.25, 1.0,
                                                        float((prof.get("fields") or {}).get(f, 1.0)), 0.25, key=f"w-{f}")

        st.markdown("**Skills** (used for matching; found automatically in your resume)")
        known = list(CAT.skills)
        current = prof.get("skills") or []
        skills = st.multiselect("Skills", sorted(set(known) | set(current)), default=current)
        custom = st.text_input("Other skills, comma-separated", ", ".join(s for s in current if s not in known))

        st.markdown("**Location and work style**")
        country_names = list(CAT.countries)
        loc = prof.get("location") or {}
        countries = st.multiselect("Countries you can work in", country_names, default=[c for c in loc.get("countries") or [] if c in country_names])
        city_opts = sorted({c for c, k in ((c, k) for k, v in CAT.countries.items() for c in v.cities) if not countries or k in countries}
                           | set(loc.get("preferred_cities") or []))
        cities = st.multiselect("Preferred cities (ranked higher)", city_opts, default=loc.get("preferred_cities") or [])
        extra_cities = st.text_input("Other preferred cities, comma-separated", "")
        styles = st.multiselect("Work styles you'd accept", profiles.WORK_STYLES, default=loc.get("work_styles") or profiles.WORK_STYLES)
        keep_unknown = st.checkbox("Keep postings with no location listed", bool(loc.get("keep_unknown_location", True)))

        st.markdown("**Fine-tuning**")
        background = st.text_input("Words from your background that should boost a posting (comma-separated)",
                                   ", ".join((prof.get("bonus") or {}).get("background_keywords") or []),
                                   help="e.g. cognitive science, psychology, sustainability, bilingual")
        exclude = st.text_input("Hide titles containing (comma-separated)", ", ".join(prof.get("exclude_title_words") or []))
        claude = st.checkbox("Claude 'why this fits' summaries for top matches", bool(prof.get("claude_summaries", True)),
                             help="Sends your resume (name, email, phone and links removed) and the posting to Anthropic. Needs credentials; see README.")
        save = st.form_submit_button("Save", type="primary")

    if save:
        all_skills = list(dict.fromkeys(skills + csv(custom)))
        prof.update({
            "name": name or prof.get("name"),
            "job_types": job_types or ["internship"],
            "allow_senior": allow_senior,
            "term": {"season": season, "year": int(year), "start_month": int(start_month)} if has_term and "internship" in job_types else None,
            "education": {"level": level, "graduation_year": int(grad) or None},
            "fields": weights,
            "skills": all_skills,
            "exclude_title_words": csv(exclude),
            "claude_summaries": claude,
        })
        prof["location"].update({
            "countries": countries, "preferred_cities": list(dict.fromkeys(cities + csv(extra_cities))),
            "work_styles": styles or profiles.WORK_STYLES, "keep_unknown_location": keep_unknown,
        })
        prof["bonus"]["background_keywords"] = csv(background)
        profiles.save(prof)
        refresh.start(pid, fetch=False)
        st.rerun()

    st.divider()
    st.subheader("⭐ Dream companies")
    st.caption(
        "Postings from these companies are always shown, even if they don't match your location, field, term, "
        "work style or degree settings, and they get +10 on their score. Matching is by company name, across "
        "every source. If you know the company's careers page link (Greenhouse, Lever or Ashby), paste it under "
        "Job board, or leave it blank and the app will look for one."
    )
    dream_df = pd.DataFrame(prof.get("dream_companies") or [], columns=["name", "board"])
    with st.form("dream"):
        edited_dreams = st.data_editor(
            dream_df, num_rows="dynamic", hide_index=True, use_container_width=True, key=f"dream-{pid}",
            column_config={
                "name": st.column_config.TextColumn("Company", required=True),
                "board": st.column_config.TextColumn("Job board (optional)", help="e.g. https://jobs.lever.co/spotify or greenhouse:figma"),
            },
        )
        all_types = st.checkbox(
            "Also show their roles of other job types and seniority",
            bool(prof.get("dream_all_job_types")),
            help=f"Off: only {types_txt} roles from these companies. On: every role they post.",
        )
        save_dreams = st.form_submit_button("Save dream companies", type="primary")
    if save_dreams:
        from finder import dream

        rows, missing = [], []
        with st.spinner("Looking for job boards…"):
            for _, row in edited_dreams.iterrows():
                def cell(v) -> str:
                    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()

                name_ = cell(row.get("name"))
                if not name_:
                    continue
                board = cell(row.get("board"))
                parsed = dream.parse_board(board) or (None if board else dream.probe(name_))
                if parsed:
                    board = f"{parsed[0]}:{parsed[1]}"
                elif not board:
                    missing.append(name_)
                rows.append({"name": name_, "board": board or None})
        prof["dream_companies"] = rows
        prof["dream_all_job_types"] = all_types
        profiles.save(prof)
        if missing:
            st.session_state["dream_missing"] = missing
        refresh.start(pid, fetch=False, dream=True)
        st.rerun()
    if missing := st.session_state.pop("dream_missing", None):
        st.info(
            f"No public job board found for {', '.join(missing)}. Their postings still get the dream treatment "
            "whenever another source lists them. If you find their careers page on Greenhouse, Lever or Ashby, paste the link."
        )

    st.divider()
    st.subheader("Resume")
    st.caption(f"Current file: {prof.get('resume_file') or 'none'}")
    with st.form("resume"):
        upload = st.file_uploader("Replace resume", type=["pdf", "docx", "txt", "md"])
        refill = st.checkbox("Also re-detect skills from the new resume", True)
        replace = st.form_submit_button("Upload")
    if replace and upload:
        try:
            prof["resume_file"] = profiles.store_resume(pid, upload.name, upload.getvalue())
            if refill:
                from finder.scoring.resume import resume_text

                prof["skills"] = profiles.suggest_from_resume(resume_text(profiles.resume_path(prof)))["skills"]
            profiles.save(prof)
        except Exception as e:
            st.error(str(e))
        else:
            refresh.start(pid, fetch=False)
            st.rerun()

    st.divider()
    with st.expander("Delete this profile"):
        st.write("Removes this profile, its resume copy, its scores and its application tracker from this computer.")
        sure = st.checkbox(f"Yes, delete {prof.get('name') or pid}")
        if st.button("Delete profile", disabled=not sure):
            db.forget_profile(con, pid)
            profiles.delete(pid)
            st.session_state.pop("pid", None)
            st.rerun()
