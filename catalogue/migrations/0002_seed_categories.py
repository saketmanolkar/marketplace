# RunPython supplies the historical model registry when this migration runs.
from django.db import migrations


def seed_categories(apps, schema_editor):
    # Use the category definition and database connection for this point in migration history.
    Category = apps.get_model("catalogue", "Category")
    categories = Category.objects.using(schema_editor.connection.alias)
    for code in ("STRING", "PERCUSSION", "KEYBOARD", "WIND"):
        categories.get_or_create(name=code)


class Migration(migrations.Migration):
    dependencies = [("catalogue", "0001_initial")]

    operations = [
        # Keep categories on rollback. Existing listings may already reference them.
        migrations.RunPython(seed_categories, reverse_code=migrations.RunPython.noop),
    ]
