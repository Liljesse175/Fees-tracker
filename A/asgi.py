"""ASGI config for SchoolFees Manager."""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'A.settings')

application = get_asgi_application()
