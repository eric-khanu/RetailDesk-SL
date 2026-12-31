from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MinValueValidator,
)
from django.db import models
from django.db.models import Q
from django.utils import timezone

from stores.managers import StoreScopedManager


# ---------------------------------------------------------------------
# PAYMENT FILE VALIDATION
# ---------------------------------------------------------------------

MAX_PAYMENT_PROOF_SIZE = 5 * 1024 * 1024  # 5 MB

PAYMENT_PROOF_ALLOWED_EXTENSIONS = (
    "jpg",
    "jpeg",
    "png",
    "pdf",
)


def validate_payment_proof_size(file):
    """Reject payment evidence larger than 5 MB."""
    if file and file.size > MAX_PAYMENT_PROOF_SIZE:
        raise ValidationError(
            "Payment proof must not exceed 5 MB."
        )


payment_proof_validators = [
    FileExtensionValidator(
        allowed_extensions=PAYMENT_PROOF_ALLOWED_EXTENSIONS,
    ),
    validate_payment_proof_size,
]


# ---------------------------------------------------------------------
# SUBSCRIPTION PLAN
# ---------------------------------------------------------------------

class Plan(models.Model):
    """
    Subscription packages available to retail stores.
    """

    name = models.CharField(
        max_length=80,
        unique=True,
    )

    description = models.TextField(blank=True)

    duration_days = models.PositiveIntegerField(
        default=30,
        validators=[MinValueValidator(1)],
        help_text="Subscription duration in days.",
    )

    price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
        ],
    )

    currency = models.CharField(
        max_length=3,
        default="SLE",
        help_text="Three-letter ISO currency code, e.g. SLE.",
    )

    is_trial = models.BooleanField(default=False)

    is_active = models.BooleanField(
        default=True,
        db_index=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Plans are global, not store-scoped.
    objects = models.Manager()

    class Meta:
        ordering = ("duration_days", "price", "name")

        indexes = [
            models.Index(
                fields=("is_active", "duration_days"),
                name="plan_active_duration_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=Q(duration_days__gte=1),
                name="plan_duration_positive",
            ),
            models.CheckConstraint(
                condition=Q(price__gte=Decimal("0.00")),
                name="plan_price_nonnegative",
            ),
        ]

    def clean(self):
        super().clean()

        self.name = (self.name or "").strip()
        self.currency = (self.currency or "").strip().upper()

        errors = {}

        if not self.name:
            errors["name"] = "Plan name is required."

        if (
            len(self.currency) != 3
            or not self.currency.isascii()
            or not self.currency.isalpha()
        ):
            errors["currency"] = (
                "Currency must be a three-letter ISO currency code."
            )

        if self.price is not None and self.price < Decimal("0.00"):
            errors["price"] = "Plan price cannot be negative."

        if self.is_trial and self.price != Decimal("0.00"):
            errors["price"] = (
                "A trial plan must have a price of zero."
            )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.name} ({self.duration_days} days)"


# ---------------------------------------------------------------------
# STORE SUBSCRIPTION
# ---------------------------------------------------------------------

class Subscription(models.Model):
    """
    A subscription period assigned to a store.

    - Trial subscriptions use TRIAL.
    - Paid subscriptions awaiting payment approval use PENDING.
    - Approved paid subscriptions use ACTIVE.
    - Only current ACTIVE or TRIAL subscriptions grant access.
    """

    class Status(models.TextChoices):
        TRIAL = "trial", "Trial"
        ACTIVE = "active", "Active"
        EXPIRED = "expired", "Expired"
        PENDING = "pending_verification", "Pending verification"
        SUSPENDED = "suspended", "Suspended"

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="subscriptions",
    )

    plan = models.ForeignKey(
        Plan,
        on_delete=models.PROTECT,
        related_name="subscriptions",
    )

    start_date = models.DateField()
    end_date = models.DateField()

    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="subscriptions_created",
    )

    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="subscriptions_verified",
    )

    verified_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    suspension_reason = models.TextField(blank=True)
    admin_notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = StoreScopedManager()

    class Meta:
        ordering = ("-start_date", "-created_at")

        indexes = [
            models.Index(
                fields=("store", "status"),
                name="sub_store_status_idx",
            ),
            models.Index(
                fields=("store", "end_date"),
                name="sub_store_end_date_idx",
            ),
            models.Index(
                fields=("status", "end_date"),
                name="sub_status_end_date_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=Q(
                    end_date__gte=models.F("start_date"),
                ),
                name="subscription_valid_date_range",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        verified_by__isnull=True,
                        verified_at__isnull=True,
                    )
                    | Q(
                        verified_by__isnull=False,
                        verified_at__isnull=False,
                    )
                ),
                name="subscription_verification_pair",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        # Date validation.
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                errors["end_date"] = (
                    "End date cannot be earlier than start date."
                )

        # Plan and status consistency.
        if self.plan_id:
            plan = self.plan

            if plan.is_trial:
                allowed_trial_statuses = {
                    self.Status.TRIAL,
                    self.Status.EXPIRED,
                    self.Status.SUSPENDED,
                }

                if self.status not in allowed_trial_statuses:
                    errors["status"] = (
                        "A trial plan must use trial status, "
                        "unless expired or suspended."
                    )

            elif self.status == self.Status.TRIAL:
                errors["plan"] = (
                    "A trial subscription must use a trial plan."
                )

            # Paid ACTIVE subscriptions must have been verified.
            elif (
                self.status == self.Status.ACTIVE
                and not self.verified_by_id
            ):
                errors["verified_by"] = (
                    "An active paid subscription must have "
                    "a verifying administrator."
                )

        # Verification fields must always be supplied together.
        if (
            self.verified_by_id is None
            and self.verified_at is not None
        ):
            errors["verified_at"] = (
                "A verification timestamp requires a verifying user."
            )

        elif (
            self.verified_by_id is not None
            and self.verified_at is None
        ):
            errors["verified_at"] = (
                "A verifying user requires a verification timestamp."
            )

        if errors:
            raise ValidationError(errors)

    @property
    def is_current(self):
        today = timezone.localdate()

        return (
            self.status in {
                self.Status.ACTIVE,
                self.Status.TRIAL,
            }
            and self.start_date is not None
            and self.end_date is not None
            and self.start_date <= today <= self.end_date
        )

    @property
    def days_remaining(self):
        if not self.is_current:
            return 0

        return max(
            (self.end_date - timezone.localdate()).days,
            0,
        )

    @property
    def is_expired(self):
        today = timezone.localdate()

        return (
            self.end_date is not None
            and self.end_date < today
        )

    def __str__(self):
        store_name = self.store.name if self.store_id else "Unassigned"
        plan_name = self.plan.name if self.plan_id else "No plan"

        return (
            f"{store_name} - {plan_name} - "
            f"{self.get_status_display()}"
        )


# ---------------------------------------------------------------------
# PAYMENT PROOF
# ---------------------------------------------------------------------

class PaymentProof(models.Model):
    """
    Payment evidence submitted by a store.

    Submission details are immutable after submission.
    An administrator can review a pending record once.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    class Method(models.TextChoices):
        MOBILE_MONEY = "mobile_money", "Mobile Money"
        BANK_TRANSFER = "bank_transfer", "Bank Transfer"
        CASH_DEPOSIT = "cash_deposit", "Cash Deposit"
        OTHER = "other", "Other"

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="payment_proofs",
    )

    plan = models.ForeignKey(
        Plan,
        on_delete=models.PROTECT,
        related_name="payment_proofs",
    )

    method = models.CharField(
        max_length=30,
        choices=Method.choices,
    )

    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0.01")),
        ],
    )

    reference = models.CharField(max_length=120)

    proof = models.FileField(
        upload_to="payment-proofs/%Y/%m/",
        validators=payment_proof_validators,
    )

    notes = models.TextField(blank=True)

    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    feedback = models.TextField(blank=True)

    submitted_at = models.DateTimeField(auto_now_add=True)

    reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="payment_proofs_reviewed",
    )

    objects = StoreScopedManager()

    class Meta:
        ordering = ("-submitted_at",)

        indexes = [
            models.Index(
                fields=("store", "status"),
                name="proof_store_status_idx",
            ),
            models.Index(
                fields=("status", "submitted_at"),
                name="proof_status_date_idx",
            ),
        ]

        constraints = [
            models.UniqueConstraint(
                fields=("store", "reference"),
                name="unique_payment_reference_per_store",
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0.00")),
                name="payment_proof_amount_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status="pending",
                        reviewed_by__isnull=True,
                        reviewed_at__isnull=True,
                    )
                    | Q(
                        status__in=("verified", "rejected"),
                        reviewed_by__isnull=False,
                        reviewed_at__isnull=False,
                    )
                ),
                name="payment_review_details_consistent",
            ),
        ]

    def clean(self):
        super().clean()

        self.reference = (self.reference or "").strip()

        errors = {}

        if not self.reference:
            errors["reference"] = "Payment reference is required."

        if (
            self.amount is not None
            and self.amount <= Decimal("0.00")
        ):
            errors["amount"] = (
                "Payment amount must be greater than zero."
            )

        if self.status == self.Status.PENDING:
            if self.reviewed_by_id is not None or self.reviewed_at is not None:
                errors["reviewed_at"] = (
                    "Pending payments cannot have review details."
                )

        elif self.status in {
            self.Status.VERIFIED,
            self.Status.REJECTED,
        }:
            if self.reviewed_by_id is None:
                errors["reviewed_by"] = (
                    "A reviewer is required for a reviewed payment."
                )

            if self.reviewed_at is None:
                errors["reviewed_at"] = (
                    "A review timestamp is required."
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        """
        Protect original payment submission details.

        A pending payment can transition to VERIFIED or REJECTED.
        Once reviewed, its review decision and submission data
        cannot be changed through model.save().
        """

        if self.pk:
            old = (
                type(self)._base_manager
                .get(pk=self.pk)
            )

            immutable_fields = (
                "store_id",
                "plan_id",
                "method",
                "amount",
                "reference",
                "notes",
                "submitted_at",
            )

            for field in immutable_fields:
                if getattr(old, field) != getattr(self, field):
                    raise ValidationError(
                        "Submitted payment details are immutable."
                    )

            old_proof_name = old.proof.name if old.proof else ""
            new_proof_name = self.proof.name if self.proof else ""

            if old_proof_name != new_proof_name:
                raise ValidationError(
                    "Submitted payment evidence cannot be replaced."
                )

            # A reviewed payment is permanently locked.
            if old.status != self.Status.PENDING:
                review_fields = (
                    "status",
                    "feedback",
                    "reviewed_at",
                    "reviewed_by_id",
                )

                changed_review_fields = [
                    field
                    for field in review_fields
                    if getattr(old, field) != getattr(self, field)
                ]

                if changed_review_fields:
                    raise ValidationError(
                        "A reviewed payment record cannot be changed."
                    )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Payment proof records cannot be deleted."
        )

    def __str__(self):
        store_name = self.store.name if self.store_id else "Unassigned"

        return (
            f"{store_name} - {self.reference} - "
            f"{self.get_status_display()}"
        )