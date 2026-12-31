
from django.conf import settings
from django.db import models
from django.utils import timezone


class AuditLog(models.Model):
    """
    Records important actions performed across the platform.

    Supports both platform-wide and store-specific audit events.
    """

    class Action(models.TextChoices):
        CREATE = "create", "Create"
        UPDATE = "update", "Update"
        DELETE = "delete", "Delete"
        LOGIN = "login", "Login"
        LOGOUT = "logout", "Logout"
        APPROVE = "approve", "Approve"
        REJECT = "reject", "Reject"
        SALE = "sale", "Sale"
        REFUND = "refund", "Refund"
        PAYMENT = "payment", "Payment"
        STOCK_ADJUSTMENT = "stock_adjustment", "Stock Adjustment"
        OTHER = "other", "Other"

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )

    action = models.CharField(
        max_length=30,
        choices=Action.choices,
        default=Action.OTHER,
        db_index=True,
    )

    object_type = models.CharField(
        max_length=100,
        blank=True,
    )

    object_id = models.CharField(
        max_length=100,
        blank=True,
    )

    description = models.TextField(
        blank=True,
    )

    details = models.JSONField(
        default=dict,
        blank=True,
    )

    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
    )

    user_agent = models.TextField(
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["store", "-created_at"],
                name="audit_store_date_idx",
            ),
            models.Index(
                fields=["actor", "-created_at"],
                name="audit_actor_date_idx",
            ),
            models.Index(
                fields=["store", "action"],
                name="audit_store_action_idx",
            ),
            models.Index(
                fields=["object_type", "object_id"],
                name="audit_object_idx",
            ),
        ]

        verbose_name = "Audit Log"
        verbose_name_plural = "Audit Logs"

    def __str__(self):
        return (
            f"{self.get_action_display()} - "
            f"{self.object_type or 'System'} "
            f"({self.created_at:%Y-%m-%d %H:%M})"
        )


class Notification(models.Model):
    """
    Store-specific notifications delivered to individual users
    or, when recipient is null, made available to the entire store.
    """

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"
        URGENT = "urgent", "Urgent"

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="notifications",
    )

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="notifications",
    )

    title = models.CharField(
        max_length=180,
    )

    message = models.TextField()

    priority = models.CharField(
        max_length=10,
        choices=Priority.choices,
        default=Priority.NORMAL,
        db_index=True,
    )

    is_read = models.BooleanField(
        default=False,
        db_index=True,
    )

    read_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    action_url = models.CharField(
        max_length=500,
        blank=True,
    )

    metadata = models.JSONField(
        default=dict,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    expires_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]

        indexes = [
            models.Index(
                fields=["store", "-created_at"],
                name="notif_store_date_idx",
            ),
            models.Index(
                fields=["recipient", "is_read"],
                name="notif_user_read_idx",
            ),
            models.Index(
                fields=["store", "is_read"],
                name="notif_store_read_idx",
            ),
        ]

        verbose_name = "Notification"
        verbose_name_plural = "Notifications"

    def mark_as_read(self):
        """
        Mark notification as read.
        """

        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()

            self.save(
                update_fields=["is_read", "read_at"]
            )

    def mark_as_unread(self):
        """
        Mark notification as unread.
        """

        if self.is_read:
            self.is_read = False
            self.read_at = None

            self.save(
                update_fields=["is_read", "read_at"]
            )

    @property
    def is_expired(self):
        return (
            self.expires_at is not None
            and self.expires_at <= timezone.now()
        )

    def __str__(self):
        return self.title
