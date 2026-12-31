
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.text import slugify

from django.db import models, transaction
import re



from mptt.models import MPTTModel, TreeForeignKey

from stores.managers import StoreScopedManager


# ==========================================================
# CATEGORY
# ==========================================================
class Category(MPTTModel):
    """
    Hierarchical product categories.

    Category codes are generated automatically per store.

    Example:
        CAT-0001
        CAT-0002
        CAT-0003
    """

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="categories",
    )

    name = models.CharField(max_length=120)

    code = models.CharField(
        max_length=12,
        blank=True,
        editable=False,
    )

    slug = models.SlugField(
        max_length=140,
        blank=True,
    )

    parent = TreeForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
    )

    description = models.TextField(blank=True)

    is_active = models.BooleanField(
        default=True,
        db_index=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = StoreScopedManager()

    class MPTTMeta:
        order_insertion_by = ["name"]

    class Meta:
        ordering = ["tree_id", "lft"]

        constraints = [
            models.UniqueConstraint(
                fields=["store", "slug"],
                name="uniq_category_slug_store",
            ),
            models.UniqueConstraint(
                fields=["store", "code"],
                condition=~Q(code=""),
                name="uniq_category_code_store",
            ),
        ]

        indexes = [
            models.Index(
                fields=["store", "is_active"],
                name="category_store_active_idx",
            ),
        ]

        verbose_name = "Product Category"
        verbose_name_plural = "Product Categories"

    @classmethod
    def generate_code(cls, store):
        """
        Generate the next available category code for a store.

        The store row is locked to serialize code generation
        between concurrent category creation requests.
        """
        existing_codes = (
            cls._base_manager
            .filter(store_id=store.pk)
            .values_list("code", flat=True)
        )

        highest_number = 0

        for existing_code in existing_codes:
            match = re.fullmatch(r"CAT-(\d+)", existing_code or "")

            if match:
                highest_number = max(
                    highest_number,
                    int(match.group(1)),
                )

        return f"CAT-{highest_number + 1:04d}"

    def clean(self):
        super().clean()

        if self.parent_id:
            if self.parent.store_id != self.store_id:
                raise ValidationError({
                    "parent": (
                        "Parent category must belong to the same store."
                    )
                })

            if self.pk and self.parent_id == self.pk:
                raise ValidationError({
                    "parent": "A category cannot be its own parent."
                })

    def save(self, *args, **kwargs):
        if not self.store_id:
            raise ValidationError("A store must be assigned to the category.")

        with transaction.atomic():
            if not self.code:
                # Lock the store row so concurrent category creation
                # requests for the same store do not generate the same code.
                from stores.models import Store

                Store.objects.select_for_update().get(pk=self.store_id)

                self.code = self.generate_code(self.store)

            if not self.slug:
                base_slug = slugify(self.name)[:140] or "category"
                candidate = base_slug
                counter = 2

                while (
                    Category._base_manager
                    .filter(store_id=self.store_id, slug=candidate)
                    .exclude(pk=self.pk)
                    .exists()
                ):
                    suffix = f"-{counter}"
                    candidate = f"{base_slug[:140 - len(suffix)]}{suffix}"
                    counter += 1

                self.slug = candidate

            super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.code})"


# ==========================================================
# SUPPLIER
# ==========================================================

class Supplier(models.Model):
    """
    Store-specific supplier information.
    """

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="suppliers",
    )

    name = models.CharField(
        max_length=180,
    )

    phone = models.CharField(
        max_length=40,
        blank=True,
    )

    email = models.EmailField(
        blank=True,
    )

    address = models.TextField(
        blank=True,
    )

    contact_person = models.CharField(
        max_length=150,
        blank=True,
    )

    notes = models.TextField(
        blank=True,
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

    objects = StoreScopedManager()

    class Meta:
        ordering = ["name"]

        indexes = [
            models.Index(
                fields=["store", "is_active"],
                name="supplier_store_active_idx",
            ),
            models.Index(
                fields=["store", "name"],
                name="supplier_store_name_idx",
            ),
        ]

        verbose_name = "Supplier"
        verbose_name_plural = "Suppliers"

    def __str__(self):
        return self.name


# ==========================================================
# PRODUCT
# ==========================================================

class Product(models.Model):
    """
    Store-specific inventory product.

    Stock is maintained in base units.

    Example:
        Product: Paracetamol
        Base unit: tablet
        Pack size: 10 tablets

        5 packs = 50 base units.
    """

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="products",
    )

    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
    )

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
    )

    name = models.CharField(
        max_length=180,
    )

    sku = models.CharField(
        max_length=40,
        editable=False,
        blank=True,
    )

    barcode = models.CharField(
        max_length=100,
        blank=True,
    )

    description = models.TextField(
        blank=True,
    )

    base_unit = models.CharField(
        max_length=24,
        default="piece",
    )

    pack_size = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )

    cost_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
    )

    piece_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
    )

    pack_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
    )

    stock_base_units = models.PositiveIntegerField(
        default=0,
    )

    reorder_level = models.PositiveIntegerField(
        default=0,
        help_text="Minimum stock level before a low-stock alert.",
    )

    expiry_date = models.DateField(
        null=True,
        blank=True,
    )

    image = models.ImageField(
        upload_to="products/%Y/%m/",
        null=True,
        blank=True,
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

    objects = StoreScopedManager()

    class Meta:
        ordering = ["name"]

        constraints = [
            models.UniqueConstraint(
                fields=["store", "sku"],
                name="uniq_sku_store",
            ),
            models.UniqueConstraint(
                fields=["store", "barcode"],
                condition=~Q(barcode=""),
                name="uniq_barcode_store",
            ),
            models.CheckConstraint(
                condition=Q(pack_size__gte=1),
                name="product_pack_size_positive",
            ),
            models.CheckConstraint(
                condition=Q(cost_price__gte=0),
                name="product_cost_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(piece_price__gte=0),
                name="product_piece_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(pack_price__gte=0),
                name="product_pack_price_nonnegative",
            ),
        ]

        indexes = [
            models.Index(
                fields=["store", "is_active"],
                name="product_store_active_idx",
            ),
            models.Index(
                fields=["store", "category"],
                name="product_store_category_idx",
            ),
            models.Index(
                fields=["store", "name"],
                name="product_store_name_idx",
            ),
            models.Index(
                fields=["store", "stock_base_units"],
                name="product_store_stock_idx",
            ),
            models.Index(
                fields=["store", "expiry_date"],
                name="product_store_expiry_idx",
            ),
        ]

        verbose_name = "Product"
        verbose_name_plural = "Products"

    def clean(self):
        super().clean()

        errors = {}

        if self.category_id and self.store_id:
            if self.category.store_id != self.store_id:
                errors["category"] = (
                    "Category belongs to another store."
                )

        if self.supplier_id and self.store_id:
            if self.supplier.store_id != self.store_id:
                errors["supplier"] = (
                    "Supplier belongs to another store."
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.sku:
            self.sku = f"PRD-{uuid.uuid4().hex[:12].upper()}"

        super().save(*args, **kwargs)

    @property
    def is_low_stock(self):
        return self.stock_base_units <= self.reorder_level

    @property
    def available_packs(self):
        if self.pack_size <= 0:
            return 0

        return self.stock_base_units // self.pack_size

    @property
    def remaining_units(self):
        if self.pack_size <= 0:
            return 0

        return self.stock_base_units % self.pack_size

    def __str__(self):
        return f"{self.name} ({self.sku})"


# ==========================================================
# STOCK MOVEMENT
# ==========================================================

class StockMovement(models.Model):
    """
    Records every inventory quantity change.

    Positive quantity_delta = stock added.
    Negative quantity_delta = stock removed.
    """

    class Kind(models.TextChoices):
        SALE = "sale", "Sale"
        RESTOCK = "restock", "Restock"
        ADJUSTMENT = "adjustment", "Adjustment"
        VOID = "void", "Sale Reversal"
        RETURN = "return", "Customer Return"
        DAMAGE = "damage", "Damaged Stock"
        EXPIRED = "expired", "Expired Stock"

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="stock_movements",
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )

    kind = models.CharField(
        max_length=20,
        choices=Kind.choices,
        db_index=True,
    )

    quantity_delta = models.IntegerField(
        validators=[
            MinValueValidator(-2147483647),
        ],
    )

    unit = models.CharField(
        max_length=24,
        default="piece",
    )

    reference = models.CharField(
        max_length=80,
        blank=True,
        db_index=True,
    )

    reason = models.TextField(
        blank=True,
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    objects = StoreScopedManager()

    class Meta:
        ordering = ["-created_at"]

        indexes = [
            models.Index(
                fields=["store", "-created_at"],
                name="movement_store_date_idx",
            ),
            models.Index(
                fields=["store", "product"],
                name="movement_store_product_idx",
            ),
            models.Index(
                fields=["store", "kind"],
                name="movement_store_kind_idx",
            ),
        ]

        verbose_name = "Stock Movement"
        verbose_name_plural = "Stock Movements"

    def clean(self):
        super().clean()

        errors = {}

        if self.product_id and self.store_id:
            if self.product.store_id != self.store_id:
                errors["product"] = (
                    "Product belongs to another store."
                )

        if self.user_id and self.store_id:
            user_store_id = self.user.store_id

            is_superadmin = (
                getattr(self.user, "role", None) == "superadmin"
            )

            if not is_superadmin and user_store_id != self.store_id:
                errors["user"] = (
                    "User does not belong to this store."
                )

        if self.quantity_delta == 0:
            errors["quantity_delta"] = (
                "Stock movement quantity cannot be zero."
            )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return (
            f"{self.product.name} | "
            f"{self.get_kind_display()} | "
            f"{self.quantity_delta:+d} {self.unit}"
        )
