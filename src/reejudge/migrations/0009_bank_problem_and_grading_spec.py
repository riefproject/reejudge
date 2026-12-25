from __future__ import annotations

import django.db.models.deletion
from django.db import migrations, models

import reejudge.core.helpers.time_helper
import reejudge.modules.problems.models.grading_spec_model


def _try_fetch_openedx_html_statement(statement_usage_key: str) -> str:
    if not statement_usage_key:
        return ""
    try:
        from opaque_keys.edx.keys import UsageKey
        from xmodule.modulestore import ModuleStoreEnum
        from xmodule.modulestore.django import modulestore

        store = modulestore()
        parsed_key = UsageKey.from_string(statement_usage_key)
        course_key = getattr(parsed_key, "course_key", None)
        with store.branch_setting(ModuleStoreEnum.Branch.draft_preferred, course_key):
            item = store.get_item(parsed_key)
            if item is None:
                return ""
            return str(getattr(item, "data", "") or "")
    except Exception:
        return ""


def _backfill_bank_problems_and_specs(apps, schema_editor) -> None:
    del schema_editor
    from reejudge.modules.problems.helpers.statement_render_helper import sanitize_statement_html

    ProblemConfig = apps.get_model("reejudge", "ProblemConfig")
    GradingSpec = apps.get_model("reejudge", "GradingSpec")
    BankProblem = apps.get_model("reejudge", "BankProblem")
    TestcaseBundle = apps.get_model("reejudge", "TestcaseBundle")

    for problem in ProblemConfig.objects.all().order_by("id"):
        spec = GradingSpec.objects.create(
            label="Default",
            active_bundle_id=problem.active_bundle_id,
            grading_type=problem.grading_type,
            scoring_style=problem.scoring_style,
            checker_type=problem.checker_type,
            float_epsilon=problem.float_epsilon,
            time_limit_ms=problem.time_limit_ms,
            memory_limit_kb=problem.memory_limit_kb,
            allowed_languages=list(problem.allowed_languages or []),
            starter_code=dict(problem.starter_code or {}),
            created_at=problem.created_at,
        )

        statement_format = "MARKDOWN"
        statement_source = ""
        statement_html = ""
        if problem.statement_usage_key:
            raw_html = _try_fetch_openedx_html_statement(problem.statement_usage_key)
            if raw_html.strip():
                statement_format = "HTML"
                statement_html = sanitize_statement_html(raw_html)
                statement_source = statement_html

        bank = BankProblem.objects.create(
            slug=problem.slug or "problem",
            title=problem.title or problem.slug or "Problem",
            statement_format=statement_format,
            statement_source=statement_source,
            statement_html=statement_html,
            default_grading_spec=spec,
            owner_user_id=0,
            visibility="SHARED_STAFF",
            created_at=problem.created_at,
        )

        ProblemConfig.objects.filter(id=problem.id).update(bank_problem=bank)
        TestcaseBundle.objects.filter(problem_id=problem.id).update(grading_spec=spec)


class Migration(migrations.Migration):
    dependencies = [
        ("reejudge", "0008_submissionreadmodel"),
    ]

    operations = [
        migrations.CreateModel(
            name="GradingSpec",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("label", models.CharField(blank=True, default="", max_length=128)),
                (
                    "grading_type",
                    models.CharField(
                        choices=[
                            ("BATCH", "BATCH"),
                            ("OUTPUT_ONLY", "OUTPUT_ONLY"),
                            ("FUNCTIONAL", "FUNCTIONAL"),
                            ("INTERACTIVE", "INTERACTIVE"),
                        ],
                        default="BATCH",
                        max_length=16,
                    ),
                ),
                (
                    "scoring_style",
                    models.CharField(
                        choices=[("ICPC", "ICPC"), ("IOI", "IOI")],
                        default="IOI",
                        max_length=16,
                    ),
                ),
                (
                    "checker_type",
                    models.CharField(
                        choices=[
                            ("DIFF", "DIFF"),
                            ("FLOAT_EPSILON", "FLOAT_EPSILON"),
                            ("CUSTOM_SCORER", "CUSTOM_SCORER"),
                        ],
                        default="DIFF",
                        max_length=24,
                    ),
                ),
                ("float_epsilon", models.FloatField(blank=True, null=True)),
                ("time_limit_ms", models.IntegerField(default=2000)),
                ("memory_limit_kb", models.IntegerField(default=262144)),
                (
                    "allowed_languages",
                    models.JSONField(
                        default=reejudge.modules.problems.models.grading_spec_model.default_allowed_languages
                    ),
                ),
                ("starter_code", models.JSONField(blank=True, default=dict)),
                (
                    "created_at",
                    models.DateTimeField(default=reejudge.core.helpers.time_helper.utc_now),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "active_bundle",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="reejudge.testcasebundle",
                    ),
                ),
            ],
            options={
                "db_table": "oj_grading_spec",
            },
        ),
        migrations.CreateModel(
            name="BankProblem",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("slug", models.CharField(db_index=True, max_length=128)),
                ("title", models.CharField(db_index=True, max_length=255)),
                (
                    "statement_format",
                    models.CharField(
                        choices=[("MARKDOWN", "MARKDOWN"), ("HTML", "HTML")],
                        default="MARKDOWN",
                        max_length=16,
                    ),
                ),
                ("statement_source", models.TextField(blank=True, default="")),
                ("statement_html", models.TextField(blank=True, default="")),
                ("owner_user_id", models.IntegerField(db_index=True, default=0)),
                (
                    "visibility",
                    models.CharField(
                        choices=[("SHARED_STAFF", "SHARED_STAFF"), ("PRIVATE", "PRIVATE")],
                        db_index=True,
                        default="SHARED_STAFF",
                        max_length=24,
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(default=reejudge.core.helpers.time_helper.utc_now),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "default_grading_spec",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="default_for_bank_problem",
                        to="reejudge.gradingspec",
                    ),
                ),
                (
                    "forked_from",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="forks",
                        to="reejudge.bankproblem",
                    ),
                ),
            ],
            options={
                "db_table": "oj_bank_problem",
            },
        ),
        migrations.CreateModel(
            name="BankProblemAsset",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("filename", models.CharField(max_length=128)),
                ("content_type", models.CharField(max_length=64)),
                ("size_bytes", models.BigIntegerField()),
                ("storage_path", models.CharField(max_length=512)),
                ("uploaded_by_user_id", models.IntegerField(default=0)),
                (
                    "created_at",
                    models.DateTimeField(default=reejudge.core.helpers.time_helper.utc_now),
                ),
                (
                    "bank_problem",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="assets",
                        to="reejudge.bankproblem",
                    ),
                ),
            ],
            options={
                "db_table": "oj_bank_problem_asset",
            },
        ),
        migrations.AddConstraint(
            model_name="bankproblemasset",
            constraint=models.UniqueConstraint(
                fields=("bank_problem", "filename"),
                name="uq_oj_bank_asset_problem_filename",
            ),
        ),
        migrations.AddField(
            model_name="problemconfig",
            name="bank_problem",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="placements",
                to="reejudge.bankproblem",
            ),
        ),
        migrations.AddField(
            model_name="problemconfig",
            name="grading_spec_override",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="overriding_placements",
                to="reejudge.gradingspec",
            ),
        ),
        migrations.AddField(
            model_name="testcasebundle",
            name="grading_spec",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="bundles",
                to="reejudge.gradingspec",
            ),
        ),
        migrations.RunPython(
            _backfill_bank_problems_and_specs,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="problemconfig",
            name="bank_problem",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="placements",
                to="reejudge.bankproblem",
            ),
        ),
        migrations.AlterField(
            model_name="testcasebundle",
            name="grading_spec",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="bundles",
                to="reejudge.gradingspec",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="problemconfig",
            name="uq_oj_problem_course_statement_key",
        ),
        migrations.RemoveConstraint(
            model_name="testcasebundle",
            name="uq_oj_bundle_problem_sha256",
        ),
        migrations.AddConstraint(
            model_name="testcasebundle",
            constraint=models.UniqueConstraint(
                fields=("grading_spec", "sha256"),
                name="uq_oj_bundle_spec_sha256",
            ),
        ),
        migrations.RemoveField(model_name="problemconfig", name="active_bundle"),
        migrations.RemoveField(model_name="problemconfig", name="allowed_languages"),
        migrations.RemoveField(model_name="problemconfig", name="checker_type"),
        migrations.RemoveField(model_name="problemconfig", name="float_epsilon"),
        migrations.RemoveField(model_name="problemconfig", name="grading_type"),
        migrations.RemoveField(model_name="problemconfig", name="memory_limit_kb"),
        migrations.RemoveField(model_name="problemconfig", name="scoring_style"),
        migrations.RemoveField(model_name="problemconfig", name="starter_code"),
        migrations.RemoveField(model_name="problemconfig", name="statement_usage_key"),
        migrations.RemoveField(model_name="problemconfig", name="time_limit_ms"),
        migrations.RemoveField(model_name="testcasebundle", name="problem"),
    ]
