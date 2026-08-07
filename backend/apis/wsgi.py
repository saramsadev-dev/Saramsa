"""
WSGI config for apis project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

from .observability.bootstrap import setup_observability


os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'apis.settings')

# Must come before get_wsgi_application(): the handler snapshots
# settings.MIDDLEWARE at construction, so the request-span middleware has to be
# in place first. See apis/observability/bootstrap.py.
setup_observability()
application = get_wsgi_application()
