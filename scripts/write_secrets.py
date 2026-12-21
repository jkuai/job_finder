"""Write .streamlit/secrets.toml (Google sign-in settings) from environment variables.

Used when hosting: the host stores the values as environment variables, and this turns them into
the file Streamlit reads. Does nothing unless GOOGLE_CLIENT_ID is set, so local use is unaffected.

  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET   from Google Cloud (OAuth client, type "Web application")
  AUTH_COOKIE_SECRET                       a long random string (python -c "import secrets; print(secrets.token_hex(32))")
  AUTH_REDIRECT_URI                        https://<your-site>/oauth2callback (Railway: filled in from RAILWAY_PUBLIC_DOMAIN)
"""
import json
import os
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / ".streamlit" / "secrets.toml"


def main() -> int:
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    if not client_id:
        print("Sign-in not configured (GOOGLE_CLIENT_ID unset): running without login.")
        return 0
    redirect = os.environ.get("AUTH_REDIRECT_URI", "").strip()
    if not redirect and os.environ.get("RAILWAY_PUBLIC_DOMAIN"):
        redirect = f"https://{os.environ['RAILWAY_PUBLIC_DOMAIN']}/oauth2callback"
    values = {
        "redirect_uri": redirect,
        "cookie_secret": os.environ.get("AUTH_COOKIE_SECRET", "").strip(),
        "client_id": client_id,
        "client_secret": os.environ.get("GOOGLE_CLIENT_SECRET", "").strip(),
        "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
    }
    missing = [k for k, v in values.items() if not v]
    if missing:
        print(f"Sign-in settings missing: {', '.join(missing)}. Refusing to start without login.", file=sys.stderr)
        return 1
    if len(values["cookie_secret"]) < 32:
        print("AUTH_COOKIE_SECRET must be at least 32 characters.", file=sys.stderr)
        return 1
    if not os.environ.get("ALLOWED_EMAILS", "").strip():
        print("Warning: ALLOWED_EMAILS is empty, so nobody can sign in yet.", file=sys.stderr)
    OUT.parent.mkdir(exist_ok=True)
    # json.dumps gives valid TOML basic strings for these values
    OUT.write_text("[auth]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in values.items()))
    OUT.chmod(0o600)
    print(f"Sign-in configured (redirect {redirect}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
