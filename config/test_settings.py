import os

os.environ.setdefault("DJANGO_SECRET_KEY", "local-test-key-no-production-use-at-least-32-bytes")

from .settings import *  # noqa: E402,F403

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
