
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render, redirect

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.permissions import roles_required
from inventory.forms import ProductForm
from inventory.services import create_product


logger = logging.getLogger(__name__)


from accounts.permissions import roles_required
from inventory.forms import SupplierForm
from inventory.models import Supplier

from accounts.permissions import roles_required

from .models import Product, Category
from .forms import ProductForm
from .services import create_product

from accounts.permissions import roles_required
from inventory.forms import ProductForm
from inventory.models import Product, StockMovement


import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

# ============================================================
# STORE ACCESS
# ============================================================

def get_request_store(request):
    """
    Resolve the active store and enforce tenant isolation.

    Ordinary store users can only access their own store.
    A request.store value supplied by middleware is not trusted
    until it has been checked against the authenticated user.
    """

    user = request.user

    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("You are not authorized to access this page.")

    store = getattr(request, "store", None)

    if store is None:
        store = getattr(user, "store", None)

    if store is None:
        raise PermissionDenied("Your account is not assigned to a store.")

    if user.store_id != store.pk:
        raise PermissionDenied(
            "You cannot access another store's information."
        )

    return store


# ============================================================
# PRODUCT LIST
# ============================================================

@login_required
@roles_required("owner", "manager", "salesperson")
def product_list(request):
    """
    Display active products belonging to the user's store.

    Supports:
        - Product name search
        - SKU search
        - Barcode search
        - Category filtering
        - Pagination
    """

    store = get_request_store(request)

    products = (
        Product.objects
        .for_store(store)
        .filter(is_active=True)
        .select_related("category", "supplier")
        .order_by("name")
    )

    # --------------------------------------------------------
    # Search
    # --------------------------------------------------------

    search_query = request.GET.get("q", "").strip()

    if search_query:
        products = products.filter(
            Q(name__icontains=search_query)
            | Q(sku__icontains=search_query)
            | Q(barcode__icontains=search_query)
        )

    # --------------------------------------------------------
    # Category filter
    # --------------------------------------------------------

    category_id = request.GET.get("category", "").strip()

    selected_category = None

    if category_id.isdigit():
        selected_category = (
            Category.objects
            .for_store(store)
            .filter(pk=category_id)
            .first()
        )

        if selected_category:
            products = products.filter(category=selected_category)

    # --------------------------------------------------------
    # Pagination
    # --------------------------------------------------------

    paginator = Paginator(products, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "store": store,
        "products": page_obj.object_list,
        "page_obj": page_obj,
        "search_query": search_query,
        "categories": (
            Category.objects
            .for_store(store)
            .filter(is_active=True)
            .order_by("tree_id", "lft")
        ),
        "selected_category": selected_category,
        "total_products": paginator.count,
    }

    return render(
        request,
        "inventory/product_list.html",
        context,
    )


# ============================================================
# PRODUCT CREATION
# ============================================================

@login_required
@roles_required("owner", "manager")
@require_http_methods(["GET", "POST"])
def product_create(request):
    """
    Create a product for the authenticated user's store.

    Product creation is delegated to the inventory service.
    Opening stock is recorded as an auditable stock movement.
    """

    store = get_request_store(request)

    if request.method == "POST":

        form = ProductForm(
            request.POST,
            request.FILES,
            store=store,
        )

        if form.is_valid():

            data = form.cleaned_data.copy()

            # ------------------------------------------------
            # Extract service-specific fields
            # ------------------------------------------------

            category = data.pop("category")

            initial_stock = data.pop(
                "initial_stock_base_units",
                0,
            )

            initial_stock_reason = data.pop(
                "initial_stock_reason",
                "Opening stock during product creation",
            )

            # ------------------------------------------------
            # Remove generated / assigned fields if present
            # ------------------------------------------------

            data.pop("store", None)
            data.pop("sku", None)
            data.pop("created_at", None)
            data.pop("updated_at", None)

            # Do not silently accept stock_base_units here.
            # The service rejects direct stock assignment.

            # ------------------------------------------------
            # Create product and record opening stock
            # ------------------------------------------------

            try:

                with transaction.atomic():

                    product = create_product(
                        store=store,
                        category=category,
                        user=request.user,
                        initial_stock_base_units=initial_stock,
                        initial_stock_reason=initial_stock_reason,
                        **data,
                    )

            except ValidationError as exc:

                form.add_error(None, exc)

            except IntegrityError:

                logger.exception(
                    "Product creation integrity error. "
                    "Store ID: %s, User ID: %s",
                    store.pk,
                    request.user.pk,
                )

                form.add_error(
                    None,
                    "The product could not be saved because of "
                    "a duplicate or conflicting record. "
                    "Please check the product details and try again.",
                )

            else:

                messages.success(
                    request,
                    (
                        f"{product.name} was created successfully. "
                        f"Opening stock: {product.stock_base_units} "
                        f"{product.base_unit}."
                    ),
                )

                return redirect("inventory:product_list")

    else:

        form = ProductForm(store=store)

    context = {
        "store": store,
        "form": form,
        "page_title": "Add Product",
        "submit_label": "Create Product",
        "is_update": False,
    }

    return render(
        request,
        "inventory/product_form.html",
        context,
    )

logger = logging.getLogger(__name__)


def get_product_management_store(request):
    """
    Return the authenticated owner's or manager's assigned store.

    The request store, when supplied by middleware, must match the
    authenticated user's assigned store.
    """
    user = request.user

    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if user.role not in ("owner", "manager"):
        raise PermissionDenied(
            "You do not have permission to manage products."
        )

    store = getattr(user, "store", None)

    if store is None:
        raise PermissionDenied(
            "Your account is not assigned to a store."
        )

    request_store = getattr(request, "store", None)

    if request_store is not None and request_store.pk != store.pk:
        raise PermissionDenied(
            "You cannot manage products belonging to another store."
        )

    return store


def get_store_product_or_404(store, product_id, *, for_update=False):
    """
    Retrieve a product belonging to the supplied store only.
    """
    queryset = Product._base_manager.filter(
        store_id=store.pk,
    )

    if for_update:
        queryset = queryset.select_for_update()

    return get_object_or_404(queryset, pk=product_id)


@login_required
@roles_required("owner", "manager")
@require_http_methods(["GET", "POST"])
def product_update(request, product_id):
    """
    Update product information without allowing direct stock changes.
    """
    store = get_product_management_store(request)

    if request.method == "POST":
        try:
            with transaction.atomic():
                product = get_store_product_or_404(
                    store,
                    product_id,
                    for_update=True,
                )

                form = ProductForm(
                    request.POST,
                    request.FILES,
                    instance=product,
                    store=store,
                )

                if form.is_valid():
                    updated_product = form.save()

                    messages.success(
                        request,
                        f"{updated_product.name} was updated successfully.",
                    )

                    return redirect("inventory:product_list")

        except ValidationError as exc:
            for error in getattr(exc, "messages", [str(exc)]):
                form.add_error(None, error)

        except IntegrityError:
            logger.exception(
                "Product update integrity error. Store ID: %s, Product ID: %s",
                store.pk,
                product_id,
            )
            form.add_error(
                None,
                "The product could not be updated because it conflicts "
                "with an existing record. Check the SKU, barcode and "
                "other unique fields.",
            )

    else:
        product = get_store_product_or_404(store, product_id)

        form = ProductForm(
            instance=product,
            store=store,
        )

    context = {
        "store": store,
        "product": product,
        "form": form,
        "page_title": "Edit product",
        "submit_label": "Save changes",
        "is_update": True,
    }

    return render(
        request,
        "inventory/product_form.html",
        context,
    )


@login_required
@roles_required("owner", "manager")
@require_http_methods(["GET", "POST"])
def product_delete(request, product_id):
    """
    Delete a product only when it has no stock movement history
    and is not protected by another database relationship.

    Products with stock history should be deactivated instead.
    """
    store = get_product_management_store(request)

    if request.method == "POST":
        try:
            with transaction.atomic():
                product = get_store_product_or_404(
                    store,
                    product_id,
                    for_update=True,
                )

                has_stock_history = StockMovement._base_manager.filter(
                    store_id=store.pk,
                    product_id=product.pk,
                ).exists()

                if has_stock_history:
                    messages.error(
                        request,
                        "This product has stock movement history and "
                        "cannot be deleted. Deactivate it instead.",
                    )
                    return redirect("inventory:product_list")

                product_name = product.name
                product.delete()

            messages.success(
                request,
                f"{product_name} was deleted successfully.",
            )

            return redirect("inventory:product_list")

        except ProtectedError:
            messages.error(
                request,
                "This product is linked to existing records and cannot "
                "be deleted. Deactivate it instead.",
            )
            return redirect("inventory:product_list")

        except IntegrityError:
            logger.exception(
                "Product deletion integrity error. Store ID: %s, Product ID: %s",
                store.pk,
                product_id,
            )
            messages.error(
                request,
                "The product could not be deleted because it is still "
                "being used by another record.",
            )
            return redirect("inventory:product_list")

    product = get_store_product_or_404(store, product_id)

    has_stock_history = StockMovement._base_manager.filter(
        store_id=store.pk,
        product_id=product.pk,
    ).exists()

    context = {
        "store": store,
        "product": product,
        "has_stock_history": has_stock_history,
        "can_delete": not has_stock_history,
    }

    return render(
        request,
        "inventory/product_confirm_delete.html",
        context,
    )

# ============================================================
# CATEGORY TREE
# ============================================================

@login_required
@roles_required("owner", "manager", "salesperson")
def category_tree(request):
    """
    Display the store's category hierarchy.

    MPTT ordering keeps parent categories and their children
    together in the correct tree order.
    """

    store = get_request_store(request)

    categories = (
        Category.objects
        .for_store(store)
        .select_related("parent")
        .order_by("tree_id", "lft")
    )

    context = {
        "store": store,
        "categories": categories,
        "page_title": "Product Categories",
        "can_manage_categories": request.user.role in {
            "owner",
            "manager",
        },
    }

    return render(
        request,
        "inventory/category_tree.html",
        context,
    )



from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import roles_required

from .forms import CategoryForm
from .models import Category, Product


# ============================================================
# STORE ACCESS
# ============================================================

def get_category_store(request):
    """
    Return the authenticated owner's or manager's assigned store.

    Never trust a store ID supplied through GET or POST.
    """

    user = request.user

    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if user.role not in {"owner", "manager"}:
        raise PermissionDenied(
            "Only store owners and managers can manage categories."
        )

    user_store = getattr(user, "store", None)

    if not user_store or not user_store.pk:
        raise PermissionDenied(
            "Your account is not assigned to a store."
        )

    request_store = getattr(request, "store", None)

    if request_store is not None:
        if request_store.pk != user_store.pk:
            raise PermissionDenied(
                "Your active store context does not match your account."
            )

    return user_store


def get_store_category_or_404(request, category_id):
    """
    Retrieve a category only if it belongs to the current store.
    """

    store = get_category_store(request)

    category = get_object_or_404(
        Category._base_manager,
        pk=category_id,
        store_id=store.pk,
    )

    return store, category


# ============================================================
# CATEGORY LIST
# ============================================================

@login_required
@roles_required("owner", "manager")
def category_list(request):
    store = get_category_store(request)

    categories = (
        Category._base_manager
        .filter(store_id=store.pk)
        .select_related("parent")
        .order_by("tree_id", "lft")
    )

    context = {
        "store": store,
        "categories": categories,
        "total_categories": categories.count(),
        "active_categories": categories.filter(is_active=True).count(),
        "inactive_categories": categories.filter(is_active=False).count(),
    }

    return render(
        request,
        "inventory/categories/category_list.html",
        context,
    )


# ============================================================
# CATEGORY CREATE
# ============================================================

@login_required
@roles_required("owner", "manager")
def category_create(request):
    store = get_category_store(request)

    if request.method == "POST":
        form = CategoryForm(
            request.POST,
            store=store,
        )

        if form.is_valid():
            try:
                with transaction.atomic():
                    category = form.save()

                messages.success(
                    request,
                    f'Category "{category.name}" was created successfully.',
                )

                return redirect("inventory:category_list")

            except (ValidationError, IntegrityError) as exc:
                if isinstance(exc, ValidationError):
                    for error in exc.messages:
                        form.add_error(None, error)
                else:
                    form.add_error(
                        None,
                        "This category could not be saved. "
                        "Check that its name and code are unique.",
                    )
    else:
        form = CategoryForm(store=store)

    return render(
        request,
        "inventory/categories/category_form.html",
        {
            "store": store,
            "form": form,
            "page_title": "Create Category",
            "submit_label": "Create Category",
        },
    )


# ============================================================
# CATEGORY UPDATE
# ============================================================

@login_required
@roles_required("owner", "manager")
def category_update(request, category_id):
    store, category = get_store_category_or_404(
        request,
        category_id,
    )

    if request.method == "POST":
        form = CategoryForm(
            request.POST,
            instance=category,
            store=store,
        )

        if form.is_valid():
            try:
                with transaction.atomic():
                    updated_category = form.save()

                messages.success(
                    request,
                    f'Category "{updated_category.name}" was updated successfully.',
                )

                return redirect("inventory:category_list")

            except (ValidationError, IntegrityError) as exc:
                if isinstance(exc, ValidationError):
                    for error in exc.messages:
                        form.add_error(None, error)
                else:
                    form.add_error(
                        None,
                        "The category could not be updated. "
                        "Check its name, code and parent category.",
                    )
    else:
        form = CategoryForm(
            instance=category,
            store=store,
        )

    return render(
        request,
        "inventory/categories/category_form.html",
        {
            "store": store,
            "category": category,
            "form": form,
            "page_title": "Edit Category",
            "submit_label": "Save Changes",
        },
    )


# ============================================================
# CATEGORY ACTIVATE / DEACTIVATE
# ============================================================

@login_required
@roles_required("owner", "manager")
@require_POST
def category_toggle_status(request, category_id):
    store, category = get_store_category_or_404(
        request,
        category_id,
    )

    category.is_active = not category.is_active

    try:
        category.full_clean()
        category.save(update_fields=("is_active", "updated_at"))
    except ValidationError as exc:
        for error in exc.messages:
            messages.error(request, error)
        return redirect("inventory:category_list")

    status = "activated" if category.is_active else "deactivated"

    messages.success(
        request,
        f'Category "{category.name}" was {status}.',
    )

    return redirect("inventory:category_list")


# ============================================================
# CATEGORY DELETE
# ============================================================

@login_required
@roles_required("owner", "manager")
def category_delete(request, category_id):
    store, category = get_store_category_or_404(
        request,
        category_id,
    )

    if request.method == "POST":
        has_children = category.get_children().exists()

        has_products = Product._base_manager.filter(
            store_id=store.pk,
            category_id=category.pk,
        ).exists()

        if has_children:
            messages.error(
                request,
                "This category has subcategories. "
                "Move or delete its subcategories first.",
            )
            return redirect("inventory:category_list")

        if has_products:
            messages.error(
                request,
                "This category contains products and cannot be deleted. "
                "Deactivate it instead.",
            )
            return redirect("inventory:category_list")

        try:
            with transaction.atomic():
                category.delete()

            messages.success(
                request,
                "Category deleted successfully.",
            )

            return redirect("inventory:category_list")

        except (ValidationError, IntegrityError):
            messages.error(
                request,
                "This category cannot be deleted because it is being used "
                "by another record. Deactivate it instead.",
            )
            return redirect("inventory:category_list")

    return render(
        request,
        "inventory/categories/category_confirm_delete.html",
        {
            "store": store,
            "category": category,
        },
    )



# ==========================================================
# SUPPLIER MANAGEMENT
# ==========================================================

def get_supplier_store(request):
    """
    Return the authenticated owner's or manager's store.

    Never trust a store ID submitted through a form or URL.
    """

    user = request.user

    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if user.role not in ("owner", "manager"):
        raise PermissionDenied(
            "You do not have permission to manage suppliers."
        )

    store = getattr(user, "store", None)

    if store is None:
        raise PermissionDenied(
            "Your account is not assigned to a store."
        )

    request_store = getattr(request, "store", None)

    if request_store is not None and request_store.pk != store.pk:
        raise PermissionDenied(
            "You cannot manage suppliers for another store."
        )

    return store


def get_store_supplier_or_404(request, supplier_id):
    """
    Retrieve a supplier belonging to the current user's store.
    """

    store = get_supplier_store(request)

    supplier = get_object_or_404(
        Supplier._base_manager.select_related("store"),
        pk=supplier_id,
        store_id=store.pk,
    )

    return store, supplier


@login_required
@roles_required("owner", "manager")
@require_http_methods(["GET", "POST"])
def supplier_list(request):
    """
    Display suppliers belonging to the current store.
    """

    store = get_supplier_store(request)

    suppliers = (
        Supplier._base_manager
        .filter(store_id=store.pk)
        .order_by("name")
    )

    context = {
        "store": store,
        "suppliers": suppliers,
        "total_suppliers": suppliers.count(),
        "active_suppliers": suppliers.filter(is_active=True).count(),
        "inactive_suppliers": suppliers.filter(is_active=False).count(),
        "page_title": "Suppliers",
    }

    return render(
        request,
        "inventory/suppliers/supplier_list.html",
        context,
    )


@login_required
@roles_required("owner", "manager")
@require_http_methods(["GET", "POST"])
def supplier_create(request):
    """
    Create a supplier for the current store.
    """

    store = get_supplier_store(request)

    if request.method == "POST":
        form = SupplierForm(
            request.POST,
            store=store,
        )

        if form.is_valid():
            try:
                with transaction.atomic():
                    supplier = form.save()

                messages.success(
                    request,
                    f"Supplier '{supplier.name}' was created successfully.",
                )

                return redirect("inventory:supplier_list")

            except ValidationError as exc:
                for error in exc.messages:
                    form.add_error(None, error)

            except IntegrityError:
                messages.error(
                    request,
                    "The supplier could not be created because of a database conflict.",
                )

            except Exception:
                messages.error(
                    request,
                    "An unexpected error occurred while creating the supplier.",
                )

    else:
        form = SupplierForm(store=store)

    context = {
        "store": store,
        "form": form,
        "page_title": "Add Supplier",
        "submit_label": "Save Supplier",
    }

    return render(
        request,
        "inventory/suppliers/supplier_form.html",
        context,
    )


@login_required
@roles_required("owner", "manager")
@require_http_methods(["GET", "POST"])
def supplier_update(request, supplier_id):
    """
    Update an existing supplier belonging to the current store.
    """

    store, supplier = get_store_supplier_or_404(
        request,
        supplier_id,
    )

    if request.method == "POST":
        form = SupplierForm(
            request.POST,
            instance=supplier,
            store=store,
        )

        if form.is_valid():
            try:
                with transaction.atomic():
                    supplier = form.save()

                messages.success(
                    request,
                    f"Supplier '{supplier.name}' was updated successfully.",
                )

                return redirect("inventory:supplier_list")

            except ValidationError as exc:
                for error in exc.messages:
                    form.add_error(None, error)

            except IntegrityError:
                form.add_error(
                    None,
                    "The supplier could not be updated because of a database conflict.",
                )

            except Exception:
                form.add_error(
                    None,
                    "An unexpected error occurred while updating the supplier.",
                )

    else:
        form = SupplierForm(
            instance=supplier,
            store=store,
        )

    context = {
        "store": store,
        "supplier": supplier,
        "form": form,
        "page_title": "Edit Supplier",
        "submit_label": "Update Supplier",
    }

    return render(
        request,
        "inventory/suppliers/supplier_form.html",
        context,
    )


@login_required
@roles_required("owner", "manager")
@require_POST
def supplier_toggle_status(request, supplier_id):
    """
    Activate or deactivate a supplier.

    Deactivation is preferable to deleting suppliers that may
    already be associated with inventory records.
    """

    store, supplier = get_store_supplier_or_404(
        request,
        supplier_id,
    )

    supplier.is_active = not supplier.is_active

    try:
        supplier.full_clean(
            exclude=["store"],
        )

        supplier.save(
            update_fields=["is_active", "updated_at"],
        )

        if supplier.is_active:
            messages.success(
                request,
                f"{supplier.name} has been activated.",
            )
        else:
            messages.success(
                request,
                f"{supplier.name} has been deactivated.",
            )

    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))

    return redirect("inventory:supplier_list")


@login_required
@roles_required("owner", "manager")
@require_http_methods(["GET", "POST"])
def supplier_delete(request, supplier_id):
    """
    Delete a supplier only when it is not referenced by products.
    """

    store, supplier = get_store_supplier_or_404(
        request,
        supplier_id,
    )

    if request.method == "POST":
        from inventory.models import Product

        has_products = Product._base_manager.filter(
            store_id=store.pk,
            supplier_id=supplier.pk,
        ).exists()

        if has_products:
            messages.error(
                request,
                "This supplier cannot be deleted because products are linked to it. "
                "Deactivate the supplier instead.",
            )

            return redirect("inventory:supplier_list")

        try:
            with transaction.atomic():
                supplier.delete()

            messages.success(
                request,
                "Supplier deleted successfully.",
            )

        except (IntegrityError, ValidationError):
            messages.error(
                request,
                "This supplier cannot be deleted because it is referenced by another record.",
            )

        return redirect("inventory:supplier_list")

    return render(
        request,
        "inventory/suppliers/supplier_confirm_delete.html",
        {
            "store": store,
            "supplier": supplier,
        },
    )
