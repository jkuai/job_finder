#!/bin/sh
# Start the web app the way a host runs it: sign-in settings from env, listen on $PORT.
set -e
cd "$(dirname "$0")/.."
python scripts/write_secrets.py
exec python -m streamlit run finder/ui/app.py \
  --server.port "${PORT:-8501}" --server.address 0.0.0.0 --server.headless true
