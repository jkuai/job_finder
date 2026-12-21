"""fetch (shared) -> per profile: filter -> enrich -> score -> (optional) Claude review."""
from __future__ import annotations

import difflib
import json
import logging
import re
import sqlite3
import threading
from collections import defaultdict
from typing import Callable

import numpy as np

from finder import profiles as profiles_mod
from finder.config import load_companies, load_settings
from finder.filters import apply_filters, find_deadline
from finder.models import Job
from finder.scoring.embeddings import Embedder, from_blob, job_chunks, to_blob
from finder.scoring.resume import resume_chunks, resume_text, scrub_contact, text_hash
from finder.scoring.score import score_job, similarity
from finder.sources import ats, plan
from finder.sources.http import pause
from finder.storage import db

log = logging.getLogger(__name__)
Progress = Callable[[str], None]

# ---------------------------------------------------------------- fetch (shared by all profiles)

def fetch_all(con: sqlite3.Connection, settings: dict, profiles: list[dict], say: Progress) -> dict:
    companies = load_companies()
    counts = {}
    started = db.now()
    complete: set[str] = set()      # sources that returned a full snapshot this run
    failed: set[str] = set()
    for name, fn in plan(settings, companies, profiles):
        say(f"Fetching {name}…")
        try:
            jobs = fn()
        except Exception as e:
            log.warning("source %s failed: %s", name, e)
            say(f"  {name} failed: {e}")
            failed.add(name)
            continue
        new = sum(db.upsert_job(con, job) == "new" for job in jobs)
        con.commit()
        counts[name] = (len(jobs), new)
        complete |= {j.source for j in jobs}
        say(f"  {name}: {len(jobs)} postings, {new} new")
    # Postings a full-snapshot source no longer lists have closed (or nobody's job types want them any more).
    # Adzuna is a search, not a snapshot, so its postings are left alone; they age out after 120 days.
    snapshot = (complete - {"adzuna"}) if not failed else set()
    if snapshot:
        marks = ",".join("?" * len(snapshot))
        con.execute(
            f"UPDATE jobs SET active=0 WHERE active=1 AND added_by IS NULL AND source IN ({marks}) AND last_seen < ?",
            (*snapshot, started),
        )
    con.execute("UPDATE jobs SET active=0 WHERE source='adzuna' AND last_seen < date('now', '-120 days')")
    con.commit()
    prune(con)
    # Deadlines found in descriptions are stored once for everyone.
    for r in con.execute("SELECT * FROM jobs WHERE deadline IS NULL AND active=1 AND LENGTH(COALESCE(description,''))>0"):
        if d := find_deadline(db.row_to_job(r)):
            con.execute("UPDATE jobs SET deadline=? WHERE id=?", (d, r["id"]))
    con.commit()
    return counts

def fetch_dream(con: sqlite3.Connection, prof: dict, say: Progress = print) -> int:
    """Fetch just one profile's dream-company boards (quick, for when the list changes)."""
    from finder import dream

    boards = dream.boards(prof)
    if not boards:
        return 0
    wanted = set() if prof.get("dream_all_job_types") else set(prof.get("job_types") or [])
    say(f"Fetching {len(boards)} dream company board(s)…")
    jobs = ats.fetch_boards(boards, wanted)
    new = sum(db.upsert_job(con, j) == "new" for j in jobs)
    con.commit()
    say(f"  {len(jobs)} postings, {new} new")
    return new


def prune(con: sqlite3.Connection, days: int = 30) -> int:
    """Delete postings closed for `days` days that nobody is tracking, to keep the database small."""
    from datetime import datetime, timedelta, timezone

    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")   # same format as last_seen
    gone = f"""SELECT id FROM jobs WHERE active=0 AND added_by IS NULL AND last_seen < '{cutoff}'
               AND id NOT IN (SELECT job_id FROM status)"""
    n = con.execute(f"SELECT COUNT(*) FROM ({gone})").fetchone()[0]
    if n:
        for table, col in (("matches", "job_id"), ("embeddings", "job_id")):
            con.execute(f"DELETE FROM {table} WHERE {col} IN ({gone})")
        con.execute(f"DELETE FROM jobs WHERE id IN ({gone})")
        con.commit()
    return n

# ---------------------------------------------------------------- per-profile filtering

def _store_match(con, pid: str, job_id: str, res) -> None:
    loc = res.location
    con.execute(
        """INSERT INTO matches (profile_id, job_id, passed, filter_reason, fields, job_types, term_status, term_detail,
                               loc_bucket, work_style, dream)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(profile_id, job_id) DO UPDATE SET passed=excluded.passed, filter_reason=excluded.filter_reason,
               fields=excluded.fields, job_types=excluded.job_types, term_status=excluded.term_status,
               term_detail=excluded.term_detail, loc_bucket=excluded.loc_bucket, work_style=excluded.work_style,
               dream=excluded.dream""",
        (pid, job_id, int(res.passed), res.reason, ",".join(res.fields), ",".join(res.job_types), res.term,
         res.term_detail, loc.bucket if loc else None, loc.workplace if loc else None, getattr(res, "dream", None)),
    )


def filter_profile(con: sqlite3.Connection, prof: dict, only_ids: list[str] | None = None) -> int:
    pid = prof["id"]
    if only_ids is None:
        rows = con.execute(
            "SELECT * FROM jobs WHERE active=1 AND (added_by IS NULL OR added_by=?)", (pid,)
        ).fetchall()
        con.execute("DELETE FROM matches WHERE profile_id=? AND job_id NOT IN (SELECT id FROM jobs WHERE active=1)", (pid,))
    else:
        rows = con.execute(f"SELECT * FROM jobs WHERE id IN ({','.join('?' * len(only_ids))})", only_ids).fetchall()
    for r in rows:
        res = apply_filters(db.row_to_job(r), prof)
        if r["added_by"] == pid:
            # You added this one yourself, so it is always shown; any concern is kept as a note.
            res.reason, res.passed = res.reason or "", True
            res.fields = res.fields or list((prof.get("fields") or {"software": 1})).copy()[:1]
        _store_match(con, pid, r["id"], res)
    con.commit()
    return con.execute("SELECT COUNT(*) FROM matches WHERE profile_id=? AND passed=1", (pid,)).fetchone()[0]


def enrich(con: sqlite3.Connection, settings: dict, profs: list[dict], say: Progress, limit: int = 400) -> int:
    """Fetch full descriptions for postings that passed for someone, then re-filter those."""
    if not settings.get("sources", {}).get("enrich_descriptions", True):
        return 0
    rows = con.execute(
        """SELECT DISTINCT j.* FROM jobs j JOIN matches m ON m.job_id=j.id
           WHERE m.passed=1 AND j.enriched=0 AND LENGTH(COALESCE(j.description,'')) < 300"""
    ).fetchall()
    todo = [r for r in rows if ats.can_enrich(r["url"])][:limit]
    if todo:
        say(f"Fetching full descriptions for {len(todo)} postings…")
    done = 0
    for r in todo:
        try:
            extra = ats.enrich(r["url"])
        except Exception as e:
            log.info("enrich failed for %s: %s", r["url"], e)
            extra = None
        if extra and extra.get("description"):
            job = db.row_to_job(r)
            job.description = extra["description"]
            con.execute(
                """UPDATE jobs SET description=?, deadline=COALESCE(deadline, ?, ?), workplace=COALESCE(?, workplace),
                       employment_type=COALESCE(?, employment_type) WHERE id=?""",
                (extra["description"], extra.get("deadline"), find_deadline(job), extra.get("workplace"),
                 extra.get("employment_type"), r["id"]),
            )
            done += 1
        con.execute("UPDATE jobs SET enriched=1 WHERE id=?", (r["id"],))
        con.commit()          # don't hold the database's write lock while waiting on the network
        pause(0.15)
    ids = [r["id"] for r in todo]
    if ids:
        for prof in profs:
            filter_profile(con, prof, ids)
    return done

# ---------------------------------------------------------------- dedupe (shared)

_CO_SUFFIX = re.compile(r"\b(inc|ltd|llc|corp|corporation|co|limited|technologies|technology|labs|group|canada)\b")
_TITLE_NOISE = re.compile(
    r"\((?:[^)]*(?:20\d\d|summer|winter|fall|spring|month|term)[^)]*)\)|[-–,]?\s*(summer|winter|fall|spring)\s*'?\d{2,4}|"
    r"\b20\d\d\b|\b(intern(ship)?|co-?op|student|program)\b|\b\d{1,2}[- ]?(month|mo)s?\b",
    re.I,
)


def norm_company(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _CO_SUFFIX.sub("", (name or "").lower()))


def norm_title(title: str) -> str:
    t = _TITLE_NOISE.sub(" ", title or "").lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#/ ]", " ", t)).strip()


def _city(loc: str) -> str:
    return re.sub(r"[^a-z]", "", (loc or "").split(";")[0].split(",")[0].lower())


def dedupe(con: sqlite3.Connection) -> int:
    """Mark the same posting found through several sources (same company, city and near-identical title)."""
    rows = con.execute(
        "SELECT id, company, title, location, LENGTH(COALESCE(description,'')) AS dlen, first_seen FROM jobs WHERE active=1"
    ).fetchall()
    con.execute("UPDATE jobs SET duplicate_of=NULL")
    groups: dict[tuple, list] = defaultdict(list)
    for r in rows:
        groups[(norm_company(r["company"]), _city(r["location"]))].append(r)
    dupes = 0
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda r: (-min(r["dlen"], 1), r["first_seen"]))   # best copy first
        kept: list[tuple[str, str]] = []
        for r in group:
            nt = norm_title(r["title"])
            match = next((kid for kid, kt in kept if difflib.SequenceMatcher(None, nt, kt).ratio() >= 0.9), None)
            if match:
                con.execute("UPDATE jobs SET duplicate_of=? WHERE id=?", (match, r["id"]))
                dupes += 1
            else:
                kept.append((r["id"], nt))
    con.commit()
    return dupes

# ---------------------------------------------------------------- score

_embedder: Embedder | None = None


def embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        _embedder = Embedder()
    return _embedder


class Scorer:
    def __init__(self, con: sqlite3.Connection, prof: dict) -> None:
        self.con, self.prof, self.pid = con, prof, prof["id"]
        path = profiles_mod.resume_path(prof)
        if not path:
            raise FileNotFoundError(f"Profile {prof['name'] or self.pid} has no resume yet.")
        self.resume = resume_text(path)
        self.embedder = embedder()
        chunks = resume_chunks(self.resume)
        if self.embedder.name == "tfidf":
            corpus = chunks + [r["description"] or r["title"] for r in con.execute("SELECT title, description FROM jobs WHERE active=1")]
            self.embedder.fit_fallback(corpus)
        self.resume_vecs = self.embedder.encode(chunks)

    def job_vecs(self, r: sqlite3.Row) -> np.ndarray:
        chunks = job_chunks(r["title"], r["company"], r["description"] or "")
        h = text_hash("\n".join(chunks))
        if self.embedder.name != "tfidf":
            cached = self.con.execute("SELECT text_hash, model, vec FROM embeddings WHERE job_id=?", (r["id"],)).fetchone()
            if cached and cached["text_hash"] == h and cached["model"] == self.embedder.name:
                return from_blob(cached["vec"])
        vecs = self.embedder.encode(chunks)
        if self.embedder.name != "tfidf":
            self.con.execute(
                "INSERT OR REPLACE INTO embeddings (job_id, text_hash, model, vec) VALUES (?,?,?,?)",
                (r["id"], h, self.embedder.name, to_blob(vecs)),
            )
        return vecs

    def score_rows(self, rows: list[sqlite3.Row], say: Progress | None = None) -> None:
        vecs = {}
        for i, r in enumerate(rows, 1):
            vecs[r["id"]] = self.job_vecs(r)
            if i % 25 == 0:
                self.con.commit()     # keep finished work if the server restarts, and let others write
                if say:
                    say(f"  read {i} of {len(rows)} postings")
        self.con.commit()
        feedback = self._feedback({k: v.mean(axis=0) for k, v in vecs.items()})
        for r in rows:
            desc = r["description"] or ""
            parts = score_job(
                raw_sim=similarity(self.resume_vecs, vecs[r["id"]]),
                has_description=len(desc) >= 300,
                title=r["title"],
                text=f"{r['title']}\n{desc}",
                fields=[f for f in (r["fields"] or "").split(",") if f],
                loc_bucket=r["loc_bucket"] or "Unknown",
                term=r["term_status"] or "n/a",
                dream=bool(r["dream"]),
                posted=r["posted"],
                deadline=r["deadline"],
                filter_note=r["filter_reason"] or "",
                profile=self.prof,
                feedback=feedback.get(r["id"], 0.0),
            )
            self.con.execute(
                "UPDATE matches SET score=?, score_parts=? WHERE profile_id=? AND job_id=?",
                (parts.total, json.dumps(parts.to_dict()), self.pid, r["id"]),
            )
        self.con.commit()

    def _feedback(self, job_means: dict[str, np.ndarray]) -> dict[str, float]:
        """Nudge scores toward postings like the ones you marked Interested/Applied and away from Not a fit."""
        labels = {r["job_id"]: r["status"] for r in self.con.execute("SELECT job_id, status FROM status WHERE profile_id=?", (self.pid,))}
        if not labels or not job_means:
            return {}
        for jid in labels:
            if jid not in job_means:
                row = self.con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
                if row:
                    job_means[jid] = self.job_vecs(row).mean(axis=0)
        pos = [job_means[j] for j, s in labels.items() if s in ("Interested", "Applied") and j in job_means]
        neg = [job_means[j] for j, s in labels.items() if s == "Not a fit" and j in job_means]
        ids = list(job_means)
        m = np.stack([job_means[i] / (np.linalg.norm(job_means[i]) or 1) for i in ids])

        def sims(group):
            c = np.mean(group, axis=0)
            c = c / (np.linalg.norm(c) or 1)
            s = m @ c
            return s - s.mean()           # relative to the average posting

        adj = np.zeros(len(ids))
        if pos:
            adj += sims(pos)
        if neg:
            adj -= sims(neg)
        # One or two labels should only nudge; the effect grows to full strength by ~6 labels.
        strength = min(1.0, (len(pos) + len(neg)) / 6)
        return {i: float(np.clip(40 * strength * a, -10, 10)) for i, a in zip(ids, adj)}


MATCH_ROWS = """SELECT j.*, m.fields, m.loc_bucket, m.term_status, m.passed, m.dream, m.filter_reason FROM jobs j
                JOIN matches m ON m.job_id=j.id AND m.profile_id=?
                WHERE m.passed=1 AND j.duplicate_of IS NULL AND j.active=1"""


def score_profile(con: sqlite3.Connection, prof: dict, say: Progress) -> Scorer:
    rows = con.execute(MATCH_ROWS, (prof["id"],)).fetchall()
    say(f"Scoring {len(rows)} matches for {prof['name'] or prof['id']}…")
    scorer = Scorer(con, prof)
    scorer.score_rows(rows, say)
    return scorer

# ---------------------------------------------------------------- Claude review

def review_top(con: sqlite3.Connection, prof: dict, settings: dict, resume: str, say: Progress) -> int:
    from finder.scoring.llm import make_reviewer

    reviewer = make_reviewer(prof, settings, scrub_contact(resume))
    if reviewer is None:
        return 0
    pid = prof["id"]
    top_n = int(settings.get("llm", {}).get("top_n", 30))
    rows = con.execute(
        f"""SELECT j.*, m.llm_hash FROM jobs j JOIN matches m ON m.job_id=j.id AND m.profile_id=?
            LEFT JOIN status s ON s.job_id=j.id AND s.profile_id=?
            WHERE m.passed=1 AND j.duplicate_of IS NULL AND j.active=1 AND COALESCE(s.status,'') != 'Not a fit'
            ORDER BY m.score DESC LIMIT ?""",
        (pid, pid, top_n),
    ).fetchall()
    todo = []
    for r in rows:
        h = text_hash(f"{reviewer.model}|{r['title']}|{r['description']}|{text_hash(resume)}")
        if r["llm_hash"] != h:
            todo.append((r, h))
    if todo:
        say(f"Asking Claude about {len(todo)} top matches…")
    done = 0
    for r, h in todo:
        try:
            note = reviewer.review(r["title"], r["company"], r["location"] or "", r["description"] or "")
        except (reviewer.anthropic.AuthenticationError, TypeError):
            # TypeError: the SDK found no credentials at all.
            say("  Claude summaries skipped: no Claude credentials (run `ant auth login`, or set ANTHROPIC_API_KEY in .env).")
            return done
        except reviewer.anthropic.APIError as e:
            log.warning("Claude review failed for %s: %s", r["id"], e)
            continue
        if note:
            con.execute("UPDATE matches SET llm_json=?, llm_hash=? WHERE profile_id=? AND job_id=?",
                        (note.model_dump_json(), h, pid, r["id"]))
            con.commit()
            done += 1
    return done

# ---------------------------------------------------------------- manual add

def add_manual(con: sqlite3.Connection, pid: str, url: str, company: str, title: str, location: str,
               description: str) -> str:
    prof = profiles_mod.load(pid)
    job = Job(source="manual", company=company, title=title, url=url, locations=[location] if location else [],
              description=description)
    if not description and ats.can_enrich(url):
        job.description = (ats.enrich(url) or {}).get("description", "")
    job.deadline = find_deadline(job)
    db.upsert_job(con, job, added_by=pid)
    con.execute("UPDATE jobs SET enriched=1, added_by=COALESCE(added_by, ?) WHERE id=?", (pid, job.id))
    filter_profile(con, prof, [job.id])
    con.execute("UPDATE matches SET passed=1 WHERE profile_id=? AND job_id=?", (pid, job.id))
    con.commit()
    row = con.execute(MATCH_ROWS + " AND j.id=?", (pid, job.id)).fetchone()
    if row is None:   # it was merged as a duplicate of a posting we already had
        row = con.execute("SELECT j.*, m.fields, m.loc_bucket, m.term_status, m.passed FROM jobs j JOIN matches m "
                          "ON m.job_id=j.id AND m.profile_id=? WHERE j.id=?", (pid, job.id)).fetchone()
    Scorer(con, prof).score_rows([row])
    return job.id

# ---------------------------------------------------------------- the whole run

# One refresh at a time per server process (the web app's button and its scheduled refresh share this).
RUN_LOCK = threading.Lock()


def run(profile_ids: list[str] | None = None, fetch: bool = True, llm: bool = True, say: Progress = print) -> dict:
    """Refresh postings (shared), then filter and score for each profile (all profiles by default)."""
    with RUN_LOCK:
        return _run(profile_ids, fetch, llm, say)


def _run(profile_ids: list[str] | None, fetch: bool, llm: bool, say: Progress) -> dict:
    settings = load_settings()
    all_ids = profiles_mod.list_profiles()
    ids = [p for p in (profile_ids or all_ids) if p in all_ids]
    profs = [profiles_mod.load(p) for p in ids]
    profs = [p for p in profs if p.get("resume_file")]
    if not profs:
        say("No profiles with a resume yet. Create one on the My profile tab.")
        return {}
    con = db.connect()
    stats: dict = {}
    if fetch:
        db.set_meta(con, "last_fetch_started", db.now())
        # Fetch for every profile, so one person's refresh doesn't leave others' sources stale.
        everyone = [p for p in (profiles_mod.load(i) for i in all_ids) if p.get("resume_file")]
        stats["fetched"] = fetch_all(con, settings, everyone, say)
    stats["duplicates"] = dedupe(con)
    for prof in profs:
        stats[f"matching:{prof['id']}"] = filter_profile(con, prof)
    if fetch:
        stats["enriched"] = enrich(con, settings, profs, say)
    for prof in profs:
        scorer = score_profile(con, prof, say)
        if llm:
            stats[f"reviewed:{prof['id']}"] = review_top(con, prof, settings, scorer.resume, say)
        db.set_meta(con, f"last_run:{prof['id']}", db.now())
        shown = con.execute(
            "SELECT COUNT(*) FROM matches m JOIN jobs j ON j.id=m.job_id WHERE m.profile_id=? AND m.passed=1 "
            "AND j.duplicate_of IS NULL AND j.active=1", (prof["id"],)
        ).fetchone()[0]
        stats[f"shown:{prof['id']}"] = shown
        say(f"{prof['name'] or prof['id']}: {shown} matching postings.")
    return stats
