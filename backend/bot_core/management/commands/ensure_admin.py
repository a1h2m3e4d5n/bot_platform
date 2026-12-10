from django.core.management.base import BaseCommand
from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token


class Command(BaseCommand):
    help = "Create or verify the platform superuser account"

    def handle(self, *args, **options):
        User = get_user_model()
        email = settings.ADMIN_EMAIL.strip().lower()
        password = settings.ADMIN_PASSWORD
        user, created = User.objects.get_or_create(
            username=email,
            defaults={"email": email, "is_staff": True, "is_superuser": True},
        )
        changed = False
        if not user.email:
            user.email = email
            changed = True
        if not user.is_staff:
            user.is_staff = True
            changed = True
        if not user.is_superuser:
            user.is_superuser = True
            changed = True
        if created:
            user.set_password(password)
            changed = True
        if changed:
            user.save()
        Token.objects.get_or_create(user=user)
        self.stdout.write(
            self.style.SUCCESS(
                f"Platform administrator {'created' if created else 'verified'}: {email}"
            )
        )
