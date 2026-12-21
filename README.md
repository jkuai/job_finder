# Job finder

A local app that collects job postings, hides the ones that don't fit you, scores the rest 0-100 against
your resume, and tracks what you've applied to. It works for any field (software, marketing, finance,
design, sales, …), any job type (internship/co-op, new grad, full-time, part-time, contract) and any
mix of countries, cities and work styles.

Several people can use the same install: each person creates a **profile** by uploading their resume.
Profiles have their own settings, scores and application tracker. Postings are downloaded once and shared.

## Quick start

```bash
cd internship-finder
.venv/bin/python -m finder ui         # opens http://localhost:8501
```

1. Choose **➕ New profile** in the sidebar, enter a name and upload a resume (PDF, Word or text).
2. The app pre-fills the profile from the resume: skills, likely fields, degree and graduation year,
   internship vs. full-time, and city. Check and adjust it on the **My profile** tab, then **Save**.
3. Click **🔄 Refresh postings**. The first time takes a few minutes. It runs in the background, so you can close the page.

Setup on a new computer (needs Python 3.11+, e.g. `brew install python@3.12`):

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env                  # then fill in any keys you have
```

The first run downloads a small local model (~90 MB) used for resume matching. After that, everything
runs on the computer except downloading postings and the optional Claude summaries.

**Privacy:** run locally, resumes and profiles stay in `data/profiles/<name>/` on this computer and there's no login, so anyone using this computer can open every profile. Hosted with sign-in (below), each person only sees their own profiles.

## What you can set per profile

| Setting | Options |
|---|---|
| Job types | Internship / co-op, New grad / entry level, Full-time, Part-time, Contract / temporary |
| Term | For internships: a specific term (e.g. Summer 2027) or any |
| Seniority | Hide or include Senior / Lead / Manager / Director titles |
| Fields | Any of 13 fields with a weight each: Software, AI/ML & data, UX/UI & product design, Graphic/brand/creative, Marketing & communications, Sales & partnerships, Product management, Finance & accounting, Quant & trading, Business/strategy/operations, People/HR/recruiting, Hardware & electrical, IT & cybersecurity |
| Education | Highest degree and graduation year (hides graduate-only roles, "must graduate by 2026" roles, …) |
| Skills | Detected from the resume; add or remove any, including custom ones |
| Location | Countries you can work in, preferred cities (ranked higher), keep or hide postings with no location |
| Work style | Any mix of Onsite, Hybrid, Remote (Remote-only hides postings that aren't clearly remote) |
| Fine-tuning | Background words that boost a posting, title words to hide, Claude summaries on/off |
| ⭐ Dream companies | Companies whose postings are always shown, even outside your location, field, term, work style or degree settings (+10 score). Optionally every job type they post. |

### Dream companies

On **My profile → ⭐ Dream companies**, list the companies you most want. Their postings:
- skip your location, field, term, work style and degree filters (the miss is shown as a note on the posting),
- get a ⭐ badge, +10 on their score, and a sidebar filter "Only dream companies",
- stay limited to your job types unless you tick "Also show their roles of other job types and seniority".

Matching is by company name across every source ("Meta" matches "Meta Platforms", not "Metabase").
When you save, the app looks for each company's public Greenhouse, Lever or Ashby board and checks it on every refresh.
If it can't find one (e.g. Shopify, Canva), paste the careers-page link under Job board, or rely on the other sources.

To add a field, job type, country or skill for everyone, edit **`catalog.yaml`**. Each entry is a few
title patterns. For example, a "Healthcare" field would be a block with patterns like `nurs`, `clinical`, `health`.

## Where postings come from

| Source | Covers | Used when |
|---|---|---|
| SimplifyJobs internship list (GitHub) | ~18,000 tech internships, US and Canada | a profile wants internships |
| SimplifyJobs new-grad list (GitHub) | ~18,000 tech new-grad roles | a profile wants new-grad or full-time |
| Canadian Tech Internships list (GitHub) | Canadian tech internships | a profile wants internships in Canada |
| Company boards (Greenhouse / Lever / Ashby) | **every department** at the ~95 companies in `companies.yaml` | always |
| Adzuna job search API | **every field**, 10 countries; searches built from each profile's fields, job types and countries | when `.env` has an Adzuna key |
| You | LinkedIn, Indeed, Handshake, school job boards | "Add a posting" tab |

**For non-tech fields (marketing, finance, HR, …), set up Adzuna.** The GitHub lists only cover tech roles,
so without Adzuna, marketing results come only from the company boards. In testing, a marketing student
looking for Summer 2027 internships in Canada got 4 matches without Adzuna. The same resume searching for
full-time roles in Canada and the US got 762. Adding companies that hire in your field to `companies.yaml`
also helps. Look for `job-boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>` or `jobs.ashbyhq.com/<slug>`
in their careers page links.

LinkedIn, Indeed, Glassdoor and Handshake aren't searched automatically, because their terms don't allow it.

### API keys (all optional)

- **Adzuna:** sign up free at <https://developer.adzuna.com/signup>, then put `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` in `.env`.
- **Claude "why this fits" summaries:** for each profile's top 30 matches, Claude explains the fit, the gaps,
  and what to put first on the application. Sign in once with `ant auth login` (install with
  `brew install anthropics/tap/ant`; it opens a browser to sign in to a Claude Console account, no key needed),
  or put an API key from the Console in `.env` as `ANTHROPIC_API_KEY`. API use is billed to that Console account,
  about 1-3 cents per posting, and only new or changed postings are re-checked. Only the resume with name,
  email, phone and links removed, plus the posting, is sent.

## How scoring works

The number on each posting combines how well it fits you with how worth applying to it is right now.

| Part | Points | What it measures |
|---|---|---|
| Resume similarity | 35 | Local embeddings of resume bullets vs. the posting |
| Skill overlap | 15 | How many of the profile's skills the posting mentions |
| Field match | 10 | The profile's weight for the posting's field; +2 for roles spanning two of your fields |
| Recency | 15 | Full marks if posted in the last 3 days, then halves every 30 days (30 days old ≈ 9, 60 ≈ 4, 90 ≈ 2) |
| Location | 10 | Preferred city 10, remote 8, elsewhere in your countries 6, not stated 3, outside your settings (dream companies) 0 |
| Eligibility | 10 | −3 if the term isn't stated, −6 if it misses one of your settings (dream companies, postings you added), 0 if the deadline has passed |
| Extras | 5 | Your background words (+3), structured early-career program (+2) |
| Dream company | +10 | One of your ⭐ dream companies |
| Your feedback | ±10 | Postings like ones you mark **Interested/Applied** go up; like **Not a fit** go down |

Each posting's **Details** shows its breakdown, and cards posted in the last week get a 🆕.
To make freshness count more or less, change `RECENCY_HALF_LIFE` (days) in `finder/scoring/score.py`,
then run `.venv/bin/python -m finder run --no-fetch`. Scores also update by themselves on each refresh, as postings age.

Every hidden posting stores its reason (wrong job type, senior role, field, term, degree, location, work style).
To see why something was hidden:
`sqlite3 data/jobs.db "select j.title, m.filter_reason from matches m join jobs j on j.id=m.job_id where m.profile_id='<id>' and j.company like '%Name%'"`

## Command line

```bash
.venv/bin/python -m finder run                       # refresh postings, score every profile
.venv/bin/python -m finder run --profile sam         # score one profile
.venv/bin/python -m finder run --no-fetch            # re-score without downloading (after editing catalog.yaml)
.venv/bin/python -m finder profiles                  # list profiles
.venv/bin/python -m finder new-profile "Sam" ~/resume.pdf
.venv/bin/python -m finder digest --profile sam      # top new matches + deadlines in the next 7 days
```

## Daily run

```bash
scripts/daily.sh on 09:00    # every day: refresh, write each profile's digest, show a Mac notification
scripts/daily.sh off
```

## Hosting it for friends (Railway + Google sign-in)

Hosted, the site asks people to sign in with Google, lets in only the emails you list, and shows each person
only their own profiles, with a **Log out** button at the top. If a sign-in setting is missing, the hosted site stays
locked and says which one. Profiles made without sign-in have no owner, so nobody sees them on the hosted site.
Running it on your own computer is unchanged: no sign-in.

**1. Create the Google sign-in client** (free)
1. Go to <https://console.cloud.google.com>, create a project (e.g. "Job finder").
2. **APIs & Services → OAuth consent screen**: choose *External*, fill in the app name and your email, and
   while it's in *Testing* add your friends' Gmail addresses as **Test users**.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**, type **Web application**.
   Leave the redirect URI for now; you'll add it in step 3. Copy the **Client ID** and **Client secret**.

**2. Create the Railway service** (Hobby plan, about $5/month, billed by usage)
1. Sign up at <https://railway.com> with your GitHub account and choose the Hobby plan.
   A refresh uses up to about 1 GB of memory, so allow the service at least 2 GB; with less it can restart partway.
2. **New Project → Deploy from GitHub repo →** this repository. Railway finds the `Dockerfile` and builds it.
3. On the service: **right-click → Attach volume**, mount path **`/data`** (resumes, profiles and the job database live here).
4. **Settings → Networking → Generate Domain**. You get something like `job-finder-production.up.railway.app`.
5. **Variables**: add

   | Variable | Value |
   |---|---|
   | `GOOGLE_CLIENT_ID` | from step 1 |
   | `GOOGLE_CLIENT_SECRET` | from step 1 |
   | `AUTH_COOKIE_SECRET` | output of `python3 -c "import secrets; print(secrets.token_hex(32))"` |
   | `ALLOWED_EMAILS` | `you@gmail.com, friend1@gmail.com, friend2@gmail.com` (or `@school.ca` for a whole domain) |
   | `REFRESH_EVERY_HOURS` | `12` (postings refresh by themselves) |
   | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | optional |
   | `ANTHROPIC_API_KEY` | optional; summaries are billed to you for everyone's matches |

   The sign-in address is filled in from Railway's domain automatically. With a custom domain, also set
   `AUTH_REDIRECT_URI=https://<your-domain>/oauth2callback`.

**3. Connect the two:** in Google Cloud → Credentials → your OAuth client, add the **Authorized redirect URI**
`https://<your-railway-domain>/oauth2callback` and save. Open the site, sign in, create your profile, click Refresh.

To invite someone: add their email to `ALLOWED_EMAILS` (and as a Google test user while the consent screen is in Testing);
Railway redeploys in about a minute. Every push to `main` redeploys the site too.

## Project layout

```
catalog.yaml     fields, job types, seniority, countries, skills (shared definitions)
settings.yaml    which sources to use, Claude model settings
companies.yaml   company job boards to check
finder/
  profiles.py    create/load/save profiles, pre-fill from a resume
  sources/       simplify.py, canada_list.py, ats.py (Greenhouse/Lever/Ashby), adzuna.py; __init__.plan() picks sources for the current profiles
  filters/       job type, seniority, field, term, degree, location and work-style checks
  scoring/       resume.py (PDF/Word/text), embeddings.py, score.py, llm.py (optional Claude pass)
  storage/db.py  SQLite: shared postings, per-profile matches and statuses
  ui/app.py      the web app
  pipeline.py    fetch → dedupe → filter per profile → enrich → score → review
data/            jobs.db and profiles/<id>/ (resume copy, profile.yaml, digest.md); not shared. Hosted: FINDER_DATA_DIR=/data
Dockerfile, railway.json, scripts/start.sh, scripts/write_secrets.py   hosting
finder/ui/auth.py, finder/refresh.py, finder/scheduler.py   sign-in, background and scheduled refresh
tests/           .venv/bin/python -m pytest tests
```
