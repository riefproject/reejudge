from __future__ import annotations

from django.db import migrations, models

from reejudge.modules.problems.helpers.slug_helper import build_unique_slug_candidate


def _deduplicate_bank_problem_slugs(apps, schema_editor) -> None:
    del schema_editor
    BankProblem = apps.get_model("reejudge", "BankProblem")
    ProblemConfig = apps.get_model("reejudge", "ProblemConfig")
    SubmissionReadModel = apps.get_model("reejudge", "SubmissionReadModel")

    seen: set[str] = set()
    for bank in BankProblem.objects.all().order_by("id"):
        unique_slug = build_unique_slug_candidate(bank.slug, seen)
        seen.add(unique_slug)
        if bank.slug != unique_slug:
            bank.slug = unique_slug
            bank.save(update_fields=["slug"])

            placement_ids = list(
                ProblemConfig.objects.filter(bank_problem_id=bank.id).values_list("id", flat=True)
            )
            if placement_ids:
                ProblemConfig.objects.filter(id__in=placement_ids).update(slug=unique_slug)
                SubmissionReadModel.objects.filter(problem_id__in=placement_ids).update(
                    problem_slug=unique_slug
                )


class Migration(migrations.Migration):
    dependencies = [
        ("reejudge", "0011_flatten_grading_spec_into_bank_problem"),
    ]

    operations = [
        migrations.RunPython(
            _deduplicate_bank_problem_slugs,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="bankproblem",
            name="slug",
            field=models.CharField(max_length=128, unique=True),
        ),
    ]
