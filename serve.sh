#!/bin/sh
# Production server for self-hosting (e.g. an old laptop). Reads settings from .env.
# Listens on 127.0.0.1 only: put a tunnel or reverse proxy in front for public access.
# Set HOST=0.0.0.0 to reach it from other devices on your home network instead.
cd "$(dirname "$0")"
exec ./venv/bin/gunicorn app:app \
  --bind "${HOST:-127.0.0.1}:${PORT:-8000}" \
  --workers 1 --threads 4 --timeout 180 \
  --access-logfile -
