from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import AuthenticationFailed


class ExpiringTokenAuthentication(TokenAuthentication):
    """Expire API tokens after a configurable lifetime and require a fresh login."""

    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        max_age_days = max(1, int(getattr(settings, "API_TOKEN_MAX_AGE_DAYS", 30)))
        if token.created < timezone.now() - timedelta(days=max_age_days):
            token.delete()
            raise AuthenticationFailed("انتهت جلسة الدخول؛ يرجى تسجيل الدخول مرة أخرى.")
        return user, token
