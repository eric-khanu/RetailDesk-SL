
"""
WSGI configuration for RetailDesk SL.
"""

import os

from django.core.wsgi import get_wsgi_application


os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings",
)

application = get_wsgi_application()

# Compatibility alias
app = application
