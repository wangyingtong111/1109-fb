from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reversion", "0002_add_index_on_version_for_content_type_and_db"),
    ]

    operations = [
        migrations.AddField(
            model_name="version",
            name="object_key",
            field=models.CharField(
                blank=True,
                db_index=True,
                default="",
                help_text="Stable key of the business object under version control.",
                max_length=191,
            ),
        ),
    ]
