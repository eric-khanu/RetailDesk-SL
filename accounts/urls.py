# accounts/urls.py

from django.urls import path

from .views import (
    SignInView,
    SignOutView,
    create_staff,
)


app_name = "accounts"

urlpatterns = [
    # Authentication
    path(
        "login/",
        SignInView.as_view(),
        name="login",
    ),

    path(
        "logout/",
        SignOutView.as_view(),
        name="logout",
    ),

    # Staff management
    path(
        "staff/new/",
        create_staff,
        name="create-staff",
    ),
]