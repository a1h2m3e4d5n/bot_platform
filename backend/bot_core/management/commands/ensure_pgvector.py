from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Ensure the pgvector extension exists when PostgreSQL is selected."

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            self.stdout.write(self.style.WARNING(
                f"Database vendor is '{connection.vendor}'; pgvector is not required."
            ))
            return

        try:
            with connection.cursor() as cursor:
                cursor.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        except Exception as exc:
            raise CommandError(
                "Could not enable pgvector. Ensure pgvector is installed on the PostgreSQL "
                "server and the configured database user can create extensions. "
                f"Original error: {exc}"
            ) from exc

        self.stdout.write(self.style.SUCCESS("pgvector extension is ready."))
