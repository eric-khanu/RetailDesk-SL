import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from accounts.permissions import roles_required
from subscriptions.forms import PaymentProofForm
from subscriptions.models import PaymentProof, Subscription


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# STORE ACCESS
# ---------------------------------------------------------------------

def get_subscription_store(request):
    """
    Resolve the authenticated owner's store.

    Never accept a store ID from submitted form data or URL parameters.
    """

    user = request.user

    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if user.role == "superadmin":
        return None

    if user.role != "owner":
        raise PermissionDenied(
            "Only store owners can access the subscription portal."
        )

    store = getattr(request, "store", None)

    if store is None:
        store = getattr(user, "store", None)

    if store is None or user.store_id != store.pk:
        raise PermissionDenied(
            "Your account is not assigned to a valid store."
        )

    if not store.is_active:
        raise PermissionDenied(
            "Your store is inactive. Contact the platform administrator."
        )

    return store


# ---------------------------------------------------------------------
# SUBSCRIPTION PORTAL
# ---------------------------------------------------------------------

@login_required
@roles_required("owner", "superadmin")
@require_http_methods(["GET", "POST"])
def portal(request):

    if request.user.role == "superadmin":
        return redirect("console_dashboard")

    store = get_subscription_store(request)

    subscription = (
        Subscription.objects
        .for_store(store)
        .select_related(
            "plan",
            "created_by",
            "verified_by",
        )
        .order_by("-created_at", "-pk")
        .first()
    )

    payments = (
        PaymentProof.objects
        .for_store(store)
        .select_related(
            "plan",
            "reviewed_by",
        )
        .order_by("-submitted_at", "-pk")
    )

    if request.method == "POST":

        form = PaymentProofForm(
            request.POST,
            request.FILES,
            store=store,
        )

        if form.is_valid():
            try:
                with transaction.atomic():
                    payment = form.save()

                logger.info(
                    "Payment proof submitted. "
                    "Payment ID: %s, Store ID: %s, User ID: %s",
                    payment.pk,
                    store.pk,
                    request.user.pk,
                )

                messages.success(
                    request,
                    (
                        "Your payment proof has been submitted successfully. "
                        "It is awaiting administrator verification."
                    ),
                )

                return redirect(
                    "subscriptions:subscription_portal"
                )

            except ValidationError as exc:
                logger.warning(
                    "Payment proof validation failed. "
                    "Store ID: %s, User ID: %s, Errors: %s",
                    store.pk,
                    request.user.pk,
                    exc,
                )

                for error in exc.messages:
                    form.add_error(None, error)

            except IntegrityError:
                logger.warning(
                    "Payment proof integrity error. "
                    "Store ID: %s, User ID: %s",
                    store.pk,
                    request.user.pk,
                    exc_info=True,
                )

                form.add_error(
                    "reference",
                    "This payment reference has already been submitted.",
                )

            except Exception:
                logger.exception(
                    "Unexpected payment proof submission failure. "
                    "Store ID: %s, User ID: %s",
                    store.pk,
                    request.user.pk,
                )

                form.add_error(
                    None,
                    (
                        "We could not save your payment proof. "
                        "Please try again or contact the administrator."
                    ),
                )

    else:
        form = PaymentProofForm(store=store)

    context = {
        "store": store,
        "form": form,
        "subscription": subscription,
        "payments": payments,
        "today": timezone.localdate(),
        "pending_payments": payments.filter(
            status=PaymentProof.Status.PENDING,
        ).count(),
        "verified_payments": payments.filter(
            status=PaymentProof.Status.VERIFIED,
        ).count(),
        "rejected_payments": payments.filter(
            status=PaymentProof.Status.REJECTED,
        ).count(),
    }

    return render(
        request,
        "subscriptions/portal.html",
        context,
    )