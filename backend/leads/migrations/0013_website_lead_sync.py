import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("leads", "0012_add_call_schedule_form_sent_statuses")]

    operations = [
        migrations.CreateModel(
            name="WebsiteLeadCheckpoint",
            fields=[
                ("source", models.CharField(max_length=40, primary_key=True, serialize=False)),
                ("scanned_until", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="WebsiteLeadSubmission",
            fields=[
                ("source_key", models.CharField(max_length=200, primary_key=True, serialize=False)),
                (
                    "lead",
                    models.OneToOneField(
                        null=True, on_delete=django.db.models.deletion.SET_NULL, to="leads.lead"
                    ),
                ),
            ],
        ),
    ]
