"""Paths, shared settings and environment."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# Where resumes, profiles and the job database live. Hosted: point this at a permanent volume (e.g. /data).
DATA_DIR = Path(os.environ.get("FINDER_DATA_DIR") or ROOT / "data")
DB_PATH = DATA_DIR / "jobs.db"
PROFILES_DIR = DATA_DIR / "profiles"
SETTINGS_PATH = ROOT / "settings.yaml"
COMPANIES_PATH = ROOT / "companies.yaml"


def load_settings(path: Path = SETTINGS_PATH) -> dict:
    with open(path) as f:
        return yaml.safe_load(f) or {}


def load_companies(path: Path = COMPANIES_PATH) -> dict:
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    out = {k: [str(s) for s in (v or [])] for k, v in data.items() if k != "names"}
    out["names"] = data.get("names") or {}
    return out


def env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def hosted() -> bool:
    """True on a server (set by the Dockerfile, or Railway itself). Hosted sites must never run without sign-in."""
    return bool(env("FINDER_HOSTED") or env("RAILWAY_ENVIRONMENT_ID") or env("RAILWAY_PUBLIC_DOMAIN"))
