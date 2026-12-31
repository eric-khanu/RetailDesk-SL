
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from django.conf import settings
from django.conf.urls.static import static


urlpatterns = [
    # --------------------------------------------------
    # Django administration
    # --------------------------------------------------
    path("django-admin/", admin.site.urls),

    # --------------------------------------------------
    # Authentication and user accounts
    # --------------------------------------------------
    path("accounts/", include("accounts.urls")),

    # --------------------------------------------------
    # Store operations
    # --------------------------------------------------
    path("inventory/", include("inventory.urls")),
    path("sales/", include("sales.urls")),

    # --------------------------------------------------
    # Reports and analytics
    # --------------------------------------------------
    path("reports/", include("reports.urls")),

    # --------------------------------------------------
    # Subscription and billing
    # --------------------------------------------------
    path("subscriptions/", include("subscriptions.urls")),

    # --------------------------------------------------
    # Platform superadmin console
    # --------------------------------------------------
    path("console/", include("console.urls")),

    # --------------------------------------------------
    # Core pages and store dashboard
    # Keep this last because it may contain a catch-all route.
    # --------------------------------------------------
    path("", include("core.urls")),
]


if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )