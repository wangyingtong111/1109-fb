from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0019_audiobook"),
    ]

    operations = [
        migrations.CreateModel(
            name="SupplementaryImport",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("name", models.CharField(max_length=100)),
                (
                    "note",
                    models.CharField(blank=True, max_length=100, null=True),
                ),
                (
                    "price",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        max_digits=10,
                        null=True,
                    ),
                ),
            ],
        ),
    ]
