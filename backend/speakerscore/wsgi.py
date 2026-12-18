"""WSGI config for the SpeakerScore project."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "speakerscore.settings")

application = get_wsgi_application()
