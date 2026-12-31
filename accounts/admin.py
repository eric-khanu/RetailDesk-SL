
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    """Administration for store users and platform administrators."""

    list_display = (
        "username",
        "email",
        "first_name",
        "last_name",
        "role",
        "store",
        "is_store_owner",
        "is_active",
        "is_staff",
        "is_superuser",
    )

    list_filter = (
        "role",
        "store",
        "is_store_owner",
        "is_active",
        "is_staff",
        "is_superuser",
    )

    search_fields = (
        "username",
        "email",
        "first_name",
        "last_name",
        "store__name",
        "store__code",
    )

    ordering = ("username",)

    autocomplete_fields = ("store",)

    # These fields are system-managed or inherited account metadata.
    # is_store_owner is non-editable and must never be included in
    # a generated ModelForm.
    readonly_fields = (
        "is_store_owner",
        "last_login",
        "date_joined",
    )

    fieldsets = (
        (
            "Account Information",
            {
                "fields": (
                    "username",
                    "password",
                ),
            },
        ),
        (
            "Personal Information",
            {
                "fields": (
                    "first_name",
                    "last_name",
                    "email",
                ),
            },
        ),
        (
            "Store Access",
            {
                "fields": (
                    "role",
                    "store",
                    "is_store_owner",
                ),
            },
        ),
        (
            "Permissions",
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                ),
            },
        ),
        (
            "Important Dates",
            {
                "fields": (
                    "last_login",
                    "date_joined",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    add_fieldsets = (
        (
            "Create Account",
            {
                "classes": ("wide",),
                "fields": (
                    "username",
                    "email",
                    "role",
                    "store",
                    "password1",
                    "password2",
                    "is_active",
                    "is_staff",
                    "is_superuser",
                ),
            },
        ),
    )

    filter_horizontal = (
        "groups",
        "user_permissions",
    )

    def get_queryset(self, request):
        queryset = super().get_queryset(request)

        return queryset.select_related("store")

    def get_readonly_fields(self, request, obj=None):
        """
        Keep system-managed fields read-only.
        """
        return self.readonly_fields
