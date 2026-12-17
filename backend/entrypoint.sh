#!/bin/sh
set -e

python manage.py migrate --noinput

exec gunicorn speakerscore.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers 2 \
    --threads 4 \
    --timeout 300 \
    --access-logfile - \
    --error-logfile -
