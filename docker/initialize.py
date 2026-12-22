"""Initialize the Compose database before Gunicorn accepts connections."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import django
from django.core.management import call_command
from django.db import connection


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()

    # Test the schema before migrating. Even a shop whose last product or
    # account was deliberately deleted still has tables and must stay empty.
    fresh = not connection.introspection.table_names(include_views=True)
    call_command("migrate", interactive=False)
    if not fresh:
        print("Existing database detected. Skipping initial seed.")
        return

    # The command prints newly generated passwords once. Keep that output in
    # the private state volume, never in Compose logs or web-accessible files.
    report = Path("/var/lib/marketplace/seed-logins.txt")
    with NamedTemporaryFile(mode="w", dir=report.parent, delete=False) as output:
        call_command("seed_marketplace", demo=os.getenv("SEED_DEMO", "1") == "1", stdout=output)
    Path(output.name).replace(report)
    print(f"Initial seed complete. Private account and auction details: {report}")


if __name__ == "__main__":
    main()
