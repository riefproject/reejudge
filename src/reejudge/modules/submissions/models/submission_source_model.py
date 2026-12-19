from __future__ import annotations

from django.db import models


class SubmissionSource(models.Model):
    submission = models.OneToOneField(
        "reejudge.Submission",
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="source",
    )
    source_code = models.TextField()
    source_size_bytes = models.IntegerField()
    source_sha256 = models.CharField(max_length=64)

    class Meta:
        app_label = "reejudge"
        db_table = "oj_submission_source"
