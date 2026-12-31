
from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path(
        "products/",
        views.product_list,
        name="product_list",
    ),
    path(
        "products/create/",
        views.product_create,
        name="product_create",
    ),

    path(
        "products/<int:product_id>/edit/",
        views.product_update,
        name="product_update",
    ),
    path(
        "products/<int:product_id>/delete/",
        views.product_delete,
        name="product_delete",
    ),

    # Categories
    path(
        "categories/",
        views.category_list,
        name="category_list",
    ),
    path(
        "categories/create/",
        views.category_create,
        name="category_create",
    ),
    path(
        "categories/<int:category_id>/edit/",
        views.category_update,
        name="category_update",
    ),
    path(
        "categories/<int:category_id>/toggle-status/",
        views.category_toggle_status,
        name="category_toggle_status",
    ),
    path(
        "categories/<int:category_id>/delete/",
        views.category_delete,
        name="category_delete",
    ),

    path(
        "categories/",
        views.category_tree,
        name="category_tree",
    ),

    # ==========================================================
# SUPPLIER URLS
# ==========================================================

path(
    "suppliers/",
    views.supplier_list,
    name="supplier_list",
),

path(
    "suppliers/create/",
    views.supplier_create,
    name="supplier_create",
),

path(
    "suppliers/<int:supplier_id>/edit/",
    views.supplier_update,
    name="supplier_update",
),

path(
    "suppliers/<int:supplier_id>/toggle-status/",
    views.supplier_toggle_status,
    name="supplier_toggle_status",
),

path(
    "suppliers/<int:supplier_id>/delete/",
    views.supplier_delete,
    name="supplier_delete",
),

]
