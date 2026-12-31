
# apps/console/views.py

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.shortcuts import render
from django.utils import timezone

from stores.models import Store
from subscriptions.models import (
    PaymentProof,
    Plan,
    Subscription,
)


@login_required
def dashboard(request):
    """
    Platform-wide dashboard.

    Only active Django staff users with the superadmin role
    can access this dashboard.
    """

    user = request.user

    if not (
        user.is_authenticated
        and user.is_active
        and user.is_staff
        and getattr(user, "role", None) == "superadmin"
    ):
        raise PermissionDenied(
            "You do not have permission to access the platform dashboard."
        )

    today = timezone.localdate()

    # --------------------------------------------------
    # STORES
    # --------------------------------------------------

    stores = Store.objects.all()

    store_stats = stores.aggregate(
        total=Count("pk"),
        active=Count("pk", filter=Q(is_active=True)),
        inactive=Count("pk", filter=Q(is_active=False)),
    )

    recent_stores = (
        stores
        .select_related("owner")
        .order_by("-created_at", "-pk")[:8]
    )

    # --------------------------------------------------
    # SUBSCRIPTION PLANS
    # --------------------------------------------------

    plans = Plan.objects.all()

    plan_stats = plans.aggregate(
        total=Count("pk"),
        active=Count("pk", filter=Q(is_active=True)),
        inactive=Count("pk", filter=Q(is_active=False)),
    )

    # --------------------------------------------------
    # SUBSCRIPTIONS
    # --------------------------------------------------

    subscriptions = Subscription.objects.all()

    subscription_stats = subscriptions.aggregate(
        total=Count("pk"),
        active=Count(
            "pk",
            filter=Q(
                status=Subscription.Status.ACTIVE,
                start_date__lte=today,
                end_date__gte=today,
            ),
        ),
        trial=Count(
            "pk",
            filter=Q(
                status=Subscription.Status.TRIAL,
                start_date__lte=today,
                end_date__gte=today,
            ),
        ),
        expired=Count(
            "pk",
            filter=Q(
                Q(status=Subscription.Status.EXPIRED)
                | Q(end_date__lt=today)
            ),
        ),
        suspended=Count(
            "pk",
            filter=Q(status=Subscription.Status.SUSPENDED),
        ),
    )

    recent_subscriptions = (
        subscriptions
        .select_related("store", "plan")
        .order_by("-created_at", "-pk")[:8]
    )

    # --------------------------------------------------
    # PAYMENT PROOFS
    # --------------------------------------------------

    payments = PaymentProof.objects.all()

    payment_stats = payments.aggregate(
        total=Count("pk"),
        pending=Count(
            "pk",
            filter=Q(status=PaymentProof.Status.PENDING),
        ),
        verified=Count(
            "pk",
            filter=Q(status=PaymentProof.Status.VERIFIED),
        ),
        rejected=Count(
            "pk",
            filter=Q(status=PaymentProof.Status.REJECTED),
        ),
    )

    pending_payments = (
        payments
        .filter(status=PaymentProof.Status.PENDING)
        .select_related("store", "plan")
        .order_by("submitted_at", "pk")[:10]
    )

    recent_payments = (
        payments
        .select_related("store", "plan", "reviewed_by")
        .order_by("-submitted_at", "-pk")[:8]
    )

    # --------------------------------------------------
    # DASHBOARD CONTEXT
    # --------------------------------------------------

    context = {
        "today": today,

        # Store metrics
        "stores": store_stats["total"],
        "active_stores": store_stats["active"],
        "inactive_stores": store_stats["inactive"],
        "recent_stores": recent_stores,

        # Plan metrics
        "plans": plan_stats["total"],
        "active_plans": plan_stats["active"],
        "inactive_plans": plan_stats["inactive"],

        # Subscription metrics
        "subscriptions": subscription_stats["total"],
        "active_subscriptions": subscription_stats["active"],
        "trial_subscriptions": subscription_stats["trial"],
        "expired_subscriptions": subscription_stats["expired"],
        "suspended_subscriptions": subscription_stats["suspended"],
        "recent_subscriptions": recent_subscriptions,

        # Payment metrics
        "total_payments": payment_stats["total"],
        "pending": payment_stats["pending"],
        "verified_payments": payment_stats["verified"],
        "rejected_payments": payment_stats["rejected"],
        "pending_payments": pending_payments,
        "recent_payments": recent_payments,
    }

    return render(
        request,
        "console/dashboard.html",
        context,
    )
