from __future__ import annotations

from django.core.management.base import BaseCommand

from reejudge.modules.submissions.repositories.submission_read_model_repository import (
    SubmissionReadModelRepository,
)


class Command(BaseCommand):
    help = "Backfill oj_submission_read_model and repair submission course_id mismatches."

    def handle(self, *args: object, **options: object) -> None:
        del args, options
        repo = SubmissionReadModelRepository()
        count = repo.backfill_all()
        self.stdout.write(
            self.style.SUCCESS(f"Backfilled {count} submission(s) into oj_submission_read_model.")
        )
