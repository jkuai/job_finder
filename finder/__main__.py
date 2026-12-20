"""Command line. Most people only need `ui`; everything else is also available there.

  python -m finder ui                          open the web app (create profiles, see matches)
  python -m finder run [--profile ID]          refresh postings and scores (all profiles by default)
  python -m finder run --digest                ...then write each profile's digest and show a Mac notification
  python -m finder digest --profile ID         top new matches + deadlines in the next 7 days
  python -m finder profiles                    list profiles
  python -m finder new-profile NAME RESUME     create a profile from a resume file (pre-filled from it)
  python -m finder add URL --profile ID --company X --title Y [--location Z] [--description-file F]
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from pathlib import Path

from finder.config import ROOT


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="finder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="refresh postings and scores")
    r.add_argument("--profile", action="append", help="only this profile (repeatable); default: all")
    r.add_argument("--no-fetch", action="store_true", help="re-filter and re-score without downloading")
    r.add_argument("--no-llm", action="store_true", help="skip the Claude summaries")
    r.add_argument("--digest", action="store_true", help="write the digest afterwards and notify")
    d = sub.add_parser("digest", help="top new matches and upcoming deadlines")
    d.add_argument("--profile", action="append")
    sub.add_parser("ui", help="open the web app")
    sub.add_parser("profiles", help="list profiles")
    n = sub.add_parser("new-profile", help="create a profile from a resume")
    n.add_argument("name")
    n.add_argument("resume", type=Path)
    a = sub.add_parser("add", help="add a posting by hand (LinkedIn, SCOPE, Handshake, ...)")
    a.add_argument("url")
    a.add_argument("--profile", required=True)
    a.add_argument("--company", required=True)
    a.add_argument("--title", required=True)
    a.add_argument("--location", default="")
    a.add_argument("--description-file", type=Path)
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    from finder import profiles

    if args.cmd == "run":
        from finder.pipeline import run

        run(profile_ids=args.profile, fetch=not args.no_fetch, llm=not args.no_llm)
        if args.digest:
            from finder.digest import digest

            for pid in args.profile or profiles.list_profiles():
                digest(pid, notify=True)
    elif args.cmd == "digest":
        from finder.digest import digest

        for pid in args.profile or profiles.list_profiles():
            digest(pid)
    elif args.cmd == "ui":
        # run from the project folder so .streamlit/config.toml (theme) is picked up
        return subprocess.call([sys.executable, "-m", "streamlit", "run", str(ROOT / "finder" / "ui" / "app.py")], cwd=ROOT)
    elif args.cmd == "profiles":
        for pid in profiles.list_profiles():
            p = profiles.load(pid)
            print(f"{pid}\t{p.get('name')}\t{', '.join(p.get('job_types') or [])}\t{', '.join(p.get('fields') or {})}")
    elif args.cmd == "new-profile":
        p = profiles.create(args.name, args.resume.name, args.resume.read_bytes())
        print(f"Created profile '{p['id']}'. Review it on the My profile tab, then refresh.")
    elif args.cmd == "add":
        from finder.pipeline import add_manual
        from finder.storage import db

        desc = args.description_file.read_text() if args.description_file else ""
        con = db.connect()
        jid = add_manual(con, args.profile, args.url, args.company, args.title, args.location, desc)
        row = con.execute("SELECT score, filter_reason FROM matches WHERE profile_id=? AND job_id=?", (args.profile, jid)).fetchone()
        print(f"Added. Fit score {row['score']:.0f}/100" + (f" (note: {row['filter_reason']})" if row["filter_reason"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
