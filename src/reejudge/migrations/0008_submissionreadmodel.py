from __future__ import annotations

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

import reejudge.core.helpers.time_helper


def backfill_submission_read_model(
    apps: StateApps,
    schema_editor: BaseDatabaseSchemaEditor,
) -> None:
    del schema_editor
    submission_model = apps.get_model("reejudge", "Submission")
    read_model = apps.get_model("reejudge", "SubmissionReadModel")
    user_app_label, user_model_name = settings.AUTH_USER_MODEL.split(".")
    user_model = apps.get_model(user_app_label, user_model_name)

    submissions = list(
        submission_model.objects.select_related("problem", "latest_grading_run").order_by("id")
    )
    if not submissions:
        return

    user_ids = {sub.user_id for sub in submissions}
    usernames = {
        int(uid): str(uname or "")
        for uid, uname in user_model.objects.filter(id__in=user_ids).values_list("id", "username")
    }
    for sub in submissions:
        problem = sub.problem
        effective_course_id = problem.course_id or sub.course_id
        if problem.course_id and sub.course_id != problem.course_id:
            sub.course_id = problem.course_id
            sub.save(update_fields=["course_id"])
        run = sub.latest_grading_run
        read_model.objects.update_or_create(
            submission_id=sub.id,
            defaults={
                "problem_id": sub.problem_id,
                "course_id": effective_course_id,
                "user_id": sub.user_id,
                "username": usernames.get(sub.user_id, ""),
                "problem_title": problem.title or problem.slug,
                "problem_slug": problem.slug,
                "chapter": problem.chapter,
                "language": sub.language,
                "status": run.status if run is not None else "PENDING_ENQUEUE",
                "verdict": run.verdict if run is not None else None,
                "raw_score": run.raw_score if run is not None else None,
                "max_time_ms": run.max_time_ms if run is not None else None,
                "max_memory_kb": run.max_memory_kb if run is not None else None,
                "is_late": sub.is_late,
                "is_staff_submission": sub.is_staff_submission,
                "submitted_at": sub.submitted_at,
                "graded_at": run.graded_at if run is not None else None,
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("reejudge", "0007_problemconfig_directory_metadata"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SubmissionReadModel",
            fields=[
                (
                    "submission",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="read_model",
                        serialize=False,
                        to="reejudge.submission",
                    ),
                ),
                ("problem_id", models.IntegerField(db_index=True)),
                ("course_id", models.CharField(db_index=True, max_length=255)),
                ("user_id", models.IntegerField(db_index=True)),
                (
                    "username",
                    models.CharField(blank=True, db_index=True, default="", max_length=150),
                ),
                (
                    "problem_title",
                    models.CharField(blank=True, db_index=True, default="", max_length=255),
                ),
                (
                    "problem_slug",
                    models.CharField(blank=True, db_index=True, default="", max_length=128),
                ),
                (
                    "chapter",
                    models.CharField(blank=True, db_index=True, default="", max_length=255),
                ),
                (
                    "language",
                    models.CharField(
                        choices=[
                            ("C", "C"),
                            ("CPP20", "CPP20"),
                            ("PY312", "PY312"),
                            ("JAVA21", "JAVA21"),
                            ("NODE22", "NODE22"),
                            ("GO124", "GO124"),
                            ("RUST", "RUST"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "status",
                    models.CharField(db_index=True, default="PENDING_ENQUEUE", max_length=24),
                ),
                ("verdict", models.CharField(blank=True, db_index=True, max_length=16, null=True)),
                ("raw_score", models.FloatField(blank=True, null=True)),
                ("max_time_ms", models.IntegerField(blank=True, null=True)),
                ("max_memory_kb", models.IntegerField(blank=True, null=True)),
                ("is_late", models.BooleanField(default=False)),
                ("is_staff_submission", models.BooleanField(default=False)),
                (
                    "submitted_at",
                    models.DateTimeField(
                        db_index=True,
                        default=reejudge.core.helpers.time_helper.utc_now,
                    ),
                ),
                ("graded_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "db_table": "oj_submission_read_model",
                "indexes": [
                    models.Index(
                        fields=["course_id", "submitted_at", "submission"],
                        name="idx_oj_srm_course_time",
                    ),
                    models.Index(
                        fields=["course_id", "problem_id", "submitted_at"],
                        name="idx_oj_srm_course_prob_time",
                    ),
                    models.Index(
                        fields=["course_id", "status", "verdict"],
                        name="idx_oj_srm_course_stat_verd",
                    ),
                ],
            },
        ),
        migrations.RunPython(backfill_submission_read_model, migrations.RunPython.noop),
    ]
