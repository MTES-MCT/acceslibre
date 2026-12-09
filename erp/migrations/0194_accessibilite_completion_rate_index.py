from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("erp", "0193_erptransferrequest"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="accessibilite",
            index=models.Index(fields=["completion_rate"], name="erp_access_completion_rate_idx"),
        ),
    ]
