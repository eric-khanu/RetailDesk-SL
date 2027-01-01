
"""
ASGI configuration for RetailDesk SL.
"""

import os

from django.core.asgi import get_asgi_application


os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings",
)

application = get_asgi_application()

# Compatibility alias
app = application
