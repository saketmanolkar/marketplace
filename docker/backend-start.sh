#!/bin/sh
set -eu

# Keep the local container's signing key across restarts and Gunicorn workers.
# An explicit runtime key takes priority. Never store the key in public media.
if [ -z "${DJANGO_SECRET_KEY:-}" ] && [ ! -s "$DJANGO_SECRET_KEY_FILE" ]; then
    (umask 077 && python -c 'import secrets; print(secrets.token_urlsafe(64))' > "$DJANGO_SECRET_KEY_FILE.tmp")
    mv "$DJANGO_SECRET_KEY_FILE.tmp" "$DJANGO_SECRET_KEY_FILE"
fi

# Decide whether this is a new shop before migrations create any tables.
# Fail closed so neither Gunicorn nor the worker starts on an initialization error.
python -m docker.initialize
python manage.py collectstatic --noinput --verbosity 0

# Compose manages the process. Avoid creating a control socket in the read-only
# source directory and allow time for AI requests before recycling a worker.
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2 --timeout 75 --no-control-socket
