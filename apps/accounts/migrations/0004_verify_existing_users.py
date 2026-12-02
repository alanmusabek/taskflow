from django.db import migrations


def verify_existing_users(apps, schema_editor):
    # Users created during the midterm had no email verification.
    # Mark them as verified so they can still log in.
    User = apps.get_model("accounts", "User")
    User.objects.update(is_email_verified=True)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0003_user_language_and_email_verification"),
    ]

    operations = [
        migrations.RunPython(verify_existing_users, migrations.RunPython.noop),
    ]
