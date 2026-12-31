
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Sum, Count
from django.shortcuts import render

from sales.models import Sale
from inventory.models import Product


@login_required
def dashboard(request):
    """
    Store dashboard with role-based sales visibility
    and tenant-level data isolation.
    """

    user = request.user

    # --------------------------------------------------
    # 1. Resolve and validate the current store
    # --------------------------------------------------

    store = getattr(request, "store", None)

    # Fall back to the authenticated user's assigned store.
    if store is None:
        store = user.store

    if store is None:
        raise PermissionDenied(
            "You are not associated with a store."
        )

    # Prevent tenant switching through request middleware.
    if user.store_id and user.store_id != store.pk:
        raise PermissionDenied(
            "You cannot access another store's dashboard."
        )

    # Only authorized store roles can access this dashboard.
    allowed_roles = {
        "owner",
        "manager",
        "salesperson",
    }

    if user.role not in allowed_roles:
        raise PermissionDenied(
            "You do not have permission to access this dashboard."
        )

    # --------------------------------------------------
    # 2. Retrieve store sales
    # --------------------------------------------------

    sales_queryset = Sale.objects.for_store(store)

    # Salespersons can only see their own sales.
    if user.role == "salesperson":
        sales_queryset = sales_queryset.filter(
            salesperson=user
        )

    # --------------------------------------------------
    # 3. Sales statistics
    # --------------------------------------------------

    sales_summary = sales_queryset.aggregate(
        revenue=Sum("total"),
        count=Count("id"),
    )

    sales_summary["revenue"] = (
        sales_summary["revenue"] or Decimal("0.00")
    )

    sales_summary["count"] = (
        sales_summary["count"] or 0
    )

    # --------------------------------------------------
    # 4. Inventory statistics
    # --------------------------------------------------

    products_queryset = Product.objects.for_store(store)

    active_products = products_queryset.filter(
        is_active=True
    )

    low_stock_queryset = active_products.filter(
        stock_base_units__lte=1
    )

    low_stock_count = low_stock_queryset.count()

    # --------------------------------------------------
    # 5. Recent sales
    # --------------------------------------------------

    recent_sales = (
        sales_queryset
        .order_by("-created_at")[:8]
    )

    # --------------------------------------------------
    # 6. Dashboard context
    # --------------------------------------------------

    context = {
        "store": store,
        "sales": sales_summary,
        "low_stock": low_stock_count,
        "recent": recent_sales,

        "active_products_count": active_products.count(),

        "dashboard_role": user.role,

        "can_manage_inventory": user.role in {
            "owner",
            "manager",
        },

        "can_manage_staff": user.role == "owner",

        "can_view_all_sales": user.role in {
            "owner",
            "manager",
        },
    }

    return render(
        request,
        "core/dashboard.html",
        context,
    )



from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def profile(request):
    """
    Display the authenticated user's profile.
    """

    return render(
        request,
        "accounts/profile.html",
        {
            "profile_user": request.user,
            "store": request.user.store,
        },
    )
