
from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.deprecation import MiddlewareMixin


# ---------------------------------------------------------------------
# ROUTE EXEMPTIONS
# ---------------------------------------------------------------------

EXEMPT_NAMES = {
    "login",
    "logout",
    "subscription_portal",
    "profile",
}

# Requests to these paths should not be blocked by subscription checks.
EXEMPT_PATH_PREFIXES = (
    "/static/",
    "/media/",
    "/favicon.ico",
)


# ---------------------------------------------------------------------
# STORE CONTEXT MIDDLEWARE
# ---------------------------------------------------------------------

class StoreContextMiddleware(MiddlewareMixin):
    """
    Bind each authenticated non-superadmin request to its own store.

    Tenant identity is derived from the authenticated user's store
    relationship, never from a URL parameter, query string or POST body.

    Middleware ordering requirements:
      - SessionMiddleware must run before this middleware.
      - AuthenticationMiddleware must run before this middleware.
    """

    def process_request(self, request):
        request.store = None

        user = getattr(request, "user", None)

        if not user or not user.is_authenticated:
            return None

        # Superadmins do not automatically inherit a store.
        # Store selection for superadmins requires a separate,
        # explicitly authorized workflow.
        if getattr(user, "role", None) == "superadmin":
            return None

        store = getattr(user, "store", None)

        if store is None:
            logout(request)
            return redirect("accounts:login")

        if not store.is_active:
            logout(request)
            return redirect("accounts:login")

        # Prevent a session previously bound to another tenant
        # from silently switching to a different store.
        bound_store_id = request.session.get("bound_store_id")

        if bound_store_id is not None:
            try:
                bound_store_id = int(bound_store_id)
            except (TypeError, ValueError):
                logout(request)
                return redirect("accounts:login")

            if bound_store_id != store.pk:
                logout(request)
                return redirect("accounts:login")

        # Bind the session to the authenticated user's store.
        request.session["bound_store_id"] = store.pk

        request.store = store

        return None


# ---------------------------------------------------------------------
# SUBSCRIPTION GATE MIDDLEWARE
# ---------------------------------------------------------------------

class SubscriptionGateMiddleware(MiddlewareMixin):
    """
    Restrict store access when its subscription is not valid.

    This middleware:
      - Runs after StoreContextMiddleware.
      - Uses the resolved URL name to identify exempt views.
      - Allows the subscription portal to remain accessible.
      - Requires an active, unexpired subscription.
      - Optionally requires a verified first payment.
    """

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, "user", None)

        if not user or not user.is_authenticated:
            return None

        # Superadmins are not restricted by an individual store's
        # subscription.
        if getattr(user, "role", None) == "superadmin":
            return None

        store = getattr(request, "store", None)

        # StoreContextMiddleware is responsible for binding the store.
        if store is None:
            return None

        # Allow static and media requests.
        if request.path.startswith(EXEMPT_PATH_PREFIXES):
            return None

        # URL resolution is available in process_view().
        match = getattr(request, "resolver_match", None)
        url_name = getattr(match, "url_name", None)

        if url_name in EXEMPT_NAMES:
            return None

        if not self._subscription_is_valid(store):
            return redirect("subscriptions:subscription_portal")

        return None

    @staticmethod
    def _subscription_is_valid(store):
        """
        Return True only when the store has a valid subscription.

        The latest subscription record determines the store's
        subscription state.
        """
        from subscriptions.models import (
            Subscription,
            PaymentProof,
        )

        today = timezone.localdate()

        subscription = (
            Subscription.objects
            .filter(store=store)
            .order_by("-end_date", "-pk")
            .first()
        )

        if subscription is None:
            return False

        if subscription.status != Subscription.Status.ACTIVE:
            return False

        if subscription.end_date is None:
            return False

        if subscription.end_date < today:
            return False

        # Optional first-payment verification requirement.
        require_first_payment = getattr(
            settings,
            "REQUIRE_FIRST_PAYMENT_BEFORE_USE",
            False,
        )

        if require_first_payment:
            verified_payment_exists = (
                PaymentProof.objects
                .filter(
                    store=store,
                    status=PaymentProof.Status.VERIFIED,
                )
                .exists()
            )

            if not verified_payment_exists:
                return False

        return True
