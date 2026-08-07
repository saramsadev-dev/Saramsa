"""
WSGI config for apis project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/
"""

import os

import django
from django.core.wsgi import get_wsgi_application

from .infrastructure.otel import setup_otel


os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'apis.settings')

# setup_otel() sits between the two: it needs LOGGING applied to attach its log
# handler, and it must run before the WSGI handler is built, since Django
# snapshots settings.MIDDLEWARE at construction and the request-span middleware
# has to be in that list already. django.setup() applies LOGGING on its own.
django.setup()
setup_otel()
application = get_wsgi_application()
