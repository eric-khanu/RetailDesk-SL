
from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.html import format_html

from .models import Plan, Subscription, PaymentProof
from .services import review_payment_proof


# =====================================================================
# ADMIN FORMS
# =====================================================================

class SubscriptionAdminForm(forms.ModelForm):
    """
    Creator and verification details are controlled by the admin logic.
    """

    class Meta:
        model = Subscription
        exclude = (
            "created_by",
            "verified_by",
            "verified_at",
        )


class PaymentProofReviewForm(forms.ModelForm):
    """
    Request-aware form.

    The reviewer and review timestamp are assigned before ModelForm
    validation so model validation sees a consistent review state.
    """

    class Meta:
        model = PaymentProof
        fields = ("status", "feedback")

    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop("request", None)
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status")

        if status == PaymentProof.Status.PENDING:
            self.instance.reviewed_by = None
            self.instance.reviewed_at = None

        elif status in {
            PaymentProof.Status.VERIFIED,
            PaymentProof.Status.REJECTED,
        }:
            if not self.request or not self.request.user.is_authenticated:
                raise ValidationError(
                    "The administrator reviewing this payment could not be identified."
                )

            self.instance.reviewed_by = self.request.user
            self.instance.reviewed_at = timezone.now()

        return cleaned_data


# =====================================================================
# SUBSCRIPTION PLAN ADMIN
# =====================================================================

@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "duration_days",
        "price",
        "currency",
        "is_trial",
        "is_active",
        "created_at",
    )

    list_display_links = ("name",)

    list_filter = (
        "is_trial",
        "is_active",
        "currency",
        "created_at",
    )

    search_fields = (
        "name",
        "description",
    )

    ordering = (
        "duration_days",
        "price",
        "name",
    )

    list_per_page = 25
    date_hierarchy = "created_at"

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    fieldsets = (
        (
            "Plan Information",
            {
                "fields": (
                    "name",
                    "description",
                    "duration_days",
                ),
            },
        ),
        (
            "Pricing",
            {
                "fields": (
                    "price",
                    "currency",
                    "is_trial",
                ),
            },
        ),
        (
            "Availability",
            {
                "fields": ("is_active",),
            },
        ),
        (
            "System Information",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    actions = (
        "activate_plans",
        "deactivate_plans",
    )

    def save_model(self, request, obj, form, change):
        obj.full_clean()
        super().save_model(request, obj, form, change)

    @admin.action(description="Activate selected plans")
    def activate_plans(self, request, queryset):
        updated = queryset.filter(is_active=False).update(is_active=True)

        self.message_user(
            request,
            f"{updated} plan(s) activated.",
            messages.SUCCESS,
        )

    @admin.action(description="Deactivate selected plans")
    def deactivate_plans(self, request, queryset):
        updated = queryset.filter(is_active=True).update(is_active=False)

        self.message_user(
            request,
            f"{updated} plan(s) deactivated.",
            messages.WARNING,
        )

    def has_delete_permission(self, request, obj=None):
        return False


# =====================================================================
# STORE SUBSCRIPTION ADMIN
# =====================================================================

@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):

    form = SubscriptionAdminForm

    list_display = (
        "store",
        "plan",
        "start_date",
        "end_date",
        "status_display",
        "days_remaining_display",
        "verified_by",
        "created_at",
    )

    list_display_links = (
        "store",
        "plan",
    )

    list_filter = (
        "status",
        "plan",
        "start_date",
        "end_date",
        "created_at",
    )

    search_fields = (
        "store__name",
        "store__code",
        "plan__name",
        "created_by__username",
        "verified_by__username",
    )

    autocomplete_fields = (
        "store",
        "plan",
    )

    ordering = ("-start_date", "-created_at")
    list_per_page = 25
    date_hierarchy = "created_at"

    readonly_fields = (
        "created_by",
        "verified_by",
        "verified_at",
        "created_at",
        "updated_at",
        "days_remaining_display",
        "is_current_display",
        "is_expired_display",
    )

    fieldsets = (
        (
            "Subscription Assignment",
            {
                "fields": (
                    "store",
                    "plan",
                    "status",
                ),
            },
        ),
        (
            "Subscription Period",
            {
                "fields": (
                    "start_date",
                    "end_date",
                    "days_remaining_display",
                    "is_current_display",
                    "is_expired_display",
                ),
            },
        ),
        (
            "Verification and Ownership",
            {
                "fields": (
                    "created_by",
                    "verified_by",
                    "verified_at",
                ),
            },
        ),
        (
            "Administration",
            {
                "fields": (
                    "suspension_reason",
                    "admin_notes",
                ),
            },
        ),
        (
            "System Information",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    actions = (
        "activate_subscriptions",
        "suspend_subscriptions",
        "expire_subscriptions",
    )

    def get_queryset(self, request):
        return (
            Subscription._base_manager
            .select_related(
                "store",
                "plan",
                "created_by",
                "verified_by",
            )
            .order_by("-start_date", "-created_at")
        )

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user

        if obj.status in {
            Subscription.Status.TRIAL,
            Subscription.Status.PENDING,
        }:
            obj.verified_by = None
            obj.verified_at = None

        elif (
            obj.status == Subscription.Status.ACTIVE
            and obj.plan_id
            and not obj.plan.is_trial
            and not obj.verified_by_id
        ):
            obj.verified_by = request.user
            obj.verified_at = timezone.now()

        elif obj.verified_by_id and not obj.verified_at:
            obj.verified_at = timezone.now()

        obj.full_clean()
        super().save_model(request, obj, form, change)

    @admin.display(description="Status", ordering="status")
    def status_display(self, obj):
        colors = {
            Subscription.Status.TRIAL: "#2563eb",
            Subscription.Status.ACTIVE: "#15803d",
            Subscription.Status.EXPIRED: "#dc2626",
            Subscription.Status.PENDING: "#d97706",
            Subscription.Status.SUSPENDED: "#b91c1c",
        }

        return format_html(
            '<span style="color:{};font-weight:600;">{}</span>',
            colors.get(obj.status, "#64748b"),
            obj.get_status_display(),
        )

    @admin.display(description="Days remaining", ordering="end_date")
    def days_remaining_display(self, obj):
        if not obj or not obj.start_date or not obj.end_date:
            return "—"

        if obj.is_expired:
            return "Expired"

        if not obj.is_current:
            return "—"

        return obj.days_remaining

    @admin.display(description="Currently Valid", boolean=True)
    def is_current_display(self, obj):
        return bool(obj and obj.is_current)

    @admin.display(description="Expired", boolean=True)
    def is_expired_display(self, obj):
        return bool(obj and obj.is_expired)

    def _update_subscription_status(
        self,
        request,
        queryset,
        *,
        new_status,
        allowed_statuses,
        require_expired=False,
        verify=False,
    ):
        updated = 0
        skipped = 0
        now = timezone.now()
        today = timezone.localdate()

        with transaction.atomic():
            subscriptions = (
                queryset.select_for_update()
                .select_related("plan")
            )

            for subscription in subscriptions:
                if subscription.status not in allowed_statuses:
                    skipped += 1
                    continue

                if require_expired and subscription.end_date >= today:
                    skipped += 1
                    continue

                subscription.status = new_status

                if verify:
                    if subscription.plan.is_trial:
                        skipped += 1
                        continue

                    subscription.verified_by = request.user
                    subscription.verified_at = now

                try:
                    subscription.full_clean()
                    subscription.save(
                        update_fields=(
                            "status",
                            "verified_by",
                            "verified_at",
                            "updated_at",
                        ) if verify else (
                            "status",
                            "updated_at",
                        )
                    )
                except ValidationError:
                    skipped += 1
                    continue

                updated += 1

        level = messages.SUCCESS if updated else messages.WARNING

        self.message_user(
            request,
            f"{updated} subscription(s) updated. {skipped} skipped.",
            level,
        )

    @admin.action(description="Activate selected paid subscriptions")
    def activate_subscriptions(self, request, queryset):
        self._update_subscription_status(
            request,
            queryset,
            new_status=Subscription.Status.ACTIVE,
            allowed_statuses={
                Subscription.Status.PENDING,
                Subscription.Status.SUSPENDED,
                Subscription.Status.EXPIRED,
            },
            require_expired=False,
            verify=True,
        )

    @admin.action(description="Suspend selected active subscriptions and trials")
    def suspend_subscriptions(self, request, queryset):
        self._update_subscription_status(
            request,
            queryset,
            new_status=Subscription.Status.SUSPENDED,
            allowed_statuses={
                Subscription.Status.ACTIVE,
                Subscription.Status.TRIAL,
            },
        )

    @admin.action(description="Expire selected subscriptions past their end date")
    def expire_subscriptions(self, request, queryset):
        self._update_subscription_status(
            request,
            queryset,
            new_status=Subscription.Status.EXPIRED,
            allowed_statuses={
                Subscription.Status.ACTIVE,
                Subscription.Status.TRIAL,
            },
            require_expired=True,
        )

    def has_delete_permission(self, request, obj=None):
        return False


# =====================================================================
# PAYMENT PROOF ADMIN
# =====================================================================

@admin.register(PaymentProof)
class PaymentProofAdmin(admin.ModelAdmin):

    list_display = (
        "reference",
        "store",
        "plan",
        "amount_display",
        "method",
        "status_display",
        "submitted_at",
        "reviewed_by",
    )

    list_display_links = ("reference",)

    list_filter = (
        "status",
        "method",
        "plan",
        "submitted_at",
        "reviewed_at",
    )

    search_fields = (
        "reference",
        "store__name",
        "store__code",
        "plan__name",
        "reviewed_by__username",
    )

    ordering = ("-submitted_at",)
    list_per_page = 25
    date_hierarchy = "submitted_at"

    readonly_fields = (
        "store",
        "plan",
        "method",
        "amount",
        "reference",
        "proof",
        "proof_preview",
        "notes",
        "submitted_at",
        "reviewed_at",
        "reviewed_by",
    )

    fieldsets = (
        (
            "Payment Submission",
            {
                "fields": (
                    "store",
                    "plan",
                    "method",
                    "amount",
                    "reference",
                    "proof",
                    "proof_preview",
                    "notes",
                    "submitted_at",
                ),
            },
        ),
        (
            "Payment Review",
            {
                "fields": (
                    "status",
                    "feedback",
                    "reviewed_by",
                    "reviewed_at",
                ),
            },
        ),
    )

    actions = (
        "verify_payments",
        "reject_payments",
    )

    def get_queryset(self, request):
        return (
            PaymentProof._base_manager
            .select_related(
                "store",
                "plan",
                "reviewed_by",
            )
            .order_by("-submitted_at")
        )

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))

        if obj and obj.status != PaymentProof.Status.PENDING:
            fields.extend(("status", "feedback"))

        return tuple(fields)

    def get_form(self, request, obj=None, **kwargs):
        base_form = super().get_form(request, obj, **kwargs)

        class RequestAwarePaymentForm(base_form):
            def __init__(self, *args, **form_kwargs):
                form_kwargs["request"] = request
                super().__init__(*args, **form_kwargs)

        return RequestAwarePaymentForm

    @admin.display(description="Amount", ordering="amount")
    def amount_display(self, obj):
        return f"{obj.amount:,.2f} {obj.plan.currency}"

    @admin.display(description="Status", ordering="status")
    def status_display(self, obj):
        colors = {
            PaymentProof.Status.PENDING: "#d97706",
            PaymentProof.Status.VERIFIED: "#15803d",
            PaymentProof.Status.REJECTED: "#dc2626",
        }

        return format_html(
            '<span style="color:{};font-weight:600;">{}</span>',
            colors.get(obj.status, "#64748b"),
            obj.get_status_display(),
        )

    @admin.display(description="Payment Evidence")
    def proof_preview(self, obj):
        if not obj or not obj.proof:
            return "No payment evidence uploaded."

        try:
            file_url = obj.proof.url
        except (ValueError, OSError):
            return "Payment evidence is unavailable."

        extension = obj.proof.name.rsplit(".", 1)[-1].lower()

        if extension in {"jpg", "jpeg", "png"}:
            return format_html(
                '<a href="{}" target="_blank" rel="noopener noreferrer">'
                '<img src="{}" alt="Payment evidence" '
                'style="max-width:350px;max-height:250px;'
                'object-fit:contain;border-radius:8px;'
                'border:1px solid #ddd;" />'
                '</a>',
                file_url,
                file_url,
            )

        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">'
            'Open payment document'
            '</a>',
            file_url,
        )

    def save_model(self, request, obj, form, change):
        if not change:
            raise ValidationError(
                "Payment proofs must be submitted through the store portal."
            )

        if obj.status == PaymentProof.Status.PENDING:
            # Pending submissions may have their administrator feedback
            # edited, but their submitted payment details remain immutable.
            with transaction.atomic():
                try:
                    old = (
                        PaymentProof._base_manager
                        .select_for_update()
                        .get(pk=obj.pk)
                    )
                except PaymentProof.DoesNotExist:
                    raise ValidationError("Payment record no longer exists.")

                if old.status != PaymentProof.Status.PENDING:
                    raise ValidationError(
                        "This payment has already been reviewed."
                    )

                old.feedback = (obj.feedback or "").strip()
                old.full_clean()
                old.save(update_fields=("feedback",))

            self.message_user(
                request,
                "Payment feedback updated. No review decision was made.",
                messages.INFO,
            )
            return

        payment, subscription = review_payment_proof(
            payment_proof=obj.pk,
            reviewer=request.user,
            decision=obj.status,
            feedback=obj.feedback,
        )

        if payment.status == PaymentProof.Status.VERIFIED:
            self.message_user(
                request,
                (
                    "Payment verified successfully. "
                    f"Subscription #{subscription.pk} was created and activated."
                ),
                messages.SUCCESS,
            )
        else:
            self.message_user(
                request,
                "Payment rejected. The store can review your feedback.",
                messages.WARNING,
            )

    @admin.action(description="Verify selected pending payments")
    def verify_payments(self, request, queryset):
        verified = 0
        skipped = 0

        for payment_id in queryset.values_list("pk", flat=True):
            try:
                review_payment_proof(
                    payment_proof=payment_id,
                    reviewer=request.user,
                    decision=PaymentProof.Status.VERIFIED,
                    feedback="Payment verified by platform administration.",
                )
                verified += 1
            except ValidationError:
                skipped += 1

        self.message_user(
            request,
            (
                f"{verified} payment(s) verified and subscriptions created. "
                f"{skipped} skipped."
            ),
            messages.SUCCESS if verified else messages.WARNING,
        )

    @admin.action(description="Reject selected pending payments")
    def reject_payments(self, request, queryset):
        rejected = 0
        skipped = 0

        for payment_id in queryset.values_list("pk", flat=True):
            try:
                review_payment_proof(
                    payment_proof=payment_id,
                    reviewer=request.user,
                    decision=PaymentProof.Status.REJECTED,
                    feedback=(
                        "Payment rejected by platform administration. "
                        "Please contact support for further information."
                    ),
                )
                rejected += 1
            except ValidationError:
                skipped += 1

        self.message_user(
            request,
            f"{rejected} payment(s) rejected. {skipped} skipped.",
            messages.WARNING if rejected else messages.INFO,
        )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
