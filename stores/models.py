
import re
import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, router, transaction
from django.utils.text import slugify


# ---------------------------------------------------------------------
# VALIDATORS
# ---------------------------------------------------------------------

store_code_validator = RegexValidator(
    regex=r"^[A-Z0-9][A-Z0-9-]{1,11}$",
    message=(
        "Store code must contain 2–12 uppercase letters, "
        "numbers or hyphens."
    ),
)

currency_code_validator = RegexValidator(
    regex=r"^[A-Z]{3}$",
    message="Currency must be a valid three-letter currency code.",
)


# ---------------------------------------------------------------------
# STORE
# ---------------------------------------------------------------------

class Store(models.Model):
    """
    A retail business using the platform.

    Each store is an independent tenant.

    Store creation workflow:
        1. Superadmin creates a store without an owner.
        2. Superadmin creates an owner account assigned to the store.
        3. Superadmin edits the store and assigns the owner.

    Store code and slug are generated automatically.
    """

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_store",
        limit_choices_to={"role": "owner"},
        null=True,
        blank=True,
        help_text="Assign the store owner after creating the store.",
    )

    name = models.CharField(
        max_length=180,
    )

    code = models.CharField(
        max_length=12,
        unique=True,
        validators=[store_code_validator],
        editable=False,
        blank=True,
        help_text="Automatically generated store identifier.",
    )

    slug = models.SlugField(
        max_length=200,
        unique=True,
        editable=False,
        blank=True,
        help_text="Automatically generated from the store name.",
    )

    address = models.TextField(
        blank=True,
    )

    phone = models.CharField(
        max_length=40,
        blank=True,
    )

    email = models.EmailField(
        blank=True,
    )

    logo = models.ImageField(
        upload_to="store-logos/",
        blank=True,
        null=True,
    )

    receipt_footer = models.CharField(
        max_length=240,
        blank=True,
        default="Thank you for shopping with us!",
    )

    currency = models.CharField(
        max_length=3,
        default="SLE",
        validators=[currency_code_validator],
        help_text="ISO 4217 currency code, e.g. SLE.",
    )

    currency_symbol = models.CharField(
        max_length=8,
        default="NLe",
        help_text="Currency symbol displayed in the application.",
    )

    is_active = models.BooleanField(
        default=True,
        db_index=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["name"]

        indexes = [
            models.Index(
                fields=["is_active", "name"],
                name="store_active_name_idx",
            ),
        ]

        verbose_name = "Store"
        verbose_name_plural = "Stores"

    def __str__(self):
        if self.code:
            return f"{self.name} ({self.code})"
        return self.name

    # -------------------------------------------------------------
    # DATABASE ALIAS
    # -------------------------------------------------------------

    def _get_database_alias(self, kwargs):
        return (
            kwargs.get("using")
            or self._state.db
            or router.db_for_write(
                type(self),
                instance=self,
            )
        )

    # -------------------------------------------------------------
    # AUTOMATIC STORE CODE
    # -------------------------------------------------------------

    def _generate_unique_code(self, using=None):
        """
        Generate a unique 12-character store code.

        Example:
            EX1A2B3C4D5E

        The first two characters are derived from the store name.
        The remaining ten characters are random hexadecimal digits.

        The database unique constraint is the final protection
        against duplicate codes.
        """

        prefix = re.sub(
            r"[^A-Z0-9]",
            "",
            (self.name or "").upper(),
        )[:2]

        prefix = (prefix + "ST")[:2]

        manager = Store.objects

        if using:
            manager = manager.using(using)

        for _ in range(30):
            random_part = secrets.token_hex(5).upper()
            candidate = f"{prefix}{random_part}"

            if not manager.filter(code=candidate).exists():
                return candidate

        raise ValidationError({
            "code": (
                "Unable to generate a unique store code. "
                "Please try again."
            )
        })

    # -------------------------------------------------------------
    # AUTOMATIC SLUG GENERATION
    # -------------------------------------------------------------

    def _generate_unique_slug(self, using=None):
        """
        Generate a unique slug from the store name.

        Duplicate names receive a numeric suffix.

        Examples:
            excel-academy
            excel-academy-2
            excel-academy-3
        """

        base_slug = slugify(self.name or "") or "store"
        base_slug = base_slug[:200].rstrip("-") or "store"

        manager = Store.objects

        if using:
            manager = manager.using(using)

        queryset = manager.all()

        if self.pk:
            queryset = queryset.exclude(pk=self.pk)

        candidate = base_slug
        counter = 2

        while queryset.filter(slug=candidate).exists():
            suffix = f"-{counter}"
            candidate = (
                f"{base_slug[:200 - len(suffix)]}{suffix}"
            )
            counter += 1

        return candidate

    # -------------------------------------------------------------
    # MODEL VALIDATION
    # -------------------------------------------------------------

    def clean(self):
        super().clean()

        errors = {}

        self.name = (self.name or "").strip()
        self.currency = (self.currency or "").strip().upper()
        self.currency_symbol = (
            self.currency_symbol or ""
        ).strip()

        if not self.name:
            errors["name"] = "Store name is required."

        if not self.currency_symbol:
            errors["currency_symbol"] = (
                "Currency symbol is required."
            )

        if self.owner_id:
            owner = self.owner

            if owner.role != "owner":
                errors["owner"] = (
                    "The selected user must have the Store Owner role."
                )

            elif not owner.is_active:
                errors["owner"] = (
                    "The store owner account must be active."
                )

            elif not self.pk:
                errors["owner"] = (
                    "Create the store before assigning its owner."
                )

            elif owner.store_id != self.pk:
                errors["owner"] = (
                    "The selected owner must belong to this store."
                )

        if errors:
            raise ValidationError(errors)

    # -------------------------------------------------------------
    # SAVE
    # -------------------------------------------------------------

    def save(self, *args, **kwargs):
        """
        Normalize fields and generate identifiers.

        Store and its initial numbering sequence are created
        in the same transaction.

        Existing sequence counters are never reset.

        Slugs are regenerated only when:
            - The store is new.
            - The store name has changed.
            - The existing slug is empty.
        """

        self.name = (self.name or "").strip()
        self.currency = (self.currency or "").strip().upper()
        self.currency_symbol = (
            self.currency_symbol or ""
        ).strip()

        if not self.name:
            raise ValidationError({
                "name": "Store name is required."
            })

        using = self._get_database_alias(kwargs)
        kwargs["using"] = using

        is_new = self._state.adding

        # ---------------------------------------------------------
        # Detect whether the name has changed.
        # ---------------------------------------------------------

        name_changed = is_new

        if not is_new and self.pk:
            old_name = (
                Store.objects.using(using)
                .filter(pk=self.pk)
                .values_list("name", flat=True)
                .first()
            )

            name_changed = old_name != self.name

        # ---------------------------------------------------------
        # Generate store code only once.
        # ---------------------------------------------------------

        code_generated = False

        if not self.code:
            self.code = self._generate_unique_code(
                using=using,
            )
            code_generated = True

        # ---------------------------------------------------------
        # Generate slug only when required.
        # ---------------------------------------------------------

        slug_generated = False

        if not self.slug or name_changed:
            self.slug = self._generate_unique_slug(
                using=using,
            )
            slug_generated = True

        # ---------------------------------------------------------
        # Respect update_fields.
        # ---------------------------------------------------------

        update_fields = kwargs.get("update_fields")

        if update_fields is not None:
            update_fields = set(update_fields)

            update_fields.update({
                "name",
                "currency",
                "currency_symbol",
                "updated_at",
            })

            if code_generated:
                update_fields.add("code")

            if slug_generated:
                update_fields.add("slug")

            kwargs["update_fields"] = update_fields

        # ---------------------------------------------------------
        # Save store and initialize sequence atomically.
        # ---------------------------------------------------------

        with transaction.atomic(using=using):

            super().save(*args, **kwargs)

            if is_new:
                StoreSequence.objects.using(using).get_or_create(
                    store=self,
                )

    # -------------------------------------------------------------
    # DISPLAY HELPERS
    # -------------------------------------------------------------

    @property
    def display_currency(self):
        return f"{self.currency_symbol} ({self.currency})"

    @property
    def has_owner(self):
        return self.owner_id is not None

    @property
    def owner_status(self):
        return (
            "Assigned"
            if self.has_owner
            else "Awaiting owner"
        )


# ---------------------------------------------------------------------
# STORE SEQUENCE
# ---------------------------------------------------------------------

class StoreSequence(models.Model):
    """
    Centralized numbering sequences for each store.

    product_number:
        Used for generating product SKU numbers.

    receipt_number:
        Used for generating sales receipt numbers.

    Increment sequence values inside transaction.atomic()
    while holding a select_for_update() lock.
    """

    store = models.OneToOneField(
        Store,
        on_delete=models.CASCADE,
        related_name="sequence",
    )

    product_number = models.PositiveBigIntegerField(
        default=0,
    )

    receipt_number = models.PositiveBigIntegerField(
        default=0,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["store__name"]

        verbose_name = "Store Sequence"
        verbose_name_plural = "Store Sequences"

        constraints = [
            models.CheckConstraint(
                condition=models.Q(product_number__gte=0),
                name="store_product_sequence_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(receipt_number__gte=0),
                name="store_receipt_sequence_nonnegative",
            ),
        ]

    def __str__(self):
        return (
            f"{self.store.code} | "
            f"Products: {self.product_number} | "
            f"Receipts: {self.receipt_number}"
        )
