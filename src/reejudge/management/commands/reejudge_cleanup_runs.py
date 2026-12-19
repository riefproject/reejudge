from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from reejudge.core.constants import DEFAULT_CUSTOM_RUN_RETENTION_DAYS
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.submissions.repositories import CustomRunRepository


class Command(BaseCommand):
    help = "Delete ephemeral oj_custom_run rows older than the configured retention period."

    def add_arguments(self, parser: CommandParser) -> None:
        default_days = int(
            getattr(
                settings,
                "REEJUDGE_CUSTOM_RUN_RETENTION_DAYS",
                DEFAULT_CUSTOM_RUN_RETENTION_DAYS,
            )
        )
        parser.add_argument(
            "--days",
            type=int,
            default=default_days,
            help="Delete custom runs older than this many days (default: 14).",
        )

    def handle(self, *args: object, **options: object) -> None:
        days = int(str(options["days"]))
        if days < 1:
            raise CommandError("--days must be at least 1.")
        cutoff = utc_now() - timedelta(days=days)
        deleted = CustomRunRepository().delete_older_than(cutoff)
        self.stdout.write(f"Deleted {deleted} custom run(s) older than {days} day(s).")
