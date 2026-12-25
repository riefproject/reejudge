from __future__ import annotations

from django.db import models

from reejudge.core.helpers.time_helper import utc_now


class BankProblemAsset(models.Model):
    bank_problem = models.ForeignKey(
        "reejudge.BankProblem",
        on_delete=models.CASCADE,
        related_name="assets",
    )
    filename = models.CharField(max_length=128)
    content_type = models.CharField(max_length=64)
    size_bytes = models.BigIntegerField()
    storage_path = models.CharField(max_length=512)
    uploaded_by_user_id = models.IntegerField(default=0)
    created_at = models.DateTimeField(default=utc_now)

    class Meta:
        app_label = "reejudge"
        db_table = "oj_bank_problem_asset"
        constraints = [
            models.UniqueConstraint(
                fields=["bank_problem", "filename"],
                name="uq_oj_bank_asset_problem_filename",
            ),
        ]
