from django.db import migrations, models


def rename(apps, schema_editor):
    """Runs sent to production's backend went, since 3 December 2026, to the dictionary service;
    staging's backend holds no dictionary any more."""

    runs = apps.get_model("catalog", "LexiconPublishRun")
    runs.objects.filter(target="staging").delete()
    runs.objects.filter(target="prod").update(target="dictionary")


class Migration(migrations.Migration):
    dependencies = [("catalog", "0063_outside_requests")]

    operations = [
        migrations.RunPython(rename, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="lexiconpublishrun",
            name="target",
            field=models.CharField(
                choices=[("local", "Local"), ("dictionary", "Dictionary")], max_length=16
            ),
        ),
    ]
