# accounts/views.py

from django.contrib import messages
from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, redirect
from django.urls import reverse_lazy
from django.views.decorators.http import require_http_methods

from .forms import StaffCreationForm
from .models import User
from .permissions import roles_required


class SignInView(LoginView):
    """
    Custom login view for the Inventory Management SaaS.
    """

    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        user = self.request.user

        if user.role == User.Role.SUPERADMIN:
            return reverse_lazy("admin:index")

        return reverse_lazy("core:dashboard")


class SignOutView(LogoutView):
    """
    Secure logout view.
    """

    next_page = reverse_lazy("accounts:login")



from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.forms import StaffCreationForm
from accounts.models import User


@login_required
@roles_required(
    User.Role.OWNER,
    User.Role.MANAGER,
)
@require_http_methods(["GET", "POST"])
def create_staff(request):
    user = request.user

    # Only owners and managers can create staff.
    if user.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise PermissionDenied(
            "You do not have permission to create staff accounts."
        )

    store = user.store

    if store is None:
        raise PermissionDenied(
            "Your account is not associated with a store."
        )

    # Owners can create managers and salespersons.
    # Managers can create salespersons only.
    if user.role == User.Role.OWNER:
        allowed_roles = (
            User.Role.MANAGER,
            User.Role.SALESPERSON,
        )
    else:
        allowed_roles = (
            User.Role.SALESPERSON,
        )

    if request.method == "POST":
        form = StaffCreationForm(
            request.POST,
            store=store,
            allowed_roles=allowed_roles,
        )

        if form.is_valid():
            staff = form.save()

            messages.success(
                request,
                f"{staff.get_full_name() or staff.username} "
                "was successfully created."
            )

            return redirect("core:dashboard")

    else:
        form = StaffCreationForm(
            store=store,
            allowed_roles=allowed_roles,
        )

    return render(
        request,
        "accounts/staff_form.html",
        {
            "form": form,
            "store": store,
            "allowed_roles": allowed_roles,
        },
    )
