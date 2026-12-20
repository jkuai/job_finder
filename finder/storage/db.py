"""SQLite storage.

jobs        postings, shared by every profile (one row per posting URL)
matches     one row per (profile, posting): filter result, score, Claude summary
status      one row per (profile, posting) you marked Interested / Applied / Not a fit
embeddings  cached posting embeddings (shared)
meta        run times and other small values
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from finder.config import DB_PATH
from finder.models import Job

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    source TEXT, sources TEXT, added_by TEXT,
    company TEXT, title TEXT, url TEXT,
    location TEXT, locations_json TEXT, workplace TEXT,
    terms_json TEXT, category TEXT,
    posted TEXT, deadline TEXT,
    description TEXT, employment_type TEXT, degrees_json TEXT,
    active INTEGER DEFAULT 1,
    enriched INTEGER DEFAULT 0,
    duplicate_of TEXT,
    first_seen TEXT, last_seen TEXT
);
CREATE TABLE IF NOT EXISTS matches (
    profile_id TEXT, job_id TEXT,
    passed INTEGER, filter_reason TEXT,
    fields TEXT, job_types TEXT, term_status TEXT, term_detail TEXT, loc_bucket TEXT, work_style TEXT, dream TEXT,
    score REAL, score_parts TEXT,
    llm_json TEXT, llm_hash TEXT,
    PRIMARY KEY (profile_id, job_id)
);
CREATE INDEX IF NOT EXISTS matches_passed ON matches(profile_id, passed);
CREATE TABLE IF NOT EXISTS embeddings (job_id TEXT PRIMARY KEY, text_hash TEXT, model TEXT, vec BLOB);
CREATE TABLE IF NOT EXISTS status (
    profile_id TEXT, job_id TEXT, status TEXT, notes TEXT, updated_at TEXT, applied_at TEXT,
    PRIMARY KEY (profile_id, job_id)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

STATUSES = ("Interested", "Applied", "Not a fit")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(matches)")}
    if "dream" not in cols:
        con.execute("ALTER TABLE matches ADD COLUMN dream TEXT")
    return con


def upsert_job(con: sqlite3.Connection, job: Job, added_by: str | None = None) -> str:
    """Insert or refresh a posting. Returns 'new', 'updated' or 'skipped'."""
    row = con.execute("SELECT sources, description FROM jobs WHERE id=?", (job.id,)).fetchone()
    ts = now()
    if row is None:
        if not job.active:
            return "skipped"          # a closed posting we never saw: not worth storing
        con.execute(
            """INSERT INTO jobs (id, source, sources, added_by, company, title, url, location, locations_json, workplace,
                   terms_json, category, posted, deadline, description, employment_type, degrees_json, active,
                   first_seen, last_seen)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (job.id, job.source, job.source, added_by, job.company, job.title, job.url, job.location,
             json.dumps(job.locations), job.workplace, json.dumps(job.terms), job.category, job.posted,
             job.deadline, job.description, job.employment_type, json.dumps(job.degrees), int(job.active), ts, ts),
        )
        return "new"
    sources = set(filter(None, (row["sources"] or "").split(","))) | {job.source}
    description = job.description if len(job.description) > len(row["description"] or "") else row["description"]
    con.execute(
        """UPDATE jobs SET sources=?, title=?, location=?, locations_json=?, workplace=COALESCE(?, workplace),
               terms_json=?, category=COALESCE(?, category), posted=COALESCE(posted, ?), deadline=COALESCE(?, deadline),
               description=?, employment_type=COALESCE(?, employment_type), active=?, last_seen=?
           WHERE id=?""",
        (",".join(sorted(sources)), job.title, job.location, json.dumps(job.locations), job.workplace,
         json.dumps(job.terms), job.category, job.posted, job.deadline, description, job.employment_type,
         int(job.active), ts, job.id),
    )
    return "updated"


def row_to_job(r: sqlite3.Row) -> Job:
    return Job(
        source=r["source"], company=r["company"], title=r["title"], url=r["url"],
        locations=json.loads(r["locations_json"] or "[]"), description=r["description"] or "",
        posted=r["posted"], deadline=r["deadline"], terms=json.loads(r["terms_json"] or "[]"),
        employment_type=r["employment_type"], workplace=r["workplace"],
        degrees=json.loads(r["degrees_json"] or "[]"), category=r["category"], active=bool(r["active"]),
    )


def set_status(con: sqlite3.Connection, pid: str, job_id: str, status: str | None, notes: str | None = None) -> None:
    if status is None:
        con.execute("DELETE FROM status WHERE profile_id=? AND job_id=?", (pid, job_id))
    else:
        prev = con.execute("SELECT applied_at, notes FROM status WHERE profile_id=? AND job_id=?", (pid, job_id)).fetchone()
        applied_at = (prev["applied_at"] if prev else None) or (now() if status == "Applied" else None)
        notes = notes if notes is not None else (prev["notes"] if prev else None)
        con.execute(
            "INSERT OR REPLACE INTO status (profile_id, job_id, status, notes, updated_at, applied_at) VALUES (?,?,?,?,?,?)",
            (pid, job_id, status, notes, now(), applied_at),
        )
    con.commit()


def set_notes(con: sqlite3.Connection, pid: str, job_id: str, notes: str) -> None:
    con.execute("UPDATE status SET notes=?, updated_at=? WHERE profile_id=? AND job_id=?", (notes, now(), pid, job_id))
    con.commit()


def forget_profile(con: sqlite3.Connection, pid: str) -> None:
    for table in ("matches", "status"):
        con.execute(f"DELETE FROM {table} WHERE profile_id=?", (pid,))
    con.execute("DELETE FROM jobs WHERE added_by=?", (pid,))
    con.execute("DELETE FROM meta WHERE key LIKE ?", (f"%:{pid}",))
    con.commit()


def get_meta(con: sqlite3.Connection, key: str) -> str | None:
    r = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r["value"] if r else None


def set_meta(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, value))
    con.commit()
