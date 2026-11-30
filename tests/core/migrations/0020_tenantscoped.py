from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0019_audiobook"),
    ]

    operations = [
        migrations.CreateModel(
            name="TenantScoped",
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
                ("tenant", models.CharField(max_length=100)),
                ("code", models.CharField(max_length=100)),
                ("title", models.CharField(max_length=100)),
            ],
            options={
                "unique_together": {("tenant", "code")},
            },
        ),
    ]
