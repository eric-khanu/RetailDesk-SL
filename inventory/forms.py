
from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Product, Category, Supplier


from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction

from inventory.models import Product, Category, Supplier


class ProductForm(forms.ModelForm):
    """
    Create and update products with strict store-level isolation.

    Opening stock is a form-only field and must be processed through
    inventory.services.create_product().

    Existing stock cannot be modified through this form.
    """

    initial_stock_base_units = forms.IntegerField(
        label="Opening stock",
        required=False,
        initial=0,
        min_value=0,
        help_text=(
            "Enter the quantity currently available when creating "
            "this product. Opening stock is recorded in stock history."
        ),
        widget=forms.NumberInput(attrs={
            "min": 0,
            "step": 1,
            "placeholder": "Enter opening quantity",
            "class": "form-input w-full",
        }),
    )

    class Meta:
        model = Product

        exclude = (
            "store",
            "sku",
            "stock_base_units",
            "created_at",
            "updated_at",
        )

        widgets = {
            "name": forms.TextInput(attrs={
                "placeholder": "Enter product name",
                "class": "form-input w-full",
            }),

            "barcode": forms.TextInput(attrs={
                "placeholder": "Enter barcode (optional)",
                "class": "form-input w-full",
            }),

            "description": forms.Textarea(attrs={
                "rows": 3,
                "placeholder": "Product description",
                "class": "form-textarea w-full",
            }),

            "base_unit": forms.TextInput(attrs={
                "placeholder": "e.g. piece, bottle, tablet",
                "class": "form-input w-full",
            }),

            "pack_size": forms.NumberInput(attrs={
                "min": 1,
                "step": 1,
                "class": "form-input w-full",
            }),

            "cost_price": forms.NumberInput(attrs={
                "min": 0,
                "step": "0.01",
                "class": "form-input w-full",
            }),

            "piece_price": forms.NumberInput(attrs={
                "min": 0,
                "step": "0.01",
                "class": "form-input w-full",
            }),

            "pack_price": forms.NumberInput(attrs={
                "min": 0,
                "step": "0.01",
                "class": "form-input w-full",
            }),

            "reorder_level": forms.NumberInput(attrs={
                "min": 0,
                "step": 1,
                "class": "form-input w-full",
            }),

            "expiry_date": forms.DateInput(attrs={
                "type": "date",
                "class": "form-input w-full",
            }),

            "category": forms.Select(attrs={
                "class": "form-select w-full",
            }),

            "supplier": forms.Select(attrs={
                "class": "form-select w-full",
            }),

            "image": forms.ClearableFileInput(attrs={
                "accept": "image/jpeg,image/png,image/webp",
                "class": "form-input w-full",
            }),

            "is_active": forms.CheckboxInput(attrs={
                "class": "form-checkbox",
            }),
        }

    # ---------------------------------------------------------
    # INITIALIZATION AND TENANT ISOLATION
    # ---------------------------------------------------------

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)

        if store is None or not getattr(store, "pk", None):
            raise ValueError(
                "ProductForm requires a saved store instance."
            )

        self.store = store
        self.is_update = bool(self.instance and self.instance.pk)

        # Assign the store before model validation.
        # This is important because Product.clean() validates
        # category and supplier ownership against the store.
        if not self.is_update:
            self.instance.store = self.store

        # -----------------------------------------------------
        # Existing product must belong to the current store.
        # -----------------------------------------------------

        if self.is_update:
            if self.instance.store_id != self.store.pk:
                raise ValidationError(
                    "You cannot edit a product belonging to another store."
                )

            exists = Product._base_manager.filter(
                pk=self.instance.pk,
                store_id=self.store.pk,
            ).exists()

            if not exists:
                raise ValidationError(
                    "The selected product does not belong to your store."
                )

        # -----------------------------------------------------
        # Store-scoped category choices.
        # -----------------------------------------------------

        self.fields["category"].queryset = (
            Category.objects
            .for_store(self.store)
            .filter(is_active=True)
            .order_by("name")
        )

        self.fields["category"].empty_label = "Select category"

        # -----------------------------------------------------
        # Store-scoped supplier choices.
        # -----------------------------------------------------

        self.fields["supplier"].queryset = (
            Supplier.objects
            .for_store(self.store)
            .filter(is_active=True)
            .order_by("name")
        )

        self.fields["supplier"].required = False
        self.fields["supplier"].empty_label = "Select supplier"

        # -----------------------------------------------------
        # Opening stock is only applicable during creation.
        # -----------------------------------------------------

        if self.is_update:
            self.fields["initial_stock_base_units"].disabled = True
            self.fields["initial_stock_base_units"].initial = 0
            self.fields["initial_stock_base_units"].help_text = (
                "Existing stock cannot be changed here. "
                "Use the stock adjustment or restocking feature."
            )

    # ---------------------------------------------------------
    # FIELD VALIDATION
    # ---------------------------------------------------------

    def clean_name(self):
        name = self.cleaned_data.get("name", "").strip()

        if not name:
            raise ValidationError("Product name is required.")

        return name

    def clean_barcode(self):
        barcode = self.cleaned_data.get("barcode", "").strip()

        if not barcode:
            return ""

        existing = Product._base_manager.filter(
            store_id=self.store.pk,
            barcode__iexact=barcode,
        )

        if self.instance.pk:
            existing = existing.exclude(pk=self.instance.pk)

        if existing.exists():
            raise ValidationError(
                "This barcode is already registered in your store."
            )

        return barcode

    def clean_initial_stock_base_units(self):
        quantity = self.cleaned_data.get(
            "initial_stock_base_units"
        )

        if quantity is None:
            return 0

        if isinstance(quantity, bool) or quantity < 0:
            raise ValidationError(
                "Opening stock cannot be negative."
            )

        return quantity

    # ---------------------------------------------------------
    # FORM-WIDE VALIDATION
    # ---------------------------------------------------------

    def clean(self):
        cleaned_data = super().clean()

        category = cleaned_data.get("category")
        supplier = cleaned_data.get("supplier")

        pack_size = cleaned_data.get("pack_size")
        cost_price = cleaned_data.get("cost_price")
        piece_price = cleaned_data.get("piece_price")
        pack_price = cleaned_data.get("pack_price")

        # Category must belong to this store.
        if category and category.store_id != self.store.pk:
            self.add_error(
                "category",
                "Select a category belonging to your store."
            )

        # Supplier must belong to this store.
        if supplier and supplier.store_id != self.store.pk:
            self.add_error(
                "supplier",
                "Select a supplier belonging to your store."
            )

        # Pack size.
        if pack_size is not None and pack_size < 1:
            self.add_error(
                "pack_size",
                "Pack size must be at least one."
            )

        # Price validation.
        for field_name, value in (
            ("cost_price", cost_price),
            ("piece_price", piece_price),
            ("pack_price", pack_price),
        ):
            if value is not None and value < 0:
                self.add_error(
                    field_name,
                    "Price cannot be negative."
                )

        # Existing products cannot receive opening stock.
        if self.is_update:
            cleaned_data["initial_stock_base_units"] = 0

        return cleaned_data

    # ---------------------------------------------------------
    # SAVE
    # ---------------------------------------------------------

    @transaction.atomic
    def save(self, commit=True):
        """
        Save product information without allowing direct stock changes.

        For new products with opening stock, use create_product()
        in inventory.services from the product creation view.
        """

        if self.store is None:
            raise ValidationError("A valid store is required.")

        if not self.is_valid():
            raise ValueError(
                "Cannot save an invalid ProductForm."
            )

        product = super().save(commit=False)

        # Always enforce tenant ownership server-side.
        product.store = self.store

        if self.is_update:
            # Lock and retrieve the authoritative stock value.
            existing_product = (
                Product._base_manager
                .select_for_update()
                .filter(
                    pk=self.instance.pk,
                    store_id=self.store.pk,
                )
                .first()
            )

            if existing_product is None:
                raise ValidationError(
                    "The product no longer exists in your store."
                )

            # Never allow the ordinary product form to change stock.
            product.stock_base_units = (
                existing_product.stock_base_units
            )

        else:
            # New products always start at zero.
            # Opening stock is added separately by the service.
            product.stock_base_units = 0

            opening_stock = self.cleaned_data.get(
                "initial_stock_base_units",
                0,
            )

            if opening_stock:
                raise ValidationError(
                    "Opening stock must be processed through "
                    "the inventory product creation service."
                )

        if commit:
            product.full_clean()
            product.save()
            self.save_m2m()

        return product



from django import forms
from django.core.exceptions import ValidationError
from django.utils.text import slugify

from .models import Category



from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction

from inventory.models import Category


class CategoryForm(forms.ModelForm):

    class Meta:
        model = Category
        fields = (
            "name",
            "parent",
            "description",
            "is_active",
        )

        widgets = {
            "name": forms.TextInput(attrs={
                "class": (
                    "w-full rounded-lg border border-gray-300 px-4 py-2.5 "
                    "text-sm focus:border-indigo-500 focus:ring-indigo-500"
                ),
                "placeholder": "e.g. Medicine, Food Items, Electronics",
            }),
            "parent": forms.Select(attrs={
                "class": (
                    "w-full rounded-lg border border-gray-300 px-4 py-2.5 "
                    "text-sm focus:border-indigo-500 focus:ring-indigo-500"
                ),
            }),
            "description": forms.Textarea(attrs={
                "class": (
                    "w-full rounded-lg border border-gray-300 px-4 py-2.5 "
                    "text-sm focus:border-indigo-500 focus:ring-indigo-500"
                ),
                "rows": 4,
                "placeholder": "Describe this category...",
            }),
            "is_active": forms.CheckboxInput(attrs={
                "class": (
                    "h-4 w-4 rounded border-gray-300 text-indigo-600 "
                    "focus:ring-indigo-500"
                ),
            }),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)

        if store is None or not store.pk:
            raise ValueError("A valid store is required.")

        self.store = store

        # IMPORTANT:
        # Assign the store before ModelForm performs model validation.
        self.instance.store = store

        # Explicitly scope parent categories to this store.
        parent_queryset = (
            Category._base_manager
            .filter(store_id=store.pk)
            .order_by("tree_id", "lft")
        )

        # When editing, prevent selecting itself or one of its descendants.
        if self.instance.pk:
            parent_queryset = parent_queryset.exclude(
                pk__in=self.instance.get_descendants(
                    include_self=True
                ).values_list("pk", flat=True)
            )

            # Ensure the category being edited belongs to this store.
            if self.instance.store_id != store.pk:
                raise ValidationError(
                    "You cannot edit a category belonging to another store."
                )

        self.fields["parent"].queryset = parent_queryset
        self.fields["parent"].empty_label = "No parent (main category)"

    def clean_name(self):
        name = self.cleaned_data.get("name", "").strip()

        if not name:
            raise ValidationError("Category name is required.")

        return name

    def clean(self):
        cleaned_data = super().clean()

        parent = cleaned_data.get("parent")

        if parent and parent.store_id != self.store.pk:
            self.add_error(
                "parent",
                "Select a parent category belonging to your store."
            )

        return cleaned_data

    def save(self, commit=True):
        category = super().save(commit=False)

        category.store = self.store

        if commit:
            with transaction.atomic():
                category.full_clean()
                category.save()
                self.save_m2m()

        return category



from django import forms
from django.core.exceptions import ValidationError

from inventory.models import Supplier


class SupplierForm(forms.ModelForm):

    class Meta:
        model = Supplier
        fields = (
            "name",
            "contact_person",
            "phone",
            "email",
            "address",
            "notes",
            "is_active",
        )

        widgets = {
            "name": forms.TextInput(attrs={
                "placeholder": "Enter supplier or company name",
            }),
            "contact_person": forms.TextInput(attrs={
                "placeholder": "Enter contact person's name",
            }),
            "phone": forms.TextInput(attrs={
                "placeholder": "e.g. +232 76 123456",
            }),
            "email": forms.EmailInput(attrs={
                "placeholder": "supplier@example.com",
            }),
            "address": forms.Textarea(attrs={
                "rows": 3,
                "placeholder": "Supplier's business address",
            }),
            "notes": forms.Textarea(attrs={
                "rows": 4,
                "placeholder": "Additional supplier information",
            }),
            "is_active": forms.CheckboxInput(),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)

        if store is None or not store.pk:
            raise ValueError("A valid store is required.")

        self.store = store

        if self.instance.pk and self.instance.store_id != store.pk:
            raise ValidationError(
                "You cannot edit a supplier belonging to another store."
            )

    def clean_name(self):
        name = self.cleaned_data.get("name", "").strip()

        if not name:
            raise ValidationError("Supplier name is required.")

        return name

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").strip()
        return phone

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip()
        return email.lower()

    def save(self, commit=True):
        supplier = super().save(commit=False)
        supplier.store = self.store

        if commit:
            supplier.full_clean()
            supplier.save()
            self.save_m2m()

        return supplier
