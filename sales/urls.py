from django.urls import path

from sales import views


app_name = "sales"

urlpatterns = [
    # Sales dashboard
    path(
        "",
        views.sales_dashboard,
        name="dashboard",
    ),

    # Point of sale
    path(
        "checkout/",
        views.checkout,
        name="checkout",
    ),

    # Sales history
    path(
        "history/",
        views.sale_history,
        name="sale_history",
    ),

    # Public receipt verification
    path(
        "verify/<str:token>/",
        views.verify_receipt,
        name="verify_receipt",
    ),

    # Individual sale
    path(
        "<int:sale_id>/",
        views.sale_detail,
        name="sale_detail",
    ),

    # Printable receipt
    path(
        "<int:sale_id>/receipt/",
        views.sale_receipt,
        name="sale_receipt",
    ),

    # Void transaction (POST only)
    path(
        "<int:sale_id>/void/",
        views.void_sale,
        name="void_sale",
    ),
]