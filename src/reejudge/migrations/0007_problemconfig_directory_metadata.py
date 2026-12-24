from __future__ import annotations

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps


def backfill_problem_titles(
    apps: StateApps,
    schema_editor: BaseDatabaseSchemaEditor,
) -> None:
    del schema_editor
    problem_model = apps.get_model("reejudge", "ProblemConfig")
    for problem in problem_model.objects.filter(title="").only("id", "slug"):
        problem.title = problem.slug
        problem.save(update_fields=["title"])


class Migration(migrations.Migration):
    dependencies = [
        ("reejudge", "0006_problemconfig_statement_usage_key"),
    ]

    operations = [
        migrations.AddField(
            model_name="problemconfig",
            name="chapter",
            field=models.CharField(blank=True, db_index=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="problemconfig",
            name="title",
            field=models.CharField(blank=True, db_index=True, default="", max_length=255),
        ),
        migrations.AlterField(
            model_name="problemconfig",
            name="slug",
            field=models.CharField(db_index=True, max_length=128),
        ),
        migrations.RunPython(backfill_problem_titles, migrations.RunPython.noop),
    ]
