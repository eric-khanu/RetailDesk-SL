
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from subscriptions.models import Subscription


class Command(BaseCommand):
    help = (
        "Mark active and trial subscriptions as expired "
        "when their end date has passed."
    )

    def handle(self, *args, **options):
        today = timezone.localdate()

        eligible_statuses = [
            Subscription.Status.ACTIVE,
            Subscription.Status.TRIAL,
        ]

        with transaction.atomic():
            expired_subscriptions = (
                Subscription.objects
                .filter(
                    status__in=eligible_statuses,
                    end_date__lt=today,
                )
            )

            expired_count = expired_subscriptions.count()

            if expired_count:
                expired_subscriptions.update(
                    status=Subscription.Status.EXPIRED,
                    updated_at=timezone.now(),
                )

        if expired_count:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Successfully expired {expired_count} subscription(s)."
                )
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    "No subscriptions required expiration."
                )
            )
