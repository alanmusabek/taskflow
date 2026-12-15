from django.db import migrations


class Migration(migrations.Migration):
    """TeamMeeting.description was renamed to agenda in the model."""

    dependencies = [
        ("teams", "0002_teammeeting"),
    ]

    operations = [
        migrations.RenameField(
            model_name="teammeeting",
            old_name="description",
            new_name="agenda",
        ),
    ]
