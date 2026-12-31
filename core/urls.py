
from django.urls import path

from .views import dashboard, profile
from subscriptions.views import portal


app_name = "core"


urlpatterns = [
    path("", dashboard, name="dashboard"),

    path("profile/", profile, name="profile"),

    path(
        "subscriptions/",
        portal,
        name="subscription-portal",
    ),
]
