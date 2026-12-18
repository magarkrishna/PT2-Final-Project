"""ASGI config for the SpeakerScore project."""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "speakerscore.settings")

application = get_asgi_application()
