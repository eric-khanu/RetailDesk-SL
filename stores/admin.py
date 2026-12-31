
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.utils.html import format_html

from .models import Store, StoreSequence


# ---------------------------------------------------------------------
# STORE SEQUENCE INLINE
# ---------------------------------------------------------------------

class StoreSequenceInline(admin.StackedInline):
    model = StoreSequence

    extra = 0
    max_num = 1
    can_delete = False
    show_change_link = False

    verbose_name = "Store Numbering Sequence"
    verbose_name_plural = "Store Numbering Sequences"

    fields = (
        "product_number",
        "receipt_number",
        "updated_at",
    )

    readonly_fields = (
        "product_number",
        "receipt_number",
        "updated_at",
    )

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------
# STORE ADMIN
# ---------------------------------------------------------------------

@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "code",
        "owner_display",
        "owner_status",
        "phone",
        "currency_display",
        "store_status",
        "created_at",
    )

    list_display_links = (
        "name",
        "code",
    )

    list_filter = (
        "is_active",
        "currency",
        "created_at",
    )

    search_fields = (
        "name",
        "code",
        "slug",
        "owner__username",
        "owner__email",
        "owner__first_name",
        "owner__last_name",
        "phone",
        "email",
    )

    ordering = ("name",)
    list_per_page = 25
    date_hierarchy = "created_at"

    autocomplete_fields = ("owner",)
    inlines = (StoreSequenceInline,)

    readonly_fields = (
        "code",
        "slug",
        "created_at",
        "updated_at",
        "logo_preview",
        "display_currency",
    )

    # -----------------------------------------------------------------
    # DYNAMIC FIELDSETS
    # -----------------------------------------------------------------

    def get_fieldsets(self, request, obj=None):
        store_fields = [
            "name",
            "code",
            "slug",
            "is_active",
        ]

        # Owner can only be assigned after store creation.
        if obj is not None:
            store_fields.insert(3, "owner")

        return (
            (
                "Store Information",
                {
                    "fields": tuple(store_fields),
                },
            ),
            (
                "Contact Information",
                {
                    "fields": (
                        "address",
                        "phone",
                        "email",
                    ),
                },
            ),
            (
                "Branding and Receipts",
                {
                    "fields": (
                        "logo",
                        "logo_preview",
                        "receipt_footer",
                    ),
                },
            ),
            (
                "Currency Settings",
                {
                    "fields": (
                        "currency",
                        "currency_symbol",
                        "display_currency",
                    ),
                },
            ),
            (
                "System Information",
                {
                    "fields": (
                        "created_at",
                        "updated_at",
                    ),
                    "classes": ("collapse",),
                },
            ),
        )

    # -----------------------------------------------------------------
    # ADMIN ACTIONS
    # -----------------------------------------------------------------

    actions = (
        "activate_stores",
        "deactivate_stores",
    )

    # -----------------------------------------------------------------
    # QUERYSET OPTIMIZATION
    # -----------------------------------------------------------------

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("owner")
            .prefetch_related("sequence")
        )

    # -----------------------------------------------------------------
    # DISPLAY HELPERS
    # -----------------------------------------------------------------

    @admin.display(
        description="Owner",
        ordering="owner__username",
    )
    def owner_display(self, obj):
        if not obj.owner_id:
            return "—"

        full_name = obj.owner.get_full_name().strip()

        return full_name or obj.owner.username

    @admin.display(description="Owner Status")
    def owner_status(self, obj):
        if obj.owner_id:
            return format_html(
                '<span style="color:green;font-weight:600;">{}</span>',
                "Assigned",
            )

        return format_html(
            '<span style="color:#b45309;font-weight:600;">{}</span>',
            "Awaiting Owner",
        )

    @admin.display(
        description="Currency",
        ordering="currency",
    )
    def currency_display(self, obj):
        return obj.display_currency

    @admin.display(
        description="Store Status",
        boolean=True,
        ordering="is_active",
    )
    def store_status(self, obj):
        return obj.is_active

    @admin.display(description="Logo Preview")
    def logo_preview(self, obj):
        if not obj or not obj.logo:
            return "No logo uploaded"

        try:
            return format_html(
                '<img src="{}" style="'
                'max-height:90px;'
                'max-width:180px;'
                'object-fit:contain;'
                'border-radius:8px;" />',
                obj.logo.url,
            )
        except (ValueError, OSError):
            return "Logo unavailable"

    # -----------------------------------------------------------------
    # VALIDATION AND SAVING
    # -----------------------------------------------------------------

    def save_model(self, request, obj, form, change):
        """
        Automatically activate a store when a valid owner is assigned.

        Rules:
        - New stores are initially inactive.
        - Assigning an active owner activates the store.
        - Removing the owner deactivates the store.
        - An inactive owner cannot be assigned.
        """

        previous_owner_id = None

        if change and obj.pk:
            previous_owner_id = (
                Store.objects
                .filter(pk=obj.pk)
                .values_list("owner_id", flat=True)
                .first()
            )

        if obj.owner_id:
            owner = obj.owner

            if owner.role != "owner":
                raise ValidationError({
                    "owner": "The assigned user must have the Store Owner role."
                })

            if not owner.is_active:
                raise ValidationError({
                    "owner": "The assigned owner account must be active."
                })

            if owner.store_id != obj.pk:
                raise ValidationError({
                    "owner": (
                        "The owner account must already be assigned "
                        "to this store."
                    )
                })

            # Automatically activate the store.
            obj.is_active = True

        else:
            # A store without an owner must remain inactive.
            obj.is_active = False

        obj.full_clean()

        super().save_model(request, obj, form, change)

        # Give administrators feedback when ownership changes.
        if obj.owner_id and obj.owner_id != previous_owner_id:
            self.message_user(
                request,
                f"{obj.name} has been activated because an owner was assigned.",
                messages.SUCCESS,
            )

        elif not obj.owner_id and previous_owner_id:
            self.message_user(
                request,
                f"{obj.name} has been deactivated because its owner was removed.",
                messages.WARNING,
            )

    # -----------------------------------------------------------------
    # STORE ACTIONS
    # -----------------------------------------------------------------

    @admin.action(description="Activate selected stores")
    def activate_stores(self, request, queryset):
        # Only activate stores with valid, active owners.
        eligible = queryset.filter(
            owner__isnull=False,
            owner__is_active=True,
            owner__role="owner",
            is_active=False,
        )

        updated = eligible.update(is_active=True)

        self.message_user(
            request,
            f"{updated} eligible store(s) activated successfully.",
            messages.SUCCESS,
        )

    @admin.action(description="Deactivate selected stores")
    def deactivate_stores(self, request, queryset):
        updated = queryset.filter(
            is_active=True,
        ).update(
            is_active=False,
        )

        self.message_user(
            request,
            f"{updated} store(s) deactivated successfully.",
            messages.WARNING,
        )

    # -----------------------------------------------------------------
    # PERMISSIONS
    # -----------------------------------------------------------------

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------
# STORE SEQUENCE ADMIN
# ---------------------------------------------------------------------

@admin.register(StoreSequence)
class StoreSequenceAdmin(admin.ModelAdmin):

    list_display = (
        "store",
        "product_number",
        "receipt_number",
        "updated_at",
    )

    list_select_related = ("store",)

    search_fields = (
        "store__name",
        "store__code",
        "store__slug",
    )

    ordering = ("store__name",)
    list_per_page = 25

    readonly_fields = (
        "store",
        "product_number",
        "receipt_number",
        "updated_at",
    )

    fieldsets = (
        (
            "Store",
            {
                "fields": ("store",),
            },
        ),
        (
            "Numbering",
            {
                "fields": (
                    "product_number",
                    "receipt_number",
                ),
            },
        ),
        (
            "System Information",
            {
                "fields": ("updated_at",),
            },
        ),
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False
