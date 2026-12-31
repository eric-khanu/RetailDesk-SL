
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.contrib.auth.decorators import login_required


def roles_required(*roles):
    """
    Restrict access to users with one of the specified roles.

    Usage:
        @roles_required(User.Role.OWNER)
        @roles_required(User.Role.OWNER, User.Role.MANAGER)
    """

    if not roles:
        raise ValueError(
            "At least one role must be specified."
        )

    allowed_roles = frozenset(roles)

    def decorator(view_func):

        @wraps(view_func)
        def wrapped(request, *args, **kwargs):

            user = request.user

            # Require authentication.
            if not user.is_authenticated:
                raise PermissionDenied(
                    "Authentication is required."
                )

            # Require an active account.
            if not user.is_active:
                raise PermissionDenied(
                    "Your account is inactive."
                )

            # Check assigned role.
            if getattr(user, "role", None) not in allowed_roles:
                raise PermissionDenied(
                    "You do not have permission to access this page."
                )

            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


def store_owner_required(view_func):
    """
    Restrict access to authenticated store owners
    who are assigned to a store.
    """

    @wraps(view_func)
    def wrapped(request, *args, **kwargs):

        user = request.user

        if not user.is_authenticated:
            raise PermissionDenied(
                "Authentication is required."
            )

        if not user.is_active:
            raise PermissionDenied(
                "Your account is inactive."
            )

        if user.role != "owner" or not user.store_id:
            raise PermissionDenied(
                "Only authorized store owners can access this page."
            )

        return view_func(request, *args, **kwargs)

    return wrapped


def store_staff_required(view_func):
    """
    Allow owners, managers and salespersons
    with valid store assignments.
    """

    @wraps(view_func)
    def wrapped(request, *args, **kwargs):

        user = request.user

        if not user.is_authenticated:
            raise PermissionDenied(
                "Authentication is required."
            )

        if not user.is_active:
            raise PermissionDenied(
                "Your account is inactive."
            )

        allowed_roles = {
            "owner",
            "manager",
            "salesperson",
        }

        if user.role not in allowed_roles or not user.store_id:
            raise PermissionDenied(
                "You do not have access to this store."
            )

        return view_func(request, *args, **kwargs)

    return wrapped
