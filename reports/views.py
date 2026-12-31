
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Sum, Count, Avg, DecimalField, Value
from django.db.models.functions import Coalesce
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date

from accounts.permissions import roles_required
from sales.models import Sale


# ============================================================
# HELPERS
# ============================================================

def get_report_store(request):
    """
    Resolve the store and enforce tenant isolation.
    """

    user = request.user

    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied(
            "You are not authorized to access reports."
        )

    store = getattr(request, "store", None)

    if store is None:
        store = getattr(user, "store", None)

    if store is None or user.store_id != store.pk:
        raise PermissionDenied(
            "You cannot access reports for this store."
        )

    return store


def get_sale_date_field():
    """
    Find the Sale model's date field.

    created_at is preferred. The alternatives support projects
    that use a different naming convention.
    """

    candidates = (
        "created_at",
        "sold_at",
        "sale_date",
        "date",
    )

    for field_name in candidates:
        try:
            field = Sale._meta.get_field(field_name)
        except Exception:
            continue

        if field.get_internal_type() in {
            "DateField",
            "DateTimeField",
        }:
            return field_name

    return None


def parse_report_date(value, label):
    """
    Parse a YYYY-MM-DD date supplied by the report filters.
    """

    if not value:
        return None

    parsed = parse_date(value)

    if parsed is None:
        raise ValueError(
            f"Enter a valid {label} date."
        )

    return parsed


# ============================================================
# REPORT OVERVIEW
# ============================================================

@login_required
@roles_required("owner", "manager", "salesperson")
def overview(request):
    """
    Store sales overview.

    Owners and managers:
        View all sales belonging to their store.

    Salespeople:
        View only their own sales.

    Supports:
        - Start and end date filters
        - Transaction count
        - Total revenue
        - Average transaction value
        - Paginated transaction list
    """

    store = get_report_store(request)

    # --------------------------------------------------------
    # Base tenant-scoped queryset
    # --------------------------------------------------------

    sales = Sale.objects.for_store(store)

    if request.user.role == "salesperson":
        sales = sales.filter(
            salesperson=request.user
        )

    # --------------------------------------------------------
    # Date filters
    # --------------------------------------------------------

    today = timezone.localdate()

    date_from_value = request.GET.get("date_from", "").strip()
    date_to_value = request.GET.get("date_to", "").strip()

    try:
        date_from = parse_report_date(
            date_from_value,
            "start",
        )

        date_to = parse_report_date(
            date_to_value,
            "end",
        )

        if date_from and date_to and date_from > date_to:
            raise ValueError(
                "The start date cannot be after the end date."
            )

    except ValueError as exc:
        messages.error(request, str(exc))
        date_from = None
        date_to = None

    sale_date_field = get_sale_date_field()

    if sale_date_field:
        if date_from:
            sales = sales.filter(
                **{
                    f"{sale_date_field}__date__gte": date_from
                }
            ) if Sale._meta.get_field(
                sale_date_field
            ).get_internal_type() == "DateTimeField" else sales.filter(
                **{
                    f"{sale_date_field}__gte": date_from
                }
            )

        if date_to:
            sales = sales.filter(
                **{
                    f"{sale_date_field}__date__lte": date_to
                }
            ) if Sale._meta.get_field(
                sale_date_field
            ).get_internal_type() == "DateTimeField" else sales.filter(
                **{
                    f"{sale_date_field}__lte": date_to
                }
            )

    elif date_from or date_to:
        messages.warning(
            request,
            "Date filtering is unavailable because the Sale model "
            "does not have a recognized date field.",
        )

    # --------------------------------------------------------
    # Aggregates
    # --------------------------------------------------------

    money_field = DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    totals = sales.aggregate(
        revenue=Coalesce(
            Sum("total"),
            Value(Decimal("0.00")),
            output_field=money_field,
        ),
        transactions=Count("pk"),
        average_sale=Coalesce(
            Avg("total"),
            Value(Decimal("0.00")),
            output_field=money_field,
        ),
    )

    # --------------------------------------------------------
    # Recent sales and pagination
    # --------------------------------------------------------

    if sale_date_field:
        sales = sales.order_by(
            f"-{sale_date_field}",
            "-pk",
        )
    else:
        sales = sales.order_by("-pk")

    paginator = Paginator(sales, 25)

    page_obj = paginator.get_page(
        request.GET.get("page")
    )

    # --------------------------------------------------------
    # Context
    # --------------------------------------------------------

    context = {
        "store": store,
        "totals": totals,
        "sales": page_obj.object_list,
        "page_obj": page_obj,
        "date_from": date_from.isoformat() if date_from else "",
        "date_to": date_to.isoformat() if date_to else "",
        "today": today,
        "is_salesperson": request.user.role == "salesperson",
        "can_view_all_sales": request.user.role in {
            "owner",
            "manager",
        },
    }

    return render(
        request,
        "reports/overview.html",
        context,
    )
