
from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """
    Configuration for the Accounts application.

    Handles authentication, user management,
    staff accounts and role-based permissions.
    """

    default_auto_field = "django.db.models.BigAutoField"

    name = "accounts"

    label = "accounts"

    verbose_name = "User Accounts"

    def ready(self):
        """
        Load application signals when the application starts.

        Uncomment when signals.py has been created.
        """
        # from . import signals
        pass
