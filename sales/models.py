
# sales/models.py

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q

from stores.managers import StoreScopedManager


ZERO = Decimal("0.00")


class Sale(models.Model):

    class PaymentMethod(models.TextChoices):
        CASH = "cash", "Cash"
        MOBILE_MONEY = "mobile_money", "Mobile Money"
        BANK_TRANSFER = "bank_transfer", "Bank Transfer"
        CARD = "card", "Card"
        CREDIT = "credit", "Credit"
        MIXED = "mixed", "Mixed Payment"

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.PROTECT,
        related_name="sales",
    )

    receipt_number = models.CharField(max_length=40)

    salesperson = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="sales",
    )

    subtotal = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=ZERO,
        validators=[MinValueValidator(ZERO)],
    )

    discount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=ZERO,
        validators=[MinValueValidator(ZERO)],
    )

    total = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=ZERO,
        validators=[MinValueValidator(ZERO)],
    )

    payment_method = models.CharField(
        max_length=24,
        choices=PaymentMethod.choices,
        default=PaymentMethod.CASH,
    )

    # Amount actually applied to this sale.
    # Customer change must not be included in this value.
    amount_paid = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=ZERO,
        validators=[MinValueValidator(ZERO)],
    )

    is_void = models.BooleanField(default=False, db_index=True)

    void_reason = models.CharField(
        max_length=500,
        blank=True,
    )

    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="voided_sales",
        null=True,
        blank=True,
    )

    voided_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    objects = StoreScopedManager()

    class Meta:
        ordering = ["-created_at", "-pk"]

        constraints = [
            models.UniqueConstraint(
                fields=["store", "receipt_number"],
                name="uniq_receipt_store",
            ),
            models.CheckConstraint(
                condition=Q(subtotal__gte=0),
                name="sale_subtotal_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(discount__gte=0),
                name="sale_discount_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(total__gte=0),
                name="sale_total_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(amount_paid__gte=0),
                name="sale_paid_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(discount__lte=F("subtotal")),
                name="sale_discount_lte_subtotal",
            ),
            models.CheckConstraint(
                condition=Q(
                    total=F("subtotal") - F("discount")
                ),
                name="sale_total_matches_subtotal",
            ),
        ]

        indexes = [
            models.Index(
                fields=["store", "-created_at"],
                name="sale_store_date_idx",
            ),
            models.Index(
                fields=["store", "salesperson", "-created_at"],
                name="sale_staff_date_idx",
            ),
            models.Index(
                fields=["store", "payment_method"],
                name="sale_store_payment_idx",
            ),
            models.Index(
                fields=["store", "is_void", "-created_at"],
                name="sale_store_void_date_idx",
            ),
        ]

    def __str__(self):
        return f"{self.receipt_number} - {self.store}"

    @property
    def balance_due(self):
        return max(self.total - self.amount_paid, ZERO)

    @property
    def change_due(self):
        return max(self.amount_paid - self.total, ZERO)

    @property
    def is_fully_paid(self):
        return self.amount_paid >= self.total

    @property
    def is_partially_paid(self):
        return ZERO < self.amount_paid < self.total

    @property
    def is_unpaid(self):
        return self.amount_paid <= ZERO and self.total > ZERO

    @property
    def payment_status(self):
        if self.is_void:
            return "void"
        if self.is_unpaid:
            return "unpaid"
        if self.is_partially_paid:
            return "partially_paid"
        return "paid"

    def clean(self):
        super().clean()
        errors = {}

        self.receipt_number = (self.receipt_number or "").strip()

        if not self.receipt_number:
            errors["receipt_number"] = "Receipt number is required."

        if self.payment_method not in self.PaymentMethod.values:
            errors["payment_method"] = "Select a valid payment method."

        if self.store_id and self.salesperson_id:
            if self.salesperson.role != "superadmin":
                if self.salesperson.store_id != self.store_id:
                    errors["salesperson"] = (
                        "The salesperson must belong to this store."
                    )

        for field in ("subtotal", "discount", "total", "amount_paid"):
            value = getattr(self, field)
            if value is not None and value < ZERO:
                errors[field] = "This amount cannot be negative."

        if (
            self.subtotal is not None
            and self.discount is not None
            and self.discount > self.subtotal
        ):
            errors["discount"] = "Discount cannot exceed subtotal."

        if (
            self.subtotal is not None
            and self.discount is not None
            and self.total is not None
            and self.total != self.subtotal - self.discount
        ):
            errors["total"] = (
                "Total must equal subtotal minus discount."
            )

        if self.is_void:
            if not self.void_reason.strip():
                errors["void_reason"] = (
                    "A reason is required when voiding a sale."
                )
            if not self.voided_by_id:
                errors["voided_by"] = (
                    "The user who voided the sale is required."
                )
            if not self.voided_at:
                errors["voided_at"] = (
                    "The void timestamp is required."
                )
        elif self.void_reason or self.voided_by_id or self.voided_at:
            errors["is_void"] = (
                "Void details cannot be set on an active sale."
            )

        if errors:
            raise ValidationError(errors)


class SaleItem(models.Model):

    sale = models.ForeignKey(
        Sale,
        on_delete=models.PROTECT,
        related_name="items",
    )

    product = models.ForeignKey(
        "inventory.Product",
        on_delete=models.PROTECT,
        related_name="sale_items",
    )

    # Inventory base units deducted.
    quantity_base = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        help_text="Quantity deducted from inventory in base units.",
    )

    # Unit selected at checkout.
    unit_label = models.CharField(max_length=24)

    # Price per selling unit.
    unit_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(ZERO)],
    )

    # Number of selling units purchased.
    quantity_sold = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
    )

    subtotal = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(ZERO)],
    )

    class Meta:
        ordering = ["pk"]

        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_base__gt=0),
                name="sale_item_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(quantity_sold__gt=0),
                name="sale_item_sold_positive",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0),
                name="sale_item_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(subtotal__gte=0),
                name="sale_item_subtotal_nonnegative",
            ),
        ]

        indexes = [
            models.Index(
                fields=["sale"],
                name="sale_item_sale_idx",
            ),
            models.Index(
                fields=["product"],
                name="sale_item_product_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.product.name} x "
            f"{self.quantity_sold} {self.unit_label}"
        )

    @property
    def base_unit_quantity(self):
        return self.quantity_base

    @property
    def line_total(self):
        return self.subtotal

    def clean(self):
        super().clean()
        errors = {}

        if self.sale_id and self.product_id:
            if self.sale.store_id != self.product.store_id:
                errors["product"] = (
                    "The product must belong to the sale's store."
                )

        if not (self.unit_label or "").strip():
            errors["unit_label"] = "Selling unit is required."

        if self.quantity_base is not None and self.quantity_base <= 0:
            errors["quantity_base"] = "Quantity must be greater than zero."

        if self.quantity_sold is not None and self.quantity_sold <= 0:
            errors["quantity_sold"] = "Quantity must be greater than zero."

        if self.unit_price is not None and self.unit_price < ZERO:
            errors["unit_price"] = "Price cannot be negative."

        if self.subtotal is not None and self.subtotal < ZERO:
            errors["subtotal"] = "Subtotal cannot be negative."

        if (
            self.unit_price is not None
            and self.quantity_sold
            and self.subtotal is not None
        ):
            expected = self.unit_price * self.quantity_sold
            if self.subtotal != expected:
                errors["subtotal"] = (
                    "Subtotal must equal quantity multiplied by unit price."
                )

        if errors:
            raise ValidationError(errors)


class SaleSequence(models.Model):
    """Independent receipt counter for each store."""

    store = models.OneToOneField(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="sale_sequence",
    )

    next_number = models.PositiveBigIntegerField(default=1)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Sale receipt sequence"
        verbose_name_plural = "Sale receipt sequences"

    def __str__(self):
        return f"Sales sequence - {self.store}"
