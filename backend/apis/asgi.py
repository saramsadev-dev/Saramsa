"""
ASGI config for apis project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/asgi/
"""

import os

from django.core.asgi import get_asgi_application

from .observability.bootstrap import setup_observability

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'apis.settings')

# Same ordering requirement as wsgi.py — ASGIHandler also builds its middleware
# chain at construction. Production runs WSGI today, so this path is unused;
# it is here so switching servers does not silently drop telemetry.
setup_observability()
application = get_asgi_application()
