from __future__ import annotations

from django.db import models

from reejudge.core.enums import BundleVerificationStatus
from reejudge.core.helpers.time_helper import utc_now
from reejudge.modules.bundles.builders.testcase_bundle_builder import TestcaseBundleQuerySet


class TestcaseBundle(models.Model):
    __test__ = False

    bank_problem = models.ForeignKey(
        "reejudge.BankProblem",
        on_delete=models.CASCADE,
        related_name="bundles",
    )
    sha256 = models.CharField(max_length=64)
    storage_path = models.CharField(max_length=512)
    archive_size_bytes = models.BigIntegerField()
    file_count = models.IntegerField()
    manifest_json = models.JSONField()
    checker_language = models.CharField(max_length=16, null=True, blank=True)
    verification_status = models.CharField(
        max_length=16,
        choices=[(s.value, s.value) for s in BundleVerificationStatus],
        default=BundleVerificationStatus.READY.value,
    )
    verification_log = models.TextField(null=True, blank=True)
    uploaded_by_user_id = models.IntegerField()
    created_at = models.DateTimeField(default=utc_now)

    objects = TestcaseBundleQuerySet.as_manager()

    class Meta:
        app_label = "reejudge"
        db_table = "oj_testcase_bundle"
        constraints = [
            models.UniqueConstraint(
                fields=["bank_problem", "sha256"],
                name="uq_oj_bundle_bank_sha256",
            ),
        ]
