
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class CustomUserManager(UserManager):
    """
    Custom manager for platform and store user accounts.

    Superadmins:
        - Belong to the platform.
        - Must not belong to a store.
        - Must have Django staff and superuser privileges.

    Store users:
        - Must belong to a store.
        - Must have a valid store-level role.
    """

    def create_superuser(
        self,
        username,
        email=None,
        password=None,
        **extra_fields,
    ):
        extra_fields.update({
            "is_staff": True,
            "is_superuser": True,
            "is_active": True,
            "role": "superadmin",
            "store": None,
            "is_store_owner": False,
        })

        return super().create_superuser(
            username=username,
            email=email,
            password=password,
            **extra_fields,
        )


class User(AbstractUser):

    class Role(models.TextChoices):
        SUPERADMIN = "superadmin", "Super Admin"
        OWNER = "owner", "Store Owner"
        MANAGER = "manager", "Manager"
        SALESPERSON = "salesperson", "Salesperson"

    # Always use the custom manager.
    objects = CustomUserManager()

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.SALESPERSON,
        db_index=True,
    )

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="users",
    )

    is_store_owner = models.BooleanField(
        default=False,
        editable=False,
    )

    class Meta:
        ordering = ["username"]

        indexes = [
            models.Index(
                fields=["store", "role"],
                name="accounts_store_role_idx",
            ),
            models.Index(
                fields=["store", "is_active"],
                name="accounts_store_active_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        role="superadmin",
                        store__isnull=True,
                    )
                    | Q(
                        role__in=[
                            "owner",
                            "manager",
                            "salesperson",
                        ],
                        store__isnull=False,
                    )
                ),
                name="accounts_valid_role_store",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        valid_roles = dict(self.Role.choices)

        if self.role not in valid_roles:
            errors["role"] = "Select a valid user role."

        elif self.role == self.Role.SUPERADMIN:
            if self.store_id is not None:
                errors["store"] = (
                    "Super Admin accounts cannot belong to a store."
                )

        elif self.store_id is None:
            errors["store"] = (
                "Store users must be assigned to a store."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        """
        Keep the owner flag synchronized with the account role.

        The database constraint separately protects the role/store
        relationship.
        """
        self.is_store_owner = self.role == self.Role.OWNER

        update_fields = kwargs.get("update_fields")

        if update_fields is not None:
            kwargs["update_fields"] = set(update_fields) | {
                "is_store_owner"
            }

        super().save(*args, **kwargs)

    @property
    def is_superadmin(self):
        return self.role == self.Role.SUPERADMIN

    @property
    def is_owner(self):
        return self.role == self.Role.OWNER

    @property
    def is_manager(self):
        return self.role == self.Role.MANAGER

    @property
    def is_salesperson(self):
        return self.role == self.Role.SALESPERSON

    def __str__(self):
        display_name = self.get_full_name() or self.username
        return f"{display_name} ({self.get_role_display()})"
