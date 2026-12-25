from __future__ import annotations

import django.db.models.deletion
from django.db import migrations, models

import reejudge.modules.problems.models.bank_problem_model


def _flatten_specs_into_bank_problems(apps, schema_editor) -> None:
    del schema_editor
    from reejudge.modules.problems.helpers.statement_render_helper import (
        rewrite_statement_asset_urls,
    )

    BankProblem = apps.get_model("reejudge", "BankProblem")
    BankProblemAsset = apps.get_model("reejudge", "BankProblemAsset")
    ProblemConfig = apps.get_model("reejudge", "ProblemConfig")
    TestcaseBundle = apps.get_model("reejudge", "TestcaseBundle")

    # 1. Copy each BankProblem's default_grading_spec onto BankProblem and re-home its bundles.
    for bank in BankProblem.objects.select_related("default_grading_spec").order_by("id"):
        spec = bank.default_grading_spec
        bank.active_bundle_id = spec.active_bundle_id
        bank.grading_type = spec.grading_type
        bank.scoring_style = spec.scoring_style
        bank.checker_type = spec.checker_type
        bank.float_epsilon = spec.float_epsilon
        bank.time_limit_ms = spec.time_limit_ms
        bank.memory_limit_kb = spec.memory_limit_kb
        bank.allowed_languages = list(spec.allowed_languages or [])
        bank.starter_code = dict(spec.starter_code or {})
        bank.save(
            update_fields=[
                "active_bundle",
                "grading_type",
                "scoring_style",
                "checker_type",
                "float_epsilon",
                "time_limit_ms",
                "memory_limit_kb",
                "allowed_languages",
                "starter_code",
            ]
        )
        TestcaseBundle.objects.filter(grading_spec_id=spec.id).update(bank_problem_id=bank.id)

    # 2. Auto-fork any placement that previously had a grading_spec_override so zero data is lost.
    overridden_placements = (
        ProblemConfig.objects.select_related("bank_problem", "grading_spec_override")
        .filter(grading_spec_override_id__isnull=False)
        .order_by("id")
    )
    for placement in overridden_placements:
        src_bank = placement.bank_problem
        override_spec = placement.grading_spec_override
        forked = BankProblem.objects.create(
            slug=placement.slug or f"{src_bank.slug}-fork",
            title=placement.title or f"{src_bank.title} (Fork)",
            statement_format=src_bank.statement_format,
            statement_source=src_bank.statement_source,
            statement_html=src_bank.statement_html,
            active_bundle_id=override_spec.active_bundle_id,
            grading_type=override_spec.grading_type,
            scoring_style=override_spec.scoring_style,
            checker_type=override_spec.checker_type,
            float_epsilon=override_spec.float_epsilon,
            time_limit_ms=override_spec.time_limit_ms,
            memory_limit_kb=override_spec.memory_limit_kb,
            allowed_languages=list(override_spec.allowed_languages or []),
            starter_code=dict(override_spec.starter_code or {}),
            forked_from_id=src_bank.id,
            owner_user_id=src_bank.owner_user_id,
            visibility=src_bank.visibility,
            default_grading_spec_id=override_spec.id,
        )
        for asset in BankProblemAsset.objects.filter(bank_problem_id=src_bank.id):
            BankProblemAsset.objects.create(
                bank_problem_id=forked.id,
                filename=asset.filename,
                content_type=asset.content_type,
                size_bytes=asset.size_bytes,
                storage_path=asset.storage_path,
                uploaded_by_user_id=asset.uploaded_by_user_id,
            )
        rewritten_src = rewrite_statement_asset_urls(
            src_bank.statement_source,
            src_bank.id,
            forked.id,
        )
        rewritten_html = rewrite_statement_asset_urls(
            src_bank.statement_html,
            src_bank.id,
            forked.id,
        )
        if rewritten_src != src_bank.statement_source or rewritten_html != src_bank.statement_html:
            forked.statement_source = rewritten_src
            forked.statement_html = rewritten_html
            forked.save(update_fields=["statement_source", "statement_html"])

        TestcaseBundle.objects.filter(grading_spec_id=override_spec.id).update(
            bank_problem_id=forked.id
        )
        placement.bank_problem_id = forked.id
        placement.grading_spec_override_id = None
        placement.save(update_fields=["bank_problem", "grading_spec_override"])


class Migration(migrations.Migration):
    dependencies = [
        ("reejudge", "0010_problemconfig_is_setup_completed"),
    ]

    operations = [
        migrations.AddField(
            model_name="bankproblem",
            name="active_bundle",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="reejudge.testcasebundle",
            ),
        ),
        migrations.AddField(
            model_name="bankproblem",
            name="allowed_languages",
            field=models.JSONField(
                default=reejudge.modules.problems.models.bank_problem_model.default_allowed_languages
            ),
        ),
        migrations.AddField(
            model_name="bankproblem",
            name="checker_type",
            field=models.CharField(
                choices=[
                    ("DIFF", "DIFF"),
                    ("FLOAT_EPSILON", "FLOAT_EPSILON"),
                    ("CUSTOM_SCORER", "CUSTOM_SCORER"),
                ],
                default="DIFF",
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="bankproblem",
            name="float_epsilon",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="bankproblem",
            name="grading_type",
            field=models.CharField(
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
        migrations.AddField(
            model_name="bankproblem",
            name="memory_limit_kb",
            field=models.IntegerField(default=262144),
        ),
        migrations.AddField(
            model_name="bankproblem",
            name="scoring_style",
            field=models.CharField(
                choices=[("ICPC", "ICPC"), ("IOI", "IOI")],
                default="IOI",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="bankproblem",
            name="starter_code",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="bankproblem",
            name="time_limit_ms",
            field=models.IntegerField(default=2000),
        ),
        migrations.AddField(
            model_name="testcasebundle",
            name="bank_problem",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="bundles",
                to="reejudge.bankproblem",
            ),
        ),
        migrations.RunPython(
            _flatten_specs_into_bank_problems,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="testcasebundle",
            name="bank_problem",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="bundles",
                to="reejudge.bankproblem",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="testcasebundle",
            name="uq_oj_bundle_spec_sha256",
        ),
        migrations.AddConstraint(
            model_name="testcasebundle",
            constraint=models.UniqueConstraint(
                fields=("bank_problem", "sha256"),
                name="uq_oj_bundle_bank_sha256",
            ),
        ),
        migrations.RemoveField(
            model_name="testcasebundle",
            name="grading_spec",
        ),
        migrations.RemoveField(
            model_name="problemconfig",
            name="grading_spec_override",
        ),
        migrations.RemoveField(
            model_name="bankproblem",
            name="default_grading_spec",
        ),
        migrations.DeleteModel(
            name="GradingSpec",
        ),
    ]
