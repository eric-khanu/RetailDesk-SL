import base64
import json
import logging
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

import qrcode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import (
    Case,
    Count,
    DecimalField,
    F,
    Q,
    Sum,
    When,
)
from django.db.models.functions import TruncDate
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import (
    require_GET,
    require_http_methods,
    require_POST,
)

from accounts.permissions import roles_required
from inventory.models import Product
from sales.models import Sale, SaleItem
from sales.services import (
    complete_sale,
    void_sale as void_sale_service,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------

ZERO = Decimal("0.00")
MONEY_FIELD = DecimalField(max_digits=14, decimal_places=2)

SALES_ROLES = ("owner", "manager", "salesperson")
MANAGEMENT_ROLES = ("owner", "manager")

DASHBOARD_PAGE_SIZE = 20
HISTORY_PAGE_SIZE = 20
MAX_CHECKOUT_LINES = 200
MAX_SEARCH_LENGTH = 100
MAX_VOID_REASON_LENGTH = 500

RECEIPT_QR_SALT = "sales.receipt.verification.v1"


# ---------------------------------------------------------------------
# STORE ACCESS AND TENANT SCOPING
# ---------------------------------------------------------------------

def get_sales_store(request):
    """
    Resolve the current user's assigned store.

    Never accept a store ID from GET or POST data.

    Superadmins use a separate store-selection workflow and are not
    automatically granted access through this sales endpoint.
    """
    user = request.user

    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if getattr(user, "role", None) not in SALES_ROLES:
        raise PermissionDenied(
            "You do not have permission to access sales."
        )

    store = getattr(user, "store", None)

    if store is None:
        raise PermissionDenied(
            "Your account is not assigned to a store."
        )

    request_store = getattr(request, "store", None)

    if request_store is not None and request_store.pk != store.pk:
        raise PermissionDenied(
            "You cannot access another store."
        )

    if not getattr(store, "is_active", True):
        raise PermissionDenied(
            "This store is currently inactive."
        )

    return store


def get_store_sales_queryset(request, store=None):
    """
    Return sales belonging to the resolved store.

    Salespersons can only access their own transactions.
    Owners and managers can access all store transactions.
    """
    store = store or get_sales_store(request)

    queryset = (
        Sale.objects.for_store(store)
        .select_related("store", "salesperson")
    )

    if request.user.role == "salesperson":
        queryset = queryset.filter(
            salesperson_id=request.user.pk
        )

    return queryset


def get_accessible_sale(request, sale_id):
    """Return a sale only if the current user can access it."""
    store = get_sales_store(request)

    queryset = (
        get_store_sales_queryset(request, store)
        .prefetch_related("items__product")
    )

    return get_object_or_404(queryset, pk=sale_id)


# ---------------------------------------------------------------------
# SHARED VALIDATION AND FINANCIAL CALCULATIONS
# ---------------------------------------------------------------------

def add_validation_messages(request, exc):
    """Convert Django validation errors into readable messages."""
    if hasattr(exc, "messages"):
        for error in exc.messages:
            messages.error(request, error)
    else:
        messages.error(request, str(exc))


def get_collected_expression():
    """
    Return the amount of a sale actually applied to its total.

    If amount_paid includes money tendered by the customer, this caps
    the collected amount at the sale total so change is not revenue.
    """
    return Case(
        When(
            amount_paid__gte=F("total"),
            then=F("total"),
        ),
        default=F("amount_paid"),
        output_field=MONEY_FIELD,
    )


def get_balance_expression():
    """Calculate the unpaid balance without allowing negative values."""
    return Case(
        When(
            amount_paid__lt=F("total"),
            then=F("total") - F("amount_paid"),
        ),
        default=ZERO,
        output_field=MONEY_FIELD,
    )


def aggregate_sales(queryset):
    """
    Produce consistent financial totals for a sales queryset.

    The supplied queryset must already have the correct tenant,
    salesperson, date and other filters applied.

    Gross sales include voided transactions.
    Net sales exclude voided transactions.
    Collections exclude voided transactions and are capped at totals.
    """
    result = queryset.aggregate(
        transaction_count=Count("pk"),

        gross_sales=Sum(
            "total",
            default=ZERO,
            output_field=MONEY_FIELD,
        ),

        voided_count=Count(
            "pk",
            filter=Q(is_void=True),
        ),

        voided_amount=Sum(
            "total",
            filter=Q(is_void=True),
            default=ZERO,
            output_field=MONEY_FIELD,
        ),

        net_sales=Sum(
            "total",
            filter=Q(is_void=False),
            default=ZERO,
            output_field=MONEY_FIELD,
        ),

        collected=Sum(
            get_collected_expression(),
            filter=Q(is_void=False),
            default=ZERO,
            output_field=MONEY_FIELD,
        ),

        discounts=Sum(
            "discount",
            filter=Q(is_void=False),
            default=ZERO,
            output_field=MONEY_FIELD,
        ),
    )

    result["outstanding"] = max(
        result["net_sales"] - result["collected"],
        ZERO,
    )

    result["sales_count"] = (
        result["transaction_count"] - result["voided_count"]
    )

    # Compatibility aliases for templates using the older names.
    result["present_sales"] = result["net_sales"]
    result["total_received"] = result["collected"]

    return result


def get_sales_period_summary(queryset):
    """
    Backwards-compatible summary helper.

    New code should use aggregate_sales() directly.
    """
    return aggregate_sales(queryset)


def parse_optional_date(value):
    """
    Parse a YYYY-MM-DD date.

    Returns None for an empty or invalid value.
    """
    if not value:
        return None

    try:
        return parse_date(value)
    except (TypeError, ValueError):
        return None


def get_payment_method_choices():
    """Read payment choices from the actual Sale model field."""
    return Sale._meta.get_field("payment_method").choices


def get_payment_method_values():
    """Return valid payment-method values."""
    return {
        value
        for value, _label in get_payment_method_choices()
    }


def get_currency_symbol(store):
    """Return the store's configured currency symbol."""
    return getattr(store, "currency_symbol", None) or "NLe"


def get_sales_search_filter(search_query):
    """Build the shared receipt and salesperson search condition."""
    return (
        Q(receipt_number__icontains=search_query)
        | Q(salesperson__username__icontains=search_query)
        | Q(salesperson__first_name__icontains=search_query)
        | Q(salesperson__last_name__icontains=search_query)
    )



# ---------------------------------------------------------------------
# SALES DASHBOARD
# ---------------------------------------------------------------------

@login_required
@roles_required(*SALES_ROLES)
@require_GET
def sales_dashboard(request):
    """
    Sales dashboard.

    Transaction visibility:
        - Owners and managers: all transactions belonging to their store.
        - Salespersons: only their own transactions.

    Financial reporting:
        - Voided transactions are excluded from revenue and collections.
        - Voided transactions remain visible in transaction history.

    Dashboard filters:
        - q
        - payment
        - status
        - date_from
        - date_to
    """

    store = get_sales_store(request)
    today = timezone.localdate()

    month_start = today.replace(day=1)
    seven_days_ago = today - timedelta(days=6)

    is_salesperson = request.user.role == "salesperson"

    # -------------------------------------------------------------
    # BASE TENANT-SCOPED QUERYSETS
    # -------------------------------------------------------------

    # Includes voided transactions.
    store_sales = get_store_sales_queryset(request, store)

    # Financial calculations must never include voided transactions.
    valid_sales = store_sales.filter(is_void=False)

    # Voided transactions are maintained separately for audit reporting.
    voided_sales = store_sales.filter(is_void=True)

    # -------------------------------------------------------------
    # TODAY AND MONTH-TO-DATE FINANCIAL STATISTICS
    # -------------------------------------------------------------

    today_sales = valid_sales.filter(
        created_at__date=today,
    )

    monthly_sales = valid_sales.filter(
        created_at__date__gte=month_start,
        created_at__date__lte=today,
    )

    today_stats = aggregate_sales(today_sales)
    monthly_stats = aggregate_sales(monthly_sales)

    # -------------------------------------------------------------
    # VOIDED TRANSACTION STATISTICS
    # -------------------------------------------------------------

    voided_stats = voided_sales.aggregate(
        transaction_count=Count("pk"),
        amount=Sum("total"),
    )

    voided_count = voided_stats["transaction_count"] or 0
    voided_amount = voided_stats["amount"] or ZERO

    today_voided_stats = voided_sales.filter(
        created_at__date=today,
    ).aggregate(
        transaction_count=Count("pk"),
        amount=Sum("total"),
    )

    monthly_voided_stats = voided_sales.filter(
        created_at__date__gte=month_start,
        created_at__date__lte=today,
    ).aggregate(
        transaction_count=Count("pk"),
        amount=Sum("total"),
    )

    today_voided_count = (
        today_voided_stats["transaction_count"] or 0
    )
    today_voided_amount = today_voided_stats["amount"] or ZERO

    monthly_voided_count = (
        monthly_voided_stats["transaction_count"] or 0
    )
    monthly_voided_amount = (
        monthly_voided_stats["amount"] or ZERO
    )

    # -------------------------------------------------------------
    # SEVEN-DAY SALES CHART
    # -------------------------------------------------------------

    chart_queryset = (
        valid_sales.filter(
            created_at__date__gte=seven_days_ago,
            created_at__date__lte=today,
        )
        .annotate(
            sale_day=TruncDate("created_at"),
        )
        .values("sale_day")
        .annotate(
            revenue=Sum("total"),
            sales_count=Count("pk"),
        )
        .order_by("sale_day")
    )

    chart_lookup = {
        row["sale_day"]: row
        for row in chart_queryset
    }

    chart_data = []

    for offset in range(7):
        chart_day = seven_days_ago + timedelta(days=offset)
        row = chart_lookup.get(chart_day, {})

        chart_data.append({
            "date": chart_day,
            "label": chart_day.strftime("%a"),
            "revenue": row.get("revenue") or ZERO,
            "sales_count": row.get("sales_count") or 0,
            "bar_width": 0,
        })

    highest_revenue = max(
        (row["revenue"] for row in chart_data),
        default=ZERO,
    )

    for row in chart_data:
        if highest_revenue > ZERO:
            row["bar_width"] = float(
                row["revenue"] / highest_revenue * 100
            )

    # -------------------------------------------------------------
    # PAYMENT METHOD BREAKDOWN
    # -------------------------------------------------------------

    payment_labels = dict(get_payment_method_choices())

    payment_rows = (
        monthly_sales
        .values("payment_method")
        .annotate(
            transaction_count=Count("pk"),
            revenue=Sum("total"),
            collected=Sum(get_collected_expression()),
        )
        .order_by("-revenue")
    )

    payment_breakdown = []

    for row in payment_rows:
        method = row["payment_method"]

        payment_breakdown.append({
            "payment_method": method,
            "label": payment_labels.get(
                method,
                str(method).replace("_", " ").title(),
            ),
            "transaction_count": row["transaction_count"],
            "revenue": row["revenue"] or ZERO,
            "collected": row["collected"] or ZERO,
        })

    # -------------------------------------------------------------
    # TOP-SELLING PRODUCTS
    # -------------------------------------------------------------

    # Product performance excludes voided transactions.
    product_sales = SaleItem.objects.filter(
        sale__store_id=store.pk,
        sale__is_void=False,
        sale__created_at__date__gte=month_start,
        sale__created_at__date__lte=today,
    )

    if is_salesperson:
        product_sales = product_sales.filter(
            sale__salesperson_id=request.user.pk,
        )

    top_products = (
        product_sales
        .values(
            "product_id",
            "product__name",
            "product__base_unit",
        )
        .annotate(
            quantity_sold=Sum("quantity_sold"),
            revenue=Sum("subtotal"),
            transaction_count=Count(
                "sale_id",
                distinct=True,
            ),
        )
        .order_by("-quantity_sold", "-revenue")[:5]
    )

    # -------------------------------------------------------------
    # RECENT TRANSACTIONS AND FILTERS
    # -------------------------------------------------------------

    # IMPORTANT:
    # Start with store_sales, NOT valid_sales.
    # This ensures voided transactions appear in the default list.
    sales = (
        store_sales
        .select_related("salesperson")
        .annotate(
            item_count=Count("items", distinct=True),
        )
        .order_by("-created_at", "-pk")
    )

    search_query = (
        request.GET.get("q", "").strip()[:MAX_SEARCH_LENGTH]
    )

    payment_filter = request.GET.get(
        "payment",
        "",
    ).strip()

    status_filter = request.GET.get(
        "status",
        "",
    ).strip().lower()

    raw_date_from = request.GET.get(
        "date_from",
        "",
    ).strip()

    raw_date_to = request.GET.get(
        "date_to",
        "",
    ).strip()

    date_from = parse_optional_date(raw_date_from)
    date_to = parse_optional_date(raw_date_to)

    date_error = None

    # -------------------------------------------------------------
    # SEARCH FILTER
    # -------------------------------------------------------------

    if search_query:
        sales = sales.filter(
            get_sales_search_filter(search_query)
        )

    # -------------------------------------------------------------
    # PAYMENT METHOD FILTER
    # -------------------------------------------------------------

    if payment_filter in get_payment_method_values():
        sales = sales.filter(
            payment_method=payment_filter,
        )
    else:
        payment_filter = ""

    # -------------------------------------------------------------
    # DATE FILTER
    # -------------------------------------------------------------

    invalid_date_range = False

    if raw_date_from and date_from is None:
        date_error = "The start date is invalid."
        invalid_date_range = True

    if raw_date_to and date_to is None:
        date_error = "The end date is invalid."
        invalid_date_range = True

    if (
        date_from
        and date_to
        and date_from > date_to
    ):
        date_error = (
            "The start date cannot be later than the end date."
        )
        invalid_date_range = True

    if not invalid_date_range:
        if date_from:
            sales = sales.filter(
                created_at__date__gte=date_from,
            )

        if date_to:
            sales = sales.filter(
                created_at__date__lte=date_to,
            )

    # -------------------------------------------------------------
    # TRANSACTION STATUS FILTER
    # -------------------------------------------------------------

    if status_filter == "void":
        # Show only voided transactions.
        sales = sales.filter(is_void=True)

    elif status_filter == "paid":
        sales = sales.filter(
            is_void=False,
            amount_paid__gte=F("total"),
        )

    elif status_filter in ("partial", "partially_paid"):
        sales = sales.filter(
            is_void=False,
            amount_paid__gt=ZERO,
            amount_paid__lt=F("total"),
        )

        status_filter = "partially_paid"

    elif status_filter == "unpaid":
        sales = sales.filter(
            is_void=False,
            amount_paid__lte=ZERO,
            total__gt=ZERO,
        )

    elif status_filter in ("", "all"):
        # All transactions, including voided transactions.
        status_filter = ""

    else:
        # Unknown status values safely fall back to all.
        status_filter = ""

    # -------------------------------------------------------------
    # PAGINATION
    # -------------------------------------------------------------

    paginator = Paginator(
        sales,
        DASHBOARD_PAGE_SIZE,
    )

    page_obj = paginator.get_page(
        request.GET.get("page", 1),
    )

    # -------------------------------------------------------------
    # ADDITIONAL TRANSACTION COUNTS
    # -------------------------------------------------------------

    total_transaction_count = store_sales.count()
    valid_transaction_count = valid_sales.count()

    # -------------------------------------------------------------
    # CONTEXT
    # -------------------------------------------------------------

    context = {
        # Store and permissions
        "store": store,
        "currency_symbol": get_currency_symbol(store),
        "is_salesperson": is_salesperson,
        "can_manage_sales": request.user.role in MANAGEMENT_ROLES,

        # Dates
        "today": today,
        "month_start": month_start,

        # Financial summaries (exclude voided sales)
        "today_stats": today_stats,
        "monthly_stats": monthly_stats,

        # Voided transaction summaries
        "voided_count": voided_count,
        "voided_amount": voided_amount,

        "today_voided_count": today_voided_count,
        "today_voided_amount": today_voided_amount,

        "monthly_voided_count": monthly_voided_count,
        "monthly_voided_amount": monthly_voided_amount,

        # Transaction counts
        "total_transaction_count": total_transaction_count,
        "valid_transaction_count": valid_transaction_count,

        # Charts and performance
        "chart_data": chart_data,
        "payment_breakdown": payment_breakdown,
        "top_products": top_products,

        # Recent transactions
        "sales": page_obj.object_list,
        "page_obj": page_obj,
        "paginator": paginator,

        # Active filters
        "search_query": search_query,
        "payment_filter": payment_filter,
        "status_filter": status_filter,

        # Preserve raw date values for the form inputs
        "date_from": raw_date_from,
        "date_to": raw_date_to,
        "date_error": date_error,

        "payment_methods": get_payment_method_choices(),
    }

    return render(
        request,
        "sales/dashboard.html",
        context,
    )


# ---------------------------------------------------------------------
# CHECKOUT CONTEXT
# ---------------------------------------------------------------------

def get_checkout_context(store):
    """Build the product and payment context for the POS page."""
    products = (
        Product.objects.for_store(store)
        .filter(is_active=True)
        .select_related("category")
        .order_by("name")
    )

    return {
        "store": store,
        "products": products,
        "payment_methods": get_payment_method_choices(),
        "currency_symbol": get_currency_symbol(store),
    }


# ---------------------------------------------------------------------
# POS CHECKOUT
# ---------------------------------------------------------------------

@login_required
@roles_required(*SALES_ROLES)
@require_http_methods(["GET", "POST"])
def checkout(request):
    """
    Display the POS checkout page and process submitted sales.

    The browser submits product IDs and quantities. The service layer
    must independently validate product ownership, stock, prices,
    discounts, payment details and inventory movements.
    """
    store = get_sales_store(request)

    if request.method == "GET":
        return render(
            request,
            "sales/checkout.html",
            get_checkout_context(store),
        )

    try:
        raw_items = request.POST.get("items", "[]")

        try:
            lines = json.loads(raw_items)
        except (json.JSONDecodeError, TypeError):
            raise ValidationError(
                "The submitted sale items are invalid."
            )

        if not isinstance(lines, list) or not lines:
            raise ValidationError(
                "Add at least one product to the sale."
            )

        if len(lines) > MAX_CHECKOUT_LINES:
            raise ValidationError(
                f"A sale cannot contain more than "
                f"{MAX_CHECKOUT_LINES} line items."
            )

        payment_method = request.POST.get(
            "payment_method",
            Sale.PaymentMethod.CASH,
        )

        amount_paid = request.POST.get("amount_paid") or None
        discount = request.POST.get("discount") or "0.00"

        sale = complete_sale(
            store=store,
            user=request.user,
            lines=lines,
            payment_method=payment_method,
            amount_paid=amount_paid,
            discount=discount,
        )

        messages.success(
            request,
            f"Sale {sale.receipt_number} completed successfully.",
        )

        return redirect(
            "sales:sale_detail",
            sale_id=sale.pk,
        )

    except (ValidationError, ValueError, TypeError) as exc:
        add_validation_messages(request, exc)

    except Exception:
        logger.exception(
            "Checkout failed. Store ID: %s, User ID: %s",
            store.pk,
            request.user.pk,
        )

        messages.error(
            request,
            "The sale could not be completed. Please try again.",
        )

    return render(
        request,
        "sales/checkout.html",
        get_checkout_context(store),
    )


# ---------------------------------------------------------------------
# SALE DETAILS
# ---------------------------------------------------------------------

@login_required
@roles_required(*SALES_ROLES)
@require_GET
def sale_detail(request, sale_id):
    sale = get_accessible_sale(request, sale_id)

    items = (
        sale.items
        .select_related("product")
        .order_by("pk")
    )

    can_void_sale = (
        request.user.role in MANAGEMENT_ROLES
        and not sale.is_void
    )

    return render(
        request,
        "sales/detail.html",
        {
            "sale": sale,
            "items": items,
            "store": sale.store,
            "can_void_sale": can_void_sale,
            "currency_symbol": get_currency_symbol(sale.store),
        },
    )


# ---------------------------------------------------------------------
# PRINTABLE RECEIPT
# ---------------------------------------------------------------------

@login_required
@roles_required(*SALES_ROLES)
@require_GET
def sale_receipt(request, sale_id):
    sale = get_accessible_sale(request, sale_id)

    items = (
        sale.items
        .select_related("product")
        .order_by("pk")
    )

    qr_data = build_receipt_qr(request, sale)

    return render(
        request,
        "sales/receipt.html",
        {
            "sale": sale,
            "items": items,
            "store": sale.store,
            "currency_symbol": get_currency_symbol(sale.store),
            "qr_code_data": qr_data["qr_code_data"],
            "verification_url": qr_data["verification_url"],
        },
    )


# ---------------------------------------------------------------------
# VOID SALE
# ---------------------------------------------------------------------

@login_required
@roles_required(*MANAGEMENT_ROLES)
@require_POST
def void_sale(request, sale_id):
    """
    Void a sale through the service layer.

    This view does not delete sales or directly modify inventory.
    """
    store = get_sales_store(request)

    reason = request.POST.get("reason", "").strip()

    if not reason:
        messages.error(
            request,
            "Please provide a reason for voiding this sale.",
        )

        return redirect(
            "sales:sale_detail",
            sale_id=sale_id,
        )

    if len(reason) > MAX_VOID_REASON_LENGTH:
        messages.error(
            request,
            f"The void reason cannot exceed "
            f"{MAX_VOID_REASON_LENGTH} characters.",
        )

        return redirect(
            "sales:sale_detail",
            sale_id=sale_id,
        )

    try:
        sale = void_sale_service(
            sale_id=sale_id,
            store=store,
            user=request.user,
            reason=reason,
        )

        messages.success(
            request,
            f"Sale {sale.receipt_number} has been voided successfully.",
        )

    except (ValidationError, ValueError, TypeError) as exc:
        add_validation_messages(request, exc)

    except Exception:
        logger.exception(
            "Sale void failed. Sale ID: %s, Store ID: %s, User ID: %s",
            sale_id,
            store.pk,
            request.user.pk,
        )

        messages.error(
            request,
            "The sale could not be voided. Please try again.",
        )

    return redirect(
        "sales:sale_detail",
        sale_id=sale_id,
    )


# ---------------------------------------------------------------------
# SALES HISTORY
# ---------------------------------------------------------------------

@login_required
@roles_required(*SALES_ROLES)
@require_GET
def sale_history(request):
    """
    Display tenant-scoped sales history.

    Owners and managers see all sales for their store.
    Salespersons see only their own sales.
    """
    store = get_sales_store(request)

    queryset = (
        get_store_sales_queryset(request, store)
        .select_related("salesperson")
        .prefetch_related("items__product")
        .annotate(item_count=Count("items", distinct=True))
        .order_by("-created_at", "-pk")
    )

    # -------------------------------------------------------------
    # SEARCH
    # -------------------------------------------------------------

    search_query = (
        request.GET.get("q", "").strip()[:MAX_SEARCH_LENGTH]
    )

    if search_query:
        queryset = queryset.filter(
            get_sales_search_filter(search_query)
            | Q(salesperson__email__icontains=search_query)
        )

    # -------------------------------------------------------------
    # DATE FILTERS
    # -------------------------------------------------------------

    raw_date_from = request.GET.get("date_from", "").strip()
    raw_date_to = request.GET.get("date_to", "").strip()

    parsed_date_from = parse_optional_date(raw_date_from)
    parsed_date_to = parse_optional_date(raw_date_to)

    date_error = None

    if raw_date_from and parsed_date_from is None:
        date_error = "The start date is invalid."

    if raw_date_to and parsed_date_to is None:
        date_error = "The end date is invalid."

    if (
        parsed_date_from
        and parsed_date_to
        and parsed_date_from > parsed_date_to
    ):
        date_error = "The start date cannot be after the end date."
        queryset = queryset.none()

    else:
        if parsed_date_from:
            queryset = queryset.filter(
                created_at__date__gte=parsed_date_from,
            )

        if parsed_date_to:
            queryset = queryset.filter(
                created_at__date__lte=parsed_date_to,
            )

    # -------------------------------------------------------------
    # PAYMENT METHOD
    # -------------------------------------------------------------

    payment_method = request.GET.get(
        "payment_method", ""
    ).strip()

    if payment_method in get_payment_method_values():
        queryset = queryset.filter(
            payment_method=payment_method,
        )
    else:
        payment_method = ""

    # -------------------------------------------------------------
    # TRANSACTION STATUS
    # -------------------------------------------------------------

    status = request.GET.get(
        "status", "all"
    ).strip().lower()

    if status == "void":
        queryset = queryset.filter(is_void=True)

    elif status == "paid":
        queryset = queryset.filter(
            is_void=False,
            amount_paid__gte=F("total"),
        )

    elif status in ("partial", "partially_paid"):
        queryset = queryset.filter(
            is_void=False,
            amount_paid__gt=ZERO,
            amount_paid__lt=F("total"),
        )
        status = "partial"

    elif status == "unpaid":
        queryset = queryset.filter(
            is_void=False,
            amount_paid__lte=ZERO,
            total__gt=ZERO,
        )

    elif status in ("", "all"):
        status = "all"

    else:
        status = "all"

    # -------------------------------------------------------------
    # SUMMARY
    # -------------------------------------------------------------

    summary = aggregate_sales(queryset)

    # -------------------------------------------------------------
    # PAGINATION
    # -------------------------------------------------------------

    paginator = Paginator(queryset, HISTORY_PAGE_SIZE)

    page_obj = paginator.get_page(
        request.GET.get("page", 1)
    )

    # -------------------------------------------------------------
    # CONTEXT
    # -------------------------------------------------------------

    context = {
        "store": store,
        "currency_symbol": get_currency_symbol(store),

        "sales": page_obj.object_list,
        "page_obj": page_obj,
        "paginator": paginator,

        "search_query": search_query,

        # Preserve raw input values for the filter form.
        "date_from": raw_date_from,
        "date_to": raw_date_to,
        "date_error": date_error,

        "payment_method": payment_method,
        "payment_methods": get_payment_method_choices(),
        "status": status,

        "summary": summary,

        "is_salesperson": request.user.role == "salesperson",
        "can_manage_sales": request.user.role in MANAGEMENT_ROLES,
    }

    return render(
        request,
        "sales/sale_history.html",
        context,
    )


# ---------------------------------------------------------------------
# QR RECEIPT VERIFICATION
# ---------------------------------------------------------------------

def build_receipt_qr(request, sale):
    """
    Generate a QR code containing a signed verification URL.

    The signature protects the sale ID, store ID and receipt number
    from being modified without invalidating the token.
    """
    payload = {
        "sale_id": sale.pk,
        "store_id": sale.store_id,
        "receipt_number": sale.receipt_number,
    }

    token = signing.dumps(
        payload,
        salt=RECEIPT_QR_SALT,
        compress=True,
    )

    verification_path = reverse(
        "sales:verify_receipt",
        kwargs={"token": token},
    )

    verification_url = request.build_absolute_uri(
        verification_path
    )

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=7,
        border=3,
    )

    qr.add_data(verification_url)
    qr.make(fit=True)

    image = qr.make_image(
        fill_color="black",
        back_color="white",
    )

    buffer = BytesIO()
    image.save(buffer, format="PNG")

    encoded = base64.b64encode(
        buffer.getvalue()
    ).decode("ascii")

    return {
        "qr_code_data": f"data:image/png;base64,{encoded}",
        "verification_url": verification_url,
    }


@require_GET
def verify_receipt(request, token):
    """
    Public receipt verification endpoint.

    A valid signature confirms that the receipt details were not
    altered. The page should display only basic receipt information.
    """
    try:
        payload = signing.loads(
            token,
            salt=RECEIPT_QR_SALT,
        )

        if not isinstance(payload, dict):
            raise ValueError("Invalid receipt payload.")

        sale_id = payload.get("sale_id")
        store_id = payload.get("store_id")
        receipt_number = payload.get("receipt_number")

        if (
            not isinstance(sale_id, int)
            or isinstance(sale_id, bool)
            or not isinstance(store_id, int)
            or isinstance(store_id, bool)
            or not isinstance(receipt_number, str)
            or not receipt_number.strip()
        ):
            raise ValueError("Invalid receipt payload.")

        sale = Sale.objects.select_related("store").get(
            pk=sale_id,
            store_id=store_id,
            receipt_number=receipt_number,
        )

    except (
        signing.BadSignature,
        signing.SignatureExpired,
        Sale.DoesNotExist,
        KeyError,
        TypeError,
        ValueError,
    ):
        raise Http404("Invalid receipt verification link.")

    return render(
        request,
        "sales/verify_receipt.html",
        {
            "sale": sale,
            "store": sale.store,
            "is_valid_receipt": True,
            "is_void": sale.is_void,
        },
    )