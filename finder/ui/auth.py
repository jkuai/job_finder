"""Sign-in for the hosted website.

Local use (no [auth] section in .streamlit/secrets.toml): no sign-in, every profile is visible.
Hosted without working sign-in settings: the site is locked for everyone and says which settings are missing.
Hosted (auth configured): people sign in with Google, only emails in ALLOWED_EMAILS get in,
and each person only sees the profiles they created.
"""
from __future__ import annotations

import streamlit as st

from finder.config import env, hosted

REQUIRED = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "AUTH_COOKIE_SECRET", "ALLOWED_EMAILS")


def auth_configured() -> bool:
    try:
        return "auth" in st.secrets
    except Exception:          # no secrets file at all
        return False


def allowed_emails() -> set[str]:
    return {e.strip().lower() for e in (env("ALLOWED_EMAILS") or "").replace(";", ",").split(",") if e.strip()}


def is_allowed(email: str | None, allowlist: set[str]) -> bool:
    """Allowlist entries are full emails, or '@domain.com' to let in a whole domain."""
    if not email:
        return False
    email = email.lower()
    return email in allowlist or any(a.startswith("@") and email.endswith(a) for a in allowlist)


def current_user() -> str | None:
    """None in local mode. Otherwise the signed-in, allowed email; anyone else sees the sign-in page and stops here."""
    if not auth_configured():
        if not hosted():
            return None
        st.title("🔎 Job finder")
        st.error("This site is locked because sign-in isn't set up yet.")
        missing = [k for k in REQUIRED if not env(k)]
        st.write("Site owner: " + (f"add these variables on the host, then redeploy: {', '.join(missing)}." if missing
                                   else "a sign-in setting is invalid. The host's deploy log says which one."))
        st.stop()
    if not st.user.is_logged_in:
        st.title("🔎 Job finder")
        st.write("Find internships and jobs ranked against your resume. Sign in to see your matches.")
        if st.button("Sign in with Google", type="primary"):
            st.login()
        st.caption("Only invited emails can use this site. Your resume is visible only to you and the site's owner.")
        st.stop()
    email = str(st.user.get("email") or "").lower()
    if not is_allowed(email, allowed_emails()) or not st.user.get("email_verified"):
        st.title("🔎 Job finder")
        st.error(f"{email or 'This account'} isn't on the invite list. Ask the site's owner to add you.")
        if st.button("Log out"):
            st.logout()
        st.stop()
    return email
