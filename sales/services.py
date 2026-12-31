# sales/services.py

from decimal import (
    Decimal,
    InvalidOperation,
    ROUND_HALF_UP,
)

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from inventory.models import Product, StockMovement
from stores.models import Store

from .models import Sale, SaleItem, SaleSequence


# ---------------------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------------------

ZERO = Decimal("0.00")
CENT = Decimal("0.01")

ALLOWED_UNITS = {"piece", "pack"}

CHECKOUT_ROLES = {
    "owner",
    "manager",
    "salesperson",
    "superadmin",
}

VOID_ROLES = {
    "owner",
    "manager",
    "superadmin",
}

MAX_SALE_LINES = 200
MAX_VOID_REASON_LENGTH = 500


# ---------------------------------------------------------------------
# VALIDATION HELPERS
# ---------------------------------------------------------------------

def _money(value, field_name):
    """
    Convert a value to a non-negative, two-decimal-place amount.
    """
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(
            f"{field_name} must be a valid monetary amount."
        )

    if not amount.is_finite():
        raise ValidationError(
            f"{field_name} must be a valid monetary amount."
        )

    if amount < ZERO:
        raise ValidationError(
            f"{field_name} cannot be negative."
        )

    try:
        return amount.quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        )
    except InvalidOperation:
        raise ValidationError(
            f"{field_name} is outside the supported monetary range."
        )


def _quantity(value, field_name="Quantity"):
    """
    Quantities are stored as whole base units.
    """
    if isinstance(value, bool):
        raise ValidationError(
            f"{field_name} must be a whole number."
        )

    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(
            f"{field_name} must be a valid whole number."
        )

    if not number.is_finite():
        raise ValidationError(
            f"{field_name} must be a valid whole number."
        )

    if number != number.to_integral_value():
        raise ValidationError(
            f"{field_name} must be a whole number."
        )

    number = int(number)

    if number <= 0:
        raise ValidationError(
            f"{field_name} must be greater than zero."
        )

    return number


def _product_id(value):
    """
    Normalize submitted product IDs.

    This fixes the string/int dictionary-key mismatch that caused:
        KeyError: 4
    """
    if isinstance(value, bool) or value is None:
        raise ValidationError(
            "Each sale line requires a valid product."
        )

    if isinstance(value, int):
        product_id = value

    elif isinstance(value, str):
        value = value.strip()

        if not value or not value.isdigit():
            raise ValidationError(
                "A sale contains an invalid product ID."
            )

        product_id = int(value)

    else:
        raise ValidationError(
            "A sale contains an invalid product ID."
        )

    if product_id <= 0:
        raise ValidationError(
            "A sale contains an invalid product ID."
        )

    return product_id


def _validate_store(store):
    if not isinstance(store, Store) or not store.pk:
        raise ValidationError(
            "A valid store is required."
        )


def _validate_user(*, store, user, allowed_roles):
    if not user or not getattr(user, "is_authenticated", False):
        raise ValidationError(
            "An authenticated user is required."
        )

    if not user.is_active:
        raise ValidationError(
            "This user account is inactive."
        )

    if user.role not in allowed_roles:
        raise ValidationError(
            "You are not authorized to perform this action."
        )

    if (
        user.role != "superadmin"
        and user.store_id != store.pk
    ):
        raise ValidationError(
            "You cannot perform this action for another store."
        )


def _normalise_unit(value):
    unit = str(value or "").strip().lower()

    if unit not in ALLOWED_UNITS:
        raise ValidationError(
            "Invalid selling unit. Choose piece or pack."
        )

    return unit


def _normalise_payment_method(value):
    method = str(value or "").strip()

    if method not in Sale.PaymentMethod.values:
        raise ValidationError(
            "Select a valid payment method."
        )

    return method


# ---------------------------------------------------------------------
# PRODUCT PRICING AND QUANTITY
# ---------------------------------------------------------------------

def _unit_price(product, unit):
    """
    Return the selling price for the selected unit.
    """
    if unit == "piece":
        return _money(
            product.piece_price,
            "Piece price",
        )

    if unit == "pack":
        pack_price = _money(
            product.pack_price,
            "Pack price",
        )

        if pack_price > ZERO:
            return pack_price

        piece_price = _money(
            product.piece_price,
            "Piece price",
        )

        pack_size = _quantity(
            product.pack_size,
            "Pack size",
        )

        return (piece_price * pack_size).quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        )

    raise ValidationError(
        "Unsupported selling unit."
    )


def _base_quantity(product, quantity, unit):
    """
    Convert selling quantity into the product's base stock units.

    Example:
        2 packs × 12 pieces = 24 base units.
    """
    if unit == "piece":
        return quantity

    if unit == "pack":
        pack_size = _quantity(
            product.pack_size,
            "Pack size",
        )

        return quantity * pack_size

    raise ValidationError(
        "Unsupported selling unit."
    )


# ---------------------------------------------------------------------
# RECEIPT NUMBER GENERATION
# ---------------------------------------------------------------------
def _generate_receipt_number(store):
    """
    Generate a unique receipt number for a store.

    Must be called inside complete_sale(), after the store row
    has been locked with select_for_update().
    """

    store_code = (
        str(getattr(store, "code", "") or "").strip()
    )

    if not store_code:
        raise ValidationError(
            "The store must have a code before sales can be processed."
        )

    sequence, _ = SaleSequence.objects.get_or_create(
        store=store,
        defaults={"next_number": 1},
    )

    sequence = (
        SaleSequence.objects
        .select_for_update()
        .get(pk=sequence.pk)
    )

    # Recover if the sequence is behind existing receipt numbers.
    number = max(1, int(sequence.next_number or 1))

    # Skip any receipt numbers that already exist.
    while True:
        receipt_number = f"{store_code}-R-{number:06d}"

        exists = Sale.objects.filter(
            store=store,
            receipt_number=receipt_number,
        ).exists()

        if not exists:
            break

        number += 1

    # Store the next available number.
    sequence.next_number = number + 1

    sequence.save(
        update_fields=[
            "next_number",
            "updated_at",
        ]
    )

    return receipt_number

# ---------------------------------------------------------------------
# STOCK MOVEMENTS
# ---------------------------------------------------------------------

def _record_stock_movement(
    *,
    store,
    product,
    quantity_delta,
    receipt_number,
    user,
    kind,
    reason,
):
    movement = StockMovement(
        store=store,
        product=product,
        kind=kind,
        quantity_delta=quantity_delta,
        unit="base",
        reference=receipt_number,
        reason=reason,
        user=user,
    )

    movement.full_clean()
    movement.save()

    return movement


# ---------------------------------------------------------------------
# CHECKOUT VALIDATION
# ---------------------------------------------------------------------

def _normalise_sale_lines(lines):
    """
    Validate and normalize submitted checkout lines.

    Product IDs are always integers after this step.
    """
    if not isinstance(lines, list) or not lines:
        raise ValidationError(
            "Add at least one product to the sale."
        )

    if len(lines) > MAX_SALE_LINES:
        raise ValidationError(
            f"A sale cannot contain more than {MAX_SALE_LINES} lines."
        )

    requested = []

    for index, line in enumerate(lines, start=1):
        if not isinstance(line, dict):
            raise ValidationError(
                f"Sale line {index} is invalid."
            )

        product_id = _product_id(
            line.get("product_id")
        )

        quantity = _quantity(
            line.get("quantity"),
        )

        unit = _normalise_unit(
            line.get("unit")
        )

        requested.append({
            "product_id": product_id,
            "quantity": quantity,
            "unit": unit,
        })

    return requested


def _lock_sale_products(*, store, product_ids):
    """
    Fetch and lock active products belonging to this store.

    Returns a dictionary keyed by integer product primary key.
    """
    products = (
        Product.objects
        .for_store(store)
        .filter(
            pk__in=product_ids,
            is_active=True,
        )
        .order_by("pk")
        .select_for_update()
    )

    product_map = {
        product.pk: product
        for product in products
    }

    missing_ids = set(product_ids) - set(product_map)

    if missing_ids:
        raise ValidationError(
            "One or more selected products are unavailable, inactive, "
            "or do not belong to this store. Refresh the checkout page "
            "and try again."
        )

    return product_map


# ---------------------------------------------------------------------
# COMPLETE SALE
# ---------------------------------------------------------------------

@transaction.atomic
def complete_sale(
    *,
    store,
    user,
    lines,
    payment_method=Sale.PaymentMethod.CASH,
    amount_paid=None,
    discount=ZERO,
):
    """
    Complete a sale safely.

    Responsibilities:
    - Validate the store and user.
    - Validate and normalize checkout lines.
    - Lock the store and products.
    - Validate product ownership and availability.
    - Calculate prices and totals on the server.
    - Validate stock and payment.
    - Create the sale and sale items.
    - Deduct stock.
    - Record stock movements.

    The browser must never determine authoritative prices or totals.
    """

    # -------------------------------------------------------------
    # 1. Validate store and user
    # -------------------------------------------------------------

    _validate_store(store)

    _validate_user(
        store=store,
        user=user,
        allowed_roles=CHECKOUT_ROLES,
    )

    # -------------------------------------------------------------
    # 2. Normalize checkout input
    # -------------------------------------------------------------

    requested = _normalise_sale_lines(lines)

    payment_method = _normalise_payment_method(
        payment_method
    )

    discount = _money(
        discount,
        "Discount",
    )

    # -------------------------------------------------------------
    # 3. Lock store
    # -------------------------------------------------------------

    store = (
        Store.objects
        .select_for_update()
        .get(pk=store.pk)
    )

    # -------------------------------------------------------------
    # 4. Fetch and lock products
    # -------------------------------------------------------------

    product_ids = sorted({
        line["product_id"]
        for line in requested
    })

    products = _lock_sale_products(
        store=store,
        product_ids=product_ids,
    )

    # -------------------------------------------------------------
    # 5. Prepare sale items and calculate totals
    # -------------------------------------------------------------

    prepared_items = []
    stock_requirements = {}

    subtotal = ZERO

    for line in requested:
        # Both sides of this lookup are normalized integers.
        product = products[line["product_id"]]

        quantity = line["quantity"]
        unit = line["unit"]

        base_quantity = _base_quantity(
            product,
            quantity,
            unit,
        )

        price = _unit_price(
            product,
            unit,
        )

        line_total = (
            price * quantity
        ).quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        )

        subtotal += line_total

        stock_requirements[product.pk] = (
            stock_requirements.get(product.pk, 0)
            + base_quantity
        )

        prepared_items.append({
            "product": product,
            "quantity_sold": quantity,
            "quantity_base": base_quantity,
            "unit_label": unit,
            "unit_price": price,
            "subtotal": line_total,
        })

    subtotal = subtotal.quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )

    # -------------------------------------------------------------
    # 6. Validate available stock
    # -------------------------------------------------------------

    for product_id, required in stock_requirements.items():
        product = products[product_id]

        available = product.stock_base_units

        if available < required:
            raise ValidationError(
                f"Insufficient stock for {product.name}. "
                f"Available: {available} base units; "
                f"required: {required} base units."
            )

    # -------------------------------------------------------------
    # 7. Calculate sale total
    # -------------------------------------------------------------

    if discount > subtotal:
        raise ValidationError(
            "Discount cannot exceed the sale subtotal."
        )

    total = (subtotal - discount).quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )

    # -------------------------------------------------------------
    # 8. Validate payment
    # -------------------------------------------------------------

    if amount_paid is None:
        amount_paid = (
            ZERO
            if payment_method == Sale.PaymentMethod.CREDIT
            else total
        )
    else:
        amount_paid = _money(
            amount_paid,
            "Amount paid",
        )

    if amount_paid > total:
        raise ValidationError(
            "Amount applied cannot exceed the sale total. "
            "Calculate customer change separately."
        )

    if (
        payment_method == Sale.PaymentMethod.CREDIT
        and amount_paid >= total
        and total > ZERO
    ):
        raise ValidationError(
            "A fully paid sale should not be recorded as Credit."
        )

    # -------------------------------------------------------------
    # 9. Generate receipt number
    # -------------------------------------------------------------

    receipt_number = _generate_receipt_number(
        store
    )

    # -------------------------------------------------------------
    # 10. Create sale
    # -------------------------------------------------------------

    sale = Sale(
        store=store,
        receipt_number=receipt_number,
        salesperson=user,
        subtotal=subtotal,
        discount=discount,
        total=total,
        payment_method=payment_method,
        amount_paid=amount_paid,
    )

    sale.full_clean()
    sale.save()

    # -------------------------------------------------------------
    # 11. Create sale items
    # -------------------------------------------------------------

    sale_items = []

    for item in prepared_items:
        sale_item = SaleItem(
            sale=sale,
            product=item["product"],
            quantity_sold=item["quantity_sold"],
            quantity_base=item["quantity_base"],
            unit_label=item["unit_label"],
            unit_price=item["unit_price"],
            subtotal=item["subtotal"],
        )

        sale_item.full_clean()
        sale_items.append(sale_item)

    SaleItem.objects.bulk_create(sale_items)

    # -------------------------------------------------------------
    # 12. Deduct stock and record movements
    # -------------------------------------------------------------

    for product_id, required in stock_requirements.items():
        product = products[product_id]

        product.stock_base_units -= required

        product.save(
            update_fields=[
                "stock_base_units",
            ]
        )

        _record_stock_movement(
            store=store,
            product=product,
            quantity_delta=-required,
            receipt_number=receipt_number,
            user=user,
            kind=StockMovement.Kind.SALE,
            reason=f"Sale {receipt_number}",
        )

    return sale


# ---------------------------------------------------------------------
# VOID SALE
# ---------------------------------------------------------------------

@transaction.atomic
def void_sale(
    *,
    sale_id,
    store,
    user,
    reason,
):
    """
    Void an existing sale and restore its stock.

    A sale can only be voided once.
    Stock restoration and void status changes happen atomically.
    """

    # -------------------------------------------------------------
    # 1. Validate store and user
    # -------------------------------------------------------------

    _validate_store(store)

    _validate_user(
        store=store,
        user=user,
        allowed_roles=VOID_ROLES,
    )

    reason = str(reason or "").strip()

    if not reason:
        raise ValidationError(
            "A reason is required to void this sale."
        )

    if len(reason) > MAX_VOID_REASON_LENGTH:
        raise ValidationError(
            f"The void reason cannot exceed "
            f"{MAX_VOID_REASON_LENGTH} characters."
        )

    # -------------------------------------------------------------
    # 2. Lock store
    # -------------------------------------------------------------

    store = (
        Store.objects
        .select_for_update()
        .get(pk=store.pk)
    )

    # -------------------------------------------------------------
    # 3. Lock sale and verify ownership
    # -------------------------------------------------------------

    sale = (
        Sale.objects
        .select_for_update()
        .filter(
            store=store,
            pk=sale_id,
        )
        .first()
    )

    if sale is None:
        raise ValidationError(
            "Sale not found in this store."
        )

    if sale.is_void:
        raise ValidationError(
            "This sale has already been voided."
        )

    # -------------------------------------------------------------
    # 4. Load original sale items
    # -------------------------------------------------------------

    items = list(
        SaleItem.objects
        .filter(sale=sale)
        .order_by(
            "product_id",
            "pk",
        )
    )

    if not items:
        raise ValidationError(
            "This sale has no items to restore."
        )

    # -------------------------------------------------------------
    # 5. Calculate stock restoration requirements
    # -------------------------------------------------------------

    restoration = {}

    for item in items:
        quantity = _quantity(
            item.quantity_base,
            "Original sale quantity",
        )

        restoration[item.product_id] = (
            restoration.get(item.product_id, 0)
            + quantity
        )

    product_ids = sorted(restoration)

    # -------------------------------------------------------------
    # 6. Lock original products
    # -------------------------------------------------------------

    products = (
        Product.objects
        .for_store(store)
        .filter(
            pk__in=product_ids,
        )
        .order_by("pk")
        .select_for_update()
    )

    product_map = {
        product.pk: product
        for product in products
    }

    missing_ids = set(product_ids) - set(product_map)

    if missing_ids:
        raise ValidationError(
            "One or more original products could not be found "
            "in this store. Stock restoration was cancelled."
        )

    # -------------------------------------------------------------
    # 7. Restore stock and record movements
    # -------------------------------------------------------------

    for product_id, quantity in restoration.items():
        product = product_map[product_id]

        product.stock_base_units += quantity

        product.save(
            update_fields=[
                "stock_base_units",
            ]
        )

        _record_stock_movement(
            store=store,
            product=product,
            quantity_delta=quantity,
            receipt_number=sale.receipt_number,
            user=user,
            kind=StockMovement.Kind.RETURN,
            reason=(
                f"Void of {sale.receipt_number}: {reason}"
            ),
        )

    # -------------------------------------------------------------
    # 8. Mark sale as void
    # -------------------------------------------------------------

    sale.is_void = True
    sale.void_reason = reason
    sale.voided_by = user
    sale.voided_at = timezone.now()

    sale.full_clean()

    sale.save(
        update_fields=[
            "is_void",
            "void_reason",
            "voided_by",
            "voided_at",
        ]
    )

    return sale