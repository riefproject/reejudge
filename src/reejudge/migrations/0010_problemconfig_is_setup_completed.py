from __future__ import annotations

from django.db import migrations, models


def _mark_existing_problems_setup_completed(apps, schema_editor) -> None:  # type: ignore[no-untyped-def]
    del schema_editor
    ProblemConfig = apps.get_model("reejudge", "ProblemConfig")
    ProblemConfig.objects.filter(is_setup_completed=False).update(is_setup_completed=True)


class Migration(migrations.Migration):
    dependencies = [
        ("reejudge", "0009_bank_problem_and_grading_spec"),
    ]

    operations = [
        migrations.AddField(
            model_name="problemconfig",
            name="is_setup_completed",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(
            _mark_existing_problems_setup_completed,
            migrations.RunPython.noop,
        ),
    ]
