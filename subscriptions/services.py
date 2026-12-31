
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from stores.models import Store
from .models import PaymentProof, Plan, Subscription


def _require_active_user(user, message):
    if (
        user is None
        or not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
    ):
        raise ValidationError(message)


# ---------------------------------------------------------------------
# SUBSCRIPTION CREATION
# ---------------------------------------------------------------------

@transaction.atomic
def create_subscription(
    *,
    store,
    plan,
    created_by,
    start_date=None,
    status=None,
    verified_by=None,
):
    """
    Create a subscription for a store.

    Subscription periods are inclusive:
    a 30-day subscription starting on 1 January ends on 30 January.

    Defaults:
    - Trial plan: TRIAL
    - Paid plan: PENDING

    A paid subscription cannot be ACTIVE without an administrator
    recorded as its verifier.
    """

    if not isinstance(store, Store) or not store.pk:
        raise ValidationError("A valid saved store is required.")

    if not isinstance(plan, Plan) or not plan.pk:
        raise ValidationError("A valid saved subscription plan is required.")

    _require_active_user(
        created_by,
        "An authenticated, active creator is required.",
    )

    # Re-fetch the plan so the service validates its current database state.
    try:
        plan = Plan.objects.select_for_update().get(pk=plan.pk)
    except Plan.DoesNotExist:
        raise ValidationError("The selected subscription plan no longer exists.")

    if not plan.is_active:
        raise ValidationError("This subscription plan is inactive.")

    if plan.duration_days < 1:
        raise ValidationError("The subscription plan duration must be positive.")

    if status is None:
        status = (
            Subscription.Status.TRIAL
            if plan.is_trial
            else Subscription.Status.PENDING
        )

    allowed_trial_statuses = {
        Subscription.Status.TRIAL,
        Subscription.Status.EXPIRED,
        Subscription.Status.SUSPENDED,
    }

    if plan.is_trial and status not in allowed_trial_statuses:
        raise ValidationError(
            "A trial plan cannot be used for a paid subscription."
        )

    if not plan.is_trial and status == Subscription.Status.TRIAL:
        raise ValidationError(
            "A trial status requires a trial subscription plan."
        )

    if verified_by is not None:
        _require_active_user(
            verified_by,
            "A valid, active verifying user is required.",
        )

    if (
        status == Subscription.Status.ACTIVE
        and not plan.is_trial
        and verified_by is None
    ):
        raise ValidationError(
            "A paid subscription cannot be activated without verification."
        )

    start_date = start_date or timezone.localdate()
    end_date = start_date + timedelta(days=plan.duration_days - 1)

    subscription = Subscription(
        store=store,
        plan=plan,
        start_date=start_date,
        end_date=end_date,
        status=status,
        created_by=created_by,
        verified_by=verified_by,
        verified_at=timezone.now() if verified_by else None,
    )

    subscription.full_clean()
    subscription.save()

    return subscription


# ---------------------------------------------------------------------
# PAYMENT REVIEW
# ---------------------------------------------------------------------

@transaction.atomic
def review_payment_proof(
    *,
    payment_proof,
    reviewer,
    decision,
    feedback="",
):
    """
    Approve or reject a pending payment proof.

    Approval:
    1. Locks the payment record.
    2. Confirms that it is still pending.
    3. Records the reviewer and review timestamp.
    4. Creates an active paid subscription.
    5. Commits both changes together.

    If subscription creation fails, payment approval is rolled back.
    """

    _require_active_user(
        reviewer,
        "An authenticated, active reviewer is required.",
    )

    if not reviewer.is_staff:
        raise ValidationError(
            "Only an active staff administrator can review payments."
        )

    valid_decisions = {
        PaymentProof.Status.VERIFIED,
        PaymentProof.Status.REJECTED,
    }

    if decision not in valid_decisions:
        raise ValidationError("Choose either VERIFIED or REJECTED.")

    payment_id = (
        payment_proof.pk
        if isinstance(payment_proof, PaymentProof)
        else payment_proof
    )

    if not payment_id:
        raise ValidationError("A valid payment record is required.")

    try:
        payment = (
            PaymentProof._base_manager
            .select_for_update()
            .select_related("store", "plan")
            .get(pk=payment_id)
        )
    except PaymentProof.DoesNotExist:
        raise ValidationError("Payment record not found.")

    if payment.status != PaymentProof.Status.PENDING:
        raise ValidationError("This payment has already been reviewed.")

    if decision == PaymentProof.Status.VERIFIED:
        if payment.plan.is_trial or payment.plan.price <= 0:
            raise ValidationError(
                "This payment does not reference a valid paid plan."
            )

        if not payment.plan.is_active:
            raise ValidationError(
                "The selected plan is inactive. Reactivate it before approval."
            )

    payment.status = decision
    payment.feedback = (feedback or "").strip()
    payment.reviewed_by = reviewer
    payment.reviewed_at = timezone.now()

    payment.full_clean()
    payment.save(
        update_fields=(
            "status",
            "feedback",
            "reviewed_by",
            "reviewed_at",
        )
    )

    subscription = None

    if decision == PaymentProof.Status.VERIFIED:
        subscription = create_subscription(
            store=payment.store,
            plan=payment.plan,
            created_by=reviewer,
            status=Subscription.Status.ACTIVE,
            verified_by=reviewer,
        )

    return payment, subscription
