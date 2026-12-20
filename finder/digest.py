"""Daily digest per profile: top new matches since the last digest, plus deadlines in the next 7 days."""
from __future__ import annotations

import subprocess
from datetime import date, timedelta

from finder import profiles
from finder.storage import db

BASE = """FROM jobs j JOIN matches m ON m.job_id=j.id AND m.profile_id=:pid
          LEFT JOIN status s ON s.job_id=j.id AND s.profile_id=:pid
          WHERE m.passed=1 AND j.duplicate_of IS NULL AND j.active=1 AND COALESCE(s.status,'') != 'Not a fit'"""


def digest(pid: str, notify: bool = False) -> str:
    con = db.connect()
    prof = profiles.load(pid)
    since = db.get_meta(con, f"last_digest:{pid}") or "1970-01-01"
    new = con.execute(f"SELECT j.*, m.score {BASE} AND j.first_seen > :since ORDER BY m.score DESC LIMIT 10",
                      {"pid": pid, "since": since}).fetchall()
    today = date.today()
    soon = con.execute(
        f"SELECT j.*, s.status {BASE} AND j.deadline BETWEEN :a AND :b ORDER BY j.deadline",
        {"pid": pid, "a": today.isoformat(), "b": (today + timedelta(days=7)).isoformat()},
    ).fetchall()

    name = prof.get("name") or pid
    lines = [f"# Job digest for {name}, {today:%b %d, %Y}", "", f"## Top {len(new)} new matches"]
    for r in new:
        lines.append(f"- **{r['score']:.0f}** {r['company']}: {r['title']} ({r['location'] or 'location n/a'}) {r['url']}")
    if not new:
        lines.append("- Nothing new since the last digest.")
    lines += ["", "## Deadlines in the next 7 days"]
    for r in soon:
        lines.append(f"- {r['deadline']}: {r['company']}: {r['title']} {('[' + r['status'] + ']') if r['status'] else ''} {r['url']}")
    if not soon:
        lines.append("- None.")
    text = "\n".join(lines)

    (profiles.profile_dir(pid) / "digest.md").write_text(text)
    db.set_meta(con, f"last_digest:{pid}", db.now())
    print(text)

    if notify:
        msg = f"{len(new)} new matches" + (f", {len(soon)} deadlines this week" if soon else "")
        if new:
            msg += f". Top: {new[0]['company']} ({new[0]['score']:.0f})"
        msg = msg.replace('"', "'")
        title = f"Job finder: {name}".replace('"', "'")
        subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "{title}"'], check=False)
    return text
