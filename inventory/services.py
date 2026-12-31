
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.text import slugify
from stores.models import StoreSequence

from .models import (
    Product,
    Category,
    Supplier,
    StockMovement,
)


# ============================================================
# VALIDATION HELPERS
# ============================================================

def _validate_store(store):
    if store is None or not getattr(store, "pk", None):
        raise ValidationError("A valid store is required.")


def _validate_category(*, category, store):
    if category is None:
        raise ValidationError("A product category is required.")

    if category.store_id != store.pk:
        raise ValidationError(
            "The selected category does not belong to this store."
        )

    if not category.is_active:
        raise ValidationError(
            "You cannot create a product under an inactive category."
        )


def _validate_supplier(*, supplier, store):
    if supplier is None:
        return

    if supplier.store_id != store.pk:
        raise ValidationError(
            "The selected supplier does not belong to this store."
        )

    if not supplier.is_active:
        raise ValidationError(
            "You cannot assign an inactive supplier to a product."
        )


def _validate_user(*, user, store):
    if user is None or not getattr(user, "is_authenticated", False):
        raise ValidationError("An authenticated user is required.")

    if not user.is_active:
        raise ValidationError("This user account is inactive.")

    if (
        getattr(user, "role", None) != "superadmin"
        and user.store_id != store.pk
    ):
        raise ValidationError(
            "This user is not authorized to manage this store's stock."
        )


# ============================================================
# SKU GENERATION
# ============================================================
@transaction.atomic
def generate_sku(store, category):
    """
    Generate a unique SKU for a store.

    Example:
        FRT001-MEDICINE-000001
    """
    if not store or not store.pk:
        raise ValidationError("A valid store is required.")

    if not category or category.store_id != store.pk:
        raise ValidationError(
            "Category must belong to the selected store."
        )

    locked_store = (
        store.__class__._base_manager
        .select_for_update()
        .get(pk=store.pk)
    )

    sequence, _ = StoreSequence.objects.get_or_create(
        store=locked_store,
    )

    sequence = (
        StoreSequence.objects
        .select_for_update()
        .get(pk=sequence.pk)
    )

    sequence.product_number += 1

    sequence.save(
        update_fields=[
            "product_number",
            "updated_at",
        ]
    )

    category_code = (
        getattr(category, "code", None)
        or category.slug
        or "PRODUCT"
    )

    category_code = slugify(category_code).upper()
    category_code = category_code.replace("-", "")[:12] or "PRODUCT"

    return (
        f"{locked_store.code}-"
        f"{category_code}-"
        f"{sequence.product_number:06d}"
    )


# ============================================================
# STOCK MOVEMENT CREATION
# ============================================================

@transaction.atomic
def _record_stock_movement(
    *,
    product,
    store,
    delta,
    user,
    reason,
    kind,
):
    """
    Internal helper.

    Updates stock and creates its corresponding movement
    record atomically.
    """

    _validate_store(store)
    _validate_user(user=user, store=store)

    if product.store_id != store.pk:
        raise ValidationError(
            "This product does not belong to the selected store."
        )

    if not isinstance(delta, int) or isinstance(delta, bool):
        raise ValidationError(
            "Stock quantity must be a whole number."
        )

    if delta == 0:
        raise ValidationError(
            "Stock adjustment quantity cannot be zero."
        )

    if not reason or not reason.strip():
        raise ValidationError(
            "A reason is required for every stock movement."
        )

    valid_kinds = {
        value for value, label in StockMovement.Kind.choices
    }

    if kind not in valid_kinds:
        raise ValidationError("Invalid stock movement type.")

    # Enforce movement direction.
    positive_kinds = {
        StockMovement.Kind.RESTOCK,
        StockMovement.Kind.RETURN,
    }

    negative_kinds = {
        StockMovement.Kind.SALE,
        StockMovement.Kind.DAMAGE,
        StockMovement.Kind.EXPIRED,
    }

    if kind in positive_kinds and delta < 0:
        raise ValidationError(
            "This movement type must increase stock."
        )

    if kind in negative_kinds and delta > 0:
        raise ValidationError(
            "This movement type must decrease stock."
        )

    # Lock the product row before changing stock.
    locked_product = (
        Product.objects
        .select_for_update()
        .get(pk=product.pk, store=store)
    )

    new_quantity = locked_product.stock_base_units + delta

    if new_quantity < 0:
        raise ValidationError("Insufficient stock.")

    locked_product.stock_base_units = new_quantity
    locked_product.save(update_fields=["stock_base_units"])

    movement = StockMovement(
        store=store,
        product=locked_product,
        kind=kind,
        quantity_delta=delta,
        user=user,
        reason=reason.strip(),
    )

    movement.full_clean()
    movement.save()

    return movement


# ============================================================
# STOCK ADJUSTMENT
# ============================================================

@transaction.atomic
def adjust_stock(
    *,
    product_id,
    store,
    delta,
    user,
    reason,
    kind=StockMovement.Kind.ADJUSTMENT,
):
    """
    Adjust product stock and record the movement.

    Examples:

        # Add 20 pieces.
        adjust_stock(
            product_id=product.pk,
            store=store,
            delta=20,
            user=request.user,
            reason="New stock received",
            kind=StockMovement.Kind.RESTOCK,
        )

        # Remove 5 damaged pieces.
        adjust_stock(
            product_id=product.pk,
            store=store,
            delta=-5,
            user=request.user,
            reason="Damaged products",
            kind=StockMovement.Kind.DAMAGE,
        )
    """

    _validate_store(store)

    try:
        product = Product.objects.get(
            pk=product_id,
            store=store,
        )
    except Product.DoesNotExist:
        raise ValidationError(
            "The selected product does not exist in this store."
        )

    return _record_stock_movement(
        product=product,
        store=store,
        delta=delta,
        user=user,
        reason=reason,
        kind=kind,
    )


# ============================================================
# PRODUCT CREATION
# ============================================================
from django.core.exceptions import ValidationError
from django.db import transaction

from inventory.models import Product, StockMovement


# ============================================================
# PRODUCT CREATION
# ============================================================

@transaction.atomic
def create_product(
    *,
    store,
    category,
    user,
    initial_stock_base_units=0,
    initial_stock_reason="Opening stock",
    **fields,
):
    """
    Create a product and optionally record its opening stock.

    Responsibilities:
        - Validate store ownership.
        - Validate category and supplier ownership.
        - Validate the creating user.
        - Generate a unique store-specific SKU.
        - Prevent direct stock assignment.
        - Create the product with zero stock.
        - Record opening stock through a StockMovement.
        - Roll back the entire operation if anything fails.

    Returns:
        Product instance with its final stock quantity.
    """

    # --------------------------------------------------------
    # 1. Validate required objects
    # --------------------------------------------------------

    _validate_store(store)

    _validate_category(
        category=category,
        store=store,
    )

    _validate_user(
        user=user,
        store=store,
    )

    # --------------------------------------------------------
    # 2. Prevent protected field injection
    # --------------------------------------------------------

    protected_fields = {
        "store",
        "category",
        "sku",
        "stock_base_units",
        "created_at",
        "updated_at",
        "initial_stock_base_units",
        "initial_stock_reason",
    }

    forbidden = protected_fields.intersection(fields)

    if forbidden:
        raise ValidationError(
            "These fields cannot be supplied directly: "
            + ", ".join(sorted(forbidden))
        )

    # --------------------------------------------------------
    # 3. Validate opening stock
    # --------------------------------------------------------

    if (
        not isinstance(initial_stock_base_units, int)
        or isinstance(initial_stock_base_units, bool)
        or initial_stock_base_units < 0
    ):
        raise ValidationError(
            "Opening stock must be a non-negative whole number."
        )

    if initial_stock_base_units > 0:
        if not isinstance(initial_stock_reason, str):
            raise ValidationError(
                "Opening stock reason must be valid text."
            )

        initial_stock_reason = initial_stock_reason.strip()

        if not initial_stock_reason:
            raise ValidationError(
                "A reason is required when opening stock is greater than zero."
            )

    # --------------------------------------------------------
    # 4. Validate supplier ownership
    # --------------------------------------------------------

    supplier = fields.get("supplier")

    _validate_supplier(
        supplier=supplier,
        store=store,
    )

    # --------------------------------------------------------
    # 5. Generate SKU
    # --------------------------------------------------------

    sku = generate_sku(
        store=store,
        category=category,
    )

    # --------------------------------------------------------
    # 6. Create product with zero stock
    # --------------------------------------------------------

    product = Product(
        store=store,
        category=category,
        sku=sku,
        stock_base_units=0,
        **fields,
    )

    # Validate model fields and cross-field constraints.
    product.full_clean()
    product.save()

    # --------------------------------------------------------
    # 7. Record opening stock through inventory service
    # --------------------------------------------------------

    if initial_stock_base_units > 0:

        _record_stock_movement(
            product=product,
            store=store,
            delta=initial_stock_base_units,
            user=user,
            reason=initial_stock_reason,
            kind=StockMovement.Kind.RESTOCK,
        )

        product.refresh_from_db()

    return product