#!/bin/sh
set -eu

if [ -z "${DJANGO_SECRET_KEY:-}" ]; then
    key_file=/data/config/secret-key
    if [ ! -s "$key_file" ]; then
        umask 077
        python -c 'from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())' > "$key_file.tmp"
        mv "$key_file.tmp" "$key_file"
    fi
    export DJANGO_SECRET_KEY="$(cat "$key_file")"
fi

python manage.py migrate --noinput
exec "$@"
