
"""
WSGI configuration for RetailDesk SL.

Exposes the WSGI callable as a module-level variable
named ``application`` for production deployment.
"""

import os
import logging

from django.core.wsgi import get_wsgi_application


# ============================================================
# CONFIGURATION
# ============================================================

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings",
)


# ============================================================
# LOGGING
# ============================================================

logger = logging.getLogger(__name__)


# ============================================================
# WSGI APPLICATION
# ============================================================

try:
    application = get_wsgi_application()
    logger.info("RetailDesk SL WSGI application initialized successfully.")

except Exception:
    logger.exception("Failed to initialize RetailDesk SL WSGI application.")
    raise


# Compatibility alias
app = application
