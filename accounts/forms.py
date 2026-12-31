
from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import ValidationError

from accounts.models import User


class StaffCreationForm(UserCreationForm):

    class Meta:
        model = User
        fields = (
            "username",
            "first_name",
            "last_name",
            "email",
            "role",
        )

    def __init__(
        self,
        *args,
        store=None,
        allowed_roles=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)

        self.store = store
        self.allowed_roles = tuple(allowed_roles or ())

        # CRITICAL:
        # Assign the store before form validation.
        # Django calls Model.full_clean() during is_valid().
        self.instance.store = store

        # Restrict role choices according to the logged-in user.
        self.fields["role"].choices = [
            (role, User.Role(role).label)
            for role in self.allowed_roles
        ]

        # Styling
        for field in self.fields.values():
            field.widget.attrs.update({
                "class": (
                    "w-full rounded-xl border border-slate-300 "
                    "bg-white px-4 py-3 text-sm "
                    "focus:border-indigo-500 focus:ring-2 "
                    "focus:ring-indigo-100 outline-none"
                )
            })

        self.fields["username"].help_text = None
        self.fields["password1"].help_text = None
        self.fields["password2"].help_text = None

        self.fields["email"].required = True
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(
                "An account with this email address already exists."
            )

        return email

    def clean(self):
        cleaned_data = super().clean()

        if self.store is None:
            self.add_error(
                None,
                "Your account is not associated with a store."
            )
            return cleaned_data

        # Ensure the instance still has the authenticated store.
        self.instance.store = self.store

        role = cleaned_data.get("role")

        if role and role not in self.allowed_roles:
            self.add_error(
                "role",
                "You are not permitted to create this staff role."
            )

        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)

        # Always derive tenant ownership from the authenticated user.
        user.store = self.store
        user.role = self.cleaned_data["role"]

        # Never allow staff creation to grant administrative privileges.
        user.is_store_owner = False
        user.is_staff = False
        user.is_superuser = False
        user.is_active = True

        if commit:
            user.full_clean()
            user.save()

        return user
